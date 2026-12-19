from collections.abc import AsyncIterator
import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.ai.gemini_client import (
    GeminiConfigurationError,
    GeminiRateLimitError,
    GeminiService,
    GeminiStreamChunk,
    GeminiTimeoutError,
    fallback_conversation_title,
    get_gemini_service,
)
from app.core.config import Settings, get_settings
from app.ai.provider import get_chat_provider
from app.core.database import get_db
from app.main import app


class FakeGeminiService:
    """Deterministic fake GeminiService for unit/integration testing."""

    def __init__(self, *, chunks=None, title="FastAPI Streaming Guide", error=None):
        self.chunks = chunks or [
            GeminiStreamChunk(text="Hello "),
            GeminiStreamChunk(text="world!", total_tokens=42),
        ]
        self.title = title
        self.error = error
        self.calls: list[dict] = []

    async def stream_chat(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> AsyncIterator[GeminiStreamChunk]:
        self.calls.append(
            {
                "history": list(history),
                "user_message": user_message,
                "system_prompt": system_prompt,
            }
        )
        for chunk in self.chunks:
            yield chunk
        if self.error is not None:
            raise self.error

    async def count_tokens(
        self,
        *,
        history: list[dict[str, str]],
        user_message: str,
        system_prompt: str | None = None,
    ) -> int:
        chars = len(user_message) + len(system_prompt or "") + sum(
            len(item.get("content", "")) for item in history
        )
        return max(1, chars // 4)

    async def summarize_conversation(
        self,
        *,
        existing_summary: str | None,
        messages_to_summarize: list[dict[str, str]],
    ) -> tuple[str, None]:
        return existing_summary or "Summary", None

    async def generate_title(self, user_message: str) -> str:
        return self.title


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


@pytest_asyncio.fixture
async def chat_client(db_session: AsyncSession):
    fake_gemini = FakeGeminiService()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_chat_provider] = lambda: fake_gemini

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, fake_gemini

    app.dependency_overrides.clear()


async def _register_user(client: AsyncClient) -> tuple[str, dict]:
    email = f"chat-{uuid.uuid4().hex[:10]}@example.com"
    res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Chat Tester",
            "password": "Password123",
        },
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_session_crud_and_ownership_isolation(chat_client) -> None:
    """Verify authenticated CRUD for chat sessions and strict user isolation."""
    client, _ = chat_client
    _, headers_a = await _register_user(client)
    _, headers_b = await _register_user(client)

    # Unauthenticated access rejected
    assert (await client.get("/api/v1/sessions")).status_code == 401

    # Create session for User A
    create_res = await client.post("/api/v1/sessions", json={}, headers=headers_a)
    assert create_res.status_code == 201
    session_a = create_res.json()
    assert session_a["title"] == "New Chat"
    session_id = session_a["id"]

    # List returns User A's session only
    list_a = await client.get("/api/v1/sessions", headers=headers_a)
    assert list_a.status_code == 200
    assert len(list_a.json()) == 1
    assert (await client.get("/api/v1/sessions", headers=headers_b)).json() == []

    # User B cannot access, rename, delete, or stream to User A's session
    assert (await client.get(f"/api/v1/sessions/{session_id}", headers=headers_b)).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/sessions/{session_id}",
            json={"title": "Hijacked"},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/sessions/{session_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/sessions/{session_id}/chat/stream",
            json={"message": "Hi"},
            headers=headers_b,
        )
    ).status_code == 404

    # User A renames and deletes session
    patch_res = await client.patch(
        f"/api/v1/sessions/{session_id}",
        json={"title": "Architecture Q&A"},
        headers=headers_a,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["title"] == "Architecture Q&A"

    del_res = await client.delete(f"/api/v1/sessions/{session_id}", headers=headers_a)
    assert del_res.status_code == 204
    assert (await client.get(f"/api/v1/sessions/{session_id}", headers=headers_a)).status_code == 404


@pytest.mark.asyncio
async def test_streaming_chat_persists_history_context_and_auto_title(chat_client) -> None:
    """Verify SSE streaming, DB message persistence, history context, and auto-titling."""
    client, fake_gemini = chat_client
    _, headers = await _register_user(client)

    session_res = await client.post("/api/v1/sessions", json={}, headers=headers)
    session_id = session_res.json()["id"]

    # Turn 1: should auto-generate title
    stream1 = await client.post(
        f"/api/v1/sessions/{session_id}/chat/stream",
        json={"message": "Explain SSE streaming in FastAPI"},
        headers=headers,
    )
    assert stream1.status_code == 200
    events1 = _parse_sse(stream1.text)
    event_names = [name for name, _ in events1]
    assert event_names == ["user_message", "status", "token", "token", "title", "done"]
    assert events1[2][1]["text"] == "Hello "
    assert events1[3][1]["text"] == "world!"
    assert events1[4][1]["title"] == "FastAPI Streaming Guide"
    assert events1[5][1]["message"]["content"] == "Hello world!"
    assert events1[5][1]["message"]["token_count"] == 42
    assert fake_gemini.calls[0]["history"] == []

    # Turn 2: prior user + assistant turn must be sent as history context
    stream2 = await client.post(
        f"/api/v1/sessions/{session_id}/chat/stream",
        json={"message": "Give a short code example"},
        headers=headers,
    )
    assert stream2.status_code == 200
    events2 = _parse_sse(stream2.text)
    assert "title" not in [name for name, _ in events2]
    assert fake_gemini.calls[1]["history"] == [
        {"role": "user", "content": "Explain SSE streaming in FastAPI"},
        {"role": "assistant", "content": "Hello world!"},
    ]

    # Verify full persisted history via GET /sessions/{id}
    detail = await client.get(f"/api/v1/sessions/{session_id}", headers=headers)
    assert detail.status_code == 200
    detail_json = detail.json()
    assert detail_json["title"] == "FastAPI Streaming Guide"
    assert detail_json["message_count"] == 4
    assert [m["role"] for m in detail_json["messages"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


@pytest.mark.asyncio
async def test_streaming_chat_handles_gemini_errors(db_session: AsyncSession) -> None:
    """Verify rate-limit and timeout errors emit clean SSE error events."""
    for err, expected_code in [
        (GeminiRateLimitError(), "rate_limit"),
        (GeminiTimeoutError(), "timeout"),
    ]:
        failing_gemini = FakeGeminiService(chunks=[], error=err)

        async def override_get_db():
            yield db_session

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_chat_provider] = lambda fg=failing_gemini: fg

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            _, headers = await _register_user(client)
            session_id = (
                await client.post("/api/v1/sessions", json={}, headers=headers)
            ).json()["id"]

            res = await client.post(
                f"/api/v1/sessions/{session_id}/chat/stream",
                json={"message": "Trigger error"},
                headers=headers,
            )
            assert res.status_code == 200
            events = _parse_sse(res.text)
            assert events[-1][0] == "error"
            assert events[-1][1]["code"] == expected_code

        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_streaming_chat_handles_client_cancellation(
    monkeypatch,
    chat_client,
) -> None:
    """Verify client disconnect stops generation and marks response cancelled."""
    from starlette.requests import Request

    client, _ = chat_client
    _, headers = await _register_user(client)
    session_id = (await client.post("/api/v1/sessions", json={}, headers=headers)).json()["id"]

    calls = 0

    async def fake_is_disconnected(self) -> bool:
        nonlocal calls
        calls += 1
        return calls >= 2

    monkeypatch.setattr(Request, "is_disconnected", fake_is_disconnected)

    res = await client.post(
        f"/api/v1/sessions/{session_id}/chat/stream",
        json={"message": "Cancel mid-stream"},
        headers=headers,
    )
    assert res.status_code == 200
    events = _parse_sse(res.text)
    tokens = [payload["text"] for name, payload in events if name == "token"]
    assert tokens == ["Hello "]
    done_payload = [payload for name, payload in events if name == "done"][0]
    assert done_payload["cancelled"] is True
    assert done_payload["message"]["content"] == "Hello"
    detail = await client.get(f"/api/v1/sessions/{session_id}", headers=headers)
    assert [message["role"] for message in detail.json()["messages"]] == [
        "user",
        "assistant",
    ]


@pytest.mark.asyncio
async def test_sse_heartbeat_is_sent_while_waiting_for_first_chunk(
    monkeypatch,
    chat_client,
) -> None:
    """Long first-token waits produce SSE comments without interrupting generation."""
    import asyncio
    from starlette.requests import Request
    from app.api.v1 import chat as chat_api

    client, fake_gemini = chat_client
    _, headers = await _register_user(client)
    session_id = (await client.post("/api/v1/sessions", json={}, headers=headers)).json()["id"]
    monkeypatch.setattr(chat_api, "SSE_HEARTBEAT_INTERVAL_SECONDS", 0.005)
    monkeypatch.setattr(Request, "is_disconnected", lambda self: _not_disconnected())

    async def delayed_stream(**kwargs):
        await asyncio.sleep(0.02)
        yield GeminiStreamChunk(text="delayed reply")

    async def assign_stream(**kwargs):
        fake_gemini.stream_chat = delayed_stream

    await assign_stream()
    res = await client.post(
        f"/api/v1/sessions/{session_id}/chat/stream",
        json={"message": "Wait for first token"},
        headers=headers,
    )
    assert res.status_code == 200
    assert ": keep-alive\n\n" in res.text
    assert 'event: token\ndata: {"text": "delayed reply"}' in res.text


async def _not_disconnected() -> bool:
    return False


@pytest.mark.asyncio
async def test_tool_call_loop_records_usage_and_is_user_scoped(chat_client) -> None:
    client, fake = chat_client
    _, headers = await _register_user(client)
    session = (await client.post("/api/v1/sessions", json={}, headers=headers)).json()
    calls: list[list[dict]] = []

    async def stream_with_tools(**kwargs):
        calls.append(kwargs["tool_exchanges"])
        if not kwargs["tool_exchanges"]:
            yield GeminiStreamChunk(text="", tool_calls=[{"id": "calc-1", "name": "calculator", "arguments": {"expression": "6 * 7"}}])
        else:
            assert kwargs["tool_exchanges"][0]["result"] == {"result": 42.0}
            yield GeminiStreamChunk(text="The answer is 42.", prompt_tokens=15, completion_tokens=5, total_tokens=20)

    fake.stream_chat_with_tools = stream_with_tools
    response = await client.post(
        f"/api/v1/sessions/{session['id']}/chat/stream",
        json={"message": "What is 6 times 7?"}, headers=headers,
    )
    assert response.status_code == 200
    assert 'event: tool\ndata: {"name": "calculator", "status": "started"}' in response.text
    assert '"content": "The answer is 42."' in response.text
    assert len(calls) == 2
    usage = await client.get("/api/v1/analytics/usage", headers=headers)
    assert usage.status_code == 200
    assert sum(row["total_tokens"] for row in usage.json()["daily"]) == 20
    assert usage.json()["tools"] == [{"tool_name": "calculator", "status": "success", "count": 1}]
    _, other_headers = await _register_user(client)
    other_usage = await client.get("/api/v1/analytics/usage", headers=other_headers)
    assert other_usage.status_code == 200
    assert other_usage.json()["daily"] == []
    assert other_usage.json()["tools"] == []


def test_gemini_configuration_error_and_fallback_title() -> None:
    """Verify missing GEMINI_API_KEY fails safely and fallback titles truncate cleanly."""
    service = GeminiService(Settings(GEMINI_API_KEY="your_gemini_api_key_here"))
    with pytest.raises(GeminiConfigurationError):
        service._get_client()

    title = fallback_conversation_title("   How   do I build a fast SSE endpoint in Python?   ")
    assert title == "How do I build a fast SSE endpoint in Python?"
