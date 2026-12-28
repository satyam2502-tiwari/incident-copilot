"""Provider-neutral LLM wrapper. This is the only file that knows about Gemini."""

import logging
import os
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger("incident-llm")

ENV_PATH = Path(__file__).resolve().parents[3] / ".env"
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_OUTPUT_TOKENS = 2048

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
NON_RETRYABLE_STATUS_CODES = frozenset({400, 401, 403, 404})
DEFAULT_MAX_RETRIES = 4
FALLBACK_MAX_RETRIES = 2
DEFAULT_BASE_DELAY = 2.0
MAX_RETRY_DELAY = 60.0


@dataclass
class LLMReply:
    """Provider-neutral response returned by any LLM implementation."""

    text: str | None = None
    tool_calls: list[dict] = field(default_factory=list)
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    model_used: str | None = None
    used_fallback: bool = False


class LLMRetryError(RuntimeError):
    """Raised when temporary LLM errors persist past all retries."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class DailyQuotaError(RuntimeError):
    """Raised immediately when an API error indicates a daily/per-day quota limit."""


def _get_status_code(exc: Exception) -> int | None:
    """Read HTTP status code from google.genai.errors.APIError or similar exceptions."""
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    return None


def _parse_seconds(value) -> float | None:
    """Parse values like '12s', '5.5s', or 10 into seconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*s?\s*", str(value))
    if match:
        return float(match.group(1))
    return None


def _get_retry_delay(exc: Exception) -> float | None:
    """Extract server-suggested retry delay (Retry-After header or RetryInfo), if any."""
    direct = _parse_seconds(getattr(exc, "retry_delay", None))
    if direct is not None:
        return min(max(direct, 0.0), MAX_RETRY_DELAY)

    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers:
        header_val = headers.get("retry-after") or headers.get("Retry-After")
        parsed = _parse_seconds(header_val)
        if parsed is not None:
            return min(max(parsed, 0.0), MAX_RETRY_DELAY)

    details = getattr(exc, "details", None)
    if isinstance(details, dict):
        error_obj = details.get("error", details)
        info_list = error_obj.get("details") if isinstance(error_obj, dict) else None
        if isinstance(info_list, list):
            for item in info_list:
                if isinstance(item, dict) and "retryDelay" in item:
                    parsed = _parse_seconds(item["retryDelay"])
                    if parsed is not None:
                        return min(max(parsed, 0.0), MAX_RETRY_DELAY)
    return None


def _is_daily_quota_error(exc: Exception) -> bool:
    """Return True only when the error clearly mentions a daily or per-day quota."""
    parts = [str(exc)]
    for attr in ("message", "details"):
        val = getattr(exc, attr, None)
        if val:
            parts.append(str(val))
    combined = " ".join(parts)
    return bool(
        re.search(
            r"daily\s*(?:quota|limit)|per[-_\s]?day|requestsperday|tokensperday",
            combined,
            re.IGNORECASE,
        )
    )


