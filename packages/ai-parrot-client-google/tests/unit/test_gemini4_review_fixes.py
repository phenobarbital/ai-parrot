"""FEAT-937 regression tests for the findings deferred by the feature code review."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from pydantic import BaseModel

from parrot.clients.google import gemini4_io
from parrot.clients.google.gemini4 import GeminiClient
from parrot.clients.google.gemini4_io import ManagedAgentConfig, MediaInput
from parrot.clients.google.models import ManagedAgent
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError, TruncatedResponseError


class Answer(BaseModel):
    """Structured answer."""

    value: str


def _client(create: AsyncMock, **kwargs: object) -> GeminiClient:
    """Create a client whose SDK interaction endpoint is entirely local."""
    client = GeminiClient(api_key="test-key", **kwargs)
    sdk = MagicMock()
    sdk.aio.interactions.create = create
    client.get_client = AsyncMock(return_value=sdk)
    return client


def _done(text: str = "ok", **extra: object) -> SimpleNamespace:
    """A completed interaction."""
    values = {"id": "done", "status": "completed", "output_text": text, "usage": SimpleNamespace()}
    return SimpleNamespace(**{**values, **extra})


def _calls(*names: str, **extra: object) -> SimpleNamespace:
    """An interaction asking for one function call per name."""
    steps = [
        SimpleNamespace(type="function_call", id=f"call-{index}", name=name, arguments={})
        for index, name in enumerate(names, start=1)
    ]
    values = {"id": "round-1", "status": "requires_action", "steps": steps, "usage": SimpleNamespace()}
    return SimpleNamespace(**{**values, **extra})


def _tool(name: str) -> SimpleNamespace:
    """A minimal tool declaration."""
    return SimpleNamespace(name=name, description=name, input_schema={"type": "object"})


async def _events(*values: object):
    """An SDK-like event stream."""
    for value in values:
        yield value


def _completed_event(status: str = "completed", **extra: object) -> SimpleNamespace:
    """A terminal stream event."""
    interaction = SimpleNamespace(**{"id": "stream-1", "status": status, "usage": SimpleNamespace(), **extra})
    return SimpleNamespace(event_type="interaction.completed", interaction=interaction)


def _redacting(client: GeminiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Enable a deterministic scrubber."""

    def scrub(value: object, tool_name: str | None = None) -> object:
        return value.replace("secret", "[redacted]") if isinstance(value, str) else value

    client.enable_redaction = True
    monkeypatch.setattr(client._scrubber, "scrub", scrub)


@pytest.mark.asyncio
async def test_every_path_emits_lifecycle_events_and_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    """Successful calls emit before/after events with cost; failures emit the failed event."""
    usage = SimpleNamespace(input_tokens=1000, output_tokens=1000)
    create = AsyncMock(return_value=_done(usage=usage))
    client = _client(create)
    before = MagicMock(wraps=client._emit_before_call)
    after = AsyncMock(wraps=client._emit_after_call)
    failed = AsyncMock()
    monkeypatch.setattr(client, "_emit_before_call", before)
    monkeypatch.setattr(client, "_emit_after_call", after)
    monkeypatch.setattr(client, "_emit_failed_call_safe", failed)

    message = await client.ask("Hi")
    result = await client.invoke("Hi")
    managed = await client.run_managed_agent("Hi")
    resumed = await client.resume("s", "yes", {"interaction_id": "i", "tool_call_id": "c"})
    create.return_value = _events(_completed_event(usage=usage))
    streamed = [item async for item in client.ask_stream("Hi")]

    assert (before.call_count, after.await_count) == (5, 5)
    for response in (message, result, managed, resumed, streamed[-1]):
        assert response.usage.estimated_cost and response.usage.estimated_cost > 0

    create.side_effect = ValueError("broken")
    with pytest.raises(ValueError):
        await client.ask("Hi")
    failed.assert_awaited_once()


