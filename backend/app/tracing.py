"""Optional, redacting tracing layer backed by Langfuse (default: NoOpTracer)."""

import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

log = logging.getLogger("incident-tracing")

MAX_TRACE_TEXT_CHARS = 2000
TRUNCATED_SUFFIX = "... [truncated]"
DEFAULT_LANGFUSE_HOST = "https://cloud.langfuse.com"
DEFAULT_FLUSH_TIMEOUT_SECONDS = 2.0

_SECRET_ENV_VARS = (
    "APP_API_KEY",
    "GEMINI_API_KEY",
    "LANGFUSE_SECRET_KEY",
    "BACKEND_API_KEY",
)
_AIZA_RE = re.compile(r"AIza[^\s\"'<>]*")


def redact(text: str | None) -> str:
    """Scrub known secrets and truncate text to at most 2000 characters."""
    if text is None:
        return ""
    cleaned = str(text)
    cleaned = _AIZA_RE.sub("[REDACTED]", cleaned)

    for var_name in _SECRET_ENV_VARS:
        secret = os.environ.get(var_name, "").strip()
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")

    if len(cleaned) <= MAX_TRACE_TEXT_CHARS:
        return cleaned
    keep = MAX_TRACE_TEXT_CHARS - len(TRUNCATED_SUFFIX)
    return cleaned[:keep] + TRUNCATED_SUFFIX


