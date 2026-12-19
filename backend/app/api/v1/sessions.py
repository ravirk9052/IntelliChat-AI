from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_owned_chat_session
from app.core.database import get_db
from app.models.session import ChatSession
from app.models.user import User
from app.schemas.chat import (
    ChatSessionCreate,
    ChatSessionDetailResponse,
    ChatSessionResponse,
    ChatSessionUpdate,
    MessageResponse,
)
from app.services.chat_service import (
    create_user_session,
    delete_user_session,
    get_session_messages,
    list_user_sessions,
    update_user_session,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _serialize_session(
    session: ChatSession,
    message_count: int,
    total_tokens: int,
) -> ChatSessionResponse:
    return ChatSessionResponse(
        id=session.id,
        title=session.title,
        system_prompt=session.system_prompt,
        has_summary=bool(session.summary and session.summary.strip()),
        created_at=session.created_at,
        updated_at=session.updated_at,
        message_count=message_count,
        total_tokens=total_tokens,
    )


@router.get(
    "",
    response_model=list[ChatSessionResponse],
    summary="List authenticated user's chat sessions",
)
async def list_sessions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChatSessionResponse]:
    """List all chat sessions owned by the current user."""
    rows = await list_user_sessions(db, current_user.id)
    return [
        _serialize_session(session, message_count, total_tokens)
        for session, message_count, total_tokens in rows
    ]


@router.post(
    "",
    response_model=ChatSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new chat session",
)
async def create_session(
    payload: ChatSessionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatSessionResponse:
    """Create a new chat session for the authenticated user."""
    session = await create_user_session(db, current_user.id, payload)
    return _serialize_session(session, 0, 0)


@router.get(
    "/{session_id}",
    response_model=ChatSessionDetailResponse,
    summary="Get a chat session with message history",
)
async def get_session(
    session: ChatSession = Depends(get_owned_chat_session),
    db: AsyncSession = Depends(get_db),
) -> ChatSessionDetailResponse:
    """Return an owned chat session along with its chronological messages."""
    messages = await get_session_messages(db, session.id)
    total_tokens = sum(msg.token_count or 0 for msg in messages)
    return ChatSessionDetailResponse(
        id=session.id,
        title=session.title,
        system_prompt=session.system_prompt,
        has_summary=bool(session.summary and session.summary.strip()),
        summary=session.summary,
        created_at=session.created_at,
        updated_at=session.updated_at,
        message_count=len(messages),
        total_tokens=total_tokens,
        messages=[MessageResponse.model_validate(msg) for msg in messages],
    )


@router.patch(
    "/{session_id}",
    response_model=ChatSessionResponse,
    summary="Rename or update a chat session",
)
async def update_session(
    payload: ChatSessionUpdate,
    session: ChatSession = Depends(get_owned_chat_session),
    db: AsyncSession = Depends(get_db),
) -> ChatSessionResponse:
    """Update an owned chat session's title or system prompt."""
    updated = await update_user_session(db, session, payload)
    messages = await get_session_messages(db, updated.id)
    total_tokens = sum(msg.token_count or 0 for msg in messages)
    return _serialize_session(updated, len(messages), total_tokens)


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a chat session",
)
async def delete_session(
    session: ChatSession = Depends(get_owned_chat_session),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete an owned chat session and all its persisted messages."""
    await delete_user_session(db, session)
