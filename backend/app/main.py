"""FastAPI server exposing the Incident Copilot investigation agent."""

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.agent.agent import run_agent
from app.agent.llm import DailyQuotaError, LLMRetryError, create_llm
from app.agent.mcp_client import MCPClient
from app.agent.tools import ToolRegistry, _get_searcher
from app.config import Settings, load_settings
from app.limits import DailyQuotaCounter, RateLimiter, acquire_or_503
from app.schemas import (
    InvestigateRequest,
    InvestigationOut,
    parse_cause_category,
    valid_scenario_names,
)
from app.security import require_api_key
from app.storage import InvestigationStorage
from app.tracing import NoOpTracer, get_tracer

log = logging.getLogger("incident-api")

QUOTA_OR_OVERLOAD_DETAIL = (
    "The AI model is temporarily unavailable (quota or overload). Try again later."
)


def _is_quota_or_overload_message(text: str) -> bool:
    lower = (text or "").lower()
    return any(
        marker in lower
        for marker in (
            "daily quota",
            "429",
            "503",
            "unavailable",
            "resource_exhausted",
            "too many requests",
        )
    )


def _run_investigation_sync(
    alert: str,
    scenario: str,
    llm,
    searcher,
    mcp_client_factory=None,
    tracer=None,
):
    """Run the synchronous agent loop with a per-request MCP subprocess."""
    factory = mcp_client_factory or (lambda sc: MCPClient(scenario=sc))
    with factory(scenario) as mcp_client:
        tools = ToolRegistry(mcp_client=mcp_client, searcher=searcher)
        return run_agent(
            alert,
            llm=llm,
            tools=tools,
            tracer=tracer,
            scenario=scenario,
            model_name=getattr(llm, "model", "") or "",
            end_trace=False,
        )


