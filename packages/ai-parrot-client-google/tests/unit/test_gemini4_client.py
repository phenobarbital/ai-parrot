"""FEAT-937 native Gemini 4 regression tests."""

import asyncio
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import Client
from google.genai import environments as genai_environments
from google.genai import errors as genai_errors
from google.genai.interactions import (
    AntigravityAgentConfig,
    CreateAgentInteraction,
    DeepResearchAgentConfig,
    Environment,
    FunctionResultStep,
    TextResponseFormat,
)
from pydantic import BaseModel

from parrot.clients.google.gemini4 import GeminiClient
from parrot.clients.google.gemini4_io import EnvironmentConfig, EnvironmentSource, ManagedAgentConfig, MediaInput
from parrot.clients.google.models import Gemini4Model, ManagedAgent
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError
from parrot.models import StructuredOutputConfig
from parrot.models.responses import InvokeResult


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
    sdk.aio.interactions.get = AsyncMock()
    sdk.aio.interactions.cancel = AsyncMock()
    sdk.aio.interactions.delete = AsyncMock()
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
    client.enable_redaction = True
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
    assert caught.value.state["partial_text"] == "partial answer"
    assert caught.value.state["usage"]["prompt_tokens"] == 3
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


@pytest.mark.asyncio
async def test_gemini_client_invoke_stateless_and_structured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replay stateless tool rounds and use native structured response settings."""
    first = SimpleNamespace(
        id="invoke-1",
        status="requires_action",
        steps=[SimpleNamespace(type="function_call", id="call-1", name="lookup", arguments={"city": "Madrid"})],
        usage=SimpleNamespace(input_tokens=2, output_tokens=3),
    )
    second = SimpleNamespace(
        id="invoke-2",
        status="completed",
        output_text='{"answer":{"value":"done"}}',
        usage=SimpleNamespace(input_tokens=4, output_tokens=5),
    )
    create = AsyncMock(side_effect=[first, second])
    client = _client_with_interactions(create)
    client.enable_redaction = True
    tool = SimpleNamespace(name="lookup", description="Look up a city", input_schema={"type": "object"})
    client._execute_tool = AsyncMock(return_value="secret result")
    monkeypatch.setattr(
        client._scrubber,
        "scrub",
        lambda value, tool_name=None: value.replace("secret", "[redacted]") if isinstance(value, str) else value,
    )
    budget = SimpleNamespace(max_output_tokens=64, reserve=AsyncMock())
    client.generation_budget = budget

    result = await client.invoke(
        "Weather?",
        output_type=Answer,
        structured_output=StructuredOutputConfig(output_type=StructuredAnswer),
        tools=[tool],
        use_tools=True,
    )

    assert isinstance(result, InvokeResult)
    assert result.output == StructuredAnswer(answer=Answer(value="done"))
    assert result.output_type is StructuredAnswer
    assert result.usage.total_tokens == 14
    assert budget.reserve.await_count == 2
    first_payload = create.await_args_list[0].kwargs
    second_payload = create.await_args_list[1].kwargs
    assert first_payload["store"] is False
    assert first_payload["generation_config"]["thinking_level"] == "low"
    TextResponseFormat.model_validate(first_payload["response_format"])
    assert "previous_interaction_id" not in second_payload
    assert second_payload["store"] is False
    assert second_payload["input"][0]["type"] == "user_input"
    assert {step["type"] for step in second_payload["input"]} == {
        "user_input",
        "function_call",
        "function_result",
    }
    FunctionResultStep.model_validate(second_payload["input"][-1])
    assert second_payload["input"][-1]["result"] == "[redacted] result"
    assert client._request_tools_contextvar().get() is None

    create.side_effect = [second, second]
    await client.invoke("Explicit thinking", output_type=StructuredAnswer, thinking_level="high")
    assert create.await_args.kwargs["generation_config"]["thinking_level"] == "high"

    create.side_effect = [SimpleNamespace(id="plain", status="completed", output_text="plain", usage=SimpleNamespace())]
    plain = await client.invoke("Plain")
    assert plain.output == "plain"
    assert plain.output_type is None


@pytest.mark.asyncio
async def test_gemini_client_invoke_wraps_sdk_failures() -> None:
    """Wrap ordinary stateless provider failures in the inherited invoke error."""
    client = _client_with_interactions(AsyncMock(side_effect=RuntimeError("provider unavailable")))

    with pytest.raises(InvokeError, match="provider unavailable"):
        await client.invoke("Unavailable")
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
async def test_gemini_client_resume_hitl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Validate HITL state then continue through the stored provider interaction."""
    create = AsyncMock()
    client = _client_with_interactions(create)

    with pytest.raises(ValueError, match="interaction_id"):
        await client.resume("session-1", "Yes", {"tool_call_id": "human-call"})
    with pytest.raises(ValueError, match="tool_call_id"):
        await client.resume("session-1", "Yes", {"interaction_id": "stored-1"})
    create.assert_not_awaited()

    follow_up = SimpleNamespace(
        id="resume-1",
        status="requires_action",
        steps=[SimpleNamespace(type="function_call", id="call-2", name="lookup", arguments={"city": "Madrid"})],
        usage=SimpleNamespace(input_tokens=2, output_tokens=3),
    )
    completed = SimpleNamespace(
        id="resume-2",
        status="completed",
        output_text="The weather is clear.",
        usage=SimpleNamespace(input_tokens=4, output_tokens=5),
    )
    create.side_effect = [follow_up, completed]
    registered = SimpleNamespace(name="lookup", description="Look up a city", input_schema={"type": "object"})
    monkeypatch.setattr(client.tool_manager, "all_tools", lambda: [registered])
    client.enable_tools = True
    client._execute_tool = AsyncMock(return_value="clear")

    message = await client.resume(
        "session-1",
        "Yes",
        {"interaction_id": "stored-1", "tool_call_id": "human-call", "tool_name": "handoff_to_human"},
    )

    assert message.response == "The weather is clear."
    first_payload = create.await_args_list[0].kwargs
    second_payload = create.await_args_list[1].kwargs
    assert first_payload["previous_interaction_id"] == "stored-1"
    FunctionResultStep.model_validate(first_payload["input"][0])
    assert first_payload["input"][0]["call_id"] == "human-call"
    assert second_payload["previous_interaction_id"] == "resume-1"
    FunctionResultStep.model_validate(second_payload["input"][0])
    assert second_payload["input"][0]["call_id"] == "call-2"
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
async def test_gemini_client_invoke_wraps_failures_and_keeps_usage_clean() -> None:
    """Wrap malformed provider tool arguments in ``InvokeError`` and keep tool payloads out of usage."""
    call = SimpleNamespace(
        id="interaction-1",
        status="requires_action",
        steps=[SimpleNamespace(type="function_call", id="call-1", name="lookup", arguments="not json")],
        usage=SimpleNamespace(),
    )
    client = _client_with_interactions(AsyncMock(return_value=call))
    tool = SimpleNamespace(name="lookup", description="Look up", input_schema={"type": "object"})
    with pytest.raises(InvokeError):
        await client.invoke("Answer", use_tools=True, tools=[tool])

    call.steps[0].arguments = {"secret": "token"}
    done = SimpleNamespace(id="interaction-2", status="completed", output_text="ok", usage=SimpleNamespace())
    client = _client_with_interactions(AsyncMock(side_effect=[call, done]))
    client._execute_tool = AsyncMock(return_value="found")
    result = await client.invoke("Answer", use_tools=True, tools=[tool])
    assert "tool_calls" not in result.usage.extra_usage


