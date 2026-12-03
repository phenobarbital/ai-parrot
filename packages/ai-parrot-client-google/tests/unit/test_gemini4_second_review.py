"""FEAT-937 regression tests for the independent review of the follow-up fixes."""

import inspect
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest
from google.genai import errors as genai_errors

from parrot.clients.google.analysis import GoogleAnalysis
from parrot.clients.google.client import GoogleGenAIClient
from parrot.clients.google.gemini4 import GeminiClient
from parrot.clients.google.generation import GoogleGeneration
from parrot.clients.google.models import ManagedAgent
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import InvokeError

SECRET = "TOPSECRET"


def _client(create: AsyncMock) -> GeminiClient:
    """Create a client whose SDK interaction endpoint is entirely local."""
    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.interactions.create = create
    client.get_client = AsyncMock(return_value=sdk)
    return client


def _redacting(client: GeminiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Enable a deterministic recursive scrubber."""

    def scrub(value: object, tool_name: str | None = None) -> object:
        if isinstance(value, str):
            return value.replace(SECRET, "[redacted]")
        if isinstance(value, dict):
            return {key: scrub(item) for key, item in value.items()}
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return value

    client.enable_redaction = True
    monkeypatch.setattr(client._scrubber, "scrub", scrub)


def _done(text: str = "ok", **extra: object) -> SimpleNamespace:
    """A completed interaction."""
    values = {"id": "done", "status": "completed", "output_text": text, "usage": SimpleNamespace()}
    return SimpleNamespace(**{**values, **extra})


def _call(name: str = "lookup", arguments: dict | None = None, **extra: object) -> SimpleNamespace:
    """An interaction asking for one function call."""
    step = SimpleNamespace(type="function_call", id="call-1", name=name, arguments=arguments or {})
    values = {"id": "round-1", "status": "requires_action", "steps": [step], "usage": SimpleNamespace()}
    return SimpleNamespace(**{**values, **extra})


def _tool(name: str = "lookup") -> SimpleNamespace:
    """A minimal tool declaration."""
    return SimpleNamespace(name=name, description=name, input_schema={"type": "object"})


def _interrupted() -> genai_errors.ContinuationInterruptedError:
    """A continuation interruption carrying secret partial output."""
    partial = SimpleNamespace(
        id="partial", status="requires_continuation", output_text=SECRET, usage=SimpleNamespace(input_tokens=3)
    )
    return genai_errors.ContinuationInterruptedError(
        "cut", partial_interaction=partial, continuation_token="token", interaction_id="partial"
    )


@pytest.mark.asyncio
async def test_redaction_covers_handles_interrupts_and_tool_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    """No handle, interrupt or tool record exposes model text; the tool still gets the real arguments."""
    create = AsyncMock(side_effect=[_call(arguments={"key": SECRET}), _done()])
    client = _client(create)
    _redacting(client, monkeypatch)
    client._execute_tool = AsyncMock(return_value="found")

    message = await client.ask("Go", tools=[_tool()])
    assert client._execute_tool.await_args.args[1] == {"key": SECRET}
    assert SECRET not in json.dumps([item.arguments for item in message.tool_calls])

    sdk = client.get_client.return_value
    sdk.aio.interactions.get = AsyncMock(return_value=_done(SECRET, errors=[{"message": SECRET}]))
    sdk.aio.interactions.cancel = AsyncMock(return_value=_done(SECRET))
    for handle in (await client.get_interaction("done"), await client.cancel_interaction("done")):
        assert SECRET not in handle.model_dump_json()

    create.side_effect = _interrupted()
    with pytest.raises(genai_errors.ContinuationInterruptedError) as caught:
        await client.resume("s", "yes", {"interaction_id": "i", "tool_call_id": "c"})
    assert caught.value.partial_interaction is None
    assert caught.value.state["continuation_token"] == "token"
    assert caught.value.state["usage"]["prompt_tokens"] == 3

    create.side_effect = _interrupted()
    with pytest.raises(InvokeError) as wrapped:
        await client.invoke("Go")
    assert wrapped.value.__cause__.partial_interaction is None


@pytest.mark.asyncio
@pytest.mark.parametrize("environment_id", [None, "env_abc"])
async def test_string_environment_id_survives_tool_rounds(environment_id: str | None) -> None:
    """A string environment id is never used as the environment type."""
    create = AsyncMock(side_effect=[_call(environment_id="env_abc"), _done()])
    client = _client(create)
    client._execute_tool = AsyncMock(return_value="found")

    await client.run_managed_agent("Go", tools=[_tool()], environment="env_abc", environment_id=environment_id)

    first, second = (item.kwargs["environment"] for item in create.await_args_list)
    expected = {"type": "remote", "environment_id": "env_abc"}
    assert first == (expected if environment_id else "env_abc")
    assert second == (expected if environment_id else "env_abc")


@pytest.mark.asyncio
async def test_unstored_follow_ups_keep_model_and_prior_interaction() -> None:
    """Tool follow-ups never switch model, and resume keeps the caller's previous interaction."""
    create = AsyncMock(side_effect=[_call(), RuntimeError("503 unavailable")])
    client = _client(create)
    client._execute_tool = AsyncMock(return_value="found")
    with pytest.raises(RuntimeError, match="503"):
        await client.ask("Go", tools=[_tool()], store=False)
    assert create.await_count == 2

    create.side_effect = [_call()]
    client._execute_tool = AsyncMock(side_effect=HumanInteractionInterrupt("Approve?"))
    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.ask("Go", tools=[_tool()], store=False, previous_interaction_id="prior")
    create.side_effect = [_done()]
    await client.resume("s", "yes", caught.value.state)
    assert create.await_args.kwargs["previous_interaction_id"] == "prior"


@pytest.mark.asyncio
async def test_continuation_token_and_generation_overrides_reach_the_provider() -> None:
    """A truncated result can be resumed with its token, in both SDK shapes."""
    create = AsyncMock(return_value=_done(status="requires_continuation", continuation_token="next"))
    client = _client(create)

    message = await client.ask("Go")
    assert message.metadata["truncated"] is True and message.metadata["continuation_token"] == "next"

    await client.ask("Go", continuation_token="next", previous_interaction_id="done", generation_config={"seed": 1})
    payload = create.await_args.kwargs
    assert payload["continuation_token"] == "next" and "input" not in payload
    assert payload["generation_config"]["seed"] == 1

    await client.ask("Go", continuation_token="next", store=False)
    assert create.await_args.kwargs["input"] == "Go"
    with pytest.raises(ValueError, match="previous_interaction_id"):
        await client.ask("Go", continuation_token="next")


@pytest.mark.asyncio
async def test_budget_rejects_extra_body_and_unfinished_foreground_raises() -> None:
    """Raw body overrides cannot bypass a budget; a foreground ``in_progress`` result is an error."""
    create = AsyncMock(return_value=_done(status="in_progress", usage=SimpleNamespace(input_tokens=2)))
    client = _client(create)
    with pytest.raises(InvokeError, match="in_progress") as caught:
        await client.ask("Go")
    assert caught.value.usage.prompt_tokens == 2

    create.reset_mock()
    client.generation_budget = SimpleNamespace(max_output_tokens=10, reserve=AsyncMock())
    with pytest.raises(InvokeError, match="extra_body"):
        await client.ask("Go", extra_body={"generation_config": {"max_output_tokens": 999}})
    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_collected_background_results_report_cost_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Waiting on a background interaction reports its usage once and prices every returned message."""
    client = _client(AsyncMock())
    sdk = client.get_client.return_value
    usage = SimpleNamespace(input_tokens=1000, output_tokens=1000)
    sdk.aio.interactions.get = AsyncMock(return_value=_done(usage=usage, model="gemini-4-neon"))
    after = AsyncMock(wraps=client._emit_after_call)
    monkeypatch.setattr(client, "_emit_after_call", after)

    first = await client.wait_for_interaction("done", timeout=1.0)
    second = await client.wait_for_interaction("done", timeout=1.0)

    assert after.await_count == 1
    assert first.usage.estimated_cost == second.usage.estimated_cost > 0


@pytest.mark.asyncio
async def test_empty_interaction_ids_do_not_merge_stream_usage() -> None:
    """Unstored streamed rounds with empty ids are each counted."""

    async def events(*values: object):
        for value in values:
            yield value

    def completed(status: str) -> SimpleNamespace:
        interaction = SimpleNamespace(id="", status=status, usage=SimpleNamespace(input_tokens=10))
        return SimpleNamespace(event_type="interaction.completed", interaction=interaction)

    start = SimpleNamespace(
        event_type="step.start",
        index=0,
        step=SimpleNamespace(type="function_call", id="call-1", name="lookup", arguments={}),
    )
    client = _client(
        AsyncMock(side_effect=[events(start, completed("requires_action")), events(completed("completed"))])
    )
    client._execute_tool = AsyncMock(return_value="found")

    streamed = [item async for item in client.ask_stream("Go", tools=[_tool()], store=False)]

    assert streamed[-1].usage.prompt_tokens == 20


@pytest.mark.asyncio
async def test_resumed_managed_run_keeps_sandbox_metadata_and_earlier_calls() -> None:
    """A resumed managed run reports its agent, environment and the calls made before suspension."""
    steps = [
        SimpleNamespace(type="function_call", id="call-1", name="first", arguments={}),
        SimpleNamespace(type="function_call", id="call-2", name="ask_owner", arguments={}),
    ]
    create = AsyncMock(side_effect=[_call(steps=steps, environment_id="env-1"), _done()])
    client = _client(create)

    async def execute(name: str, arguments: dict, tool_context: dict | None = None) -> object:
        if name == "ask_owner":
            raise HumanInteractionInterrupt("Approve?")
        return {"data": pd.DataFrame({"n": range(2000)})}

    client._execute_tool = execute
    with pytest.raises(HumanInteractionInterrupt) as caught:
        await client.run_managed_agent("Go", tools=[_tool("first"), _tool("ask_owner")])
    state = json.loads(json.dumps(caught.value.state))
    message = await client.resume("s", "yes", state)

    assert message.metadata["agent"] == ManagedAgent.ANTIGRAVITY.value
    assert message.metadata["environment_id"] == "env-1"
    assert [item.name for item in message.tool_calls] == ["first"]
    rows = json.loads(create.await_args.kwargs["input"][0]["result"])["data"]
    assert len(rows) == 500


def test_every_inherited_legacy_method_is_rejected() -> None:
    """No inherited public method can reach ``generate_content``, chats, live or batch APIs."""
    legacy = re.compile(
        r"generate_content|generate_images|generate_videos|aio\.chats|chats\.create|aio\.models|\.models\.|"
        r"batches|aio\.live|self\.(ask|generate_|video_|image_)"
    )
    supported = {"get_client", "close", "clean_google_schema"}
    missing = [
        name
        for cls in (GoogleGenAIClient, GoogleGeneration, GoogleAnalysis)
        for name, member in cls.__dict__.items()
        if not name.startswith("_")
        and inspect.isfunction(member)
        and name not in supported
        and name not in GeminiClient.__dict__
        and legacy.search(inspect.getsource(member))
    ]
    assert missing == []
    client = GeminiClient(api_key="test-key")
    with pytest.raises(NotImplementedError, match="analyze_sentiment"):
        client.analyze_sentiment("x")
