import pytest
from pydantic import ValidationError
from types import SimpleNamespace

from app.ai.tools import ToolCall, execute_tool, public_tool_definitions
from app.ai.gemini_client import GeminiService
from app.core.config import Settings


def test_allowlisted_calculator_executes_basic_arithmetic():
    result = execute_tool(ToolCall(id="c1", name="calculator", arguments={"expression": "(12 + 4) / 2"}))
    assert result == {"result": 8.0}


def test_calculator_rejects_code_and_unknown_tools():
    with pytest.raises(ValueError):
        execute_tool(ToolCall(id="c1", name="calculator", arguments={"expression": "__import__('os').system('whoami')"}))
    with pytest.raises(ValueError):
        execute_tool(ToolCall(id="c2", name="shell", arguments={"command": "whoami"}))


def test_tool_arguments_are_strictly_validated():
    with pytest.raises(ValidationError):
        execute_tool(ToolCall(id="c1", name="calculator", arguments={"expression": "2+2", "secret": "unexpected"}))


def test_provider_tool_schemas_are_translated():
    assert public_tool_definitions("groq")[0]["type"] == "function"
    assert public_tool_definitions("gemini")[0]["name"] == "calculator"


@pytest.mark.asyncio
async def test_gemini_stream_normalizes_function_call_parts():
    class FakeModels:
        async def generate_content_stream(self, **kwargs):
            self.config = kwargs["config"]
            async def chunks():
                yield SimpleNamespace(text="", candidates=[SimpleNamespace(content=SimpleNamespace(parts=[
                    SimpleNamespace(function_call=SimpleNamespace(id="fn-1", name="calculator", args={"expression": "2+2"}))
                ]))], usage_metadata=None)
            return chunks()

    models = FakeModels()
    service = GeminiService(Settings.model_construct(
        GEMINI_API_KEY="test-key", GEMINI_MODEL="gemini-test", GEMINI_STREAM_TIMEOUT_SECONDS=20,
    ))
    service._get_client = lambda: SimpleNamespace(aio=SimpleNamespace(models=models))
    chunks = [chunk async for chunk in service.stream_chat_with_tools(
        history=[], user_message="calculate", system_prompt=None,
        tool_definitions=public_tool_definitions("gemini"), tool_exchanges=[],
    )]
    assert chunks[0].tool_calls == [{"id": "fn-1", "name": "calculator", "arguments": {"expression": "2+2"}}]
    assert len(models.config.tools[0].function_declarations) == 2
