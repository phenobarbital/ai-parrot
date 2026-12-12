"""FEAT-1013: AbstractClient binds one ToolLoopGuard per call and gates _execute_tool with it."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

import pytest

from parrot.clients.base import AbstractClient
from parrot.clients.factory import LLMFactory
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.tools.abstract import ToolResult
from parrot.tools.manager import ToolDefinition, ToolManager


class _FakeClient(AbstractClient):
    """Concrete client whose ask() runs a scripted list of tool calls through _execute_tool."""

    client_type = "fake"
    client_name = "fake"

    async def get_client(self) -> Any:
        return None

    async def ask(self, prompt: str = "", calls: Optional[List[tuple]] = None, **kwargs: Any) -> Dict[str, Any]:
        guard = self._current_tool_loop_guard()
        results: List[Any] = []
        for name, params in calls or []:
            try:
                results.append(await self._execute_tool(name, params))
            except Exception as exc:  # noqa: BLE001 — the tests inspect it
                results.append(exc)
        return {"guard": guard, "results": results}

    async def ask_stream(self, prompt: str = "", **kwargs: Any):
        for _ in range(3):
            yield self._current_tool_loop_guard()

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> Any:
        return None

    async def invoke(self, *args: Any, **kwargs: Any) -> Any:
        return None


def _client(config: Optional[ToolLoopGuardConfig] = None) -> _FakeClient:
    """Fake client with `search_docs` (always empty), `ok_tool` (always a payload) and `boom` (raises)."""
    dispatches: Dict[str, int] = {"search_docs": 0, "ok_tool": 0, "boom": 0}

    async def _search_docs(**kwargs: Any) -> Dict[str, Any]:
        dispatches["search_docs"] += 1
        return {"hits": [], "total": 0}

    async def _ok_tool(**kwargs: Any) -> Dict[str, Any]:
        dispatches["ok_tool"] += 1
        return {"hits": [{"id": 1}], "total": 1}

    async def _boom(**kwargs: Any) -> Any:
        dispatches["boom"] += 1
        raise RuntimeError("boom exploded")

    manager = ToolManager()
    for name, function in (("search_docs", _search_docs), ("ok_tool", _ok_tool), ("boom", _boom)):
        manager.register_tool(
            ToolDefinition(
                name=name,
                description=f"fake {name} tool",
                input_schema={"type": "object", "properties": {}},
                function=function,
            )
        )
    client = _FakeClient(tool_loop_guard=config)
    client.tool_manager = manager
    client.dispatches = dispatches
    return client


async def test_entry_binds_fresh_guard_per_call() -> None:
    """Each ask() call sees its own guard; nothing is bound before or after the call."""
    client = _client()

    assert client._current_tool_loop_guard() is None
    first = await client.ask(calls=[("ok_tool", {"q": "x"})])
    assert client._current_tool_loop_guard() is None
    second = await client.ask(calls=[("ok_tool", {"q": "x"})])
    assert client._current_tool_loop_guard() is None

    assert isinstance(first["guard"], ToolLoopGuard)
    assert isinstance(second["guard"], ToolLoopGuard)
    assert first["guard"] is not second["guard"]


async def test_entry_stream_binds_per_step() -> None:
    """ask_stream() sees the same guard at every step; nothing leaks outside the stream."""
    client = _client()

    assert client._current_tool_loop_guard() is None
    seen: List[Optional[ToolLoopGuard]] = [guard async for guard in client.ask_stream()]
    assert client._current_tool_loop_guard() is None

    assert len(seen) == 3
    assert all(isinstance(guard, ToolLoopGuard) for guard in seen)
    assert seen[0] is seen[1] is seen[2]


async def test_execute_tool_refuses_duplicate_failure_without_dispatch() -> None:
    """An exact repeat of a failed/empty call is refused in-band; a repeated success still runs."""
    client = _client()

    outcome = await client.ask(
        calls=[
            ("search_docs", {"q": "x"}),
            ("search_docs", {"q": "x"}),
            ("ok_tool", {"q": "y"}),
            ("ok_tool", {"q": "y"}),
        ]
    )

    first, second, ok_first, ok_second = outcome["results"]
    assert first == {"hits": [], "total": 0}
    assert isinstance(second, dict)
    assert second["status"] == "duplicate_blocked"
    assert second["tool"] == "search_docs"
    assert ok_first == {"hits": [{"id": 1}], "total": 1}
    assert ok_second == ok_first
    assert client.dispatches == {"search_docs": 1, "ok_tool": 2, "boom": 0}


async def test_execute_tool_logs_refusal_once(caplog: pytest.LogCaptureFixture) -> None:
    """A refused call produces exactly one log record (``_execute_tool``'s), not one per layer."""
    client = _client()

    with caplog.at_level(logging.DEBUG):
        await client.ask(calls=[("search_docs", {"q": "x"}), ("search_docs", {"q": "x"})])

    refusals = [r for r in caplog.records if "refused" in r.getMessage().lower()]
    assert len(refusals) == 1
    assert refusals[0].levelno == logging.INFO


async def test_execute_tool_exhausts_tool() -> None:
    """After max_consecutive_tool_failures distinct failures the tool is refused without dispatch."""
    client = _client(ToolLoopGuardConfig(max_consecutive_tool_failures=2))

    outcome = await client.ask(
        calls=[
            ("search_docs", {"q": "a"}),
            ("search_docs", {"q": "b"}),
            ("search_docs", {"q": "c"}),
        ]
    )

    first, second, third = outcome["results"]
    assert first == {"hits": [], "total": 0}
    assert second == {"hits": [], "total": 0}
    assert isinstance(third, dict)
    assert third["status"] == "tool_exhausted"
    assert third["tool"] == "search_docs"
    assert client.dispatches["search_docs"] == 2


async def test_execute_tool_authorization_required_is_not_a_failure() -> None:
    """An authorization_required ToolResult returns the needs-auth message and its repeat is never refused."""
    client = _client(ToolLoopGuardConfig(max_consecutive_tool_failures=2))
    auth_dispatches: List[Dict[str, Any]] = []

    async def _jira_search(**kwargs: Any) -> ToolResult:
        auth_dispatches.append(kwargs)
        return ToolResult(status="authorization_required", result=None, metadata={"provider": "jira"})

    client.tool_manager.register_tool(
        ToolDefinition(
            name="jira_search",
            description="fake jira_search tool",
            input_schema={"type": "object", "properties": {}},
            function=_jira_search,
        )
    )

    outcome = await client.ask(calls=[("jira_search", {"q": "x"})] * 3)

    assert len(auth_dispatches) == 3
    for result in outcome["results"]:
        assert isinstance(result, str)
        assert "connect their jira account" in result


async def test_execute_tool_reraises_and_records_errors() -> None:
    """A raising tool propagates the same exception as the kill switch and is counted as a failure."""
    client = _client()
    kill_switch = _client(ToolLoopGuardConfig(enabled=False))

    guarded = await client.ask(calls=[("boom", {}), ("boom", {})])
    legacy = await kill_switch.ask(calls=[("boom", {})])

    guarded_exc, refusal = guarded["results"]
    legacy_exc = legacy["results"][0]
    assert type(guarded_exc) is type(legacy_exc)
    assert str(guarded_exc) == str(legacy_exc)

    # The recorded failure makes the identical call a duplicate refusal without dispatch.
    assert isinstance(refusal, dict)
    assert refusal["status"] == "duplicate_blocked"
    assert refusal["tool"] == "boom"
    assert client.dispatches["boom"] == 1
    assert kill_switch.dispatches["boom"] == 1


async def test_kill_switch_restores_legacy_behaviour() -> None:
    """enabled=False dispatches every call exactly as today: no refusals, no dedup, no exhaustion."""
    client = _client(ToolLoopGuardConfig(enabled=False))

    outcome = await client.ask(
        calls=[
            ("search_docs", {"q": "x"}),
            ("search_docs", {"q": "x"}),
            ("search_docs", {"q": "x"}),
        ]
    )

    assert outcome["results"] == [{"hits": [], "total": 0}] * 3
    assert client.dispatches["search_docs"] == 3


async def test_concurrent_calls_do_not_share_guard() -> None:
    """Two asyncio.gather'd ask() calls on ONE client each get their own guard and failure state."""
    client = _client()

    first, second = await asyncio.gather(
        client.ask(calls=[("search_docs", {"q": "shared"})]),
        client.ask(calls=[("search_docs", {"q": "shared"})]),
    )

    assert isinstance(first["guard"], ToolLoopGuard)
    assert isinstance(second["guard"], ToolLoopGuard)
    assert first["guard"] is not second["guard"]
    # Each call's own failure was dispatched once; neither saw the other's as a duplicate.
    assert first["results"] == [{"hits": [], "total": 0}]
    assert second["results"] == [{"hits": [], "total": 0}]
    assert client.dispatches["search_docs"] == 2
    assert client._current_tool_loop_guard() is None


def test_subclass_methods_wrapped_once_budget_outermost() -> None:
    """ask/ask_stream carry budget outside guard; an inheriting subclass is not re-wrapped."""
    for name in ("ask", "ask_stream"):
        wrapped = getattr(_FakeClient, name)
        assert getattr(wrapped, "__parrot_budget_wrapped__", False) is True
        inner = wrapped.__wrapped__
        assert getattr(inner, "__tool_loop_guarded__", False) is True
        assert getattr(inner, "__parrot_budget_wrapped__", False) is False

    class _DerivedClient(_FakeClient):
        """Inherits ask/ask_stream without redefining them."""

    assert _DerivedClient.ask is _FakeClient.ask
    assert _DerivedClient.ask_stream is _FakeClient.ask_stream


def test_constructor_rejects_non_config_guard() -> None:
    """tool_loop_guard accepts only a ToolLoopGuardConfig (or None)."""
    with pytest.raises(TypeError):
        _FakeClient(tool_loop_guard={"enabled": False})


@pytest.mark.parametrize(
    "spec",
    ["openai:gpt-5.4", "anthropic:claude-sonnet-5-5", "google:gemini-3.8-flash"],
)
def test_llm_factory_forwards_tool_loop_guard(spec: str) -> None:
    """The benchmark's --client-guard path: LLMFactory.create(..., tool_loop_guard=...) reaches AbstractClient."""
    provider = spec.split(":", 1)[0]
    pytest.importorskip(f"parrot.clients.{provider}")
    if provider not in LLMFactory.list_providers():
        pytest.skip(f"provider {provider!r} entry point is not installed")

    disabled = LLMFactory.create(spec, api_key="test-key", tool_loop_guard=ToolLoopGuardConfig(enabled=False))
    assert disabled._tool_loop_guard_config.enabled is False

    default_client = LLMFactory.create(spec, api_key="test-key")
    assert default_client._tool_loop_guard_config.enabled is True
