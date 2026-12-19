import json
from types import SimpleNamespace

import httpx
import pytest

from app.ai.gemini_client import GeminiStreamChunk
from app.ai.groq_client import GROQ_CHAT_COMPLETIONS_URL, GroqChatService
from app.ai.provider import get_chat_provider
from app.ai.provider_errors import (
    AIConfigurationError,
    AIModelUnavailableError,
    AIProviderUnavailableError,
    AIRateLimitError,
)
from app.core.config import Settings


class MockAsyncTransport(httpx.AsyncBaseTransport):
    def __init__(self, handler):
        self.handler = handler

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return self.handler(request)


def settings(**overrides) -> Settings:
    values = {
        "GROQ_API_KEY": "test-only-groq-key",
        "GROQ_MODEL": "openai/gpt-oss-20b",
        "CHAT_PROVIDER": "groq",
        "GEMINI_TIMEOUT_SECONDS": 60,
        "GEMINI_STREAM_TIMEOUT_SECONDS": 180,
    }
    values.update(overrides)
    return Settings.model_construct(**values)


@pytest.mark.asyncio
async def test_groq_stream_sends_compatible_messages_and_parses_usage():
    observed = {}

    def handler(request):
        observed["url"] = str(request.url)
        observed["authorization"] = request.headers.get("authorization")
        observed["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                'data: {"choices":[{"delta":{"content":"Groq "}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"works."}}]}\n\n'
                'data: {"choices":[],"x_groq":{"usage":{"prompt_tokens":12,"completion_tokens":4,"total_tokens":16}}}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    service = GroqChatService(settings(), transport=MockAsyncTransport(handler))
    chunks = [
        chunk
        async for chunk in service.stream_chat(
            history=[
                {"role": "user", "content": "Earlier question"},
                {"role": "assistant", "content": "Earlier answer"},
            ],
            user_message="Current question",
            system_prompt="IntelliChat instructions",
        )
    ]

    assert observed["url"] == GROQ_CHAT_COMPLETIONS_URL
    assert observed["authorization"] == "Bearer test-only-groq-key"
    assert observed["body"]["model"] == "openai/gpt-oss-20b"
    assert observed["body"]["stream"] is True
    assert observed["body"]["stream_options"] == {"include_usage": True}
    assert observed["body"]["messages"] == [
        {"role": "system", "content": "IntelliChat instructions"},
        {"role": "user", "content": "Earlier question"},
        {"role": "assistant", "content": "Earlier answer"},
        {"role": "user", "content": "Current question"},
    ]
    assert all(isinstance(chunk, GeminiStreamChunk) for chunk in chunks)
    assert "".join(chunk.text for chunk in chunks) == "Groq works."
    assert chunks[-1].prompt_tokens == 12
    assert chunks[-1].completion_tokens == 4
    assert chunks[-1].total_tokens == 16


@pytest.mark.asyncio
async def test_groq_stream_normalizes_tool_calls_and_tool_results():
    observed = {}

    def handler(request):
        observed["body"] = json.loads(request.content)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=(
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call-1","type":"function","function":{"name":"calculator","arguments":"{\\"expression\\":\\"2+2\\"}"}}]}}]}\n\n'
            "data: [DONE]\n\n"
        ))

    service = GroqChatService(settings(), transport=MockAsyncTransport(handler))
    chunks = [chunk async for chunk in service.stream_chat_with_tools(
        history=[], user_message="calculate", system_prompt=None,
        tool_definitions=[{"type": "function", "function": {"name": "calculator", "parameters": {}}}],
        tool_exchanges=[{"id": "prior", "name": "calculator", "arguments": {"expression": "1+1"}, "result": {"result": 2}}],
    )]
    assert observed["body"]["messages"][-1] == {"role": "tool", "tool_call_id": "prior", "content": '{"result": 2}'}
    assert chunks[-1].tool_calls == [{"id": "call-1", "name": "calculator", "arguments": {"expression": "2+2"}}]


@pytest.mark.asyncio
async def test_groq_non_stream_helpers_cover_summary_and_title():
    requests = []

    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        answer = "A useful summary." if len(requests) == 1 else "Groq Chat"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": answer}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
            },
        )

    service = GroqChatService(settings(), transport=MockAsyncTransport(handler))
    summary, usage = await service.summarize_conversation(
        existing_summary=None,
        messages_to_summarize=[{"role": "user", "content": "Remember this fact."}],
    )
    title = await service.generate_title("Explain Groq chat provider integration")

    assert summary == "A useful summary."
    assert usage is not None and usage.total_tokens == 25
    assert title == "Groq Chat"
    assert requests[0]["messages"][0]["role"] == "system"
    assert requests[1]["messages"][0]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "body", "error_type", "code", "safe_status"),
    [
        (401, {"error": {"message": "invalid key"}}, AIConfigurationError, "groq_authentication_failed", 503),
        (429, {"error": {"message": "too many requests"}}, AIRateLimitError, "rate_limit", 429),
        (404, {"error": {"message": "model not found"}}, AIModelUnavailableError, "model_unavailable", 503),
        (400, {"error": {"message": "model does not exist"}}, AIModelUnavailableError, "model_unavailable", 503),
        (503, {"error": {"message": "service unavailable"}}, AIProviderUnavailableError, "provider_unavailable", 503),
    ],
)
async def test_groq_provider_errors_are_mapped_safely(
    status_code,
    body,
    error_type,
    code,
    safe_status,
):
    service = GroqChatService(
        settings(),
        transport=MockAsyncTransport(lambda request: httpx.Response(status_code, json=body)),
    )

    with pytest.raises(error_type) as raised:
        async for _ in service.stream_chat(history=[], user_message="hello"):
            pass

    assert raised.value.code == code
    assert raised.value.status_code == safe_status
    assert "test-only-groq-key" not in raised.value.message


def test_groq_requires_credentials_without_disclosing_them():
    service = GroqChatService(settings(GROQ_API_KEY=""))

    with pytest.raises(AIConfigurationError) as raised:
        service._headers()

    assert raised.value.code == "groq_not_configured"
    assert "API key" not in raised.value.message


def test_provider_selector_preserves_gemini_and_can_select_groq():
    gemini = object()
    selected_gemini = get_chat_provider(settings(CHAT_PROVIDER="gemini"), gemini)
    selected_groq = get_chat_provider(settings(CHAT_PROVIDER="groq"), gemini)

    assert selected_gemini is gemini
    assert isinstance(selected_groq, GroqChatService)
