"""FEAT-937 regression tests for the /sdd-codereview findings, using the real output scrubber."""

import dataclasses
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict, Field

from parrot.clients.google.gemini4 import GeminiClient
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError

SECRET = "password=hunter2secret"


def _client(create: AsyncMock) -> GeminiClient:
    """Create a client whose SDK interaction endpoint is entirely local."""
    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.interactions.create = create
    client.get_client = AsyncMock(return_value=sdk)
    return client


def _interaction(status: str = "completed", **extra: object) -> SimpleNamespace:
    """A provider interaction."""
    values = {"id": "i-1", "status": status, "output_text": "ok", "usage": SimpleNamespace(input_tokens=7)}
    return SimpleNamespace(**{**values, **extra})


def _step(call_id: str, name: str, arguments: object) -> SimpleNamespace:
    """A function-call step."""
    return SimpleNamespace(type="function_call", id=call_id, name=name, arguments=arguments)


def _tool(name: str) -> SimpleNamespace:
    """A minimal tool declaration."""
    return SimpleNamespace(name=name, description=name, input_schema={"type": "object"})


@pytest.mark.asyncio
@pytest.mark.parametrize("store", [True, False])
async def test_suspension_redacts_keyed_secrets_tool_state_and_exception_chain(store: bool) -> None:
    """Key-based rules apply to arguments and tool state, and no chained exception survives."""
    arguments = {"password": "hunter2secret", "data": SECRET, "id": SECRET, "name": SECRET}
    pending = json.dumps({"api_key": "hunter2secret"})
    steps = [_step("c1", "ask_owner", arguments), _step("c2", "lookup", pending)]
    client = _client(AsyncMock(return_value=_interaction("requires_action", steps=steps)))
    client.enable_redaction = True

    async def execute(name: str, args: dict, tool_context: dict | None = None) -> None:
        try:
            raise ValueError(f"bad {args}")
        except ValueError:
            interrupt = HumanInteractionInterrupt("Approve?")
            interrupt.state = {"data": SECRET, "id": {"password": "hunter2secret"}}
            raise interrupt  # noqa: B904 - the implicit chain is under test

    client._execute_tool = execute
    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.ask("Go", tools=[_tool("ask_owner"), _tool("lookup")], store=store)

    assert "hunter2secret" not in json.dumps(caught.value.state)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert caught.value.state["gemini"]["remaining_calls"][0]["redacted"] is True


def test_dataframe_conversion_keeps_exclusions_and_survives_cycles() -> None:
    """Excluded and hidden fields are never sent; cyclic results do not recurse forever."""

    class Wrapper(BaseModel):
        model_config = ConfigDict(arbitrary_types_allowed=True)
        shown: pd.DataFrame
        frame: pd.DataFrame = Field(exclude=True)
        private: str = Field(default="DO-NOT-SEND", exclude=True)

    @dataclasses.dataclass
    class Node:
        child: object = None
        frame: object = None
        hidden: str = dataclasses.field(default="DO-NOT-SEND", repr=False)

    client = _client(AsyncMock())
    frame = pd.DataFrame({"n": [1]})
    wrapper = Wrapper(shown=frame, frame=pd.DataFrame({"secret_column": [1]}))
    sent = client._function_result("c", "t", wrapper, is_error=False)["result"]
    assert json.loads(sent) == {"shown": [{"n": 1}]}

    for with_frame in (None, frame):
        node = Node(frame=with_frame)
        node.child = Node(child=node)
        sent = client._function_result("c", "t", node, is_error=False)["result"]
        assert "DO-NOT-SEND" not in sent


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["queued", "idle", "in_progress"])
async def test_unfinished_foreground_results_raise(status: str) -> None:
    """A foreground call never returns a result the provider has not finished."""
    client = _client(AsyncMock(return_value=_interaction(status)))
    for operation in (client.ask("Go"), client.invoke("Go")):
        with pytest.raises(InvokeError, match=status):
            await operation


@pytest.mark.asyncio
async def test_managed_stream_returns_the_continuation_token() -> None:
    """A managed stream ending in ``requires_continuation`` is returned, not treated as broken."""

    async def events():
        done = _interaction("requires_continuation", continuation_token="tok")
        yield SimpleNamespace(event_type="interaction.completed", interaction=done)

    client = _client(AsyncMock(return_value=events()))
    items = [item async for item in client.stream_managed_agent("Go")]

    assert items[-1].metadata["continuation_token"] == "tok"
    assert items[-1].metadata["truncated"] is True
    assert items[-1].usage.prompt_tokens == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["generation_config", "generationConfig", "model", "temperature"])
