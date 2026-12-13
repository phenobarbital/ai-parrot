"""Request-tool isolation and scope lifecycle for GoogleGenAIClient (FEAT-931)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from typing import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel

from parrot.clients.google.client import GoogleGenAIClient
from parrot.exceptions import InvokeError
from parrot.tools.abstract import AbstractTool, ToolResult


class _ProbeTool(AbstractTool):
    """Return its configured name to make dispatch resolution observable."""

    async def _execute(self) -> dict[str, str]:
        """Return the tool name without external I/O."""
        return {"tool": self.description}


def _mocked_client() -> GoogleGenAIClient:
    """Create a client whose public entry points can run without provider calls."""
    return GoogleGenAIClient(api_key="fake", model="gemini-2.5-flash")


def _tool(name: str, description: str | None = None) -> _ProbeTool:
    """Build a distinct request-only tool."""
    return _ProbeTool(name=name, description=description or f"Probe {name}")


def _declaration_names(client: GoogleGenAIClient) -> set[str]:
    """Return declarations from the visible request overlay."""
    return {
        declaration.name
        for group in client._build_tools("custom_functions") or []
        for declaration in group.function_declarations or []
    }


class _InvokeOutput(BaseModel):
    """Structured response used by invoke() tool-loop tests."""

    answer: str


def _invoke_response(
    *,
    text: str = "",
    function_calls: list[Any] | None = None,
    usage: tuple[int, int, int] = (10, 5, 15),
) -> SimpleNamespace:
    """Build the subset of a Gemini response used by the invoke() path."""
    parts = [SimpleNamespace(function_call=call, text=None, thought=False) for call in function_calls or []]
    if text:
        parts.append(SimpleNamespace(function_call=None, text=text, thought=False))
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(parts=parts),
                finish_reason=SimpleNamespace(name="STOP"),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=usage[0],
            candidates_token_count=usage[1],
            total_token_count=usage[2],
        ),
    )


def _configure_invoke_client(client: GoogleGenAIClient, responses: list[SimpleNamespace]) -> MagicMock:
    """Configure a client with a mocked chat that returns *responses* in order."""
    chat = MagicMock()
    chat.send_message = AsyncMock(side_effect=responses)
    sdk = MagicMock()
    sdk.aio.chats.create = MagicMock(return_value=chat)
    sdk.aio.models.generate_content = AsyncMock()
    client.get_client = AsyncMock(return_value=sdk)
    return chat


@pytest.mark.asyncio
async def test_request_tools_contextvar_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent ask calls retain only their own declarations and dispatch targets."""
    client = _mocked_client()
    dm_tool = _tool("dataset_lookup")
    entered = asyncio.Event()
    release = asyncio.Event()

    async def _ask(*args: Any, **kwargs: Any) -> tuple[set[str], Any]:
        declarations = _declaration_names(client)
        entered.set()
        await release.wait()
        if "dataset_lookup" not in declarations:
            return declarations, None
        return declarations, await client._execute_tool("dataset_lookup", {})

    monkeypatch.setattr(client, "_ask_with_request_tools", _ask)
    with_tools = asyncio.create_task(client.ask("with tools", tools=[dm_tool]))
    await entered.wait()
    without_tools = asyncio.create_task(client.ask("without tools"))
    await asyncio.sleep(0)
    release.set()

    with_result, without_result = await asyncio.gather(with_tools, without_tools)
    assert with_result == ({"dataset_lookup"}, {"tool": "Probe dataset_lookup"})
    assert without_result == (set(), None)
    assert client._current_request_tools() == {}


