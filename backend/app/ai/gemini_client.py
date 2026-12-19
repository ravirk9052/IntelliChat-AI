import asyncio
import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.ai.prompts import (
    CONVERSATION_SUMMARIZATION_PROMPT,
    DEFAULT_SYSTEM_PROMPT,
    TITLE_GENERATION_PROMPT,
    build_summarization_input,
)
from app.core.config import Settings, get_settings
from app.ai.provider_errors import AIProviderError

logger = logging.getLogger(__name__)


def _sanitize_provider_error_message(
    message: object | None,
    *,
    sensitive_values: tuple[str, ...] = (),
) -> str | None:
    """Return bounded provider text with credentials and multiline content removed."""
    if not isinstance(message, str) or not message.strip():
        return None
    sanitized = " ".join(message.split())[:500]
    sanitized = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED]", sanitized)
    sanitized = re.sub(
        r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?|(?:api[_ -]?key|key)\s*[:=]\s*)\S+",
        r"\1[REDACTED]",
        sanitized,
    )
    for sensitive_value in sensitive_values:
        if len(sensitive_value.strip()) >= 4:
            sanitized = re.sub(
                re.escape(sensitive_value.strip()),
                "[REDACTED]",
                sanitized,
                flags=re.IGNORECASE,
            )
    return sanitized


def _provider_request_id(exc: genai_errors.APIError) -> str | None:
    """Read only known request-ID headers; never serialize the full response."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    for header_name in ("x-goog-request-id", "x-request-id", "request-id"):
        try:
            value = headers.get(header_name)
        except (AttributeError, TypeError):
            value = None
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return None


def _provider_retry_after(exc: genai_errors.APIError) -> str | None:
    """Read the provider's Retry-After hint without logging other headers."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        value = headers.get("retry-after")
    except (AttributeError, TypeError):
        return None
    return value.strip()[:64] if isinstance(value, str) and value.strip() else None


def _log_stream_api_error(
    exc: genai_errors.APIError,
    *,
    received_chunks: int,
    received_text_chunks: int,
    sensitive_values: tuple[str, ...],
) -> None:
    """Log safe provider diagnostics without request contents or response bodies."""
    logger.warning(
        "Gemini streaming request failed",
        extra={
            "event": "gemini_stream_failure",
            "provider_http_status": getattr(exc, "code", None),
            "provider_error_code": getattr(exc, "status", None),
            "provider_error_message": _sanitize_provider_error_message(
                getattr(exc, "message", None),
                sensitive_values=sensitive_values,
            ),
            "provider_request_id": _provider_request_id(exc),
            "provider_retry_after": _provider_retry_after(exc),
            "sdk_retry_policy": "disabled; retry_options unset",
            "sdk_configured_attempts": 1,
            "sdk_retry_count": 0,
            "stream_phase": (
                "before_first_token" if received_text_chunks == 0 else "mid_stream"
            ),
            "received_response_chunks": received_chunks,
            "received_text_chunks": received_text_chunks,
        },
    )


class GeminiServiceError(AIProviderError):
    """Base exception for sanitized Gemini API failures."""

    def __init__(self, message: str, *, code: str = "gemini_error", status_code: int = 502) -> None:
        super().__init__(message, code=code, status_code=status_code)


class GeminiConfigurationError(GeminiServiceError):
    """Raised when Gemini API key or client configuration is missing/invalid."""

    def __init__(self, message: str = "Gemini AI service is not configured.") -> None:
        super().__init__(message, code="gemini_not_configured", status_code=503)


class GeminiRateLimitError(GeminiServiceError):
    """Raised when Gemini API returns a rate-limit or quota error."""

    def __init__(self, message: str = "AI service rate limit reached. Please try again shortly.") -> None:
        super().__init__(message, code="rate_limit", status_code=429)


class GeminiTimeoutError(GeminiServiceError):
    """Raised when a Gemini request exceeds the configured timeout."""

    def __init__(self, message: str = "AI service timed out while generating a response.") -> None:
        super().__init__(message, code="timeout", status_code=504)


