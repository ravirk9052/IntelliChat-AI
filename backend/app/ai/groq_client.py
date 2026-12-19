"""Groq chat provider using its OpenAI-compatible HTTP API."""

import asyncio
from collections.abc import AsyncIterator
import json
import logging
from typing import Any

import httpx

from app.ai.chat_provider import ChatProvider
from app.ai.gemini_client import (
    GeminiStreamChunk,
    TokenUsage,
    estimate_tokens_fallback,
    fallback_conversation_title,
)
from app.ai.prompts import (
    CONVERSATION_SUMMARIZATION_PROMPT,
    DEFAULT_SYSTEM_PROMPT,
    TITLE_GENERATION_PROMPT,
    build_summarization_input,
)
from app.ai.provider_errors import (
    AIConfigurationError,
    AIModelUnavailableError,
    AIProviderError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
    AIRateLimitError,
)
from app.core.config import Settings

logger = logging.getLogger(__name__)
GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"


def _usage_from_payload(payload: Any) -> TokenUsage | None:
    if not isinstance(payload, dict):
        return None
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        groq_metadata = payload.get("x_groq")
        usage = groq_metadata.get("usage") if isinstance(groq_metadata, dict) else None
    if not isinstance(usage, dict):
        return None
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    total_tokens = usage.get("total_tokens")
    if not any(isinstance(value, int) for value in (prompt_tokens, completion_tokens, total_tokens)):
        return None
    return TokenUsage(
        prompt_tokens=prompt_tokens if isinstance(prompt_tokens, int) else None,
        completion_tokens=completion_tokens if isinstance(completion_tokens, int) else None,
        total_tokens=total_tokens if isinstance(total_tokens, int) else None,
    )


def _error_payload(response: httpx.Response) -> tuple[str, str]:
    """Extract only non-sensitive fields needed to classify an HTTP failure."""
    try:
        body = response.json()
    except (ValueError, json.JSONDecodeError):
        return "", ""
    error = body.get("error", {}) if isinstance(body, dict) else {}
    if not isinstance(error, dict):
        return "", ""
    code = error.get("code") or error.get("type") or ""
    message = error.get("message") or ""
    return str(code)[:100], str(message)[:500]


def _map_http_error(response: httpx.Response) -> AIProviderError:
    status_code = response.status_code
    provider_code, provider_message = _error_payload(response)
    normalized_message = f"{provider_code} {provider_message}".lower()

    if status_code in (401, 403):
        return AIConfigurationError(
            "Groq rejected the configured API credentials or account access.",
            code="groq_authentication_failed",
            status_code=503,
        )
    if status_code == 429:
        return AIRateLimitError(
            "Groq rate limit reached. Please try again shortly.",
            code="rate_limit",
            status_code=429,
        )
    if status_code == 404 or (
        status_code == 400
        and "model" in normalized_message
        and any(
            term in normalized_message
            for term in (
                "not found",
                "does not exist",
                "invalid model",
                "unavailable",
                "decommissioned",
                "no longer supported",
                "unknown",
            )
        )
    ):
        return AIModelUnavailableError(
            "The configured Groq model is unavailable to this account. Check GROQ_MODEL and model access.",
            code="model_unavailable",
            status_code=503,
        )
    if status_code in (408, 504):
        return AIProviderTimeoutError(
            "Groq timed out while processing the request.",
            code="provider_timeout",
            status_code=504,
        )
    if status_code >= 500:
        return AIProviderUnavailableError(
            "Groq is temporarily unavailable. Please try again shortly.",
            code="provider_unavailable",
            status_code=status_code if status_code == 503 else 502,
        )
    return AIProviderError(
        "Groq rejected the chat request. Check the request and provider configuration.",
        code="provider_error",
        status_code=502,
    )


