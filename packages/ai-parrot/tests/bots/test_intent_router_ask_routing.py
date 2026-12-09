"""FEAT-1003: intent routing on ask()/ask_stream() through _resolve_routed_context."""

from __future__ import annotations

import uuid
from typing import Any, Optional
from unittest.mock import AsyncMock

import pytest

from parrot.bots.base import BaseBot
from parrot.clients.base import AbstractClient
from parrot.core.events.lifecycle.events import AfterInvokeEvent, BeforeInvokeEvent, InvokeFailedEvent
from parrot.human.events import HitlLifecycleEvent
from parrot.human.journal import HitlEventJournal
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from parrot.registry.capabilities.models import RoutedContext, RoutingDecision, RoutingTrace, RoutingType
from parrot.tools.ambient_context import ambient_permission_context, bind_ambient_permission_context

_KWARGS = {"use_conversation_history": False, "use_tools": False}


class _RecordingClient(AbstractClient):
    """Offline client that records every system prompt it receives."""

    client_type = "stub"
    supported_models = ["stub"]

    def __init__(self, reply: str = "ok", **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self.reply = reply
        self.system_prompts: list[str] = []

    async def get_client(self) -> "_RecordingClient":
        return self

    async def _ensure_client(self) -> "_RecordingClient":
        return self

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        self.system_prompts.append(str(kwargs.get("system_prompt") or ""))
        return AIMessage(
            input=prompt,
            output=self.reply,
            model="stub",
            provider="stub",
            usage=CompletionUsage(),
            turn_id=str(uuid.uuid4()),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any):
        self.system_prompts.append(str(kwargs.get("system_prompt") or ""))
        yield self.reply

    async def resume(self, session_id: str, user_input: str, state: dict) -> Any:
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        raise NotImplementedError


def _bot() -> tuple[BaseBot, _RecordingClient]:
    """A BaseBot with the recording client and in-memory conversation memory."""
    client = _RecordingClient()
    bot = BaseBot(name="routing-probe", llm=client, memory_type="memory", injection_detection=False, model="stub")
    bot.llm = client
    bot.configure_conversation_memory()
    return bot, client


def _routed(**kwargs: Any) -> RoutedContext:
    """A RoutedContext carrying a decision and a trace by default."""
    kwargs.setdefault("decision", RoutingDecision(routing_type=RoutingType.GRAPH_PAGEINDEX))
    kwargs.setdefault("trace", RoutingTrace())
    return RoutedContext(**kwargs)


class _RecordingJournal(HitlEventJournal):
    """Journal double that records appends without requiring Redis."""

    def __init__(self) -> None:
        self.events: list[HitlLifecycleEvent] = []

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        stored = event.model_copy(update={"sequence": len(self.events) + 1})
        self.events.append(stored)
        return stored


def _record(bot: Any) -> list:
    """Subscribe a recorder to the invoke events of ``bot``; returns the live list."""
    events: list = []

    async def _capture(event: Any) -> None:
        events.append(event)

    for cls in (BeforeInvokeEvent, AfterInvokeEvent, InvokeFailedEvent):
        bot.events.subscribe(cls, _capture)
    return events


def test_routed_context_rejects_both_payloads() -> None:
    with pytest.raises(ValueError):
        RoutedContext(context="x", direct_reply="y")


@pytest.mark.asyncio
async def test_ask_uses_routed_context() -> None:
    """AC1/AC2: routed context reaches the system prompt; retrieval never runs; metadata attached."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    bot._build_vector_context = AsyncMock(return_value=("VECTOR-MARKER", {}))
    response = await bot.ask("q", **_KWARGS)
    bot._build_vector_context.assert_not_awaited()
    assert "ROUTED-MARKER" in client.system_prompts[-1]
    assert "VECTOR-MARKER" not in client.system_prompts[-1]
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
    assert "routing_trace" in response.metadata


@pytest.mark.asyncio
async def test_ask_stream_uses_routed_context() -> None:
    """AC2: the streamed turn routes; the final AIMessage carries the routing metadata."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    bot._build_vector_context = AsyncMock(return_value=("VECTOR-MARKER", {}))
    final = None
    async for item in bot.ask_stream("q", **_KWARGS):
        final = item
    bot._build_vector_context.assert_not_awaited()
    assert "ROUTED-MARKER" in client.system_prompts[-1]
    assert isinstance(final, AIMessage)
    assert final.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
    assert "routing_trace" in final.metadata


@pytest.mark.asyncio
async def test_ask_direct_reply_skips_llm() -> None:
    """AC3: a HITL direct reply returns a zero-token intent-router AIMessage, no LLM call, no invoke event."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(direct_reply="Which one?"))
    events = _record(bot)
    response = await bot.ask("q", **_KWARGS)
    assert client.system_prompts == []
    assert response.provider == "intent-router"
    assert response.usage.total_tokens == 0
    assert response.output == "Which one?"
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
    assert "routing_trace" in response.metadata
    assert events == []


@pytest.mark.asyncio
async def test_ask_stream_direct_reply_skips_llm() -> None:
    """AC3: the stream yields the text, then the intent-router AIMessage, then returns."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(direct_reply="Which one?"))
    events = _record(bot)
    items = [item async for item in bot.ask_stream("q", **_KWARGS)]
    assert client.system_prompts == []
    assert items[0] == "Which one?"
    assert isinstance(items[1], AIMessage)
    assert items[1].provider == "intent-router"
    assert items[1].usage.total_tokens == 0
    assert items[1].metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
    assert len(items) == 2
    assert events == []


@pytest.mark.asyncio
async def test_blocked_input_never_routes() -> None:
    """AC4: an input blocked by the input guardrail never calls the hook."""
    bot, _ = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))

    class _Blocked:
        blocked = True
        content = ""
        flag_reports: dict = {}

    async def blocked(*args: Any, **kwargs: Any) -> Any:
        return _Blocked()

    bot._run_input_pipeline = blocked
    response = await bot.ask("q", **_KWARGS)
    assert "security concerns" in response.output
    bot._resolve_routed_context.assert_not_awaited()


