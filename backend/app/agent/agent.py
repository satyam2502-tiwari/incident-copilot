"""Main investigation loop connecting the LLM, runbook search, and MCP tools."""

import json
import logging
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass

from app.agent.llm import (
    RETRYABLE_STATUS_CODES,
    DailyQuotaError,
    LLMRetryError,
)
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.tools import ALLOWED_TOOLS
from app.tracing import NoOpTracer, SpanContext

log = logging.getLogger("incident-agent")

MAX_TOOL_CALLS_PER_STEP = 6
MAX_TOTAL_TOOL_CALLS = 16
PREVIEW_CHARS = 120
VALID_CAUSE_CATEGORIES = frozenset(
    {"high_memory", "database_connections", "bad_deployment", "healthy", "unknown"}
)


@dataclass
class AgentResult:
    final_answer: str
    steps: list[dict]
    stopped_reason: str  # "answered", "max_steps", or "error"
    llm_calls: int = 0
    total_tokens: int | None = None
    num_steps: int = 0
    trace_handle: object = None


def _reply_tokens(reply) -> int | None:
    total = getattr(reply, "total_tokens", None)
    if total is not None:
        return total
    prompt = getattr(reply, "prompt_tokens", None)
    output = getattr(reply, "output_tokens", None)
    if prompt is not None or output is not None:
        return (prompt or 0) + (output or 0)
    return None


def _preview(text: str, limit: int = PREVIEW_CHARS) -> str:
    single_line = " ".join(text.split())
    if len(single_line) <= limit:
        return single_line
    return single_line[: limit - 3] + "..."


def _wrap_tool_data(tool_name: str, raw_output: str) -> str:
    """Wrap tool output so the model clearly sees it as untrusted data."""
    return f'<tool_data tool="{tool_name}">\n{raw_output}\n</tool_data>'


def _has_successful_tool_call(steps: list[dict]) -> bool:
    for step in steps:
        if step.get("refused") or step.get("skipped"):
            continue
        if not str(step.get("result", "")).lstrip().startswith("Error"):
            return True
    return False


def _is_temporary_or_quota_error(exc: Exception) -> bool:
    if isinstance(exc, (LLMRetryError, DailyQuotaError)):
        return True
    for attr in ("code", "status_code"):
        if getattr(exc, attr, None) in RETRYABLE_STATUS_CODES:
            return True
    text = str(exc).lower()
    return any(
        marker in text
        for marker in (
            "daily quota",
            "429",
            "500",
            "502",
            "503",
            "504",
            "unavailable",
            "resource_exhausted",
            "too many requests",
            "time limit",
        )
    )


def _build_partial_summary(steps: list[dict]) -> str:
    """Build a plain-text evidence summary in code when the LLM is unavailable."""
    lines = [
        "The AI model became unavailable before finishing. "
        "This is the evidence collected so far. No diagnosis was produced.",
        "",
    ]
    for step in steps:
        lines.append(f"- {step['tool']}: {step['result_preview']}")
    return "\n".join(lines)


def _get_deadline(timeout_seconds: float | None) -> float | None:
    if timeout_seconds is None:
        raw = os.environ.get("INVESTIGATION_TIMEOUT_SECONDS", "").strip()
        if raw:
            try:
                timeout_seconds = float(raw)
            except ValueError:
                timeout_seconds = None
    if timeout_seconds is not None and timeout_seconds > 0:
        return time.monotonic() + timeout_seconds
    return None


