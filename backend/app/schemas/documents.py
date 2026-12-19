from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    filename: str
    file_size: int
    page_count: int
    chunk_count: int
    status: str
    error_message: str | None = None
    created_at: datetime