@pytest.mark.asyncio
async def test_request_tools_scope_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Entry points restore a prior scope after errors, cancellation, and stream closure."""
    client = _mocked_client()
    outer_tool = _tool("outer")
    request_tool = _tool("request")
    outer_token = client.bind_request_tools([outer_tool])

    async def _fails(*args: Any, **kwargs: Any) -> None:
        assert client._current_request_tools() == {"request": request_tool}
        raise RuntimeError("expected")

    monkeypatch.setattr(client, "_ask_with_request_tools", _fails)
    with pytest.raises(RuntimeError, match="expected"):
        await client.ask("failure", tools=[request_tool])
    assert client._current_request_tools() == {"outer": outer_tool}

    started = asyncio.Event()

    async def _waits(*args: Any, **kwargs: Any) -> None:
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(client, "_ask_with_request_tools", _waits)
    pending = asyncio.create_task(client.ask("cancel", tools=[request_tool]))
    await started.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert client._current_request_tools() == {"outer": outer_tool}

    async def _stream(*args: Any, **kwargs: Any) -> AsyncIterator[str]:
        assert client._current_request_tools() == {"request": request_tool}
        yield "first"
        await asyncio.Event().wait()

    monkeypatch.setattr(client, "_ask_stream_with_request_tools", _stream)
    stream = client.ask_stream("stream", tools=[request_tool])
    assert await anext(stream) == "first"
    await stream.aclose()
    assert client._current_request_tools() == {"outer": outer_tool}

    async def _invoke(*args: Any, **kwargs: Any) -> str:
        return ",".join(sorted(client._current_request_tools()))

    monkeypatch.setattr(client, "_invoke_with_request_tools", _invoke)
    assert await client.invoke("invoke", use_tools=True, tools=[request_tool]) == "request"
    assert await client.invoke("tool-less", use_tools=False, tools=[request_tool]) == ""
    assert client._current_request_tools() == {"outer": outer_tool}
    client.reset_request_tools(outer_token)


@pytest.mark.asyncio
async def test_empty_overlay_and_name_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty overlay blocks inheritance and a request tool shadows a registered name."""
    client = _mocked_client()
    registered = _tool("lookup", "persistent")
    request = _tool("lookup", "request")
    client.register_tool(registered)

    async def _ask(*args: Any, **kwargs: Any) -> tuple[set[str], dict[str, str]]:
        return _declaration_names(client), await client._execute_tool("lookup", {})

    monkeypatch.setattr(client, "_ask_with_request_tools", _ask)
    names, result = await client.ask("collision", tools=[request])
    assert names == {"lookup"}
    assert result == {"tool": "request"}

    inherited = client.bind_request_tools([request])
    try:

        async def _empty(*args: Any, **kwargs: Any) -> set[str]:
            return _declaration_names(client)

        monkeypatch.setattr(client, "_ask_with_request_tools", _empty)
        assert await client.ask("empty") == {"lookup"}
    finally:
        client.reset_request_tools(inherited)


@pytest.mark.asyncio
async def test_overlay_tool_dispatches_through_tool_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    """Overlay tools use manager dispatch, including aliases and manager denials."""
    client = _mocked_client()
    overlay = _tool("lookup-data")
    with client.request_tools_scope([overlay]):
        declarations = client._build_tools("custom_functions")
        alias = declarations[0].function_declarations[0].name
        execute_tool = AsyncMock(return_value=ToolResult(success=True, status="success", result={"allowed": True}))
        direct_execute = AsyncMock(side_effect=AssertionError("Google must not bypass ToolManager"))
        monkeypatch.setattr(client.tool_manager, "execute_tool", execute_tool)
        monkeypatch.setattr(overlay, "execute", direct_execute)
        assert await client._execute_tool(alias, {}) == {"allowed": True}
        execute_tool.assert_awaited_once_with(
            "lookup-data", {}, permission_context=None, request_tools={"lookup-data": overlay}
        )

        execute_tool.reset_mock(return_value=True)
        execute_tool.return_value = ToolResult(success=False, status="forbidden", error="denied", result=None)
        assert await client._execute_tool(alias, {}) is None
        execute_tool.assert_awaited_once()
        direct_execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-3.7-flash"])
