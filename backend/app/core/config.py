import json
from functools import lru_cache
from typing import Annotated, List, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    APP_NAME: str = "IntelliChat AI"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    CORS_ORIGINS: Annotated[List[str], NoDecode] = ["http://localhost:5173"]

    # Database & Vector Store
    DATABASE_URL: str = (
        "postgresql+asyncpg://intellichat:changeme_local_dev_password@localhost:5432/intellichat_db"
    )
    CHROMA_HOST: str = "localhost"
    CHROMA_PORT: int = 8001
    CHROMA_COLLECTION: str = "intellichat_document_chunks_v1"

    # Local storage path for development PDF uploads
    UPLOAD_DIR: str = "./storage/uploads"

    # Security & JWT
    JWT_SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REFRESH_COOKIE_NAME: str = "intellichat_refresh_token"
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"

    # AI configuration (Gemini, Memory & Token Budgets)
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    GEMINI_TIMEOUT_SECONDS: int = 60
    GEMINI_STREAM_TIMEOUT_SECONDS: int = 180
    CHAT_PROVIDER: Literal["gemini", "groq"] = "gemini"
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-20b"
    CHAT_HISTORY_LIMIT: int = 12
    MAX_CONTEXT_TOKENS: int = 6000
    SUMMARIZATION_TRIGGER_TOKENS: int = 3500
    MAX_TOOL_ITERATIONS: int = Field(default=3, ge=1, le=8)
    DEFAULT_PROMPT_TEMPLATE: str = "default"

    # PDF retrieval
    MAX_PDF_SIZE_MB: int = 20
    PDF_CHUNK_SIZE: int = 1200
    PDF_CHUNK_OVERLAP: int = 180
    RAG_TOP_K: int = 5
    RAG_MIN_RELEVANCE: float = 0.15

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | List[str]) -> List[str]:
        """Support comma-separated or JSON-array CORS origins in environment variables."""
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return [str(origin).strip() for origin in parsed if str(origin).strip()]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