@pytest.mark.asyncio
async def test_gemini_client_suspension_state_resumes_the_same_call() -> None:
    """Carry model and tool name through suspension so ``resume()`` answers the suspended call."""
    call = SimpleNamespace(
        id="interaction-1",
        status="requires_action",
        steps=[SimpleNamespace(type="function_call", id="call-1", name="ask_owner", arguments={})],
        usage=SimpleNamespace(),
    )
    done = SimpleNamespace(id="interaction-2", status="completed", output_text="ok", usage=SimpleNamespace())
    create = AsyncMock(side_effect=[call, done])
    client = _client_with_interactions(create)
    client._execute_tool = AsyncMock(side_effect=HumanInteractionInterrupt("Approve?", interaction_id="human-1"))
    tool = SimpleNamespace(name="ask_owner", description="Ask", input_schema={"type": "object"})

    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.ask("Go", tools=[tool], model="gemini-4-carbon")
    assert caught.value.interaction_id == "human-1"

    await client.resume("session", "yes", caught.value.state)

    payload = create.await_args.kwargs
    assert payload["model"] == "gemini-4-carbon"
    assert payload["previous_interaction_id"] == "interaction-1"
    assert (payload["input"][0]["call_id"], payload["input"][0]["name"]) == ("call-1", "ask_owner")


