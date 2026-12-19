from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChatSessionCreate(BaseModel):
    """Payload to create a new chat session."""

    title: str | None = Field(default=None, max_length=255)
    system_prompt: str | None = Field(default=None, max_length=4000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ChatSessionUpdate(BaseModel):
    """Payload to rename or update an existing chat session."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    system_prompt: str | None = Field(default=None, max_length=4000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Session title cannot be empty.")
        return cleaned


class MessageResponse(BaseModel):
    """Serialized message returned by session and streaming endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    role: str
    content: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    token_count: int | None = None
    citations: list[dict[str, str | int]] | None = None
    created_at: datetime


class ChatSessionResponse(BaseModel):
    """Serialized chat session summary."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    system_prompt: str | None = None
    has_summary: bool = False
    created_at: datetime
    updated_at: datetime
    message_count: int = 0
    total_tokens: int = 0


class ChatSessionDetailResponse(ChatSessionResponse):
    """Serialized chat session including its ordered message history."""

    summary: str | None = None
    messages: list[MessageResponse] = []


class ChatStreamRequest(BaseModel):
    """Payload for sending a user message and streaming the AI reply."""

    message: str = Field(..., min_length=1, max_length=32000)
    use_documents: bool = False

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be blank.")
        return cleaned
