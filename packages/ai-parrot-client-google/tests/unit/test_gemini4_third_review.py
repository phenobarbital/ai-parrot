"""FEAT-937 regression tests for the second independent re-review."""

import dataclasses
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict

from parrot.clients.google.gemini4 import GeminiClient
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError

SECRET = "TOPSECRET"


def _client(create: AsyncMock, *, redact: bool = False) -> GeminiClient:
    """Create a local client, optionally with a deterministic scrubber."""
    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.interactions.create = create
    client.get_client = AsyncMock(return_value=sdk)
    if redact:

        def scrub(value: object, tool_name: str | None = None) -> object:
            if isinstance(value, str):
                return value.replace(SECRET, "[redacted]")
            if isinstance(value, dict):
                return {key: scrub(item) for key, item in value.items()}
            if isinstance(value, list):
                return [scrub(item) for item in value]
            return value

        client.enable_redaction = True
        client._scrubber.scrub = scrub
    return client


def _interaction(status: str = "completed", **extra: object) -> SimpleNamespace:
    """A provider interaction."""
    values = {"id": "i-1", "status": status, "output_text": "ok", "usage": SimpleNamespace(input_tokens=10)}
    return SimpleNamespace(**{**values, **extra})


def _step(call_id: str, name: str, arguments: object) -> SimpleNamespace:
    """A function-call step."""
    return SimpleNamespace(type="function_call", id=call_id, name=name, arguments=arguments)


def _tool(name: str) -> SimpleNamespace:
    """A minimal tool declaration."""
    return SimpleNamespace(name=name, description=name, input_schema={"type": "object"})


async def _events(*values: object):
    """Yield stream events."""
    for value in values:
        yield value


def _completed(status: str = "completed", interaction_id: str = "") -> SimpleNamespace:
    """A terminal stream event."""
    interaction = SimpleNamespace(id=interaction_id, status=status, usage=SimpleNamespace(input_tokens=10))
    return SimpleNamespace(event_type="interaction.completed", interaction=interaction)


@pytest.mark.asyncio
@pytest.mark.parametrize("store", [True, False])
async def test_suspension_state_holds_no_secret_and_redacted_calls_are_not_run(store: bool) -> None:
    """Pending calls, replay and the question are redacted; an altered call is refused on resume."""
    steps = [
        {"type": "model_output", "content": [{"type": "text", "text": f"key {SECRET}"}]},
        _step("c1", "ask_owner", {"q": SECRET}),
        _step("c2", "lookup", {"v": SECRET}),
    ]
    create = AsyncMock(side_effect=[_interaction("requires_action", steps=steps), _interaction()])
    client = _client(create, redact=True)
    executed: list[str] = []

    async def execute(name: str, arguments: dict, tool_context: dict | None = None) -> str:
        executed.append(name)
        if name == "ask_owner":
            raise HumanInteractionInterrupt(arguments["q"])
        return "found"

    client._execute_tool = execute
    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.ask("Go", tools=[_tool("ask_owner"), _tool("lookup")], store=store)
    assert SECRET not in json.dumps(caught.value.state)
    assert SECRET not in str(caught.value) and SECRET not in caught.value.prompt

    message = await client.resume("s", "yes", caught.value.state)
    assert executed == ["ask_owner"]
    assert message.tool_calls[-1].error.startswith("The arguments were redacted")


@pytest.mark.asyncio
async def test_invalid_arguments_error_does_not_carry_the_raw_text() -> None:
    """Neither the cause nor the context of an argument error holds model text."""
    step = _step("c1", "lookup", '{"v": "' + SECRET + '"')
    client = _client(AsyncMock(return_value=_interaction("requires_action", steps=[step])), redact=True)
    with pytest.raises(InvokeError) as caught:
        await client.ask("Go", tools=[_tool("lookup")])
    assert caught.value.__cause__ is None and caught.value.__context__ is None


@pytest.mark.asyncio
async def test_stream_usage_counts_each_unidentified_round_after_a_previous_interaction() -> None:
    """The caller's previous interaction id is not used to merge rounds."""
    start = SimpleNamespace(event_type="step.start", index=0, step=_step("c1", "lookup", {}))
    client = _client(AsyncMock(side_effect=[_events(start, _completed("requires_action")), _events(_completed())]))
    client._execute_tool = AsyncMock(return_value="found")
    items = [
        item
        async for item in client.ask_stream("Go", tools=[_tool("lookup")], store=False, previous_interaction_id="p")
    ]
    assert items[-1].usage.prompt_tokens == 20


@pytest.mark.asyncio
async def test_unfinished_stream_raises_and_continuation_with_calls_stops() -> None:
    """An ``in_progress`` stream fails; ``requires_continuation`` is returned without running tools."""
    client = _client(AsyncMock(return_value=_events(_completed("in_progress", "i-1"))))
    with pytest.raises(InvokeError, match="in_progress"):
        [item async for item in client.ask_stream("Go")]

    response = _interaction("requires_continuation", steps=[_step("c1", "lookup", {})], continuation_token="t")
    client = _client(AsyncMock(return_value=response))
    client._execute_tool = AsyncMock()
    message = await client.ask("Go", tools=[_tool("lookup")], automatic_continuation=False)
    assert message.metadata["truncated"] is True and message.metadata["continuation_token"] == "t"
    client._execute_tool.assert_not_awaited()


@pytest.mark.asyncio
async def test_dataframes_inside_models_and_dataclasses_are_sent_as_records() -> None:
    """No wrapper makes a DataFrame reach the provider as a repr."""

    class Wrapper(BaseModel):
        model_config = ConfigDict(arbitrary_types_allowed=True)
        frame: pd.DataFrame

    @dataclasses.dataclass
    class Holder:
        frame: pd.DataFrame

    client = _client(AsyncMock())
    frame = pd.DataFrame({"n": range(2000)})
    for value in (Wrapper(frame=frame), Holder(frame=frame), {"m": Wrapper(frame=frame)}):
        sent = json.loads(client._function_result("c", "t", value, is_error=False)["result"])
        assert len(sent.get("m", sent)["frame"]) == 500


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [{"temperature": 0.9}, {"thinking_budget": 5}, {"thinking_level": "minimal"}, 3])
async def test_generation_overrides_obey_gemini4_rules(override: object) -> None:
    """Forbidden settings never reach the provider."""
    create = AsyncMock()
    client = _client(create)
    with pytest.raises(ValueError):
        await client.ask("Go", model="gemini-4-carbon", generation_config=override)
    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_managed_agents_resume_continuations() -> None:
    """Both managed methods accept a continuation token."""
    create = AsyncMock(side_effect=[_interaction(), _events(_completed("completed", "i-2"))])
    client = _client(create)
    await client.run_managed_agent("Go", continuation_token="t", previous_interaction_id="p")
    assert create.await_args.kwargs["continuation_token"] == "t" and "input" not in create.await_args.kwargs
    [item async for item in client.stream_managed_agent("Go", continuation_token="t", previous_interaction_id="p")]
    assert create.await_args.kwargs["continuation_token"] == "t"


@pytest.mark.asyncio
async def test_background_result_completed_at_creation_is_not_reported_twice() -> None:
    """Waiting on an already-reported interaction emits nothing more."""
    client = _client(AsyncMock(return_value=_interaction(model="gemini-4-neon")))
    client.get_client.return_value.aio.interactions.get = AsyncMock(return_value=_interaction(model="gemini-4-neon"))
    after = AsyncMock(wraps=client._emit_after_call)
    client._emit_after_call = after
    await client.ask("Go", background=True)
    await client.wait_for_interaction("i-1", timeout=1.0)
    assert after.await_count == 1