@pytest.mark.asyncio
async def test_gemini_client_ask_stream_multihop_and_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """Continue streamed hops, assemble tool arguments, and emit one terminal message."""

    async def events(*values: SimpleNamespace):
        for value in values:
            yield value

    continuation = (
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="Hello ")),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(
                id="continuation-1",
                status="requires_continuation",
                usage=SimpleNamespace(input_tokens=1, output_tokens=2, cache_read_tokens=3, thought_tokens=4),
            ),
        ),
    )
    tool_round = events(
        *continuation,
        SimpleNamespace(
            event_type="step.start",
            index=0,
            interaction=SimpleNamespace(id="tool-1"),
            step=SimpleNamespace(
                type="function_call",
                function_call=SimpleNamespace(call_id="call-1", name="lookup", arguments="{}"),
            ),
        ),
        SimpleNamespace(
            event_type="step.delta",
            index=0,
            interaction=SimpleNamespace(id="tool-1"),
            delta=SimpleNamespace(type="arguments_delta", arguments='{"city":"Madrid"}'),
        ),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(
                id="tool-1",
                status="requires_action",
                usage=SimpleNamespace(input_tokens=2, output_tokens=3, cache_read_tokens=4, thought_tokens=5),
            ),
        ),
    )
    final = events(
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="world")),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(
                id="final-1",
                status="completed",
                usage=SimpleNamespace(input_tokens=4, output_tokens=5, cache_read_tokens=6, thought_tokens=7),
            ),
        ),
    )
    create = AsyncMock(side_effect=[tool_round, final])
    client = _client_with_interactions(create)
    client._execute_tool = AsyncMock(return_value="sunny")
    tool = SimpleNamespace(name="lookup", description="Look up a city", input_schema={"type": "object"})

    streamed = [item async for item in client.ask_stream("Weather?", tools=[tool])]

    assert streamed[:2] == ["Hello ", "world"]
    assert len([item for item in streamed if not isinstance(item, str)]) == 1
    message = streamed[-1]
    assert message.response == "Hello world"
    assert message.usage.total_tokens == 17
    assert message.usage.cache_read_tokens == 13
    assert message.usage.reasoning_output_tokens == 16
    assert client._execute_tool.await_args.args[:2] == ("lookup", {"city": "Madrid"})
    assert create.await_count == 2
    assert create.await_args_list[1].kwargs["previous_interaction_id"] == "tool-1"
    assert create.await_args_list[1].kwargs["input"][0]["result"] == "sunny"
    assert client._request_tools_contextvar().get() is None

    split_secret = events(
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="PASSWORD=super")),
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="secret ")),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(id="redacted-1", status="completed", usage=SimpleNamespace()),
        ),
    )
    create.side_effect = [split_secret]
    client.enable_redaction = True
    redacted = [item async for item in client.ask_stream("Redact")]
    assert "supersecret" not in "".join(item for item in redacted if isinstance(item, str))
    assert "supersecret" not in redacted[-1].response


@pytest.mark.asyncio
async def test_gemini_client_stream_early_close_and_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """Close provider streams promptly and keep concurrent request-tool scopes isolated."""
    closed = asyncio.Event()
    gate = asyncio.Event()

    async def pending_events():
        try:
            yield SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="partial "))
            await gate.wait()
        finally:
            closed.set()

    create = AsyncMock(return_value=pending_events())
    client = _client_with_interactions(create)
    monkeypatch.setattr(client._scrubber, "scrub", lambda value, tool_name=None: value)
    first_tool = SimpleNamespace(name="first", description="First", input_schema={"type": "object"})

    stream = client.ask_stream("Close me", tools=[first_tool])
    assert await anext(stream) == "partial "
    await asyncio.wait_for(stream.aclose(), timeout=0.5)
    await asyncio.wait_for(closed.wait(), timeout=0.5)
    assert client._request_tools_contextvar().get() is None

    observed_scopes: list[set[str]] = []

    async def scoped_create(**kwargs: object):
        observed_scopes.append(set(client._current_request_tools()))

        async def completed_events():
            yield SimpleNamespace(
                event_type="interaction.completed",
                interaction=SimpleNamespace(id=kwargs["model"], status="completed", usage=SimpleNamespace()),
            )

        return completed_events()

    create.side_effect = scoped_create
    second_tool = SimpleNamespace(name="second", description="Second", input_schema={"type": "object"})
    await asyncio.gather(
        anext(client.ask_stream("One", tools=[first_tool])),
        anext(client.ask_stream("Two", tools=[second_tool])),
    )

    assert {frozenset(scope) for scope in observed_scopes} == {frozenset({"first"}), frozenset({"second"})}

    create.side_effect = RuntimeError("provider unavailable")
    with pytest.raises(RuntimeError, match="provider unavailable"):
        await anext(client.ask_stream("Failure", tools=[first_tool]))
    assert client._request_tools_contextvar().get() is None