def _extract_cause_category(answer: str) -> str:
    matches = re.findall(
        r"^\s*CAUSE_CATEGORY\s*:\s*(.+?)\s*$",
        answer or "",
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if not matches:
        return "unknown"
    token = matches[-1].strip().strip("`*\"'.,").split()[0].lower()
    return token if token in VALID_CAUSE_CATEGORIES else "unknown"


def _safe_trace_call(fn, op_name: str, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        log.warning("Tracing %s failed: %s", op_name, type(exc).__name__)
        return None


@contextmanager
def _safe_span(tracer, handle, name: str, input_data=None, metadata=None):
    cm = None
    ctx = None
    try:
        cm = tracer.span(handle, name, input_data=input_data, metadata=metadata)
        ctx = cm.__enter__()
    except Exception as exc:
        log.warning("Tracing span start failed: %s", type(exc).__name__)
        cm = None
        ctx = SpanContext(metadata=dict(metadata or {}))
    try:
        yield ctx
    finally:
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception as exc:
                log.warning("Tracing span end failed: %s", type(exc).__name__)


def _extract_runbook_names(raw_output: str) -> list[str]:
    try:
        parsed = json.loads(raw_output)
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    return [
        str(item["source"])
        for item in parsed
        if isinstance(item, dict) and item.get("source")
    ]


def _finish_trace(tracer, handle, result: AgentResult, started: float, scenario: str, model_name: str):
    executed_tools = sum(
        1 for s in result.steps if not s.get("refused") and not s.get("skipped")
    )
    cause = (
        "unknown"
        if result.stopped_reason == "llm_unavailable"
        else _extract_cause_category(result.final_answer)
    )
    _safe_trace_call(
        tracer.end_trace,
        "end_trace",
        handle,
        output=result.final_answer,
        metadata={
            "scenario": scenario,
            "model": model_name,
            "cause_category": cause,
            "stopped_reason": result.stopped_reason,
            "total_tool_calls": executed_tools,
            "total_seconds": round(time.monotonic() - started, 2),
        },
        errored=(result.stopped_reason != "answered"),
    )


def run_agent(
    alert: str,
    llm,
    tools,
    max_steps: int = 6,
    timeout_seconds: float | None = None,
    tracer=None,
    scenario: str | None = None,
    model_name: str | None = None,
    tags: list[str] | None = None,
    end_trace: bool = True,
) -> AgentResult:
    """Run up to max_steps of tool-calling investigation, then return AgentResult."""
    active_tracer = tracer if tracer is not None else NoOpTracer()
    active_scenario = scenario or ""
    active_model = model_name or getattr(llm, "model", "") or ""
    trace_tags = list(tags) if tags is not None else ([active_scenario] if active_scenario else [])
    run_started = time.monotonic()

    handle = _safe_trace_call(
        active_tracer.start_trace,
        "start_trace",
        "investigation",
        metadata={"scenario": active_scenario, "model": active_model},
        input_data=alert,
        tags=trace_tags,
    )

    messages = [{"role": "user", "content": alert}]
    tool_defs = tools.tool_definitions()
    steps: list[dict] = []
    total_tool_calls = 0
    llm_calls = 0
    num_steps = 0
    known_tokens = 0
    saw_token_counts = False
    deadline = _get_deadline(timeout_seconds)

    def _return(result: AgentResult) -> AgentResult:
        result.trace_handle = handle
        if end_trace:
            _finish_trace(
                active_tracer,
                handle,
                result,
                run_started,
                active_scenario,
                active_model,
            )
        return result

    for step_num in range(1, max_steps + 1):
        if deadline is not None and time.monotonic() >= deadline:
            if _has_successful_tool_call(steps):
                return _return(
                    AgentResult(
                        final_answer=_build_partial_summary(steps),
                        steps=steps,
                        stopped_reason="llm_unavailable",
                        llm_calls=llm_calls,
                        total_tokens=known_tokens if saw_token_counts else None,
                        num_steps=num_steps,
                    )
                )
            return _return(
                AgentResult(
                    final_answer="Agent stopped due to an LLM error: investigation time limit reached.",
                    steps=steps,
                    stopped_reason="error",
                    llm_calls=llm_calls,
                    total_tokens=known_tokens if saw_token_counts else None,
                    num_steps=num_steps,
                )
            )

        num_steps = step_num
        call_started = time.monotonic()
        try:
            reply = llm.generate(SYSTEM_PROMPT, messages, tool_defs)
        except Exception as exc:
            call_duration = time.monotonic() - call_started
            log.error("Step %d: LLM call failed: %s", step_num, exc)
            _safe_trace_call(
                active_tracer.llm_call,
                "llm_call",
                handle,
                step=step_num,
                model=active_model,
                duration_seconds=call_duration,
                error=str(exc),
            )
            if _is_temporary_or_quota_error(exc) and _has_successful_tool_call(steps):
                return _return(
                    AgentResult(
                        final_answer=_build_partial_summary(steps),
                        steps=steps,
                        stopped_reason="llm_unavailable",
                        llm_calls=llm_calls,
                        total_tokens=known_tokens if saw_token_counts else None,
                        num_steps=num_steps,
                    )
                )
            return _return(
                AgentResult(
                    final_answer=f"Agent stopped due to an LLM error: {exc}",
                    steps=steps,
                    stopped_reason="error",
                    llm_calls=llm_calls,
                    total_tokens=known_tokens if saw_token_counts else None,
                    num_steps=num_steps,
                )
            )

        call_duration = time.monotonic() - call_started
        llm_calls += 1
        call_tokens = _reply_tokens(reply)
        if call_tokens is not None:
            known_tokens += call_tokens
            saw_token_counts = True

        model_used = getattr(reply, "model_used", None) or active_model
        used_fallback = bool(getattr(reply, "used_fallback", False))
        _safe_trace_call(
            active_tracer.llm_call,
            "llm_call",
            handle,
            step=step_num,
            model=model_used,
            duration_seconds=call_duration,
            prompt_tokens=getattr(reply, "prompt_tokens", None),
            output_tokens=getattr(reply, "output_tokens", None),
            used_fallback=used_fallback,
            output_preview=reply.text
            or (
                f"Requested {len(reply.tool_calls)} tool call(s)"
                if reply.tool_calls
                else None
            ),
        )

        if not reply.tool_calls:
            log.info("Step %d: model returned final answer", step_num)
            return _return(
                AgentResult(
                    final_answer=reply.text or "",
                    steps=steps,
                    stopped_reason="answered",
                    llm_calls=llm_calls,
                    total_tokens=known_tokens if saw_token_counts else None,
                    num_steps=num_steps,
                )
            )

        messages.append(
            {
                "role": "assistant",
                "content": reply.text,
                "tool_calls": reply.tool_calls,
            }
        )

        # Enforce per-step (6) and per-run (16) limits; never drop skipped calls silently.
        for index, call in enumerate(reply.tool_calls):
            call_id = call.get("id") or f"call_{step_num}_{index}"
            name = call.get("name", "")
            args = call.get("args") or {}

            refused = False
            skipped = False

            with _safe_span(
                active_tracer,
                handle,
                f"tool:{name}",
                input_data=args,
            ) as span_ctx:
                if total_tool_calls >= MAX_TOTAL_TOOL_CALLS:
                    skipped = True
                    span_ctx.status = "skipped"
                    raw_output = (
                        f"Error: skipped '{name}' (total limit of {MAX_TOTAL_TOOL_CALLS} "
                        "calls per run reached). Answer using current evidence."
                    )
                elif index >= MAX_TOOL_CALLS_PER_STEP:
                    skipped = True
                    span_ctx.status = "skipped"
                    raw_output = (
                        f"Error: skipped '{name}' (per-step limit of {MAX_TOOL_CALLS_PER_STEP} "
                        "calls reached). Request it in your next step."
                    )
                elif name not in ALLOWED_TOOLS:
                    refused = True
                    span_ctx.status = "refused"
                    raw_output = (
                        f"Error: tool '{name}' is not allowed. "
                        f"Allowed tools: {', '.join(sorted(ALLOWED_TOOLS))}"
                    )
                else:
                    total_tool_calls += 1
                    try:
                        raw_output = str(tools.call(name, args))
                        if raw_output.lstrip().startswith("Error"):
                            span_ctx.status = "error"
                            span_ctx.error = raw_output
                        else:
                            span_ctx.status = "ok"
                            if name == "search_runbooks":
                                span_ctx.metadata["runbooks"] = _extract_runbook_names(
                                    raw_output
                                )
                    except Exception as exc:
                        span_ctx.status = "error"
                        span_ctx.error = str(exc)
                        raw_output = f"Error running tool '{name}': {exc}"

                span_ctx.output = raw_output

            preview = _preview(raw_output)
            log.info(
                "Step %d: tool=%s args=%s preview=%s",
                step_num,
                name,
                args,
                preview,
            )

            steps.append(
                {
                    "tool": name,
                    "args": args,
                    "result": raw_output,
                    "result_preview": preview,
                    "refused": refused,
                    "skipped": skipped,
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": _wrap_tool_data(name, raw_output),
                }
            )

    # Max steps reached: ask the model once more to summarize with no tools.
    messages.append(
        {
            "role": "user",
            "content": (
                "You have reached the maximum number of investigation steps. "
                "Write your final answer now using only the evidence already gathered, "
                "following the required markdown format."
            ),
        }
    )
    final_started = time.monotonic()
    try:
        final_reply = llm.generate(SYSTEM_PROMPT, messages, [])
        final_duration = time.monotonic() - final_started
        llm_calls += 1
        call_tokens = _reply_tokens(final_reply)
        if call_tokens is not None:
            known_tokens += call_tokens
            saw_token_counts = True
        _safe_trace_call(
            active_tracer.llm_call,
            "llm_call",
            handle,
            step=max_steps + 1,
            model=getattr(final_reply, "model_used", None) or active_model,
            duration_seconds=final_duration,
            prompt_tokens=getattr(final_reply, "prompt_tokens", None),
            output_tokens=getattr(final_reply, "output_tokens", None),
            used_fallback=bool(getattr(final_reply, "used_fallback", False)),
            output_preview=final_reply.text,
        )
        final_text = final_reply.text or (
            "Reached maximum investigation steps without a final text summary."
        )
        return _return(
            AgentResult(
                final_answer=final_text,
                steps=steps,
                stopped_reason="max_steps",
                llm_calls=llm_calls,
                total_tokens=known_tokens if saw_token_counts else None,
                num_steps=num_steps,
            )
        )
    except Exception as exc:
        final_duration = time.monotonic() - final_started
        log.error("Final summary LLM call failed: %s", exc)
        _safe_trace_call(
            active_tracer.llm_call,
            "llm_call",
            handle,
            step=max_steps + 1,
            model=active_model,
            duration_seconds=final_duration,
            error=str(exc),
        )
        if _is_temporary_or_quota_error(exc) and _has_successful_tool_call(steps):
            return _return(
                AgentResult(
                    final_answer=_build_partial_summary(steps),
                    steps=steps,
                    stopped_reason="llm_unavailable",
                    llm_calls=llm_calls,
                    total_tokens=known_tokens if saw_token_counts else None,
                    num_steps=num_steps,
                )
            )
        return _return(
            AgentResult(
                final_answer=f"Agent stopped at max_steps; summary failed: {exc}",
                steps=steps,
                stopped_reason="error",
                llm_calls=llm_calls,
                total_tokens=known_tokens if saw_token_counts else None,
                num_steps=num_steps,
            )
        )
