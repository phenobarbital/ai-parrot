"""Request-tool isolation and scope lifecycle for GoogleGenAIClient (FEAT-931)."""

from __future__ import annotations

import asyncio
from typing import Any
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock

import pytest

from parrot.clients.google.client import GoogleGenAIClient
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