class _SdkLikeStream:
    """Mimic the SDK ``AsyncStream``: iterable with ``close()`` and no ``aclose()``."""

    def __init__(self, *events: object) -> None:
        self._events = list(events)
        self.closed = False

    def __aiter__(self) -> "_SdkLikeStream":
        return self

    async def __anext__(self) -> object:
        if not self._events:
            raise StopAsyncIteration
        event = self._events.pop(0)
        if isinstance(event, Exception):
            raise event
        return event

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_gemini_client_stream_closes_sdk_stream_and_counts_final_usage() -> None:
    """Close a real-shaped stream and ignore partial usage reported before completion."""
    stream = _SdkLikeStream(
        SimpleNamespace(event_type="interaction.created", interaction=SimpleNamespace(id="one")),
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="PASSWORD=visible done")),
        SimpleNamespace(event_type="step.stop", usage=SimpleNamespace(input_tokens=1, output_tokens=1)),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(
                id="one", status="completed", usage=SimpleNamespace(input_tokens=5, output_tokens=7)
            ),
        ),
    )
    client = _client_with_interactions(AsyncMock(return_value=stream))

    streamed = [item async for item in client.ask_stream("Go")]

    assert stream.closed
    assert streamed[0] == "PASSWORD=visible done"
    assert streamed[-1].usage.total_tokens == 12


@pytest.mark.asyncio
async def test_gemini_client_stream_interrupted_mid_iteration_keeps_resume_state() -> None:
    """Attach resume metadata when the SDK raises while the stream is being consumed."""
    interrupted = genai_errors.ContinuationInterruptedError("cut", continuation_token="token", interaction_id="one")
    stream = _SdkLikeStream(SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="part ")), interrupted)
    client = _client_with_interactions(AsyncMock(return_value=stream))

    with pytest.raises(genai_errors.ContinuationInterruptedError) as caught:
        [item async for item in client.ask_stream("Go")]

    assert stream.closed
    assert caught.value.state["continuation_token"] == "token"
    assert caught.value.state["partial_text"] == "part "


@pytest.mark.asyncio
async def test_gemini_client_stream_unfinished_continuation_is_not_success() -> None:
    """Fail a stream that stops on ``requires_continuation`` instead of re-requesting without a token."""
    stream = _SdkLikeStream(
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(id="one", status="requires_continuation", usage=SimpleNamespace()),
        )
    )
    create = AsyncMock(return_value=stream)
    client = _client_with_interactions(create)

    with pytest.raises(InvokeError):
        [item async for item in client.ask_stream("Go")]
    assert create.await_count == 1