def retry_with_backoff(
    call,
    max_retries: int = DEFAULT_MAX_RETRIES,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = MAX_RETRY_DELAY,
    sleep=time.sleep,
    jitter_fn=None,
    model_name: str | None = None,
    deadline: float | None = None,
    time_fn=time.monotonic,
):
    """Run `call()`, retrying temporary HTTP errors with exponential backoff.

    Only retries HTTP 429, 500, 502, 503, 504. Fails immediately on 400, 401,
    403, 404, daily quota limits, or unknown errors.
    """
    if jitter_fn is None:
        jitter_fn = lambda: random.uniform(0.0, 0.5)

    for attempt in range(max_retries + 1):
        if deadline is not None and time_fn() >= deadline:
            raise LLMRetryError(
                f"Investigation time limit reached before calling {model_name or 'model'}.",
                code=504,
            )
        try:
            return call()
        except Exception as exc:
            if _is_daily_quota_error(exc):
                label = model_name or "the configured model"
                raise DailyQuotaError(
                    f"Daily quota reached for {label}. "
                    "Try a different model, wait for reset, or enable billing."
                ) from exc

            status_code = _get_status_code(exc)

            if status_code in NON_RETRYABLE_STATUS_CODES or status_code not in RETRYABLE_STATUS_CODES:
                raise

            if attempt >= max_retries:
                raise LLMRetryError(
                    f"LLM call failed after {max_retries} retries (HTTP {status_code}): {exc}",
                    code=status_code,
                ) from exc

            suggested_delay = _get_retry_delay(exc)
            if suggested_delay is not None:
                wait_seconds = min(suggested_delay, max_delay)
            else:
                wait_seconds = min(base_delay * (2**attempt) + jitter_fn(), max_delay)

            if deadline is not None and (time_fn() + wait_seconds) >= deadline:
                raise LLMRetryError(
                    f"Investigation time limit reached before retry {attempt + 1} (HTTP {status_code}).",
                    code=status_code,
                ) from exc

            log.warning(
                "LLM temporary error (HTTP %s); retry %d/%d in %.2fs",
                status_code,
                attempt + 1,
                max_retries,
                wait_seconds,
            )
            sleep(wait_seconds)


def _is_retryable_or_quota_error(exc: Exception) -> bool:
    if isinstance(exc, (LLMRetryError, DailyQuotaError)):
        return True
    status_code = _get_status_code(exc)
    return status_code in RETRYABLE_STATUS_CODES


def call_with_fallback(
    models: list[str],
    call_model,
    primary_retries: int = DEFAULT_MAX_RETRIES,
    fallback_retries: int = FALLBACK_MAX_RETRIES,
    sleep=time.sleep,
    jitter_fn=None,
    deadline: float | None = None,
    time_fn=time.monotonic,
):
    """Try primary model then fallbacks in order; fail fast on 400/401/403/404."""
    if not models:
        raise ValueError("At least one model name is required.")

    for idx, model_name in enumerate(models):
        retries = primary_retries if idx == 0 else fallback_retries
        try:
            return retry_with_backoff(
                lambda m=model_name: call_model(m),
                max_retries=retries,
                sleep=sleep,
                jitter_fn=jitter_fn,
                model_name=model_name,
                deadline=deadline,
                time_fn=time_fn,
            )
        except Exception as exc:
            if not _is_retryable_or_quota_error(exc) or idx >= len(models) - 1:
                raise
            next_model = models[idx + 1]
            log.warning(
                "Model %s failed (%s); switching to fallback model %s",
                model_name,
                type(exc).__name__,
                next_model,
            )


class FakeLLM:
    """Test double that returns scripted LLMReply objects in order."""

    def __init__(self, replies: list[LLMReply]):
        self._replies = list(replies)
        self._index = 0
        self.recorded_calls: list[dict] = []

    def generate(
        self, system_prompt: str, messages: list[dict], tools: list[dict]
    ) -> LLMReply:
        self.recorded_calls.append(
            {
                "system_prompt": system_prompt,
                "messages": list(messages),
                "tools": list(tools),
            }
        )
        if self._index >= len(self._replies):
            raise RuntimeError("FakeLLM ran out of scripted replies.")
        reply = self._replies[self._index]
        self._index += 1
        return reply


def _order_tool_messages(
    tool_msgs: list[dict], expected_calls: list[dict] | None
) -> list[dict]:
    """Match consecutive tool results to the model's function calls in order."""
    if not expected_calls:
        return tool_msgs

    remaining = list(tool_msgs)
    ordered = []

    for call in expected_calls:
        call_id = call.get("id")
        call_name = call.get("name")
        matched_idx = None

        if call_id:
            for idx, msg in enumerate(remaining):
                if msg.get("tool_call_id") == call_id:
                    matched_idx = idx
                    break

        if matched_idx is None:
            for idx, msg in enumerate(remaining):
                if msg.get("name") == call_name:
                    matched_idx = idx
                    break

        if matched_idx is not None:
            ordered.append(remaining.pop(matched_idx))

    ordered.extend(remaining)
    return ordered


