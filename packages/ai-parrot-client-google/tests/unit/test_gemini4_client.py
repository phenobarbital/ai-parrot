"""FEAT-937 native Gemini 4 regression tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import errors as genai_errors
from google.genai.interactions import TextResponseFormat
from pydantic import BaseModel

from parrot.clients.google.gemini4 import GeminiClient
from parrot.exceptions import InvokeError


class Answer(BaseModel):
    """Nested structured answer used to retain JSON Schema references."""

    value: str


class StructuredAnswer(BaseModel):
    """Structured response used by the native response-format test."""

    answer: Answer


def _client_with_interactions(create: AsyncMock) -> GeminiClient:
    """Create a client whose SDK interaction endpoint is entirely local."""
    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.interactions.create = create
    client.get_client = AsyncMock(return_value=sdk)
    return client


@pytest.mark.asyncio
async def test_gemini_client_ask_multiturn_tools_and_structured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use native requests for tool rounds, budget checks, and structured output."""
    first = SimpleNamespace(
        id="interaction-1",
        status="requires_action",
        steps=[
            SimpleNamespace(
                type="function_call",
                function_call=SimpleNamespace(call_id="call-1", name="lookup", arguments={"city": "Madrid"}),
            )
        ],
        usage=SimpleNamespace(input_tokens=2, output_tokens=3),
    )
    second = SimpleNamespace(
        id="interaction-2",
        status="completed",
        steps=[
            SimpleNamespace(
                type="model_output", content=[SimpleNamespace(type="text", text='{"answer":{"value":"done"}}')]
            )
        ],
        usage=SimpleNamespace(input_tokens=5, output_tokens=7),
    )
    create = AsyncMock(side_effect=[first, second])
    client = _client_with_interactions(create)
    tool = SimpleNamespace(name="lookup", description="Look up a city", input_schema={"type": "object"})
    client._execute_tool = AsyncMock(return_value="secret result")
    monkeypatch.setattr(
        client._scrubber,
        "scrub",
        lambda value, tool_name=None: value.replace("secret", "[redacted]") if isinstance(value, str) else value,
    )
    budget = SimpleNamespace(max_output_tokens=64, reserve=AsyncMock())
    client.generation_budget = budget

    message = await client.ask("Weather?", tools=[tool], structured_output=StructuredAnswer)

    assert create.await_count == 2
    assert budget.reserve.await_count == 2
    first_payload = create.await_args_list[0].kwargs
    second_payload = create.await_args_list[1].kwargs
    response_format = first_payload["response_format"]
    assert (response_format["type"], response_format["mime_type"]) == ("text", "application/json")
    assert response_format["schema"]["$defs"]
    TextResponseFormat.model_validate(response_format)
    assert second_payload["previous_interaction_id"] == "interaction-1"
    assert second_payload["input"] == [
        {
            "type": "function_result",
            "call_id": "call-1",
            "name": "lookup",
            "result": "[redacted] result",
            "is_error": False,
        }
    ]
    assert message.output == StructuredAnswer(answer=Answer(value="done"))
    assert message.usage.total_tokens == 17
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
async def test_gemini_client_ask_continuation_interrupted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Return resumable partial output only when the caller explicitly requests it."""
    partial = SimpleNamespace(
        id="provider-interaction",
        status="requires_continuation",
        output_text="partial answer",
        usage=SimpleNamespace(input_tokens=3, output_tokens=4),
    )
    interrupted = genai_errors.ContinuationInterruptedError(
        "continuation paused",
        partial_interaction=partial,
        continuation_token="continuation-token",
        interaction_id="provider-interaction",
    )
    create = AsyncMock(side_effect=interrupted)
    client = _client_with_interactions(create)

    partial_message = await client.ask("Continue", return_partial_on_interrupt=True)

    assert partial_message.response == "partial answer"
    assert partial_message.metadata["interaction_id"] == "provider-interaction"
    assert partial_message.metadata["continuation_token"] == "continuation-token"
    assert client._request_tools_contextvar().get() is None

    create.side_effect = genai_errors.ContinuationInterruptedError(
        "continuation paused",
        partial_interaction=partial,
        continuation_token="continuation-token",
        interaction_id="provider-interaction",
    )
    with pytest.raises(genai_errors.ContinuationInterruptedError) as caught:
        await client.ask("Continue")
    assert caught.value.state["interaction_id"] == "provider-interaction"
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
async def test_gemini_client_model_validation_and_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject non-Gemini-4 models before SDK access and reset an empty tool scope."""
    with pytest.raises(ValueError, match="Unsupported Gemini 4 model"):
        GeminiClient(model="gemini-4-argon", api_key="test-key")

    completed = SimpleNamespace(id="interaction", status="completed", output_text="ok", usage=SimpleNamespace())
    create = AsyncMock(return_value=completed)
    client = _client_with_interactions(create)
    with pytest.raises(ValueError, match="Unsupported Gemini 4 model"):
        await client.ask("No legacy model", model="gemini-3.8-flash")
    client.get_client.assert_not_awaited()

    await client.ask("No tools", tools=[], background=True)

    assert "tools" not in create.await_args.kwargs
    assert create.await_args.kwargs["store"] is True
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
async def test_gemini_client_sends_registered_tools_and_encodes_results(monkeypatch: pytest.MonkeyPatch) -> None:
    """Offer ToolManager tools without an explicit ``tools`` argument and return string tool results."""
    call = SimpleNamespace(
        id="interaction-1",
        status="requires_action",
        steps=[SimpleNamespace(type="function_call", id="call-1", name="lookup", arguments={})],
        usage=SimpleNamespace(),
    )
    done = SimpleNamespace(id="interaction-2", status="completed", output_text="ok", usage=SimpleNamespace())
    create = AsyncMock(side_effect=[call, done])
    client = _client_with_interactions(create)
    registered = SimpleNamespace(name="lookup", description="Look up", input_schema={"type": "object"})
    monkeypatch.setattr(client.tool_manager, "all_tools", lambda: [registered])
    client.enable_tools = True
    client._execute_tool = AsyncMock(return_value={"city": "Madrid"})

    await client.ask("Weather?")

    assert [tool["name"] for tool in create.await_args_list[0].kwargs["tools"]] == ["lookup"]
    assert create.await_args_list[1].kwargs["input"][0]["result"] == '{"city": "Madrid"}'

    create.side_effect = [done, done]
    await client.ask("Disabled", use_tools=False)
    assert "tools" not in create.await_args.kwargs
    await client.ask("Explicitly none", tools=[])
    assert "tools" not in create.await_args.kwargs


@pytest.mark.asyncio
async def test_gemini_client_tool_loop_limit_raises_invoke_error() -> None:
    """Raise ``InvokeError`` once the function-call rounds exceed ``max_iterations``."""
    call = SimpleNamespace(
        id="interaction-1",
        status="requires_action",
        steps=[SimpleNamespace(type="function_call", id="call-1", name="lookup", arguments={})],
        usage=SimpleNamespace(),
    )
    client = _client_with_interactions(AsyncMock(return_value=call))
    client._execute_tool = AsyncMock(return_value="again")
    tool = SimpleNamespace(name="lookup", description="Look up", input_schema={"type": "object"})

    with pytest.raises(InvokeError, match="exceeded 1 iterations"):
        await client.ask("Loop", tools=[tool], max_iterations=1)