@pytest.mark.asyncio
async def test_gemini_client_background_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fetch, poll, cancel, and delete stored background interactions without multiplying usage."""
    background = SimpleNamespace(id="background-1", status="queued", model="gemini-4-carbon", usage=SimpleNamespace())
    fetched = SimpleNamespace(
        id="background-1",
        status="running",
        model="gemini-4-carbon",
        usage=SimpleNamespace(input_tokens=2, output_tokens=3),
    )
    completed = SimpleNamespace(
        id="background-1",
        status="completed",
        model="gemini-4-carbon",
        output_text="done",
        environment=SimpleNamespace(id="environment-1"),
        continuation_token="resume-token",
        continuation_ids=["continuation-1"],
        usage=SimpleNamespace(input_tokens=5, output_tokens=7),
    )
    cancelled = SimpleNamespace(id="background-1", status="cancelled", usage=SimpleNamespace())
    client = _client_with_interactions(AsyncMock(return_value=background))
    sdk = client.get_client.return_value
    sdk.aio.interactions.get = AsyncMock(side_effect=[fetched, fetched, completed])
    sdk.aio.interactions.cancel = AsyncMock(return_value=cancelled)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    submitted = await client.ask("Work in the background", background=True)
    handle = await client.get_interaction("background-1", include_input=True)
    message = await client.wait_for_interaction("background-1", poll_interval=1.0, timeout=1.0)
    cancelled_handle = await client.cancel_interaction("background-1")

    assert submitted.metadata == {"interaction_id": "background-1", "status": "queued"}
    assert handle.status == "running"
    sdk.aio.interactions.get.assert_any_await("background-1", include_input=True)
    assert message.response == "done"
    assert message.finish_reason == "completed"
    assert message.usage.total_tokens == 12
    assert message.metadata["environment_id"] == "environment-1"
    assert message.metadata["continuation_token"] == "resume-token"
    assert message.metadata["continuation_ids"] == ["continuation-1"]
    assert cancelled_handle.status == "cancelled"
    sdk.aio.interactions.cancel.assert_awaited_once_with("background-1")

    assert await client.delete_interaction("background-1") is None
    sdk.aio.interactions.delete.assert_awaited_once_with("background-1")


@pytest.mark.asyncio
async def test_gemini_client_background_lifecycle_terminal_and_timeout_states() -> None:
    """Return non-success terminal states and bound failed, cancelled, and stalled polls."""
    client = _client_with_interactions(AsyncMock())
    sdk = client.get_client.return_value

    for status in ("requires_action", "incomplete", "budget_exceeded"):
        sdk.aio.interactions.get = AsyncMock(
            return_value=SimpleNamespace(id="background-2", status=status, output_text=status, usage=SimpleNamespace())
        )
        message = await client.wait_for_interaction("background-2", timeout=1.0)
        assert message.finish_reason == status
        assert message.metadata["status"] == status

    for status in ("failed", "cancelled"):
        sdk.aio.interactions.get = AsyncMock(
            return_value=SimpleNamespace(id="background-2", status=status, usage=SimpleNamespace())
        )
        with pytest.raises(RuntimeError, match=status):
            await client.wait_for_interaction("background-2", timeout=1.0)

    async def stalled_get(*args: object, **kwargs: object) -> object:
        await asyncio.Event().wait()
        return SimpleNamespace()

    sdk.aio.interactions.get = stalled_get
    with pytest.raises(TimeoutError, match="did not finish"):
        await client.wait_for_interaction("background-2", timeout=0.01)


@pytest.mark.asyncio
async def test_gemini_client_managed_agent_antigravity_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Send typed managed-agent and environment settings through public wire shapes."""
    completed = SimpleNamespace(
        id="managed-1",
        status="queued",
        output_text="secret result",
        usage=SimpleNamespace(input_tokens=2, output_tokens=3),
    )
    create = AsyncMock(return_value=completed)
    client = _client_with_interactions(create)
    client.enable_redaction = True
    monkeypatch.setattr(
        client._scrubber,
        "scrub",
        lambda value, tool_name=None: value.replace("secret", "[redacted]") if isinstance(value, str) else value,
    )
    budget = SimpleNamespace(max_output_tokens=2048, reserve=AsyncMock())
    client.generation_budget = budget
    config = ManagedAgentConfig(
        agent=ManagedAgent.ANTIGRAVITY,
        agent_type="antigravity",
        model=Gemini4Model.GEMINI_4_CARBON,
        max_total_tokens=512,
        thinking_summaries="auto",
    )
    environment = EnvironmentConfig(environment_id="embedded-env", system_instruction="Keep the sandbox tidy")

    message = await client.run_managed_agent(
        "Research",
        agent_config=config,
        environment=environment,
        environment_id="persistent-env",
        previous_interaction_id="managed-0",
        system_instruction="Use primary sources",
        media=[MediaInput(uri="https://example.test/report.pdf", mime_type="application/pdf")],
        tools=[{"type": "code_execution"}],
        background=True,
        max_total_tokens=1024,
        timeout=30.0,
    )

    payload = create.await_args.kwargs
    assert payload["agent"] == ManagedAgent.ANTIGRAVITY.value
    assert payload["agent_config"] == {
        "type": "antigravity",
        "model": Gemini4Model.GEMINI_4_CARBON.value,
        "max_total_tokens": 1024,
        "thinking_summaries": "auto",
    }
    assert "model" not in payload
    assert payload["environment"]["environment_id"] == "persistent-env"
    assert payload["environment"]["system_instruction"] == "Keep the sandbox tidy"
    assert payload["previous_interaction_id"] == "managed-0"
    assert payload["system_instruction"] == "Use primary sources"
    assert payload["background"] is True
    assert payload["store"] is True
    assert payload["automatic_continuation"] is True
    assert payload["tools"] == [{"type": "code_execution"}]
    assert payload["timeout"] == 30.0
    AntigravityAgentConfig.model_validate(payload["agent_config"])
    Environment.model_validate(payload["environment"])
    CreateAgentInteraction.model_validate({key: value for key, value in payload.items() if key != "timeout"})
    budget.reserve.assert_awaited_once()
    assert message.response == "[redacted] result"
    assert message.metadata == {
        "interaction_id": "managed-1",
        "status": "queued",
        "agent": ManagedAgent.ANTIGRAVITY.value,
        "environment_id": "persistent-env",
    }
    assert client._request_tools_contextvar().get() is None

    create.reset_mock()
    client.get_client.reset_mock()
    completed.status = "completed"
    await client.run_managed_agent(
        "Typed limit",
        agent_config=ManagedAgentConfig(max_total_tokens=512),
    )
    assert create.await_args.kwargs["agent_config"]["max_total_tokens"] == 512

    create.reset_mock()
    client.get_client.reset_mock()
    with pytest.raises(ValueError, match="Unsupported Gemini 4 model"):
        await client.run_managed_agent(
            "Invalid",
            agent_config=ManagedAgentConfig(model="gemini-4-argon"),
        )
    with pytest.raises(ValueError, match="Unsupported Gemini 4 model"):
        await client.run_managed_agent("Invalid", agent_config={"type": "antigravity", "model": "gemini-4-argon"})
    with pytest.raises(ValueError, match="Unsupported Gemini 4 model"):
        await client.run_managed_agent("Invalid", model="gemini-3.8-flash")
    create.assert_not_awaited()
    client.get_client.assert_not_awaited()
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("agent", "expected_type"),
    [
        (ManagedAgent.ANTIGRAVITY, "antigravity"),
        (ManagedAgent.DEEP_RESEARCH, "deep-research"),
        (ManagedAgent.DEEP_RESEARCH_MAX, "deep-research"),
        ("company-managed-agent", "dynamic"),
    ],
)
async def test_gemini_client_managed_agent_variants(
    agent: str | ManagedAgent,
    expected_type: str,
) -> None:
    """Preserve every managed-agent enum and raw provider identifiers."""
    completed = SimpleNamespace(id="managed", status="completed", output_text="done", usage=SimpleNamespace())
    create = AsyncMock(return_value=completed)
    client = _client_with_interactions(create)

    await client.run_managed_agent("Run", agent=agent)

    payload = create.await_args.kwargs
    expected_agent = agent.value if isinstance(agent, ManagedAgent) else agent
    assert payload["agent"] == expected_agent
    # TASK-6121: an Antigravity config also carries the client's model, so the run uses the model it reports.
    expected_config = {"type": expected_type}
    if expected_type == "antigravity":
        expected_config["model"] = client.model
    assert payload["agent_config"] == expected_config
    if expected_type == "deep-research":
        DeepResearchAgentConfig.model_validate(payload["agent_config"])


