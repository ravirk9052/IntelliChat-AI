from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.message import Message
from app.models.session import ChatSession
from app.schemas.chat import ChatSessionCreate, ChatSessionUpdate


async def list_user_sessions(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> list[tuple[ChatSession, int, int]]:
    """Return user's chat sessions with message counts and total tokens ordered by updated_at."""
    agg_subq = (
        select(
            Message.session_id,
            func.count(Message.id).label("message_count"),
            func.coalesce(func.sum(Message.token_count), 0).label("total_tokens"),
        )
        .group_by(Message.session_id)
        .subquery()
    )

    stmt = (
        select(
            ChatSession,
            func.coalesce(agg_subq.c.message_count, 0).label("message_count"),
            func.coalesce(agg_subq.c.total_tokens, 0).label("total_tokens"),
        )
        .outerjoin(agg_subq, ChatSession.id == agg_subq.c.session_id)
        .where(ChatSession.user_id == user_id)
        .order_by(ChatSession.updated_at.desc(), ChatSession.created_at.desc())
    )
    rows = (await db.execute(stmt)).all()
    return [(row[0], int(row[1]), int(row[2])) for row in rows]


async def create_user_session(
    db: AsyncSession,
    user_id: uuid.UUID,
    payload: ChatSessionCreate,
) -> ChatSession:
    """Create a new chat session owned by the given user."""
    session = ChatSession(
        user_id=user_id,
        title=payload.title or "New Chat",
        system_prompt=payload.system_prompt,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def get_session_messages(
    db: AsyncSession,
    session_id: uuid.UUID,
    *,
    limit: int | None = None,
) -> list[Message]:
    """Fetch messages for a session in chronological order (optionally capped to most recent)."""
    if limit is not None:
        stmt = (
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        recent = list((await db.scalars(stmt)).all())
        recent.reverse()
        return recent

    stmt = (
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(Message.created_at.asc())
    )
    return list((await db.scalars(stmt)).all())


async def update_user_session(
    db: AsyncSession,
    session: ChatSession,
    payload: ChatSessionUpdate,
) -> ChatSession:
    """Update title or system prompt of an owned chat session."""
    if payload.title is not None:
        session.title = payload.title
    if "system_prompt" in payload.model_fields_set:
        session.system_prompt = payload.system_prompt

    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)
    return session


async def delete_user_session(db: AsyncSession, session: ChatSession) -> None:
    """Delete an owned chat session and its cascaded messages."""
    await db.delete(session)
    await db.commit()


async def add_message(
    db: AsyncSession,
    session: ChatSession,
    *,
    role: str,
    content: str,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    token_count: int | None = None,
    citations: list[dict] | None = None,
) -> Message:
    """Persist a message with strictly monotonic created_at and bump session updated_at."""
    latest_created_at = await db.scalar(
        select(func.max(Message.created_at)).where(Message.session_id == session.id)
    )
    now = datetime.now(timezone.utc)
    if latest_created_at is not None and now <= latest_created_at:
        now = latest_created_at + timedelta(microseconds=1)

    message = Message(
        session_id=session.id,
        role=role,
        content=content,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        token_count=token_count,
        citations=citations,
        created_at=now,
    )
    db.add(message)
    session.updated_at = now
    await db.commit()
    await db.refresh(message)
    return message


async def update_session_title(
    db: AsyncSession,
    session: ChatSession,
    title: str,
) -> ChatSession:
    """Persist an auto-generated title on the chat session."""
    session.title = title[:255]
    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)
    return session


async def update_session_summary(
    db: AsyncSession,
    session: ChatSession,
    *,
    summary: str,
    up_to_message_id: uuid.UUID,
) -> ChatSession:
    """Persist the rolling conversation summary and checkpoint message ID."""
    now = datetime.now(timezone.utc)
    session.summary = summary
    session.summary_up_to_message_id = up_to_message_id
    session.summary_updated_at = now
    session.updated_at = now
    await db.commit()
    await db.refresh(session)
    return session
