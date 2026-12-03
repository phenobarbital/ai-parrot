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
