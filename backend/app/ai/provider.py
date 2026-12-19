"""Select the active chat provider without changing Gemini RAG embeddings."""

from fastapi import Depends

from app.ai.chat_provider import ChatProvider
from app.ai.gemini_client import GeminiService, get_gemini_service
from app.ai.groq_client import GroqChatService
from app.core.config import Settings, get_settings


def get_chat_provider(
    settings: Settings = Depends(get_settings),
    gemini_service: GeminiService = Depends(get_gemini_service),
) -> ChatProvider:
    """Return Groq when selected, while retaining the existing Gemini service."""
    if settings.CHAT_PROVIDER == "groq":
        return GroqChatService(settings)
    return gemini_service
