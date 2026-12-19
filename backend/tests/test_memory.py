from collections.abc import AsyncIterator
import json
from types import SimpleNamespace
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai.gemini_client import (
    GeminiRateLimitError,
    GeminiService,
    GeminiStreamChunk,
    TokenUsage,
    estimate_tokens_fallback,
    get_gemini_service,
)
from app.ai.memory import prepare_conversation_context
from app.ai.prompts import build_system_instruction, get_prompt_template
from app.core.config import Settings, get_settings
from app.ai.provider import get_chat_provider
from app.core.database import get_db
from app.main import app
from app.models.session import ChatSession
from app.models.user import User
from app.services.chat_service import add_message


class MockMemoryGeminiService:
    """Mock GeminiService supporting token counting, summarization, and streaming."""

    def __init__(self, *, fail_summary: bool = False) -> None:
        self.fail_summary = fail_summary
        self.summary_calls: list[dict] = []
        self.stream_calls: list[dict] = []
        self.count_calls: list[dict] = []

    async def count_tokens(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> int:
        self.count_calls.append(
            {
                "history_len": len(history),
                "user_message": user_message,
                "system_prompt": system_prompt,
            }
        )
        # Predictable token count proportional to message lengths (1 char = 1 token for test control)
        total = len(user_message) + len(system_prompt or "")
        total += sum(len(item["content"]) for item in history)
        return total

    async def summarize_conversation(
        self,
        *,
        existing_summary: str | None,
        messages_to_summarize: list[dict[str, str]],
    ) -> tuple[str, TokenUsage | None]:
        self.summary_calls.append(
            {
                "existing_summary": existing_summary,
                "messages": list(messages_to_summarize),
            }
        )
        if self.fail_summary:
            raise GeminiRateLimitError()

        snippets = [m["content"] for m in messages_to_summarize]
        merged = f"{existing_summary + ' | ' if existing_summary else ''}" + " ; ".join(snippets)
        return f"RollingSummary({merged})", TokenUsage(
            prompt_tokens=30, completion_tokens=15, total_tokens=45
        )

    async def stream_chat(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> AsyncIterator[GeminiStreamChunk]:
        self.stream_calls.append(
            {
                "history": list(history),
                "user_message": user_message,
                "system_prompt": system_prompt,
            }
        )
        yield GeminiStreamChunk(text="Context ")
        yield GeminiStreamChunk(
            text="understood.",
            prompt_tokens=55,
            completion_tokens=12,
            total_tokens=67,
        )

    async def generate_title(self, user_message: str) -> str:
        return "Memory Test Chat"


@pytest_asyncio.fixture
async def db_session():
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session_maker = async_sessionmaker(
            bind=connection,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        async with session_maker() as session:
            try:
                yield session
            finally:
                await transaction.rollback()
    await engine.dispose()


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_line = "{}"
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_line = line[len("data: ") :].strip()
        events.append((event_name, json.loads(data_line)))
    return events


def test_prompt_templates_and_system_instruction_separation() -> None:
    """Verify prompt templates and structured separation of role, instructions, and memory."""
    arch = get_prompt_template("architect")
    assert arch.name == "architect"
    assert get_prompt_template("unknown_template").name == "default"

    instruction = build_system_instruction(
        template_name="concise",
        custom_system_prompt="Always answer in bullet points.",
        conversation_summary="User prefers Python 3.12 and FastAPI.",
    )
    assert "[System Role]" in instruction
    assert "[Session Instructions]\nAlways answer in bullet points." in instruction
    assert "[Conversation Memory Summary]" in instruction
    assert "User prefers Python 3.12 and FastAPI." in instruction


def test_fallback_token_estimate_is_deterministic_and_includes_prompt_and_history() -> None:
    history = [{"role": "user", "content": "abcd"}]
    estimate = estimate_tokens_fallback(
        history=history,
        user_message="efgh",
        system_prompt="ijkl",
    )
    assert estimate == 17  # 12 chars / 4 plus user and history message overhead


@pytest.mark.asyncio
async def test_gemini_service_count_tokens_with_mock_and_fallback(monkeypatch) -> None:
    """Verify GeminiService.count_tokens uses SDK API and falls back safely on error."""
    settings = Settings(GEMINI_API_KEY="fake-test-key", GEMINI_MODEL="gemini-2.5-flash")
    service = GeminiService(settings)

    captured: dict = {}

    async def fake_count_tokens(*, model, contents, config=None):
        captured["model"] = model
        captured["contents_len"] = len(contents)
        captured["system_instruction"] = getattr(config, "system_instruction", None)
        return SimpleNamespace(total_tokens=123)

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(count_tokens=fake_count_tokens))
    )
    monkeypatch.setattr(service, "_get_client", lambda: fake_client)

    tokens = await service.count_tokens(
        history=[{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}],
        user_message="How are you?",
        system_prompt="Be concise.",
    )
    assert tokens == 123
    assert captured["model"] == "gemini-2.5-flash"
    assert captured["contents_len"] == 3
    assert captured["system_instruction"] == "Be concise."

    # Fallback when SDK call fails
    async def broken_count_tokens(**kwargs):
        raise RuntimeError("Network unavailable")

    fake_client.aio.models.count_tokens = broken_count_tokens
    fallback_tokens = await service.count_tokens(
        history=[{"role": "user", "content": "Hello world"}],
        user_message="Test fallback",
        system_prompt="System prompt",
    )
    assert fallback_tokens > 0


@pytest.mark.asyncio
async def test_sliding_window_summarization_persistence_and_budget_trim(
    db_session: AsyncSession,
) -> None:
    """Verify rolling summarization persists in PostgreSQL and token limits trim oldest turns."""
    user = User(
        email=f"mem-{uuid.uuid4().hex[:8]}@example.com",
        full_name="Memory User",
        hashed_password="hashed_value",
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    chat_session = ChatSession(user_id=user.id, title="Long Session")
    db_session.add(chat_session)
    await db_session.commit()
    await db_session.refresh(chat_session)

    # Seed 6 chronological messages (3 turns) while CHAT_HISTORY_LIMIT=4
    for idx in range(1, 7):
        role = "user" if idx % 2 == 1 else "assistant"
        await add_message(db_session, chat_session, role=role, content=f"msg-{idx}")

    mock_gemini = MockMemoryGeminiService()
    settings = Settings(
        CHAT_HISTORY_LIMIT=4,
        MAX_CONTEXT_TOKENS=5000,
        SUMMARIZATION_TRIGGER_TOKENS=4000,
    )

    prepared = await prepare_conversation_context(
        db_session,
        chat_session,
        "msg-7",
        settings=settings,
        gemini_service=mock_gemini,  # type: ignore[arg-type]
    )

    # Oldest 2 messages should be summarized; newest 4 kept in chronological order
    assert prepared.summary_updated is True
    assert prepared.summarized_count == 2
    assert prepared.has_summary is True
    assert [m["content"] for m in prepared.history] == ["msg-3", "msg-4", "msg-5", "msg-6"]
    assert "RollingSummary(msg-1 ; msg-2)" in prepared.system_instruction
    assert chat_session.summary == "RollingSummary(msg-1 ; msg-2)"
    assert chat_session.summary_up_to_message_id is not None

    # Next call with same messages must reuse existing summary without re-summarizing
    summary_calls_before = len(mock_gemini.summary_calls)
    prepared_again = await prepare_conversation_context(
        db_session,
        chat_session,
        "msg-7",
        settings=settings,
        gemini_service=mock_gemini,  # type: ignore[arg-type]
    )
    assert len(mock_gemini.summary_calls) == summary_calls_before
    assert prepared_again.summary_updated is False
    assert "RollingSummary(msg-1 ; msg-2)" in prepared_again.system_instruction

    # Tight MAX_CONTEXT_TOKENS must trim oldest messages from the window in chronological order
    tight_settings = Settings(
        CHAT_HISTORY_LIMIT=4,
        MAX_CONTEXT_TOKENS=len(prepared.system_instruction) + len("msg-7") + len("msg-6") + 1,
        SUMMARIZATION_TRIGGER_TOKENS=10000,
    )
    trimmed = await prepare_conversation_context(
        db_session,
        chat_session,
        "msg-7",
        settings=tight_settings,
        gemini_service=mock_gemini,  # type: ignore[arg-type]
    )
    assert [m["content"] for m in trimmed.history] == ["msg-6"]


@pytest.mark.asyncio
async def test_summarization_failure_degrades_gracefully(db_session: AsyncSession) -> None:
    """Verify summarization errors do not crash or lose existing summary/messages."""
    user = User(
        email=f"grace-{uuid.uuid4().hex[:8]}@example.com",
        full_name="Graceful User",
        hashed_password="hashed_value",
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    chat_session = ChatSession(
        user_id=user.id,
        title="Resilient Session",
        summary="Prior factual summary.",
    )
    db_session.add(chat_session)
    await db_session.commit()
    await db_session.refresh(chat_session)

    for idx in range(1, 7):
        role = "user" if idx % 2 == 1 else "assistant"
        await add_message(db_session, chat_session, role=role, content=f"turn-{idx}")

    failing_gemini = MockMemoryGeminiService(fail_summary=True)
    settings = Settings(
        CHAT_HISTORY_LIMIT=4,
        MAX_CONTEXT_TOKENS=5000,
        SUMMARIZATION_TRIGGER_TOKENS=4000,
    )

    prepared = await prepare_conversation_context(
        db_session,
        chat_session,
        "turn-7",
        settings=settings,
        gemini_service=failing_gemini,  # type: ignore[arg-type]
    )

    assert prepared.summary_updated is False
    assert chat_session.summary == "Prior factual summary."
    assert "Prior factual summary." in prepared.system_instruction
    assert [m["content"] for m in prepared.history] == ["turn-3", "turn-4", "turn-5", "turn-6"]


@pytest.mark.asyncio
async def test_streaming_with_memory_and_conversation_isolation(
    db_session: AsyncSession,
) -> None:
    """Verify end-to-end SSE streaming with memory, token tracking, and strict session isolation."""
    mock_gemini = MockMemoryGeminiService()
    test_settings = Settings(
        JWT_SECRET_KEY="test-secret-for-phase4-memory-suite",
        CHAT_HISTORY_LIMIT=2,
        MAX_CONTEXT_TOKENS=8000,
        SUMMARIZATION_TRIGGER_TOKENS=4000,
    )

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_chat_provider] = lambda: mock_gemini
    app.dependency_overrides[get_settings] = lambda: test_settings

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            reg_res = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"iso-{uuid.uuid4().hex[:8]}@example.com",
                    "full_name": "Isolation Tester",
                    "password": "Password123",
                },
            )
            headers = {"Authorization": f"Bearer {reg_res.json()['access_token']}"}

            session_a = (
                await client.post("/api/v1/sessions", json={"title": "Session A"}, headers=headers)
            ).json()["id"]
            session_b = (
                await client.post("/api/v1/sessions", json={"title": "Session B"}, headers=headers)
            ).json()["id"]

            # Turn 1 and Turn 2 in Session A (produces 4 messages > CHAT_HISTORY_LIMIT=2)
            r1 = await client.post(
                f"/api/v1/sessions/{session_a}/chat/stream",
                json={"message": "My secret project codename is Orion."},
                headers=headers,
            )
            assert r1.status_code == 200
            r2 = await client.post(
                f"/api/v1/sessions/{session_a}/chat/stream",
                json={"message": "Remember Orion uses PostgreSQL."},
                headers=headers,
            )
            assert r2.status_code == 200

            # Turn 3 in Session A triggers rolling summarization of Turn 1 and emits token usage
            r3 = await client.post(
                f"/api/v1/sessions/{session_a}/chat/stream",
                json={"message": "What is my project codename?"},
                headers=headers,
            )
            assert r3.status_code == 200
            events3 = _parse_sse(r3.text)
            status_payload = [p for n, p in events3 if n == "status"][0]
            done_payload = [p for n, p in events3 if n == "done"][0]

            assert status_payload["memory"]["summary_updated"] is True
            assert status_payload["memory"]["has_summary"] is True
            assert done_payload["usage"] == {
                "prompt_tokens": 55,
                "completion_tokens": 12,
                "total_tokens": 67,
            }
            assert done_payload["message"]["prompt_tokens"] == 55
            assert done_payload["message"]["completion_tokens"] == 12
            assert done_payload["message"]["token_count"] == 67

            # Session A detail shows persisted summary and aggregated tokens
            detail_a = (await client.get(f"/api/v1/sessions/{session_a}", headers=headers)).json()
            assert detail_a["has_summary"] is True
            assert "Orion" in detail_a["summary"]
            assert detail_a["total_tokens"] == 67 * 3

            # Session B must remain completely isolated from Session A's memory/summary
            rb = await client.post(
                f"/api/v1/sessions/{session_b}/chat/stream",
                json={"message": "Do you know Orion?"},
                headers=headers,
            )
            assert rb.status_code == 200
            last_stream_call = mock_gemini.stream_calls[-1]
            assert last_stream_call["history"] == []
            assert "Orion" not in last_stream_call["system_prompt"]
    finally:
        app.dependency_overrides.clear()