@pytest.mark.asyncio
async def test_gemini_client_managed_agent_dict_config_is_preserved() -> None:
    """Keep provider-native Deep Research options while validating model overrides."""
    completed = SimpleNamespace(id="research", status="completed", output_text="done", usage=SimpleNamespace())
    create = AsyncMock(return_value=completed)
    client = _client_with_interactions(create)

    await client.run_managed_agent(
        "Research",
        agent=ManagedAgent.DEEP_RESEARCH,
        agent_config={
            "type": "deep-research",
            "collaborative_planning": True,
            "enable_bigquery_tool": True,
            "thinking_summaries": "auto",
        },
    )

    payload = create.await_args.kwargs
    assert payload["agent_config"] == {
        "type": "deep-research",
        "collaborative_planning": True,
        "enable_bigquery_tool": True,
        "thinking_summaries": "auto",
    }
    DeepResearchAgentConfig.model_validate(payload["agent_config"])


@pytest.mark.asyncio
async def test_gemini_client_stream_managed_agent_continuation_and_metadata() -> None:
    """Stream continuation hops and emit one terminal message with sandbox metadata."""
    stream = _SdkLikeStream(
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="first ")),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(
                id="managed-hop-1",
                status="requires_continuation",
                usage=SimpleNamespace(input_tokens=1, output_tokens=2),
            ),
        ),
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="second")),
        SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(
                id="managed-final",
                status="completed",
                agent=ManagedAgent.ANTIGRAVITY.value,
                environment_id="persistent-env",
                usage=SimpleNamespace(input_tokens=3, output_tokens=4),
            ),
        ),
    )
    create = AsyncMock(return_value=stream)
    client = _client_with_interactions(create)

    streamed = [
        item
        async for item in client.stream_managed_agent(
            "Build",
            model=Gemini4Model.GEMINI_4_CARBON,
            environment_id="persistent-env",
            previous_interaction_id="managed-previous",
            system_instruction="Be precise",
            max_total_tokens=4096,
        )
    ]

    assert stream.closed
    assert streamed[:2] == ["first ", "second"]
    assert len([item for item in streamed if not isinstance(item, str)]) == 1
    message = streamed[-1]
    assert message.response == "first second"
    assert message.usage.total_tokens == 10
    assert message.metadata == {
        "interaction_id": "managed-final",
        "status": "completed",
        "agent": ManagedAgent.ANTIGRAVITY.value,
        "environment_id": "persistent-env",
    }
    payload = create.await_args.kwargs
    assert payload["stream"] is True
    assert "model" not in payload
    assert payload["agent_config"]["model"] == Gemini4Model.GEMINI_4_CARBON.value
    assert payload["agent_config"]["max_total_tokens"] == 4096
    assert payload["environment"] == {"type": "remote", "environment_id": "persistent-env"}
    assert payload["previous_interaction_id"] == "managed-previous"
    assert payload["system_instruction"] == "Be precise"
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
async def test_gemini_client_stream_managed_agent_interrupt_and_early_close() -> None:
    """Preserve continuation state and close managed streams when consumers cancel."""
    interrupted = genai_errors.ContinuationInterruptedError(
        "cut",
        continuation_token="managed-token",
        interaction_id="managed-interaction",
        continuation_ids=["managed-hop"],
    )
    interrupted_stream = _SdkLikeStream(
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="partial ")),
        interrupted,
    )
    create = AsyncMock(return_value=interrupted_stream)
    client = _client_with_interactions(create)

    with pytest.raises(genai_errors.ContinuationInterruptedError) as caught:
        [item async for item in client.stream_managed_agent("Continue")]

    assert interrupted_stream.closed
    assert caught.value.state["interaction_id"] == "managed-interaction"
    assert caught.value.state["continuation_token"] == "managed-token"
    assert caught.value.state["continuation_ids"] == ["managed-hop"]
    assert caught.value.state["partial_text"] == "partial "
    assert client._request_tools_contextvar().get() is None

    closed = asyncio.Event()
    gate = asyncio.Event()

    async def pending_events():
        try:
            yield SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="waiting "))
            await gate.wait()
        finally:
            closed.set()

    create.side_effect = None
    create.return_value = pending_events()
    managed_stream = client.stream_managed_agent("Cancel")
    assert await anext(managed_stream) == "waiting "
    await asyncio.wait_for(managed_stream.aclose(), timeout=0.5)
    await asyncio.wait_for(closed.wait(), timeout=0.5)
    assert client._request_tools_contextvar().get() is None


