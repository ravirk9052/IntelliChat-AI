import asyncio

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.ai.gemini_client import GeminiServiceError
from app.core.config import Settings


class GeminiEmbeddingService:
    """Generate asymmetric retrieval embeddings with the official Google GenAI SDK."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        key = (self.settings.GEMINI_API_KEY or "").strip()
        if not key or key == "your_gemini_api_key_here":
            raise GeminiServiceError("Gemini AI service is not configured.", code="gemini_not_configured", status_code=503)
        if self._client is None:
            self._client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=max(5, self.settings.GEMINI_TIMEOUT_SECONDS) * 1000))
        return self._client

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts, "RETRIEVAL_DOCUMENT")

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self._embed([text], "RETRIEVAL_QUERY")
        return vectors[0]

    async def _embed(self, texts: list[str], task_type: str) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        client = self._get_client()
        try:
            for offset in range(0, len(texts), 64):
                batch = texts[offset : offset + 64]
                async with asyncio.timeout(self.settings.GEMINI_TIMEOUT_SECONDS):
                    response = await client.aio.models.embed_content(
                        model=self.settings.GEMINI_EMBEDDING_MODEL,
                        contents=batch,
                        config=types.EmbedContentConfig(task_type=task_type),
                    )
                batch_vectors = [list(item.values or []) for item in (response.embeddings or [])]
                if len(batch_vectors) != len(batch) or any(not vector for vector in batch_vectors):
                    raise GeminiServiceError("Embedding service returned incomplete results.", code="embedding_error")
                vectors.extend(batch_vectors)
        except TimeoutError as exc:
            raise GeminiServiceError("Embedding request timed out.", code="embedding_timeout", status_code=504) from exc
        except GeminiServiceError:
            raise
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", 502)
            status = 429 if code == 429 else 503 if code in (401, 403) else 502
            safe_code = "rate_limit" if code == 429 else "embedding_error"
            message = "Embedding rate limit reached." if code == 429 else "Document embedding failed at the AI provider."
            raise GeminiServiceError(message, code=safe_code, status_code=status) from exc
        return vectors
