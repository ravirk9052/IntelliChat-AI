import asyncio
from collections.abc import AsyncIterator
import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.chat_provider import ChatProvider
from app.ai.provider_errors import AIProviderError
from app.ai.provider import get_chat_provider
from app.ai.memory import prepare_conversation_context
from app.api.deps import get_current_user, get_owned_chat_session
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models.session import ChatSession
from app.models.user import User
from app.models.usage_event import UsageEvent
from app.models.tool_invocation import ToolInvocation
from app.ai.tools import ToolCall, execute_tool, public_tool_definitions
from app.models.document import Document
from sqlalchemy import select
from app.rag.embeddings import GeminiEmbeddingService
from app.rag.pipeline import fit_rag_context_to_budget, retrieve_context, source_citations
from app.rag.vector_store import ChromaVectorStore, get_vector_store
from app.api.v1.documents import get_embedding_service
from app.schemas.chat import ChatStreamRequest, MessageResponse
from app.services.chat_service import (
    add_message,
    update_session_title,
)

router = APIRouter(prefix="/sessions", tags=["chat"])
NO_RELEVANT_DOCUMENTS_RESPONSE = (
    "The uploaded documents do not contain enough relevant information to answer that question. "
    "Try rephrasing your question or upload a relevant PDF."
)
SSE_HEARTBEAT_INTERVAL_SECONDS = 15