class GroqChatService:
    """ChatProvider implementation that preserves the application's chat contract."""

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        api_key = (self._settings.GROQ_API_KEY or "").strip()
        if not api_key or api_key.lower().startswith("your_"):
            raise AIConfigurationError(
                "GROQ_API_KEY is missing or still set to a placeholder value.",
                code="groq_not_configured",
                status_code=503,
            )
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    def _client(self, *, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers=self._headers(),
            timeout=timeout,
            transport=self._transport,
        )

    def _messages(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None,
    ) -> list[dict[str, str]]:
        messages = [
            {"role": "system", "content": (system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT}
        ]
        for item in history:
            role = item.get("role")
            content = item.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        if user_message:
            messages.append({"role": "user", "content": user_message})
        return messages

    async def count_tokens(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> int:
        """Use the application's deterministic estimate; Groq has no count-tokens endpoint."""
        return estimate_tokens_fallback(
            history=history,
            user_message=user_message,
            system_prompt=system_prompt,
        )

    async def _completion(
        self,
        *,
        messages: list[dict[str, str]],
        max_completion_tokens: int,
    ) -> tuple[str, TokenUsage | None]:
        try:
            async with asyncio.timeout(self._settings.GEMINI_TIMEOUT_SECONDS):
                async with self._client(timeout=self._settings.GEMINI_TIMEOUT_SECONDS) as client:
                    response = await client.post(
                        GROQ_CHAT_COMPLETIONS_URL,
                        json={
                            "model": self._settings.GROQ_MODEL,
                            "messages": messages,
                            "max_completion_tokens": max_completion_tokens,
                        },
                    )
            if response.is_error:
                raise _map_http_error(response)
            payload = response.json()
            text = payload["choices"][0]["message"].get("content") or ""
            return str(text).strip(), _usage_from_payload(payload)
        except TimeoutError as exc:
            raise AIProviderTimeoutError(
                "Groq request exceeded the configured timeout.",
                code="provider_timeout",
                status_code=504,
            ) from exc
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                "Groq request exceeded the configured timeout.",
                code="provider_timeout",
                status_code=504,
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("Groq chat request transport failed (%s)", type(exc).__name__)
            raise AIProviderUnavailableError(
                "Could not connect to Groq. Please try again shortly.",
                code="provider_unavailable",
                status_code=502,
            ) from exc
        except AIProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIProviderUnavailableError(
                "Groq returned an invalid chat response.",
                code="invalid_provider_response",
                status_code=502,
            ) from exc

    async def summarize_conversation(
        self,
        *,
        existing_summary: str | None,
        messages_to_summarize: list[dict[str, str]],
    ) -> tuple[str, TokenUsage | None]:
        if not messages_to_summarize:
            return (existing_summary or "").strip(), None
        transcript = build_summarization_input(
            existing_summary=existing_summary,
            messages_to_summarize=messages_to_summarize,
        )
        summary, usage = await self._completion(
            messages=[
                {"role": "system", "content": CONVERSATION_SUMMARIZATION_PROMPT},
                {"role": "user", "content": transcript},
            ],
            max_completion_tokens=500,
        )
        if not summary:
            raise AIProviderUnavailableError(
                "Groq returned an empty conversation summary.",
                code="invalid_provider_response",
                status_code=502,
            )
        return summary, usage

    async def generate_title(self, user_message: str) -> str:
        fallback = fallback_conversation_title(user_message)
        try:
            title, _ = await self._completion(
                messages=[
                    {"role": "system", "content": TITLE_GENERATION_PROMPT},
                    {"role": "user", "content": user_message[:500]},
                ],
                max_completion_tokens=30,
            )
            return title.strip().strip('"\'`').splitlines()[0][:80] if title else fallback
        except Exception:
            return fallback

    async def stream_chat(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> AsyncIterator[GeminiStreamChunk]:
        messages = self._messages(
            history=history,
            user_message=user_message,
            system_prompt=system_prompt,
        )
        received_chunks = 0
        try:
            async with asyncio.timeout(self._settings.GEMINI_STREAM_TIMEOUT_SECONDS):
                async with self._client(
                    timeout=self._settings.GEMINI_STREAM_TIMEOUT_SECONDS
                ) as client:
                    async with client.stream(
                        "POST",
                        GROQ_CHAT_COMPLETIONS_URL,
                        json={
                            "model": self._settings.GROQ_MODEL,
                            "messages": messages,
                            "stream": True,
                            "stream_options": {"include_usage": True},
                        },
                    ) as response:
                        if response.is_error:
                            await response.aread()
                            raise _map_http_error(response)
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if not data:
                                continue
                            if data == "[DONE]":
                                break
                            try:
                                payload = json.loads(data)
                            except json.JSONDecodeError as exc:
                                raise AIProviderUnavailableError(
                                    "Groq returned an invalid streaming response.",
                                    code="invalid_provider_response",
                                    status_code=502,
                                ) from exc
                            received_chunks += 1
                            choices = payload.get("choices", [])
                            delta = choices[0].get("delta", {}) if choices else {}
                            text = delta.get("content") or ""
                            usage = _usage_from_payload(payload)
                            if text or usage:
                                yield GeminiStreamChunk(
                                    text=str(text),
                                    prompt_tokens=usage.prompt_tokens if usage else None,
                                    completion_tokens=usage.completion_tokens if usage else None,
                                    total_tokens=usage.total_tokens if usage else None,
                                )
        except TimeoutError as exc:
            raise AIProviderTimeoutError(
                "Groq exceeded the configured streaming time limit.",
                code="stream_timeout",
                status_code=504,
            ) from exc
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                "Groq exceeded the configured streaming time limit.",
                code="stream_timeout",
                status_code=504,
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("Groq streaming transport failed (%s chunks; %s)", received_chunks, type(exc).__name__)
            raise AIProviderUnavailableError(
                "Could not connect to Groq. Please try again shortly.",
                code="provider_unavailable",
                status_code=502,
            ) from exc

    async def stream_chat_with_tools(
        self, *, history: list[dict[str, str]], user_message: str,
        system_prompt: str | None, tool_definitions: list[dict],
        tool_exchanges: list[dict],
    ) -> AsyncIterator[GeminiStreamChunk]:
        """Stream text or normalized function calls using Groq's OpenAI-compatible API."""
        messages = self._messages(history=history, user_message=user_message, system_prompt=system_prompt)
        for exchange in tool_exchanges:
            call_id = exchange["id"]
            messages.append({"role": "assistant", "content": None, "tool_calls": [{
                "id": call_id, "type": "function", "function": {
                    "name": exchange["name"], "arguments": json.dumps(exchange["arguments"]),
                },
            }]})
            messages.append({"role": "tool", "tool_call_id": call_id, "content": json.dumps(exchange["result"])} )
        tool_calls: dict[int, dict[str, Any]] = {}
        try:
            async with asyncio.timeout(self._settings.GEMINI_STREAM_TIMEOUT_SECONDS):
                async with self._client(timeout=self._settings.GEMINI_STREAM_TIMEOUT_SECONDS) as client:
                    async with client.stream("POST", GROQ_CHAT_COMPLETIONS_URL, json={
                        "model": self._settings.GROQ_MODEL, "messages": messages,
                        "stream": True, "stream_options": {"include_usage": True},
                        "tools": tool_definitions, "tool_choice": "auto",
                    }) as response:
                        if response.is_error:
                            await response.aread()
                            raise _map_http_error(response)
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"): continue
                            data = line[5:].strip()
                            if not data: continue
                            if data == "[DONE]": break
                            payload = json.loads(data)
                            choices = payload.get("choices", [])
                            delta = choices[0].get("delta", {}) if choices else {}
                            text = delta.get("content") or ""
                            for part in delta.get("tool_calls", []) or []:
                                index = int(part.get("index", 0))
                                record = tool_calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                                record["id"] += part.get("id", "")
                                function = part.get("function", {})
                                record["name"] += function.get("name", "")
                                record["arguments"] += function.get("arguments", "")
                            usage = _usage_from_payload(payload)
                            if text or usage:
                                yield GeminiStreamChunk(text=str(text),
                                    prompt_tokens=usage.prompt_tokens if usage else None,
                                    completion_tokens=usage.completion_tokens if usage else None,
                                    total_tokens=usage.total_tokens if usage else None)
            if tool_calls:
                normalized = []
                for index in sorted(tool_calls):
                    item = tool_calls[index]
                    normalized.append({"id": item["id"] or f"groq-{index}", "name": item["name"],
                                       "arguments": json.loads(item["arguments"] or "{}")})
                yield GeminiStreamChunk(text="", tool_calls=normalized)
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise AIProviderTimeoutError("Groq exceeded the configured streaming time limit.", code="stream_timeout", status_code=504) from exc
        except httpx.HTTPError as exc:
            raise AIProviderUnavailableError("Could not connect to Groq. Please try again shortly.", code="provider_unavailable", status_code=502) from exc
        except AIProviderError:
            raise
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            raise AIProviderUnavailableError("Groq returned an invalid tool response.", code="invalid_provider_response", status_code=502) from exc
