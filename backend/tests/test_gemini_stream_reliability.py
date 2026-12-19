import asyncio
import logging
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors

from app.ai.gemini_client import (
    GeminiService,
    GeminiStreamTimeoutError,
    GeminiUpstreamTimeoutError,
    GeminiUpstreamError,
)
from app.core.config import Settings


class FakeModels:
    def __init__(self, stream_factory):
        self.stream_factory = stream_factory
        self.config = None

    async def generate_content_stream(self, *, model, contents, config):
        self.config = config
        return self.stream_factory()


def service_for(stream_factory, *, timeout=1):
    models = FakeModels(stream_factory)
    settings = Settings.model_construct(
        GEMINI_API_KEY="unit-test-key",
        GEMINI_STREAM_TIMEOUT_SECONDS=timeout,
        GEMINI_TIMEOUT_SECONDS=60,
        GEMINI_MODEL="gemini-2.5-flash",
    )
    service = GeminiService(settings)
    service._get_client = lambda: SimpleNamespace(
        aio=SimpleNamespace(models=models)
    )
    return service, models


@pytest.mark.asyncio
async def test_stream_timeout_covers_delayed_first_token_and_sets_sdk_http_timeout():
    async def chunks():
        await asyncio.sleep(0.02)
        yield SimpleNamespace(text="first", usage_metadata=None)

    service, models = service_for(chunks, timeout=0.2)
    result = [
        chunk
        async for chunk in service.stream_chat(history=[], user_message="hello")
    ]

    assert [chunk.text for chunk in result] == ["first"]
    # The SDK enforces a 5 second minimum; the application deadline can be shorter.
    assert models.config.http_options.timeout == 5000


@pytest.mark.asyncio
async def test_stream_deadline_includes_time_to_first_token():
    async def chunks():
        await asyncio.sleep(0.1)
        yield SimpleNamespace(text="too late", usage_metadata=None)

    service, _ = service_for(chunks, timeout=0.03)
    with pytest.raises(GeminiStreamTimeoutError):
        async for _ in service.stream_chat(history=[], user_message="hello"):
            pytest.fail("The first token should arrive after the application deadline")


@pytest.mark.asyncio
async def test_stream_total_deadline_applies_after_partial_output():
    async def chunks():
        yield SimpleNamespace(text="partial", usage_metadata=None)
        await asyncio.sleep(0.1)
        yield SimpleNamespace(text="late", usage_metadata=None)

    service, _ = service_for(chunks, timeout=0.03)
    received = []
    with pytest.raises(GeminiStreamTimeoutError) as raised:
        async for chunk in service.stream_chat(history=[], user_message="hello"):
            received.append(chunk.text)

    assert received == ["partial"]
    assert raised.value.code == "stream_timeout"
    assert raised.value.status_code == 504


@pytest.mark.asyncio
async def test_client_cancellation_propagates_without_becoming_timeout():
    cancelled = asyncio.Event()

    async def chunks():
        try:
            yield SimpleNamespace(text="partial", usage_metadata=None)
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    service, _ = service_for(chunks, timeout=1)

    stream = service.stream_chat(history=[], user_message="hello")
    assert (await anext(stream)).text == "partial"
    task = asyncio.create_task(anext(stream))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await stream.aclose()
    assert cancelled.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("yield_partial", [False, True])
async def test_provider_error_logs_sanitized_diagnostics_and_stream_phase(
    caplog,
    yield_partial,
):
    api_key_like_value = "AIza" + "A" * 32
    provider_error = genai_errors.ServerError(
        code=503,
        response_json={
            "error": {
                "status": "UNAVAILABLE",
                "message": (
                    f"Service unavailable; key={api_key_like_value}; "
                    "private prompt text must not be logged"
                ),
            }
        },
        response=SimpleNamespace(
            headers={"x-goog-request-id": "request-123", "retry-after": "3"}
        ),
    )

    async def chunks():
        if yield_partial:
            yield SimpleNamespace(text="partial reply", usage_metadata=None)
        raise provider_error

    service, _ = service_for(chunks)
    caplog.set_level(logging.WARNING, logger="app.ai.gemini_client")

    with pytest.raises(GeminiUpstreamError):
        async for _ in service.stream_chat(
            history=[], user_message="private prompt text must not be logged"
        ):
            pass

    record = next(
        record
        for record in caplog.records
        if getattr(record, "event", None) == "gemini_stream_failure"
    )
    assert record.provider_http_status == 503
    assert record.provider_error_code == "UNAVAILABLE"
    assert record.provider_request_id == "request-123"
    assert record.provider_retry_after == "3"
    assert record.sdk_configured_attempts == 1
    assert record.sdk_retry_count == 0
    assert record.sdk_retry_policy == "disabled; retry_options unset"
    assert record.stream_phase == ("mid_stream" if yield_partial else "before_first_token")
    assert api_key_like_value not in record.provider_error_message
    assert "[REDACTED]" in record.provider_error_message
    assert "private prompt text" not in caplog.text


def test_gemini_upstream_504_is_distinct_from_application_stream_timeout():
    error = genai_errors.APIError(code=504, response_json={"message": "gateway timeout"})
    mapped = GeminiService._map_api_error(error)

    assert isinstance(mapped, GeminiUpstreamTimeoutError)
    assert mapped.code == "upstream_timeout"
    assert mapped.status_code == 504


@pytest.mark.parametrize("code", [429, 503])
def test_existing_upstream_rate_limit_and_service_unavailable_handling_is_preserved(code):
    error = genai_errors.APIError(code=code, response_json={"message": "provider error"})
    mapped = GeminiService._map_api_error(error)

    if code == 429:
        assert mapped.code == "rate_limit"
        assert mapped.status_code == 429
    else:
        assert mapped.code == "upstream_error"
        assert mapped.status_code == 502