def _format_sse(event: str, data: dict[str, Any]) -> str:
    """Serialize an event name and JSON payload into an SSE frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post(
    "/{session_id}/chat/stream",
    summary="Stream an AI chat response over Server-Sent Events",
)
async def stream_chat_message(
    request: Request,
    payload: ChatStreamRequest,
    session: ChatSession = Depends(get_owned_chat_session),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    gemini_service: ChatProvider = Depends(get_chat_provider),
    current_user: User = Depends(get_current_user),
    embeddings: GeminiEmbeddingService = Depends(get_embedding_service),
    vectors: ChromaVectorStore = Depends(get_vector_store),
) -> StreamingResponse:
    """Prepare context memory, persist the user prompt, stream Gemini tokens, and save usage."""
    prepared = await prepare_conversation_context(
        db,
        session,
        payload.message,
        settings=settings,
        gemini_service=gemini_service,
    )
    retrieved_chunks: list[dict] = []
    citations: list[dict] = []
    rag_system_instruction = prepared.system_instruction
    rag_history = prepared.history
    prompt_token_count = prepared.prompt_token_count
    if payload.use_documents:
        has_documents = await db.scalar(
            select(Document.id).where(
                Document.user_id == current_user.id,
                Document.session_id == session.id,
                Document.status == "ready",
            ).limit(1)
        )
        if has_documents:
            retrieved_chunks = await retrieve_context(
                question=payload.message,
                user_id=str(current_user.id),
                session_id=str(session.id),
                settings=settings,
                embeddings=embeddings,
                vectors=vectors,
            )
        budgeted = await fit_rag_context_to_budget(
            base_system_instruction=prepared.system_instruction,
            history=prepared.history,
            user_message=payload.message,
            retrieved_chunks=retrieved_chunks,
            settings=settings,
            gemini_service=gemini_service,
        )
        if not budgeted.within_budget:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="This message and its required instructions exceed the configured context token limit.",
            )
        retrieved_chunks = budgeted.chunks
        citations = source_citations(retrieved_chunks)
        rag_system_instruction = budgeted.system_instruction
        rag_history = budgeted.history
        prompt_token_count = budgeted.prompt_tokens
    should_auto_title = (
        len(prepared.history) == 0
        and not prepared.has_summary
        and session.title == "New Chat"
    )

    user_message = await add_message(
        db,
        session,
        role="user",
        content=payload.message,
    )

    async def event_generator() -> AsyncIterator[str]:
        request_started = time.monotonic()
        first_token_ms: int | None = None
        yield _format_sse(
            "user_message",
            {"message": MessageResponse.model_validate(user_message).model_dump(mode="json")},
        )
        yield _format_sse(
            "status",
            {
                "stage": "generating",
                "memory": {
                    "has_summary": prepared.has_summary,
                    "summary_updated": prepared.summary_updated,
                    "window_messages": len(prepared.history),
                    "prompt_tokens": prompt_token_count,
                },
                "using_documents": payload.use_documents,
                "source_count": len(citations),
            },
        )
        if payload.use_documents:
            yield _format_sse("sources", {"sources": citations})

        accumulated_parts: list[str] = []
        latest_prompt_tokens: int | None = None
        latest_completion_tokens: int | None = None
        latest_total_tokens: int | None = None
        was_cancelled = False
        assistant_saved = False
        stream_iterator: AsyncIterator | None = None
        pending_chunk: asyncio.Task | None = None
        tool_exchanges: list[dict[str, Any]] = []
        tool_iterations = 0

        try:
            if payload.use_documents and not citations:
                # Do not let a no-evidence document request silently become ordinary AI chat.
                accumulated_parts.append(NO_RELEVANT_DOCUMENTS_RESPONSE)
                yield _format_sse("token", {"text": NO_RELEVANT_DOCUMENTS_RESPONSE})
            else:
                tool_stream = getattr(gemini_service, "stream_chat_with_tools", None)
                if tool_stream is not None:
                    stream_iterator = tool_stream(
                        history=rag_history, user_message=payload.message,
                        system_prompt=rag_system_instruction,
                        tool_definitions=public_tool_definitions(settings.CHAT_PROVIDER),
                        tool_exchanges=tool_exchanges,
                    )
                else:
                    stream_iterator = gemini_service.stream_chat(
                        history=rag_history, user_message=payload.message,
                        system_prompt=rag_system_instruction,
                    )
                pending_chunk = asyncio.create_task(anext(stream_iterator))
                while True:
                    done, _ = await asyncio.wait(
                        {pending_chunk}, timeout=SSE_HEARTBEAT_INTERVAL_SECONDS
                    )
                    if not done:
                        if await request.is_disconnected():
                            was_cancelled = True
                            pending_chunk.cancel()
                            await asyncio.gather(pending_chunk, return_exceptions=True)
                            pending_chunk = None
                            break
                        yield ": keep-alive\n\n"
                        continue

                    try:
                        chunk = pending_chunk.result()
                    except StopAsyncIteration:
                        pending_chunk = None
                        break
                    pending_chunk = None
                    if await request.is_disconnected():
                        was_cancelled = True
                        break

                    if chunk.prompt_tokens is not None:
                        latest_prompt_tokens = chunk.prompt_tokens
                    if chunk.completion_tokens is not None:
                        latest_completion_tokens = chunk.completion_tokens
                    if chunk.total_tokens is not None:
                        latest_total_tokens = chunk.total_tokens

                    if chunk.text:
                        if first_token_ms is None:
                            first_token_ms = int((time.monotonic() - request_started) * 1000)
                        accumulated_parts.append(chunk.text)
                        yield _format_sse("token", {"text": chunk.text})
                    if chunk.tool_calls:
                        tool_iterations += 1
                        if tool_iterations > settings.MAX_TOOL_ITERATIONS:
                            raise AIProviderError("The tool call limit was reached.", code="tool_limit", status_code=422)
                        for raw_call in chunk.tool_calls:
                            tool_started = time.monotonic()
                            call = ToolCall.model_validate(raw_call)
                            yield _format_sse("tool", {"name": call.name, "status": "started"})
                            try:
                                result = execute_tool(call)
                                tool_status, tool_error = "success", None
                            except Exception:
                                result = {"error": "Tool arguments were invalid or the operation failed."}
                                tool_status, tool_error = "error", "tool_execution_error"
                            db.add(ToolInvocation(
                                user_id=current_user.id, session_id=session.id,
                                tool_name=call.name, status=tool_status,
                                duration_ms=int((time.monotonic() - tool_started) * 1000),
                                error_code=tool_error,
                            ))
                            await db.commit()
                            tool_exchanges.append({"id": call.id, "name": call.name,
                                                  "arguments": call.arguments, "result": result})
                            yield _format_sse("tool", {"name": call.name, "status": tool_status})
                        await stream_iterator.aclose()
                        stream_iterator = tool_stream(
                            history=rag_history, user_message=payload.message,
                            system_prompt=rag_system_instruction,
                            tool_definitions=public_tool_definitions(settings.CHAT_PROVIDER),
                            tool_exchanges=tool_exchanges,
                        )
                        pending_chunk = asyncio.create_task(anext(stream_iterator))
                        continue
                    pending_chunk = asyncio.create_task(anext(stream_iterator))

                if stream_iterator is not None:
                    await stream_iterator.aclose()

            full_text = "".join(accumulated_parts).strip()
            assistant_payload: dict[str, Any] | None = None
            resolved_prompt_tokens = (
                latest_prompt_tokens
                if latest_prompt_tokens is not None
                else prompt_token_count
            )
            resolved_completion_tokens = (
                latest_completion_tokens
                if latest_completion_tokens is not None
                else (max(1, len(full_text) // 4) if full_text else None)
            )
            resolved_total_tokens = (
                latest_total_tokens if latest_total_tokens is not None
                else (resolved_prompt_tokens + resolved_completion_tokens
                      if resolved_completion_tokens is not None else None)
            )

            if full_text:
                assistant_message = await add_message(
                    db,
                    session,
                    role="assistant",
                    content=full_text,
                    prompt_tokens=resolved_prompt_tokens,
                    completion_tokens=resolved_completion_tokens,
                    token_count=resolved_total_tokens,
                    citations=citations,
                )
                assistant_saved = True
                assistant_payload = MessageResponse.model_validate(assistant_message).model_dump(
                    mode="json"
                )

            provider_name = settings.CHAT_PROVIDER
            provider_model = settings.GROQ_MODEL if provider_name == "groq" else settings.GEMINI_MODEL
            db.add(UsageEvent(
                user_id=current_user.id, session_id=session.id,
                assistant_message_id=assistant_message.id if full_text else None,
                provider=provider_name, model=provider_model,
                prompt_tokens=resolved_prompt_tokens,
                completion_tokens=resolved_completion_tokens,
                total_tokens=resolved_total_tokens,
                usage_source="provider" if latest_total_tokens is not None else "estimate",
                duration_ms=int((time.monotonic() - request_started) * 1000),
                time_to_first_token_ms=first_token_ms,
                outcome="cancelled" if was_cancelled else "success",
            ))
            await db.commit()

            if should_auto_title:
                generated_title = await gemini_service.generate_title(payload.message)
                updated_session = await update_session_title(db, session, generated_title)
                yield _format_sse(
                    "title",
                    {
                        "session_id": str(updated_session.id),
                        "title": updated_session.title,
                    },
                )

            yield _format_sse(
                "done",
                {
                    "message": assistant_payload,
                    "cancelled": was_cancelled,
                    "usage": {
                        "prompt_tokens": resolved_prompt_tokens,
                        "completion_tokens": resolved_completion_tokens,
                        "total_tokens": resolved_total_tokens,
                    },
                },
            )
        except asyncio.CancelledError:
            if pending_chunk is not None and not pending_chunk.done():
                pending_chunk.cancel()
                await asyncio.gather(pending_chunk, return_exceptions=True)
            if stream_iterator is not None:
                try:
                    await stream_iterator.aclose()
                except Exception:
                    pass
            partial_text = "".join(accumulated_parts).strip()
            if partial_text and not assistant_saved:
                try:
                    await asyncio.shield(
                        add_message(
                            db,
                            session,
                            role="assistant",
                            content=partial_text,
                            prompt_tokens=latest_prompt_tokens or prompt_token_count,
                            completion_tokens=latest_completion_tokens,
                            token_count=latest_total_tokens,
                            citations=citations,
                        )
                    )
                except Exception:
                    pass
            raise
        except AIProviderError as exc:
            db.add(UsageEvent(
                user_id=current_user.id, session_id=session.id,
                provider=settings.CHAT_PROVIDER,
                model=settings.GROQ_MODEL if settings.CHAT_PROVIDER == "groq" else settings.GEMINI_MODEL,
                prompt_tokens=prompt_token_count,
                total_tokens=prompt_token_count,
                usage_source="estimate",
                duration_ms=int((time.monotonic() - request_started) * 1000),
                time_to_first_token_ms=first_token_ms,
                outcome="error", error_code=exc.code,
            ))
            await db.commit()
            yield _format_sse(
                "error",
                {
                    "code": exc.code,
                    "message": exc.message,
                    "status": exc.status_code,
                },
            )
        except Exception:
            yield _format_sse(
                "error",
                {
                    "code": "internal_error",
                    "message": "An unexpected error occurred while generating the response.",
                    "status": 500,
                },
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
