"""Dedicated AI service layer isolating Google Gemini integration, prompts, and memory."""

from app.ai.gemini_client import (
    GeminiConfigurationError,
    GeminiRateLimitError,
    GeminiService,
    GeminiServiceError,
    GeminiStreamChunk,
    GeminiStreamTimeoutError,
    GeminiTimeoutError,
    GeminiUpstreamError,
    GeminiUpstreamTimeoutError,
    TokenUsage,
    estimate_tokens_fallback,
    fallback_conversation_title,
    get_gemini_service,
)
from app.ai.memory import PreparedContext, prepare_conversation_context
from app.ai.prompts import (
    DEFAULT_SYSTEM_PROMPT,
    PROMPT_TEMPLATES,
    build_system_instruction,
    get_prompt_template,
)

__all__ = [
    "DEFAULT_SYSTEM_PROMPT",
    "GeminiConfigurationError",
    "GeminiRateLimitError",
    "GeminiService",
    "GeminiServiceError",
    "GeminiStreamChunk",
    "GeminiStreamTimeoutError",
    "GeminiTimeoutError",
    "GeminiUpstreamError",
    "GeminiUpstreamTimeoutError",
    "PROMPT_TEMPLATES",
    "PreparedContext",
    "TokenUsage",
    "build_system_instruction",
    "estimate_tokens_fallback",
    "fallback_conversation_title",
    "get_gemini_service",
    "get_prompt_template",
    "prepare_conversation_context",
]