async def test_extra_body_cannot_replace_validated_fields(field: str) -> None:
    """Raw body overrides cannot get around the Gemini 4 rules."""
    create = AsyncMock()
    with pytest.raises(ValueError, match="extra_body"):
        await _client(create).ask("Go", extra_body={field: 1})
    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_none_overrides_keep_the_configured_settings() -> None:
    """A ``None`` override means "not set"."""
    create = AsyncMock(return_value=_interaction())
    client = _client(create)
    await client.ask("Go", max_tokens=100, thinking_level="high")
    configured = create.await_args.kwargs["generation_config"]
    await client.ask(
        "Go",
        max_tokens=100,
        thinking_level="high",
        generation_config={"thinking_level": None, "max_output_tokens": None},
    )
    assert create.await_args.kwargs["generation_config"] == configured
    assert configured["max_output_tokens"] == 100


@pytest.mark.asyncio
@pytest.mark.parametrize("result_type", ["code_execution_result", "function_result", "mcp_server_tool_result"])
async def test_suspension_replay_keeps_media_inside_native_tool_results(result_type: str) -> None:
    """Inline media of a tool-result block survives redaction; the text next to it is still redacted."""
    media = "QUJD" * 600_000  # larger than the scrubber's per-string limit
    blocks = [
        {"type": "image", "mime_type": "image/png", "data": media},
        {"type": "audio", "data": media},
        {"type": "text", "text": SECRET, "name": SECRET},
        {"password": "hunter2secret"},
    ]
    steps = [{"type": result_type, "call_id": "n1", "result": blocks}, _step("c1", "ask_owner", {})]
    create = AsyncMock(side_effect=[_interaction("requires_action", steps=steps), _interaction()])
    client = _client(create)
    client.enable_redaction = True
    client._execute_tool = AsyncMock(side_effect=HumanInteractionInterrupt("Approve?"))

    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.ask("Go", tools=[_tool("ask_owner")], store=False)
    state = json.loads(json.dumps(caught.value.state))
    await client.resume("s", "yes", state)

    sent = next(step for step in create.await_args.kwargs["input"] if step["type"] == result_type)["result"]
    assert [sent[0]["data"], sent[1]["data"]] == [media, media]
    assert "hunter2secret" not in json.dumps(sent[2:])


@pytest.mark.asyncio
async def test_unstored_continuation_with_tool_call_replays_pre_token_steps() -> None:
    """Stateless follow-up after an unstored continuation retains pre-token steps when supplied."""
    pre_step = {"type": "model_output", "content": [{"type": "text", "text": "Part 1"}]}
    post_step = {"type": "model_output", "content": [{"type": "text", "text": "Part 2"}]}
    call_step = _step("c1", "lookup", {"q": "alpha"})

    first_resp = _interaction("requires_continuation", continuation_token="tok-1", steps=[pre_step])
    tool_resp = _interaction("requires_action", steps=[post_step, call_step])
    final_resp = _interaction("completed", output_text="Done")

    create = AsyncMock(side_effect=[first_resp, tool_resp, final_resp])
    client = _client(create)
    client._execute_tool = AsyncMock(return_value="found")

    first = await client.ask("Go", tools=[_tool("lookup")], store=False, automatic_continuation=False)
    assert first.metadata["continuation_token"] == "tok-1"
    assert first.metadata["continuation_steps"] == [pre_step]

    final = await client.ask(
        "Go",
        tools=[_tool("lookup")],
        store=False,
        continuation_token=first.metadata["continuation_token"],
        continuation_steps=first.metadata["continuation_steps"],
    )
    assert final.output == "Done"

    round0 = create.await_args_list[1].kwargs
    assert round0["input"] == "Go"
    assert round0["continuation_token"] == "tok-1"

    round1 = create.await_args_list[2].kwargs
    assert "continuation_token" not in round1
    assert [step["type"] for step in round1["input"]] == [
        "user_input",
        "model_output",
        "model_output",
        "function_call",
        "function_result",
    ]
    assert round1["input"][1] == pre_step
    assert round1["input"][2] == post_step


@pytest.mark.asyncio
async def test_unstored_continuation_multi_hop_and_redaction() -> None:
    """Multi-hop continuations accumulate pre-token steps and redact them when enabled."""
    step1 = {"type": "model_output", "content": [{"type": "text", "text": SECRET}]}
    step2 = {"type": "model_output", "content": [{"type": "text", "text": "Second hop"}]}
    create = AsyncMock(
        side_effect=[
            _interaction("requires_continuation", continuation_token="tok-1", steps=[step1]),
            _interaction("requires_continuation", continuation_token="tok-2", steps=[step2]),
        ]
    )
    client = _client(create)
    client.enable_redaction = True

    hop1 = await client.ask("Go", store=False, automatic_continuation=False)
    assert "hunter2secret" not in json.dumps(hop1.metadata["continuation_steps"])

    hop2 = await client.ask(
        "Go",
        store=False,
        automatic_continuation=False,
        continuation_token=hop1.metadata["continuation_token"],
        continuation_steps=hop1.metadata["continuation_steps"],
    )
    assert len(hop2.metadata["continuation_steps"]) == 2
    assert hop2.metadata["continuation_steps"][1] == step2
    assert "hunter2secret" not in json.dumps(hop2.metadata["continuation_steps"])


