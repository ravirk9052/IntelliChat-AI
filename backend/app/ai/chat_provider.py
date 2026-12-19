"""Structural interface implemented by chat completion providers."""

from collections.abc import AsyncIterator
from typing import Protocol

from app.ai.gemini_client import GeminiStreamChunk, TokenUsage


class ChatProvider(Protocol):
    async def count_tokens(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> int: ...

    async def summarize_conversation(
        self,
        *,
        existing_summary: str | None,
        messages_to_summarize: list[dict[str, str]],
    ) -> tuple[str, TokenUsage | None]: ...

    def stream_chat(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> AsyncIterator[GeminiStreamChunk]: ...

    async def generate_title(self, user_message: str) -> str: ...