def to_gemini_contents(
    messages: list[dict], saved_contents: dict[tuple[str, ...], object] | None = None
):
    """Convert neutral messages to Gemini Content objects using ONLY 'user' and 'model' roles.

    Gemini does not accept role='tool'. Function responses must be sent in a single
    role='user' Content holding one Part.from_function_response per tool call.
    """
    from google.genai import types

    saved_contents = saved_contents or {}
    contents = []
    index = 0
    last_assistant_calls = None

    while index < len(messages):
        msg = messages[index]
        role = msg["role"]

        if role == "user":
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=msg.get("content") or "")],
                )
            )
            last_assistant_calls = None
            index += 1
        elif role == "assistant":
            tool_calls = msg.get("tool_calls") or []
            call_ids = tuple(call.get("id", "") for call in tool_calls)
            if msg.get("raw") is not None:
                contents.append(msg["raw"])
            elif call_ids and call_ids in saved_contents:
                contents.append(saved_contents[call_ids])
            else:
                parts = []
                if msg.get("content"):
                    parts.append(types.Part.from_text(text=msg["content"]))
                for call in tool_calls:
                    parts.append(
                        types.Part.from_function_call(
                            name=call["name"],
                            args=call.get("args") or {},
                        )
                    )
                contents.append(types.Content(role="model", parts=parts))
            last_assistant_calls = tool_calls
            index += 1
        elif role == "tool":
            # Gemini requires all parallel function responses in ONE 'user' Content,
            # ordered to match the preceding model turn's function calls.
            tool_group = []
            while index < len(messages) and messages[index]["role"] == "tool":
                tool_group.append(messages[index])
                index += 1

            ordered_group = _order_tool_messages(tool_group, last_assistant_calls)
            tool_parts = [
                types.Part.from_function_response(
                    name=tool_msg["name"],
                    response={"result": tool_msg.get("content", "")},
                )
                for tool_msg in ordered_group
            ]
            contents.append(types.Content(role="user", parts=tool_parts))
            last_assistant_calls = None
        else:
            raise ValueError(f"Unsupported message role: {role!r}")

    return contents