@pytest.mark.asyncio
async def test_gemini_client_managed_agent_tool_gating_and_background() -> None:
    """Leave registered tools out when disabled and keep background requests SDK-valid."""
    completed = SimpleNamespace(id="managed", status="completed", output_text="done", usage=SimpleNamespace())
    create = AsyncMock(return_value=completed)
    client = _client_with_interactions(create)
    registered = SimpleNamespace(name="registered", description="Registered", input_schema={"type": "object"})
    client.tool_manager.all_tools = lambda: [registered]
    client.enable_tools = False
    client.automatic_continuation = False

    await client.run_managed_agent("Run", background=True)

    assert "tools" not in create.await_args.kwargs
    assert create.await_args.kwargs["automatic_continuation"] is True


@pytest.mark.asyncio
async def test_gemini_client_environment_file_helpers_and_validation(tmp_path) -> None:
    """Verify async sandbox operations, local uploads, normalization, and traversal guards."""
    create = AsyncMock(return_value=SimpleNamespace(id="interaction", status="completed", output_text="done"))
    client = _client_with_interactions(create)
    sdk = client.get_client.return_value
    sdk.aio.environments.create = AsyncMock(return_value=genai_environments.Environment(id="environment-1"))
    file_response = genai_environments.GetEnvironmentFilesResponse(
        files=[genai_environments.EnvironmentFile(path="workspace/result.txt", type="file")]
    )
    sdk.aio.environments.files.upload = AsyncMock(return_value=file_response)
    sdk.aio.environments.files.download = AsyncMock(return_value=b"downloaded")
    sdk.aio.environments.files.list = AsyncMock(return_value=file_response)
    sdk.aio.environments.delete = AsyncMock(return_value=None)

    created = await client.create_environment(EnvironmentConfig(mode="on_demand"))
    assert created == {"id": "environment-1"}
    sdk.aio.environments.create.assert_awaited_once_with(mode="on_demand")

    uploaded = await client.upload_environment_file(
        "environment-1",
        "workspace/input.txt",
        b"inline",
        mime_type="text/plain",
        overwrite=False,
    )
    assert uploaded == {"files": [{"path": "workspace/result.txt", "type": "file"}]}
    sdk.aio.environments.files.upload.assert_awaited_once_with(
        path="workspace/input.txt",
        file=b"inline",
        environment_id="environment-1",
        mime_type="text/plain",
        overwrite=False,
    )

    local_file = tmp_path / "local.txt"
    local_file.write_bytes(b"local")
    await client.upload_environment_file("environment-1", "workspace/local.txt", local_file)
    assert sdk.aio.environments.files.upload.await_args.kwargs["file"] == b"local"
    assert sdk.aio.environments.files.upload.await_args.kwargs["mime_type"] == "text/plain"

    assert await client.download_environment_file("environment-1", "workspace/result.txt") == b"downloaded"
    sdk.aio.environments.files.download.assert_awaited_once_with(
        path="workspace/result.txt", environment_id="environment-1"
    )
    assert await client.list_environment_files("environment-1") == [{"path": "workspace/result.txt", "type": "file"}]
    sdk.aio.environments.files.list.assert_awaited_once_with(environment="environment-1", path="", recursive=True)

    assert await client.delete_environment("environment-1") is None
    sdk.aio.environments.delete.assert_awaited_once_with("environment-1")

    client.get_client.reset_mock()
    for operation in (
        client.upload_environment_file("", "workspace/file.txt", b"data"),
        client.download_environment_file("environment-1", "../secret.txt"),
        client.download_environment_file("environment-1", "workspace/../../secret.txt"),
    ):
        with pytest.raises(ValueError):
            await operation
    client.get_client.assert_not_awaited()


