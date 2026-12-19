from dataclasses import dataclass
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.chat_provider import ChatProvider
from app.ai.prompts import build_system_instruction
from app.core.config import Settings
from app.models.message import Message
from app.models.session import ChatSession
from app.services.chat_service import get_session_messages, update_session_summary

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PreparedContext:
    """Context assembled for a single Gemini turn after memory & token management."""

    system_instruction: str
    history: list[dict[str, str]]
    prompt_token_count: int
    summary_updated: bool = False
    summarized_count: int = 0
    has_summary: bool = False


def _to_history_dicts(messages: list[Message]) -> list[dict[str, str]]:
    """Serialize ORM Message rows into role/content pairs for Gemini."""
    return [
        {"role": msg.role, "content": msg.content}
        for msg in messages
        if msg.role in ("user", "assistant") and msg.content
    ]


def _slice_unsummarized_messages(
    all_messages: list[Message],
    summary_up_to_message_id,
) -> list[Message]:
    """Return chronological messages created after the last summarized checkpoint."""
    if summary_up_to_message_id is None:
        return all_messages

    for idx, msg in enumerate(all_messages):
        if msg.id == summary_up_to_message_id:
            return all_messages[idx + 1 :]

    return all_messages


async def prepare_conversation_context(
    db: AsyncSession,
    session: ChatSession,
    user_message: str,
    *,
    settings: Settings,
    gemini_service: ChatProvider,
) -> PreparedContext:
    """
    Build sliding-window + summarized conversation memory within the configured token budget.

    Strictly scoped to the given ChatSession and degrades gracefully if summarization fails.
    """
    all_messages = [
        msg
        for msg in await get_session_messages(db, session.id)
        if msg.role in ("user", "assistant")
    ]
    unsummarized = _slice_unsummarized_messages(all_messages, session.summary_up_to_message_id)

    window_limit = max(2, settings.CHAT_HISTORY_LIMIT)
    summary_updated = False
    summarized_count = 0

    should_summarize_by_count = len(unsummarized) > window_limit
    should_summarize_by_tokens = False

    if not should_summarize_by_count and len(unsummarized) > 4:
        unsummarized_tokens = await gemini_service.count_tokens(
            history=_to_history_dicts(unsummarized),
            user_message="",
            system_prompt=None,
        )
        should_summarize_by_tokens = unsummarized_tokens > settings.SUMMARIZATION_TRIGGER_TOKENS

    recent_messages = unsummarized
    if should_summarize_by_count or should_summarize_by_tokens:
        keep_count = (
            window_limit
            if should_summarize_by_count
            else max(2, len(unsummarized) // 2)
        )
        older_messages = unsummarized[:-keep_count] if keep_count < len(unsummarized) else []
        if older_messages:
            try:
                new_summary, _ = await gemini_service.summarize_conversation(
                    existing_summary=session.summary,
                    messages_to_summarize=_to_history_dicts(older_messages),
                )
                await update_session_summary(
                    db,
                    session,
                    summary=new_summary,
                    up_to_message_id=older_messages[-1].id,
                )
                recent_messages = unsummarized[-keep_count:]
                summary_updated = True
                summarized_count = len(older_messages)
            except Exception as exc:
                # Preserve existing summary and message history; trim sliding window safely
                logger.warning(
                    "Conversation summarization failed for session %s (%s); continuing with window.",
                    session.id,
                    type(exc).__name__,
                )
                recent_messages = unsummarized[-window_limit:]
        else:
            recent_messages = unsummarized[-window_limit:]
    else:
        recent_messages = unsummarized[-window_limit:]

    system_instruction = build_system_instruction(
        template_name=settings.DEFAULT_PROMPT_TEMPLATE,
        custom_system_prompt=session.system_prompt,
        conversation_summary=session.summary,
    )
    window_history = _to_history_dicts(recent_messages)

    # Enforce maximum context-window token budget by trimming oldest turns in the window
    prompt_token_count = await gemini_service.count_tokens(
        history=window_history,
        user_message=user_message,
        system_prompt=system_instruction,
    )
    while prompt_token_count > settings.MAX_CONTEXT_TOKENS and window_history:
        window_history.pop(0)
        prompt_token_count = await gemini_service.count_tokens(
            history=window_history,
            user_message=user_message,
            system_prompt=system_instruction,
        )

    return PreparedContext(
        system_instruction=system_instruction,
        history=window_history,
        prompt_token_count=prompt_token_count,
        summary_updated=summary_updated,
        summarized_count=summarized_count,
        has_summary=bool(session.summary and session.summary.strip()),
    )