class GeminiLLM:
    """Gemini implementation using the official google-genai Python SDK."""

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float = DEFAULT_TEMPERATURE,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        fallback_models: list[str] | None = None,
        fallback_model: str | None = None,
        timeout_seconds: float | None = None,
    ):
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.timeout_seconds = timeout_seconds

        # Build deduplicated fallback list preserving order, excluding primary model.
        candidates = list(fallback_models or [])
        if fallback_model:
            candidates.append(fallback_model)
        seen = {model}
        self.fallback_models: list[str] = []
        for item in candidates:
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                self.fallback_models.append(cleaned)

        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        # Remember raw model Content objects by tool call IDs so thought_signature
        # tokens are preserved when replaying multi-turn function calls.
        self._saved_contents: dict[tuple[str, ...], object] = {}
        self._call_counter = 0

    def _to_gemini_tools(self, tools: list[dict]):
        from google.genai import types

        if not tools:
            return None

        declarations = []
        for tool in tools:
            schema = tool.get("parameters") or {"type": "object", "properties": {}}
            declarations.append(
                types.FunctionDeclaration(
                    name=tool["name"],
                    description=tool.get("description", ""),
                    parameters_json_schema=schema,
                )
            )
        return [types.Tool(function_declarations=declarations)]

    def _to_gemini_contents(self, messages: list[dict]):
        return to_gemini_contents(messages, self._saved_contents)

    def generate(
        self, system_prompt: str, messages: list[dict], tools: list[dict]
    ) -> LLMReply:
        from google.genai import types

        gemini_tools = self._to_gemini_tools(tools)
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=self.temperature,
            max_output_tokens=self.max_output_tokens,
            tools=gemini_tools,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True
            ),
        )

        gemini_contents = self._to_gemini_contents(messages)
        deadline = (
            time.monotonic() + self.timeout_seconds
            if self.timeout_seconds and self.timeout_seconds > 0
            else None
        )

        attempt_info = {"model": self.model}

        def _call_model(model_name: str):
            attempt_info["model"] = model_name
            return self.client.models.generate_content(
                model=model_name,
                contents=gemini_contents,
                config=config,
            )

        models = [self.model] + self.fallback_models
        response = call_with_fallback(models, _call_model, deadline=deadline)

        text_chunks = []
        tool_calls = []
        candidate_content = None

        if response.candidates:
            candidate_content = response.candidates[0].content
            for part in getattr(candidate_content, "parts", None) or []:
                if getattr(part, "text", None) and not getattr(part, "thought", False):
                    text_chunks.append(part.text)
                if getattr(part, "function_call", None):
                    fc = part.function_call
                    self._call_counter += 1
                    call_id = getattr(fc, "id", None) or f"call_{self._call_counter}"
                    tool_calls.append(
                        {
                            "id": call_id,
                            "name": fc.name,
                            "args": dict(fc.args) if fc.args else {},
                        }
                    )

        if tool_calls and candidate_content is not None:
            key = tuple(call["id"] for call in tool_calls)
            self._saved_contents[key] = candidate_content

        usage = getattr(response, "usage_metadata", None)
        prompt_tokens = getattr(usage, "prompt_token_count", None) if usage else None
        output_tokens = getattr(usage, "candidates_token_count", None) if usage else None
        total_tokens = getattr(usage, "total_token_count", None) if usage else None
        if total_tokens is None and (prompt_tokens is not None or output_tokens is not None):
            total_tokens = (prompt_tokens or 0) + (output_tokens or 0)

        if prompt_tokens is not None or output_tokens is not None:
            log.info(
                "LLM usage: prompt_tokens=%s output_tokens=%s total_tokens=%s",
                prompt_tokens,
                output_tokens,
                total_tokens,
            )
        else:
            log.info("LLM usage: token counts not provided by SDK response")

        text = "\n".join(text_chunks).strip() if text_chunks else None
        model_used = attempt_info["model"]
        return LLMReply(
            text=text,
            tool_calls=tool_calls,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            model_used=model_used,
            used_fallback=(model_used != self.model),
        )


def create_llm():
    """Create the configured LLM provider from .env / environment variables."""
    if ENV_PATH.is_file():
        load_dotenv(ENV_PATH)
    else:
        load_dotenv()

    provider = os.environ.get("LLM_PROVIDER", "gemini").strip().lower()
    if provider != "gemini":
        raise ValueError(
            f"Unsupported LLM_PROVIDER {provider!r}. Currently only 'gemini' is implemented."
        )

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your-key-here":
        raise ValueError(
            "GEMINI_API_KEY is missing. Set a valid key in your .env file."
        )

    model = os.environ.get("GEMINI_MODEL", "").strip()
    if not model or model == "your-model-here":
        raise ValueError(
            "GEMINI_MODEL is missing. Set a Gemini model name in your .env file."
        )

    raw_fallbacks = os.environ.get("GEMINI_FALLBACK_MODELS", "").strip()
    if not raw_fallbacks:
        raw_fallbacks = os.environ.get("GEMINI_FALLBACK_MODEL", "").strip()
    fallback_models = [
        item.strip()
        for item in raw_fallbacks.split(",")
        if item.strip() and item.strip() != "your-model-here"
    ]

    raw_timeout = os.environ.get("INVESTIGATION_TIMEOUT_SECONDS", "").strip()
    timeout_seconds = float(raw_timeout) if raw_timeout else None

    return GeminiLLM(
        api_key=api_key,
        model=model,
        fallback_models=fallback_models,
        timeout_seconds=timeout_seconds,
    )


_DEFAULT_LLM = None


def generate(
    system_prompt: str, messages: list[dict], tools: list[dict]
) -> LLMReply:
    """Module-level helper matching generate(system_prompt, messages, tools) -> LLMReply."""
    global _DEFAULT_LLM
    if _DEFAULT_LLM is None:
        _DEFAULT_LLM = create_llm()
    return _DEFAULT_LLM.generate(system_prompt, messages, tools)