@pytest.mark.asyncio
async def test_budget_disables_continuation_and_caps_managed_agents() -> None:
    """Every provider request is reserved and managed output is capped, or the call is refused."""
    create = AsyncMock(return_value=_done())
    client = _client(create)
    client.generation_budget = SimpleNamespace(max_output_tokens=64, reserve=AsyncMock())

    await client.ask("Hi")
    assert create.await_args.kwargs["automatic_continuation"] is False
    assert create.await_args.kwargs["generation_config"]["max_output_tokens"] == 64

    await client.run_managed_agent("Hi")
    assert create.await_args.kwargs["agent_config"]["max_total_tokens"] == 64
    assert create.await_args.kwargs["automatic_continuation"] is False

    create.reset_mock()
    with pytest.raises(InvokeError, match="cannot cap"):
        await client.run_managed_agent("Hi", agent=ManagedAgent.DEEP_RESEARCH)
    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_redaction_covers_raw_response_and_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither the message nor the invoke result keeps unredacted provider text."""
    interaction = _done("a secret", steps=[])
    client = _client(AsyncMock(return_value=interaction))
    _redacting(client, monkeypatch)

    message = await client.ask("Hi")
    result = await client.invoke("Hi")

    assert "secret" not in json.dumps(message.raw_response, default=str)
    assert "secret" not in json.dumps(result.raw_response, default=str)
    assert message.raw_response["id"] == "done"


@pytest.mark.asyncio
async def test_suspension_keeps_sibling_results_pending_calls_and_configuration() -> None:
    """Resume answers every call of the interrupted round with the original request settings."""
    create = AsyncMock(side_effect=[_calls("first", "ask_owner", "last"), _done('{"value":"x"}')])
    client = _client(create)
    outcomes = {"first": "one", "last": "three"}

    async def execute(name: str, arguments: dict, tool_context: dict | None = None) -> str:
        if name == "ask_owner":
            raise HumanInteractionInterrupt("Approve?")
        return outcomes[name]

    client._execute_tool = execute
    tools = [_tool("first"), _tool("ask_owner"), _tool("last")]

    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.ask(
            "Go",
            tools=tools,
            system_prompt="Be brief",
            structured_output=Answer,
            thinking_level="high",
            environment="remote",
        )
    state = json.loads(json.dumps(caught.value.state))
    message = await client.resume("session", "yes", state)

    first, second = (item.kwargs for item in create.await_args_list)
    assert [(item["call_id"], item["result"]) for item in second["input"]] == [
        ("call-1", "one"),
        ("call-2", "yes"),
        ("call-3", "three"),
    ]
    for key in ("system_instruction", "response_format", "tools", "generation_config", "environment"):
        assert second[key] == first[key]
    assert second["previous_interaction_id"] == "round-1"
    assert message.structured_output == {"value": "x"}


@pytest.mark.asyncio
async def test_unstored_tool_loops_replay_instead_of_referencing() -> None:
    """``store=False`` rounds resend the exchange in ``ask``, ``ask_stream`` and ``resume``."""
    create = AsyncMock(side_effect=[_calls("lookup"), _done()])
    client = _client(create)
    client._execute_tool = AsyncMock(return_value="found")

    await client.ask("Go", tools=[_tool("lookup")], store=False)

    payload = create.await_args.kwargs
    assert "previous_interaction_id" not in payload
    assert [step["type"] for step in payload["input"]] == ["user_input", "function_call", "function_result"]

    start = SimpleNamespace(
        event_type="step.start",
        index=0,
        step=SimpleNamespace(type="function_call", id="call-1", name="lookup", arguments={}),
    )
    signature = SimpleNamespace(
        event_type="step.delta", delta=SimpleNamespace(type="thought_signature", signature="c2ln")
    )
    create.side_effect = [_events(signature, start, _completed_event("requires_action")), _events(_completed_event())]
    [item async for item in client.ask_stream("Go", tools=[_tool("lookup")], store=False)]

    payload = create.await_args.kwargs
    assert "previous_interaction_id" not in payload
    assert [step["type"] for step in payload["input"]] == ["user_input", "thought", "function_call", "function_result"]

    create.side_effect = [_calls("ask_owner")]
    client._execute_tool = AsyncMock(side_effect=HumanInteractionInterrupt("Approve?"))
    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.ask("Go", tools=[_tool("ask_owner")], store=False)
    create.side_effect = [_done()]
    await client.resume("session", "yes", caught.value.state)

    payload = create.await_args.kwargs
    assert "previous_interaction_id" not in payload
    assert [step["type"] for step in payload["input"]] == ["user_input", "function_call", "function_result"]


@pytest.mark.asyncio
async def test_tool_results_are_bounded_and_dataframes_serialized_as_records() -> None:
    """Large results are cut at the shared limit and DataFrames are sent as rows, not as their repr."""
    create = AsyncMock(side_effect=[_calls("big", "frame"), _done()])
    client = _client(create)
    results = {"big": "x" * 2_000_000, "frame": pd.DataFrame({"n": range(1000)})}
    client._execute_tool = AsyncMock(side_effect=lambda name, arguments, tool_context=None: results[name])

    await client.ask("Go", tools=[_tool("big"), _tool("frame")])

    big, frame = create.await_args.kwargs["input"]
    assert len(big["result"]) < client.MAX_TOOL_RESULT_CHARS + 100
    rows = json.loads(frame["result"])
    assert len(rows) == 500 and rows[499] == {"n": 499}


@pytest.mark.asyncio
async def test_unfinished_interactions_are_not_success() -> None:
    """Incomplete structured output and exhausted budgets raise; plain truncated text is flagged."""
    create = AsyncMock(return_value=_done('{"value":', status="incomplete"))
    client = _client(create)

    message = await client.ask("Hi")
    assert message.finish_reason == "incomplete" and message.metadata["truncated"] is True
    with pytest.raises(TruncatedResponseError):
        await client.ask("Hi", structured_output=Answer)
    with pytest.raises(TruncatedResponseError):
        await client.invoke("Hi", output_type=Answer)
    with pytest.raises(TruncatedResponseError):
        await client.invoke("Hi")

    create.return_value = _done(status="budget_exceeded")
    with pytest.raises(InvokeError, match="budget_exceeded"):
        await client.ask("Hi")
    create.return_value = _events(_completed_event("budget_exceeded"))
    with pytest.raises(InvokeError, match="budget_exceeded"):
        [item async for item in client.ask_stream("Hi")]


@pytest.mark.asyncio
async def test_capacity_error_retries_once_on_the_fallback_model() -> None:
    """A first-turn capacity error is retried on Hydrogen; other errors are not."""
    create = AsyncMock(side_effect=[RuntimeError("503 unavailable"), _done()])
    client = _client(create)

    message = await client.ask("Hi")

    assert [item.kwargs["model"] for item in create.await_args_list] == ["gemini-4-neon", "gemini-4-hydrogen"]
    assert message.model == "gemini-4-hydrogen"
    create.reset_mock()
    create.side_effect = RuntimeError("bad request")
    with pytest.raises(RuntimeError):
        await client.ask("Hi")
    assert create.await_count == 1


@pytest.mark.asyncio
async def test_managed_agents_execute_local_tools_in_the_same_sandbox() -> None:
    """Foreground managed runs, streamed or not, answer function calls in the returned environment."""
    create = AsyncMock(side_effect=[_calls("lookup", environment_id="env-9"), _done()])
    client = _client(create)
    client._execute_tool = AsyncMock(return_value="found")

    message = await client.run_managed_agent("Go", tools=[_tool("lookup")])

    payload = create.await_args.kwargs
    assert payload["input"][0]["result"] == "found"
    assert payload["environment"] == {"type": "remote", "environment_id": "env-9"}
    assert payload["previous_interaction_id"] == "round-1"
    assert message.response == "ok"

    start = SimpleNamespace(
        event_type="step.start",
        index=0,
        step=SimpleNamespace(type="function_call", id="call-1", name="lookup", arguments={}),
    )
    create.side_effect = [
        _events(start, _completed_event("requires_action", environment_id="env-9")),
        _events(SimpleNamespace(event_type="step.delta", delta=SimpleNamespace(text="done")), _completed_event()),
    ]
    streamed = [item async for item in client.stream_managed_agent("Go", tools=[_tool("lookup")])]
    assert streamed[-1].response == "done"
    assert create.await_args.kwargs["input"][0]["result"] == "found"


def test_managed_agent_type_follows_the_agent() -> None:
    """The configuration type is derived from the agent unless given."""
    assert ManagedAgentConfig(agent=ManagedAgent.DEEP_RESEARCH).to_agent_config_dict() == {"type": "deep-research"}
    assert ManagedAgentConfig(agent="company-agent").to_agent_config_dict() == {"type": "dynamic"}


@pytest.mark.asyncio
async def test_output_media_pagination_and_unsupported_surface(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep output media, follow file pages, and reject legacy features and Vertex AI."""
    step = SimpleNamespace(type="model_output", content=[SimpleNamespace(type="image", data="aGk=")])
    client = _client(AsyncMock(return_value=_done(steps=[step])))
    message = await client.ask("Draw")
    assert message.metadata["media_outputs"][0]["type"] == "image"

    sdk = client.get_client.return_value
    sdk.aio.environments.files.list = AsyncMock(
        side_effect=[{"files": [{"path": "a"}], "next_page_token": "p2"}, {"files": [{"path": "b"}]}]
    )
    assert await client.list_environment_files("env") == [{"path": "a"}, {"path": "b"}]
    assert sdk.aio.environments.files.list.await_args.kwargs["page_token"] == "p2"

    for method in ("ask_to_image", "ask_batch", "deep_research", "generate_image"):
        with pytest.raises(NotImplementedError, match=method):
            await getattr(client, method)("x")
    for method in ("summarize_text", "translate_text"):
        with pytest.raises(NotImplementedError, match=method):
            getattr(client, method)("x")
    with pytest.raises(ValueError, match="Vertex"):
        GeminiClient(api_key="test-key", vertexai=True)


def test_media_limits_and_uri_mime_errors(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Oversized inline media and untypable URIs fail with an actionable message."""
    monkeypatch.setattr(gemini4_io, "MAX_INLINE_MEDIA_BYTES", 4)
    large = tmp_path / "large.pdf"
    large.write_bytes(b"12345")
    for item in (MediaInput(path=large), MediaInput(data=b"12345", mime_type="image/png")):
        with pytest.raises(ValueError, match="inline limit"):
            gemini4_io.build_interaction_input("x", media=[item])
    with pytest.raises(ValueError, match="mime_type is required"):
        gemini4_io.build_interaction_input("x", media=[MediaInput(uri="files/abc")])
    block = gemini4_io.build_interaction_input("x", media=[MediaInput(uri="https://e.test/a.pdf?sig=1")])
    assert block[0]["content"][1]["mime_type"] == "application/pdf"