@pytest.mark.asyncio
async def test_unstored_stream_and_managed_agent_continuation_preserve_pre_token_steps() -> None:
    """Streaming and managed-agent unstored continuations include continuation_steps in tool replays."""
    pre_step = {"type": "model_output", "content": [{"type": "text", "text": "Before token"}]}
    call_step = _step("c1", "lookup", {"q": "beta"})

    async def stream_events(*items: object):
        for item in items:
            yield item

    round0_stream = stream_events(
        SimpleNamespace(
            event_type="step.start",
            index=0,
            step=SimpleNamespace(type="function_call", id="c1", name="lookup", arguments={"q": "beta"}),
        ),
        SimpleNamespace(event_type="interaction.completed", interaction=_interaction("requires_action")),
    )
    round1_stream = stream_events(
        SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(type="text", text="Stream done")),
        SimpleNamespace(event_type="interaction.completed", interaction=_interaction("completed")),
    )
    create = AsyncMock(side_effect=[round0_stream, round1_stream])
    client = _client(create)
    client._execute_tool = AsyncMock(return_value="ok")

    items = [
        item
        async for item in client.ask_stream(
            "Go",
            tools=[_tool("lookup")],
            store=False,
            continuation_token="tok-s",
            continuation_steps=[pre_step],
        )
    ]
    assert items[-1].output == "Stream done"
    assert create.await_args_list[0].kwargs["input"] == "Go"
    assert create.await_args_list[0].kwargs["continuation_token"] == "tok-s"
    follow_up_input = create.await_args_list[1].kwargs["input"]
    assert "continuation_token" not in create.await_args_list[1].kwargs
    assert follow_up_input[1] == pre_step
    assert follow_up_input[-1]["type"] == "function_result"

    agent_create = AsyncMock(
        side_effect=[
            _interaction("requires_action", steps=[call_step]),
            _interaction("completed", output_text="Agent done"),
        ]
    )
    agent_client = _client(agent_create)
    agent_client.store = False
    agent_client._execute_tool = AsyncMock(return_value="ok")

    agent_msg = await agent_client.run_managed_agent(
        "Go",
        tools=[_tool("lookup")],
        continuation_token="tok-a",
        continuation_steps=[pre_step],
    )
    assert agent_msg.output == "Agent done"
    assert agent_create.await_args_list[0].kwargs["input"] == "Go"
    assert agent_create.await_args_list[1].kwargs["input"][1] == pre_step

    stream_agent_create = AsyncMock(
        side_effect=[
            stream_events(
                SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(type="text", text="Partial stream")),
                SimpleNamespace(
                    event_type="interaction.completed",
                    interaction=_interaction("requires_continuation", continuation_token="tok-sa"),
                ),
            ),
            stream_events(
                SimpleNamespace(
                    event_type="step.start",
                    index=0,
                    step=SimpleNamespace(type="function_call", id="c1", name="lookup", arguments={"q": "gamma"}),
                ),
                SimpleNamespace(event_type="interaction.completed", interaction=_interaction("requires_action")),
            ),
            stream_events(
                SimpleNamespace(
                    event_type="step.delta", delta=SimpleNamespace(type="text", text="Managed stream done")
                ),
                SimpleNamespace(event_type="interaction.completed", interaction=_interaction("completed")),
            ),
        ]
    )
    stream_agent_client = _client(stream_agent_create)
    stream_agent_client.store = False
    stream_agent_client._execute_tool = AsyncMock(return_value="ok")

    first_agent_items = [item async for item in stream_agent_client.stream_managed_agent("Go", tools=[_tool("lookup")])]
    first_agent_msg = first_agent_items[-1]
    assert first_agent_msg.metadata["continuation_token"] == "tok-sa"
    assert first_agent_msg.metadata["continuation_steps"] == [
        {"type": "model_output", "content": [{"type": "text", "text": "Partial stream"}]}
    ]

    resumed_agent_items = [
        item
        async for item in stream_agent_client.stream_managed_agent(
            "Go",
            tools=[_tool("lookup")],
            continuation_token=first_agent_msg.metadata["continuation_token"],
            continuation_steps=first_agent_msg.metadata["continuation_steps"],
        )
    ]
    assert resumed_agent_items[-1].output == "Managed stream done"
    assert stream_agent_create.await_args_list[2].kwargs["input"][1] == {
        "type": "model_output",
        "content": [{"type": "text", "text": "Partial stream"}],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("token", "steps"),
    [
        (None, [{"type": "model_output", "content": []}]),
        ("tok", "not-a-sequence"),
        ("tok", {"type": "model_output"}),
        ("tok", ["not-a-step"]),
    ],
)
async def test_continuation_steps_validation_rejects_invalid_inputs(token: str | None, steps: object) -> None:
    """Malformed continuation_steps or steps without a token fail fast before calling the SDK."""
    create = AsyncMock()
    client = _client(create)
    with pytest.raises(ValueError, match="continuation"):
        await client.ask("Go", store=False, continuation_token=token, continuation_steps=steps)  # type: ignore[arg-type]
    create.assert_not_awaited()