async def test_split_invoke_executes_tools_before_structuring(model: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Split invoke completes every tool round before parsing its final structured answer."""
    client = GoogleGenAIClient(api_key="fake", model=model, combined_call_prefixes=())
    client.register_tool(_tool("lookup_one"))
    client.register_tool(_tool("lookup_two"))
    client.register_tool(_tool("lookup_three"))
    first_calls = [
        SimpleNamespace(id="call_1", name="lookup_one", args={}),
        SimpleNamespace(id="call_2", name="lookup_two", args={}),
    ]
    second_call = SimpleNamespace(id="call_3", name="lookup_three", args={})
    execute_tool = AsyncMock(side_effect=client._execute_tool)
    monkeypatch.setattr(client, "_execute_tool", execute_tool)
    chat = _configure_invoke_client(
        client,
        [
            _invoke_response(function_calls=first_calls),
            _invoke_response(function_calls=[second_call]),
            _invoke_response(text='{"answer": "all tools completed"}'),
        ],
    )

    result = await client.invoke("find the answer", output_type=_InvokeOutput, use_tools=True)

    assert result.output == _InvokeOutput(answer="all tools completed")
    assert [call.args[0] for call in execute_tool.await_args_list] == ["lookup_one", "lookup_two", "lookup_three"]
    assert chat.send_message.await_count == 3
    first_config = chat.send_message.call_args_list[0].kwargs["config"]
    assert first_config.response_schema is None
    assert first_config.automatic_function_calling.disable is True
    first_responses = chat.send_message.call_args_list[1].args[0]
    assert [(part.function_response.id, part.function_response.name) for part in first_responses] == [
        ("call_1", "lookup_one"),
        ("call_2", "lookup_two"),
    ]
    second_responses = chat.send_message.call_args_list[2].args[0]
    assert [(part.function_response.id, part.function_response.name) for part in second_responses] == [
        ("call_3", "lookup_three")
    ]
    assert result.usage.prompt_tokens == 30
    assert result.usage.completion_tokens == 15
    assert result.usage.total_tokens == 45


@pytest.mark.asyncio
async def test_split_invoke_denial_and_iteration_exhaustion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Split invoke reports denials, bounds rounds, and never replays tools during recovery."""
    client = GoogleGenAIClient(api_key="fake", model="gemini-3.8-flash", combined_call_prefixes=())
    denied_tool = _tool("denied_lookup")
    client.register_tool(denied_tool)
    denied_execute = AsyncMock(side_effect=AssertionError("denied tools must not execute"))
    monkeypatch.setattr(denied_tool, "_execute", denied_execute)
    manager_execute = AsyncMock(return_value=ToolResult(success=False, status="forbidden", error="denied", result=None))
    monkeypatch.setattr(client.tool_manager, "execute_tool", manager_execute)
    chat = _configure_invoke_client(
        client,
        [
            _invoke_response(function_calls=[SimpleNamespace(id="denied", name="denied_lookup", args={})]),
            _invoke_response(text="tool denial was handled"),
        ],
    )
    reformat = AsyncMock(return_value=_InvokeOutput(answer="recovered"))
    monkeypatch.setattr(client, "_reformat_to_structured", reformat)

    recovered = await client.invoke("query", output_type=_InvokeOutput, use_tools=True)

    assert recovered.output == _InvokeOutput(answer="recovered")
    manager_execute.assert_awaited_once()
    denied_execute.assert_not_awaited()
    assert chat.send_message.await_count == 2
    assert chat.send_message.call_args_list[1].args[0][0].function_response.id == "denied"
    reformat.assert_awaited_once()

    exhausted = GoogleGenAIClient(api_key="fake", model="gemini-3.8-flash", combined_call_prefixes=())
    exhausted.register_tool(_tool("loop"))
    exhausted._invoke_max_tool_rounds = 1
    _configure_invoke_client(
        exhausted,
        [
            _invoke_response(function_calls=[SimpleNamespace(id="loop_1", name="loop", args={})]),
            _invoke_response(function_calls=[SimpleNamespace(id="loop_2", name="loop", args={})]),
        ],
    )
    with pytest.raises(InvokeError, match="still requested tools after 1 rounds"):
        await exhausted.invoke("loop", output_type=_InvokeOutput, use_tools=True)

    combined = GoogleGenAIClient(api_key="fake", model="gemini-3.6-flash")
    combined.register_tool(_tool("combined_lookup"))
    combined_chat = _configure_invoke_client(combined, [_invoke_response(text='{"answer": "combined"}')])
    combined_result = await combined.invoke("combined", output_type=_InvokeOutput, use_tools=True)
    assert combined_result.output == _InvokeOutput(answer="combined")
    assert combined_chat.send_message.await_count == 1


def test_google_advertises_enforced_request_tools() -> None:
    """GoogleGenAIClient advertises enforcement for request-scoped tools."""
    assert GoogleGenAIClient.supports_enforced_request_tools is True


@pytest.mark.asyncio
async def test_ask_stream_early_close_with_full_queue_does_not_wedge_producer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fast producer blocked on a full queue is released when the consumer closes early."""
    client = _mocked_client()
    request_tool = _tool("request")
    produced: list[int] = []

    async def _stream(*args: Any, **kwargs: Any) -> AsyncIterator[str]:
        for index in range(5):
            produced.append(index)
            yield f"chunk-{index}"

    monkeypatch.setattr(client, "_ask_stream_with_request_tools", _stream)
    before = {task for task in asyncio.all_tasks() if not task.done()}
    stream = client.ask_stream("stream", tools=[request_tool])
    assert await anext(stream) == "chunk-0"
    await asyncio.sleep(0.05)  # let the producer fill the queue and block on the next put
    await asyncio.wait_for(stream.aclose(), timeout=2)
    await asyncio.sleep(0.05)
    leaked = {task for task in asyncio.all_tasks() if not task.done()} - before - {asyncio.current_task()}
    assert not leaked
    assert client._current_request_tools() == {}