def create_app(
    settings: Settings | None = None,
    llm=None,
    searcher=None,
    mcp_client_factory=None,
    tracer=None,
) -> FastAPI:
    """Build and configure the FastAPI application."""
    initial_settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        active_settings = getattr(app.state, "settings", None) or initial_settings
        app.state.settings = active_settings

        if not active_settings.app_api_key:
            log.warning(
                "APP_API_KEY is not set; API authentication is disabled (dev mode)."
            )

        storage = InvestigationStorage(active_settings.db_path)
        storage.init_db()
        app.state.storage = storage

        if getattr(app.state, "searcher", None) is None:
            app.state.searcher = searcher if searcher is not None else _get_searcher()

        if getattr(app.state, "llm", None) is None:
            app.state.llm = llm if llm is not None else create_llm()

        if getattr(app.state, "tracer", None) is None:
            app.state.tracer = tracer if tracer is not None else get_tracer()

        app.state.rate_limiter = RateLimiter(active_settings.rate_limit_per_minute)
        app.state.daily_counter = DailyQuotaCounter(
            active_settings.investigation_daily_limit
        )
        app.state.semaphore = asyncio.Semaphore(1)
        app.state.mcp_client_factory = mcp_client_factory
        try:
            yield
        finally:
            try:
                app.state.tracer.flush()
            except Exception as exc:
                log.warning("Tracer shutdown flush failed: %s", type(exc).__name__)

    app = FastAPI(title="Incident Copilot API", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=initial_settings.allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-API-Key"],
    )

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/scenarios", dependencies=[Depends(require_api_key)])
    async def list_scenarios():
        return {"scenarios": valid_scenario_names()}

    @app.post(
        "/investigate",
        response_model=InvestigationOut,
        dependencies=[Depends(require_api_key)],
    )
    async def investigate(body: InvestigateRequest, request: Request):
        client_ip = request.client.host if request.client else "unknown"
        app.state.rate_limiter.check(client_ip)
        app.state.daily_counter.check()

        semaphore: asyncio.Semaphore = app.state.semaphore
        await acquire_or_503(semaphore)
        active_tracer = getattr(app.state, "tracer", None) or NoOpTracer()
        model_name = getattr(app.state.llm, "model", "") or ""
        result = None
        trace_ended = False
        try:
            app.state.daily_counter.increment()
            started = time.monotonic()

            try:
                result = await run_in_threadpool(
                    _run_investigation_sync,
                    body.alert,
                    body.scenario,
                    app.state.llm,
                    app.state.searcher,
                    app.state.mcp_client_factory,
                    active_tracer,
                )
            except (DailyQuotaError, LLMRetryError) as exc:
                log.warning("Investigation failed due to LLM quota/overload: %s", exc)
                raise HTTPException(status_code=503, detail=QUOTA_OR_OVERLOAD_DETAIL)
            except HTTPException:
                raise
            except Exception:
                log.exception("Unexpected error during investigation")
                raise HTTPException(status_code=500, detail="Investigation failed")

            elapsed = round(time.monotonic() - started, 2)
            executed_tools = sum(
                1
                for step in result.steps
                if not step.get("refused") and not step.get("skipped")
            )

            if result.stopped_reason == "error":
                try:
                    active_tracer.end_trace(
                        result.trace_handle,
                        output=result.final_answer,
                        metadata={
                            "scenario": body.scenario,
                            "model": model_name,
                            "cause_category": "unknown",
                            "stopped_reason": result.stopped_reason,
                            "total_tool_calls": executed_tools,
                            "total_seconds": elapsed,
                        },
                        errored=True,
                    )
                    trace_ended = True
                except Exception as exc:
                    log.warning("Tracing end_trace failed: %s", type(exc).__name__)

                if _is_quota_or_overload_message(result.final_answer):
                    log.warning(
                        "Agent stopped with quota/overload error: %s",
                        result.final_answer,
                    )
                    raise HTTPException(status_code=503, detail=QUOTA_OR_OVERLOAD_DETAIL)
                log.error("Agent stopped with error: %s", result.final_answer)
                raise HTTPException(status_code=500, detail="Investigation failed")

            cause_category = (
                "unknown"
                if result.stopped_reason == "llm_unavailable"
                else parse_cause_category(result.final_answer)
            )
            record = {
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "scenario": body.scenario,
                "alert": body.alert,
                "final_answer": result.final_answer,
                "cause_category": cause_category,
                "steps": [
                    {
                        "tool": step["tool"],
                        "args": step["args"],
                        "result_preview": step["result_preview"],
                    }
                    for step in result.steps
                ],
                "stopped_reason": result.stopped_reason,
                "llm_calls": result.llm_calls,
                "total_tokens": result.total_tokens,
                "seconds": elapsed,
            }
            new_id = app.state.storage.save(record)
            try:
                active_tracer.end_trace(
                    result.trace_handle,
                    output=result.final_answer,
                    metadata={
                        "scenario": body.scenario,
                        "model": model_name,
                        "investigation_id": new_id,
                        "cause_category": cause_category,
                        "stopped_reason": result.stopped_reason,
                        "total_tool_calls": executed_tools,
                        "total_seconds": elapsed,
                    },
                    errored=(result.stopped_reason != "answered"),
                )
                trace_ended = True
            except Exception as exc:
                log.warning("Tracing end_trace failed: %s", type(exc).__name__)
            return InvestigationOut(id=new_id, **record)
        finally:
            if result is not None and result.trace_handle is not None and not trace_ended:
                try:
                    active_tracer.end_trace(
                        result.trace_handle,
                        output=result.final_answer,
                        metadata={"scenario": body.scenario, "model": model_name},
                        errored=True,
                    )
                except Exception as exc:
                    log.warning("Tracing end_trace cleanup failed: %s", type(exc).__name__)
            semaphore.release()

    @app.get(
        "/investigations",
        response_model=list[InvestigationOut],
        dependencies=[Depends(require_api_key)],
    )
    async def list_investigations(
        request: Request, limit: int = Query(default=20, ge=1, le=100)
    ):
        return request.app.state.storage.list_recent(limit=limit)

    @app.get(
        "/investigations/{investigation_id}",
        response_model=InvestigationOut,
        dependencies=[Depends(require_api_key)],
    )
    async def get_investigation(investigation_id: int, request: Request):
        record = request.app.state.storage.get(investigation_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Investigation not found")
        return record

    return app


app = create_app()