def sanitize_value(value):
    """Recursively redact and truncate strings inside dicts and lists."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {str(k): sanitize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_value(item) for item in value]
    return redact(str(value))


@dataclass
class SpanContext:
    """Mutable state populated inside a tracer.span(...) block."""

    output: object = None
    metadata: dict = field(default_factory=dict)
    status: str = "ok"
    error: str | None = None


class Tracer:
    """Minimal provider-neutral tracing interface."""

    def start_trace(
        self,
        name: str,
        metadata: dict | None = None,
        input_data: object = None,
        tags: list[str] | None = None,
    ):
        return None

    @contextmanager
    def span(
        self,
        handle,
        name: str,
        input_data: object = None,
        metadata: dict | None = None,
    ):
        ctx = SpanContext(metadata=dict(metadata or {}))
        yield ctx

    def llm_call(
        self,
        handle,
        *,
        step: int,
        model: str,
        duration_seconds: float,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        used_fallback: bool = False,
        error: str | None = None,
        output_preview: str | None = None,
    ) -> None:
        return None

    def end_trace(
        self,
        handle,
        output: object = None,
        metadata: dict | None = None,
        errored: bool = False,
    ) -> None:
        return None

    def flush(self, timeout_seconds: float = DEFAULT_FLUSH_TIMEOUT_SECONDS) -> None:
        return None


class NoOpTracer(Tracer):
    """Default tracer that records nothing."""


class FakeTracer(Tracer):
    """In-memory tracer for unit tests."""

    def __init__(self):
        self.traces: list[dict] = []
        self.flushed: bool = False

    def start_trace(
        self,
        name: str,
        metadata: dict | None = None,
        input_data: object = None,
        tags: list[str] | None = None,
    ):
        record = {
            "name": name,
            "input": sanitize_value(input_data),
            "metadata": sanitize_value(metadata or {}),
            "tags": list(tags or []),
            "llm_calls": [],
            "spans": [],
            "output": None,
            "errored": False,
            "ended": False,
        }
        self.traces.append(record)
        return record

    @contextmanager
    def span(
        self,
        handle,
        name: str,
        input_data: object = None,
        metadata: dict | None = None,
    ):
        ctx = SpanContext(metadata=dict(metadata or {}))
        started = time.monotonic()
        try:
            yield ctx
        except Exception as exc:
            ctx.status = "error"
            ctx.error = redact(str(exc))
            raise
        finally:
            duration = round(time.monotonic() - started, 4)
            if isinstance(handle, dict):
                handle["spans"].append(
                    {
                        "name": name,
                        "input": sanitize_value(input_data),
                        "output": sanitize_value(ctx.output),
                        "metadata": sanitize_value(ctx.metadata),
                        "status": ctx.status,
                        "error": sanitize_value(ctx.error),
                        "duration_seconds": duration,
                    }
                )

    def llm_call(
        self,
        handle,
        *,
        step: int,
        model: str,
        duration_seconds: float,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        used_fallback: bool = False,
        error: str | None = None,
        output_preview: str | None = None,
    ) -> None:
        if isinstance(handle, dict):
            handle["llm_calls"].append(
                {
                    "name": "llm_call",
                    "step": step,
                    "model": model,
                    "duration_seconds": round(float(duration_seconds), 4),
                    "prompt_tokens": prompt_tokens,
                    "output_tokens": output_tokens,
                    "used_fallback": used_fallback,
                    "error": sanitize_value(error),
                    "output": sanitize_value(output_preview),
                }
            )

    def end_trace(
        self,
        handle,
        output: object = None,
        metadata: dict | None = None,
        errored: bool = False,
    ) -> None:
        if isinstance(handle, dict):
            handle["output"] = sanitize_value(output)
            if metadata:
                handle["metadata"].update(sanitize_value(metadata))
            handle["errored"] = bool(errored)
            handle["ended"] = True

    def flush(self, timeout_seconds: float = DEFAULT_FLUSH_TIMEOUT_SECONDS) -> None:
        self.flushed = True


class LangfuseTracer(Tracer):
    """Langfuse v5 OpenTelemetry tracer. This is the only class importing langfuse."""

    def __init__(
        self,
        public_key: str,
        secret_key: str,
        host: str = DEFAULT_LANGFUSE_HOST,
        timeout: int = 5,
    ):
        from langfuse import Langfuse, propagate_attributes

        self._propagate_attributes = propagate_attributes
        self.client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            base_url=host,
            host=host,
            timeout=timeout,
        )

    def start_trace(
        self,
        name: str,
        metadata: dict | None = None,
        input_data: object = None,
        tags: list[str] | None = None,
    ):
        try:
            clean_tags = [str(t) for t in (tags or []) if t]
            with self._propagate_attributes(
                tags=clean_tags or None,
                trace_name=name,
            ):
                root = self.client.start_observation(
                    name=name,
                    as_type="span",
                    input=sanitize_value(input_data),
                    metadata=sanitize_value(metadata or {}),
                )
            return {"root": root, "metadata": dict(metadata or {})}
        except Exception as exc:
            log.warning("Tracing start_trace failed: %s", type(exc).__name__)
            return None

    @contextmanager
    def span(
        self,
        handle,
        name: str,
        input_data: object = None,
        metadata: dict | None = None,
    ):
        ctx = SpanContext(metadata=dict(metadata or {}))
        obs = None
        started = time.monotonic()
        try:
            if isinstance(handle, dict) and handle.get("root") is not None:
                obs = handle["root"].start_observation(
                    name=name,
                    as_type="span",
                    input=sanitize_value(input_data),
                    metadata=sanitize_value(ctx.metadata),
                )
        except Exception as exc:
            log.warning("Tracing span start failed: %s", type(exc).__name__)
            obs = None

        try:
            yield ctx
        except Exception as exc:
            ctx.status = "error"
            ctx.error = redact(str(exc))
            raise
        finally:
            duration = round(time.monotonic() - started, 4)
            if obs is not None:
                try:
                    merged_meta = dict(ctx.metadata)
                    merged_meta["status"] = ctx.status
                    merged_meta["duration_seconds"] = duration
                    obs.update(
                        output=sanitize_value(ctx.output),
                        metadata=sanitize_value(merged_meta),
                        level="ERROR" if ctx.status == "error" else "DEFAULT",
                        status_message=redact(ctx.error) if ctx.error else None,
                    )
                    obs.end()
                except Exception as exc:
                    log.warning("Tracing span end failed: %s", type(exc).__name__)

    def llm_call(
        self,
        handle,
        *,
        step: int,
        model: str,
        duration_seconds: float,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        used_fallback: bool = False,
        error: str | None = None,
        output_preview: str | None = None,
    ) -> None:
        if not (isinstance(handle, dict) and handle.get("root") is not None):
            return
        try:
            usage = {}
            if prompt_tokens is not None:
                usage["input"] = int(prompt_tokens)
            if output_tokens is not None:
                usage["output"] = int(output_tokens)

            gen = handle["root"].start_observation(
                name="llm_call",
                as_type="generation",
                model=model or None,
                usage_details=usage or None,
                metadata=sanitize_value(
                    {
                        "step": step,
                        "used_fallback": used_fallback,
                        "duration_seconds": round(float(duration_seconds), 4),
                    }
                ),
                output=sanitize_value(output_preview),
                level="ERROR" if error else "DEFAULT",
                status_message=redact(error) if error else None,
            )
            gen.end()
        except Exception as exc:
            log.warning("Tracing llm_call failed: %s", type(exc).__name__)

    def end_trace(
        self,
        handle,
        output: object = None,
        metadata: dict | None = None,
        errored: bool = False,
    ) -> None:
        if not (isinstance(handle, dict) and handle.get("root") is not None):
            return
        try:
            merged_meta = dict(handle.get("metadata") or {})
            if metadata:
                merged_meta.update(metadata)
            handle["root"].update(
                output=sanitize_value(output),
                metadata=sanitize_value(merged_meta),
                level="ERROR" if errored else "DEFAULT",
            )
            handle["root"].end()
        except Exception as exc:
            log.warning("Tracing end_trace failed: %s", type(exc).__name__)

    def flush(self, timeout_seconds: float = DEFAULT_FLUSH_TIMEOUT_SECONDS) -> None:
        def _do_flush():
            try:
                self.client.flush()
            except Exception as exc:
                log.warning("Tracing flush failed: %s", type(exc).__name__)

        worker = threading.Thread(target=_do_flush, daemon=True)
        worker.start()
        worker.join(timeout=timeout_seconds)


def get_tracer() -> Tracer:
    """Return LangfuseTracer only when enabled and configured; otherwise NoOpTracer."""
    enabled = os.environ.get("LANGFUSE_ENABLED", "").strip().lower() == "true"
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY", "").strip()
    host = (
        os.environ.get("LANGFUSE_BASE_URL", "").strip()
        or os.environ.get("LANGFUSE_HOST", "").strip()
        or DEFAULT_LANGFUSE_HOST
    )

    if not enabled or not public_key or not secret_key:
        log.info("Langfuse tracing is off; using NoOpTracer.")
        return NoOpTracer()

    try:
        return LangfuseTracer(public_key=public_key, secret_key=secret_key, host=host)
    except Exception as exc:
        log.warning(
            "Failed to initialize LangfuseTracer (%s); falling back to NoOpTracer.",
            type(exc).__name__,
        )
        return NoOpTracer()