@pytest.mark.asyncio
async def test_gemini_client_create_environment_matches_sdk_signature() -> None:
    """Send only keywords the installed SDK ``environments.create`` accepts."""
    resource = type(Client(api_key="test-key").aio.environments)
    signature = inspect.signature(resource.__mro__[1].create_environment)
    client = _client_with_interactions(AsyncMock())
    sdk = client.get_client.return_value
    sdk.aio.environments.create = AsyncMock(return_value=genai_environments.Environment(id="environment-2"))

    await client.create_environment(
        EnvironmentConfig(
            mode="self_hosted",
            sources=[EnvironmentSource(target="/workspace/a.txt", content="a")],
            system_instruction="Be tidy",
        )
    )
    signature.bind(None, **sdk.aio.environments.create.await_args.kwargs)

    await client.create_environment(EnvironmentConfig(environment_id="environment-1"))
    assert sdk.aio.environments.create.await_args.kwargs == {"from_environment": "environment-1"}

    with pytest.raises(ValueError, match="env is not supported"):
        await client.create_environment(EnvironmentConfig(env={"KEY": "value"}))


@pytest.mark.asyncio
async def test_gemini_client_drops_framework_kwargs_and_reuses_client() -> None:
    """Bot-forwarded arguments never reach the SDK and the SDK client is built once per loop."""
    completed = SimpleNamespace(id="interaction", status="completed", output_text="ok", usage=SimpleNamespace())
    create = AsyncMock(return_value=completed)
    client = _client_with_interactions(create)

    message = await client.ask("Hi", turn_id="turn-1", tool_type="any")
    await client.ask("Again")

    assert message.turn_id == "turn-1"
    sent = create.await_args_list[0].kwargs
    assert "turn_id" not in sent and "tool_type" not in sent
    assert client.get_client.await_count == 1


@pytest.mark.asyncio
async def test_gemini_client_background_and_failed_status() -> None:
    """Background forces continuation; a failed interaction raises instead of returning empty text."""
    queued = SimpleNamespace(id="interaction", status="in_progress", output_text="", usage=SimpleNamespace())
    create = AsyncMock(return_value=queued)
    client = _client_with_interactions(create)
    client.automatic_continuation = False

    await client.ask("Long job", background=True)
    assert create.await_args.kwargs["automatic_continuation"] is True

    create.return_value = SimpleNamespace(id="interaction", status="failed", output_text="", usage=SimpleNamespace())
    with pytest.raises(InvokeError, match="failed"):
        await client.ask("Hi")
    with pytest.raises(InvokeError, match="failed"):
        await client.invoke("Hi")
    assert create.await_args.kwargs["model"] == "gemini-4-hydrogen"