class GeminiStreamTimeoutError(GeminiServiceError):
    """Raised when the application's total streaming deadline expires."""

    def __init__(self) -> None:
        super().__init__(
            "AI service exceeded the configured streaming time limit.",
            code="stream_timeout",
            status_code=504,
        )


class GeminiUpstreamTimeoutError(GeminiServiceError):
    """Raised when Gemini itself returns an upstream timeout response."""

    def __init__(self) -> None:
        super().__init__(
            "Gemini timed out while processing the request. Please try again.",
            code="upstream_timeout",
            status_code=504,
        )


class GeminiUpstreamError(GeminiServiceError):
    """Raised for unexpected upstream Gemini API errors."""

    def __init__(self, message: str = "AI service encountered an unexpected error.") -> None:
        super().__init__(message, code="upstream_error", status_code=502)


@dataclass(slots=True)
class TokenUsage:
    """Normalized input/output/total token usage metrics."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(slots=True)
class GeminiStreamChunk:
    """Incremental text chunk and optional token metadata from Gemini streaming."""

    text: str
    total_tokens: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    tool_calls: list[dict] | None = None


def fallback_conversation_title(prompt: str, max_length: int = 50) -> str:
    """Create a clean fallback title from the first user prompt."""
    collapsed = " ".join(prompt.strip().split())
    if not collapsed:
        return "New Chat"
    if len(collapsed) <= max_length:
        return collapsed
    trimmed = collapsed[: max_length - 1].rsplit(" ", 1)[0].strip()
    return f"{trimmed or collapsed[: max_length - 1]}…"


def estimate_tokens_fallback(
    *,
    history: list[dict[str, str]],
    user_message: str,
    system_prompt: str | None = None,
) -> int:
    """Deterministic local token estimate (~4 chars/token) used when count_tokens is unavailable."""
    total_chars = len((system_prompt or "").strip()) + len(user_message)
    overhead = 8 if user_message else 0
    for item in history:
        total_chars += len(item.get("content", ""))
        overhead += 6
    if total_chars == 0:
        return 0
    return max(1, (total_chars // 4) + overhead)


def _extract_usage_metadata(usage_obj: object | None) -> TokenUsage | None:
    """Safely extract prompt, candidate, and total token counts from Gemini metadata."""
    if usage_obj is None:
        return None
    prompt = getattr(usage_obj, "prompt_token_count", None)
    completion = getattr(usage_obj, "candidates_token_count", None)
    total = getattr(usage_obj, "total_token_count", None)
    if prompt is None and completion is None and total is None:
        return None
    return TokenUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=total,
    )


class GeminiService:
    """Isolated service wrapper around the official google-genai Python SDK."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        """Lazily construct and validate the google-genai client."""
        api_key = (self._settings.GEMINI_API_KEY or "").strip()
        if not api_key or api_key == "your_gemini_api_key_here":
            raise GeminiConfigurationError(
                "GEMINI_API_KEY is missing or still set to the placeholder value."
            )

        if self._client is None:
            timeout_ms = max(self._settings.GEMINI_TIMEOUT_SECONDS, 5) * 1000
            self._client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=timeout_ms),
            )
        return self._client

    @staticmethod
    def _build_contents(
        history: list[dict[str, str]],
        user_message: str,
    ) -> list[types.Content]:
        """Convert stored chat history and optional current user message to Gemini Contents."""
        contents: list[types.Content] = []
        for item in history:
            role = "model" if item["role"] == "assistant" else "user"
            text = item["content"]
            if text:
                contents.append(
                    types.Content(
                        role=role,
                        parts=[types.Part.from_text(text=text)],
                    )
                )

        if user_message:
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=user_message)],
                )
            )
        return contents

    @staticmethod
    def _map_api_error(exc: genai_errors.APIError) -> GeminiServiceError:
        """Translate google-genai APIError into safe domain exceptions."""
        code = getattr(exc, "code", None)
        if code == 429:
            return GeminiRateLimitError()
        if code in (401, 403):
            return GeminiConfigurationError("Gemini API authentication failed. Check server configuration.")
        if code == 408 or code == 504:
            return GeminiUpstreamTimeoutError()
        return GeminiUpstreamError(f"Gemini API error (status {code or 'unknown'}).")

    async def count_tokens(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> int:
        """Count tokens for system instruction + history + user message via Gemini API, with fallback."""
        contents = self._build_contents(history, user_message)
        if not contents and not (system_prompt or "").strip():
            return 0

        try:
            client = self._get_client()
            config = (
                types.CountTokensConfig(system_instruction=system_prompt.strip())
                if system_prompt and system_prompt.strip()
                else None
            )
            async with asyncio.timeout(min(self._settings.GEMINI_TIMEOUT_SECONDS, 15)):
                result = await client.aio.models.count_tokens(
                    model=self._settings.GEMINI_MODEL,
                    contents=contents,
                    config=config,
                )
            total = getattr(result, "total_tokens", None)
            if isinstance(total, int) and total >= 0:
                return total
        except Exception:
            pass

        return estimate_tokens_fallback(
            history=history,
            user_message=user_message,
            system_prompt=system_prompt,
        )

    async def stream_chat(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> AsyncIterator[GeminiStreamChunk]:
        """Stream incremental text chunks from Gemini for a conversation turn."""
        client = self._get_client()
        contents = self._build_contents(history, user_message)
        config = types.GenerateContentConfig(
            system_instruction=(system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT,
            http_options=types.HttpOptions(
                timeout=max(self._settings.GEMINI_STREAM_TIMEOUT_SECONDS, 5) * 1000
            ),
        )

        try:
            received_chunks = 0
            received_text_chunks = 0
            async with asyncio.timeout(self._settings.GEMINI_STREAM_TIMEOUT_SECONDS):
                stream = await client.aio.models.generate_content_stream(
                    model=self._settings.GEMINI_MODEL,
                    contents=contents,
                    config=config,
                )
                async for chunk in stream:
                    received_chunks += 1
                    text = chunk.text or ""
                    if text:
                        received_text_chunks += 1
                    usage = _extract_usage_metadata(getattr(chunk, "usage_metadata", None))
                    if text or usage is not None:
                        yield GeminiStreamChunk(
                            text=text,
                            total_tokens=usage.total_tokens if usage else None,
                            prompt_tokens=usage.prompt_tokens if usage else None,
                            completion_tokens=usage.completion_tokens if usage else None,
                        )
        except TimeoutError as exc:
            raise GeminiStreamTimeoutError() from exc
        except genai_errors.APIError as exc:
            _log_stream_api_error(exc, received_chunks=received_chunks,
                received_text_chunks=received_text_chunks,
                sensitive_values=(user_message, system_prompt or "", *(x.get("content", "") for x in history)))
            raise self._map_api_error(exc) from exc

    async def stream_chat_with_tools(
        self, *, history: list[dict[str, str]], user_message: str,
        system_prompt: str | None, tool_definitions: list[dict],
        tool_exchanges: list[dict],
    ) -> AsyncIterator[GeminiStreamChunk]:
        """Gemini function calling mapped into the common stream chunk contract."""
        client = self._get_client()
        contents = self._build_contents(history, user_message)
        for exchange in tool_exchanges:
            contents.append(types.Content(role="model", parts=[types.Part.from_function_call(
                name=exchange["name"], args=exchange["arguments"]
            )]))
            contents.append(types.Content(role="user", parts=[types.Part.from_function_response(
                name=exchange["name"], response=exchange["result"]
            )]))
        declarations = [types.FunctionDeclaration(**item) for item in tool_definitions]
        config = types.GenerateContentConfig(
            system_instruction=(system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT,
            tools=[types.Tool(function_declarations=declarations)],
            http_options=types.HttpOptions(timeout=max(self._settings.GEMINI_STREAM_TIMEOUT_SECONDS, 5) * 1000),
        )
        try:
            async with asyncio.timeout(self._settings.GEMINI_STREAM_TIMEOUT_SECONDS):
                stream = await client.aio.models.generate_content_stream(
                    model=self._settings.GEMINI_MODEL, contents=contents, config=config,
                )
                async for chunk in stream:
                    candidate_content = getattr(getattr(chunk, "candidates", [None])[0], "content", None)
                    calls = []
                    for part in getattr(candidate_content, "parts", []) or []:
                        fn = getattr(part, "function_call", None)
                        if fn is not None:
                            calls.append({"id": getattr(fn, "id", None) or f"gemini-{len(calls)}", "name": fn.name, "arguments": dict(fn.args or {})})
                    text = chunk.text or ""
                    usage = _extract_usage_metadata(getattr(chunk, "usage_metadata", None))
                    if text or calls or usage:
                        yield GeminiStreamChunk(text=text, tool_calls=calls or None,
                            total_tokens=usage.total_tokens if usage else None,
                            prompt_tokens=usage.prompt_tokens if usage else None,
                            completion_tokens=usage.completion_tokens if usage else None)
        except TimeoutError as exc:
            raise GeminiStreamTimeoutError() from exc
        except genai_errors.APIError as exc:
            _log_stream_api_error(exc, received_chunks=0, received_text_chunks=0,
                sensitive_values=(user_message, system_prompt or "", *(x.get("content", "") for x in history)))
            raise self._map_api_error(exc) from exc

    async def summarize_conversation(
        self,
        *,
        existing_summary: str | None,
        messages_to_summarize: list[dict[str, str]],
    ) -> tuple[str, TokenUsage | None]:
        """Compress older conversation messages into a rolling summary."""
        if not messages_to_summarize:
            return (existing_summary or "").strip(), None

        client = self._get_client()
        prompt_input = build_summarization_input(
            existing_summary=existing_summary,
            messages_to_summarize=messages_to_summarize,
        )
        try:
            async with asyncio.timeout(min(self._settings.GEMINI_TIMEOUT_SECONDS, 25)):
                response = await client.aio.models.generate_content(
                    model=self._settings.GEMINI_MODEL,
                    contents=prompt_input,
                    config=types.GenerateContentConfig(
                        system_instruction=CONVERSATION_SUMMARIZATION_PROMPT,
                        max_output_tokens=400,
                        temperature=0.2,
                    ),
                )
        except TimeoutError as exc:
            raise GeminiTimeoutError("Conversation summarization timed out.") from exc
        except genai_errors.APIError as exc:
            raise self._map_api_error(exc) from exc

        summary_text = (response.text or "").strip()
        if not summary_text:
            raise GeminiUpstreamError("Gemini returned an empty conversation summary.")

        usage = _extract_usage_metadata(getattr(response, "usage_metadata", None))
        return summary_text, usage

    async def generate_title(self, user_message: str) -> str:
        """Generate a short conversation title with graceful fallback."""
        fallback = fallback_conversation_title(user_message)
        try:
            client = self._get_client()
            async with asyncio.timeout(10):
                response = await client.aio.models.generate_content(
                    model=self._settings.GEMINI_MODEL,
                    contents=f"User prompt:\n{user_message[:500]}",
                    config=types.GenerateContentConfig(
                        system_instruction=TITLE_GENERATION_PROMPT,
                        max_output_tokens=30,
                        temperature=0.3,
                    ),
                )
            raw = (response.text or "").strip().strip('"\'`').splitlines()[0].strip()
            if not raw:
                return fallback
            return raw[:80]
        except Exception:
            return fallback


def get_gemini_service(settings: Settings = Depends(get_settings)) -> GeminiService:
    """FastAPI dependency returning a configured GeminiService instance."""
    return GeminiService(settings)