@pytest.mark.asyncio
async def test_identity_bound_before_routing() -> None:
    """AC5: inside the hook the ambient context is the passed one; the outer binding is restored after."""
    bot, _ = _bot()
    marker = object()
    seen: list[Any] = []

    async def hook(question: str) -> None:
        seen.append(ambient_permission_context())
        return None

    bot._resolve_routed_context = hook
    bind_ambient_permission_context("outer")
    await bot.ask("q", permission_context=marker, **_KWARGS)
    assert seen == [marker]
    assert ambient_permission_context() == "outer"


@pytest.mark.asyncio
async def test_hook_default_is_noop() -> None:
    """AC6: the default hook returns None and the turn behaves as before."""
    bot, client = _bot()
    assert await bot._resolve_routed_context("q") is None
    response = await bot.ask("q", **_KWARGS)
    assert response.output == "ok"
    assert "routing_decision" not in (response.metadata or {})
    assert client.system_prompts  # the LLM was called


@pytest.mark.asyncio
async def test_invoke_never_routes() -> None:
    """AC7: invoke() never calls _resolve_routed_context."""
    bot, _ = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))

    async def invoke_client(prompt: str, **kwargs: Any) -> AIMessage:
        return AIMessage(
            input=prompt, output="ok", model="stub", provider="stub", usage=CompletionUsage(), turn_id=str(uuid.uuid4())
        )

    bot._llm.invoke = invoke_client
    await bot.invoke("q", use_conversation_history=False)
    bot._resolve_routed_context.assert_not_awaited()


@pytest.mark.asyncio
async def test_hitl_journal_reentry_routes_once() -> None:
    """Spec §7: with a journal bound, ask() re-enters BaseBot.ask and the hook runs exactly once."""
    bot, _ = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    bot.bind_hitl_journal(_RecordingJournal())
    response = await bot.ask("q", **_KWARGS)
    assert bot._resolve_routed_context.await_count == 1
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
