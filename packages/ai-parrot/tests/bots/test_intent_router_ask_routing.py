"""FEAT-1003: intent routing on ask()/ask_stream()/invoke() through _resolve_routed_context."""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Optional
from unittest.mock import AsyncMock

import pytest

from parrot.bots.base import BaseBot
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.clients.base import AbstractClient
from parrot.core.events.lifecycle.events import AfterInvokeEvent, BeforeInvokeEvent, InvokeFailedEvent
from parrot.human.events import HitlLifecycleEvent
from parrot.human.ingress import current_hitl_message, hitl_message_scope
from parrot.human.journal import HitlEventJournal
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from parrot.registry.capabilities.models import (
    IntentRouterConfig,
    RoutedContext,
    RoutingDecision,
    RoutingTrace,
    RoutingType,
)
from parrot.registry.capabilities.registry import CapabilityRegistry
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
async def test_invoke_routes() -> None:
    """AC7 (superseded, HOTFIX-9c6ba3259c6a-2): invoke() delegates to ask() and routes once."""
    bot, _ = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    response = await bot.invoke("q", use_conversation_history=False, use_tools=False)
    bot._resolve_routed_context.assert_awaited_once()
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX


@pytest.mark.asyncio
async def test_hitl_journal_reentry_routes_once() -> None:
    """The public accessor exposes one bound journal; every ingress path keeps one scope."""
    bot, _ = _bot()
    journal = _RecordingJournal()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))

    # Unbound bots expose no journal and keep the pre-journal behaviour.
    assert bot.hitl_journal is None
    unbound = await bot.ask("q", **_KWARGS)
    assert unbound.output == "ok"
    assert journal.events == []
    assert current_hitl_message() is None

    bot.bind_hitl_journal(journal)
    assert bot.hitl_journal is journal

    # Normal ingress opens one audit scope, retains the caller identity, routes once.
    bot._resolve_routed_context.reset_mock()
    response = await bot.ask("q", user_id="human:ada", session_id="session-1", **_KWARGS)
    assert bot._resolve_routed_context.await_count == 1
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
    assert len(journal.events) == 1
    receipt = journal.events[0]
    assert receipt.event_name == "hitl.message.received"
    assert receipt.actor_id == "human:ada"
    assert receipt.session_id == "session-1"
    assert receipt.source_agent == bot.name
    assert current_hitl_message() is None

    # Nested ingress reuses the active scope instead of appending a receipt.
    async with hitl_message_scope(
        journal,
        question="Outer trusted ingress",
        source_agent="agent:http",
        user_id="human:grace",
        session_id="session-outer",
    ) as outer:
        bot._resolve_routed_context.reset_mock()
        nested = await bot.ask("nested", user_id="human:mallory", session_id="session-nested", **_KWARGS)
        assert current_hitl_message() is outer
        assert nested.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
        assert bot._resolve_routed_context.await_count == 1
    assert len(journal.events) == 2
    assert current_hitl_message() is None

    # Cancellation restores the scope on the way out.
    cancellation_journal = _RecordingJournal()
    cancellation_bot, _ = _bot()
    cancellation_bot.bind_hitl_journal(cancellation_journal)
    entered = asyncio.Event()
    observed: list[Any] = []

    async def blocking_hook(question: str) -> None:
        observed.append(current_hitl_message())
        entered.set()
        await asyncio.Event().wait()

    cancellation_bot._resolve_routed_context = blocking_hook
    request_task = asyncio.create_task(cancellation_bot.ask("cancel", **_KWARGS))
    await entered.wait()
    request_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request_task
    assert observed[0] is not None
    assert current_hitl_message() is None
    assert len(cancellation_journal.events) == 1

    # Closing a partially consumed stream also releases its scope.
    stream_journal = _RecordingJournal()
    stream_bot, _ = _bot()
    stream_bot.bind_hitl_journal(stream_journal)
    stream = stream_bot.ask_stream("stream", **_KWARGS)
    assert await anext(stream) == "ok"
    assert current_hitl_message() is None
    await stream.aclose()
    assert current_hitl_message() is None
    assert len(stream_journal.events) == 1


class _RouterBot(IntentRouterMixin, BaseBot):
    """BaseBot with the intent-router mixin, for the M3 hook tests."""


def _router_bot(*, active: bool) -> _RouterBot:
    """Build a router bot on the recording client; configure routing when active."""
    client = _RecordingClient()
    bot = _RouterBot(
        name="router-probe",
        llm=client,
        memory_type="memory",
        injection_detection=False,
        model="stub",
    )
    bot.llm = client
    bot.configure_conversation_memory()
    if active:
        bot.configure_router(IntentRouterConfig(), CapabilityRegistry())
    return bot


@pytest.mark.asyncio
async def test_mixin_hook_inactive_returns_none() -> None:
    """AC6: an inactive mixin chains to the base no-op without routing."""
    bot = _router_bot(active=False)
    bot._route = AsyncMock()

    assert await bot._resolve_routed_context("question") is None
    bot._route.assert_not_awaited()


@pytest.mark.asyncio
async def test_mixin_hook_routes_once() -> None:
    """AC1: an active mixin routes once and ask() injects that context without retrieval."""
    bot = _router_bot(active=True)
    decision = RoutingDecision(routing_type=RoutingType.GRAPH_PAGEINDEX)
    trace = RoutingTrace()
    bot._route = AsyncMock(return_value=("CTX", decision, trace))

    routed = await bot._resolve_routed_context("question")
    assert routed == RoutedContext(context="CTX", decision=decision, trace=trace)
    bot._route.assert_awaited_once_with("question")

    bot._route.reset_mock()
    bot._build_vector_context = AsyncMock(return_value=("VECTOR", {}))
    response = await bot.ask("question", **_KWARGS)
    bot._route.assert_awaited_once_with("question")
    bot._build_vector_context.assert_not_awaited()
    assert "CTX" in bot.llm.system_prompts[-1]
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX


@pytest.mark.asyncio
async def test_mixin_hook_hitl_direct_reply() -> None:
    """AC3: a HITL decision becomes the mixin's clarifying direct reply."""
    bot = _router_bot(active=True)
    decision = RoutingDecision(routing_type=RoutingType.HITL)
    trace = RoutingTrace()
    bot._route = AsyncMock(return_value=(None, decision, trace))

    routed = await bot._resolve_routed_context("ambiguous question")

    assert routed.direct_reply == bot._build_hitl_question("ambiguous question", decision.candidates)
    assert routed.decision is decision
    assert routed.trace is trace
    bot._route.assert_awaited_once_with("ambiguous question")


@pytest.mark.asyncio
async def test_conversation_routes_once() -> None:
    """AC8: the existing conversation() override still routes exactly once."""
    bot = _router_bot(active=True)
    decision = RoutingDecision(routing_type=RoutingType.GRAPH_PAGEINDEX)
    bot._route = AsyncMock(return_value=("CTX", decision, RoutingTrace()))

    await bot.conversation("question", **_KWARGS)

    bot._route.assert_awaited_once_with("question")


def test_configure_router_warns_on_legacy_prompt(caplog: pytest.LogCaptureFixture) -> None:
    """AC9: configuration warns once for a context-less legacy prompt, but not with a builder."""
    bot = _router_bot(active=False)
    bot.system_prompt_template = "Legacy prompt without a routed-context slot."

    with caplog.at_level(logging.WARNING):
        bot.configure_router(IntentRouterConfig(), CapabilityRegistry())

    warnings = [record for record in caplog.records if "routed context will not reach the LLM" in record.message]
    assert len(warnings) == 1
    assert "router-probe" in warnings[0].message

    caplog.clear()
    bot._prompt_builder = object()
    with caplog.at_level(logging.WARNING):
        bot.configure_router(IntentRouterConfig(), CapabilityRegistry())
    assert not [record for record in caplog.records if "routed context will not reach the LLM" in record.message]


@pytest.mark.asyncio
async def test_router_llm_hook_preserves_default_behavior(caplog: pytest.LogCaptureFixture) -> None:
    """AC44: the default hook calls invoke once; absent invoke, timeout and parsing are unchanged."""
    # (1) Default hook delegates to self.invoke(prompt) once and parses the response
    bot = _router_bot(active=True)
    reply = AIMessage(
        input="q",
        output='{"routing_type": "free_llm", "confidence": 0.9}',
        model="stub",
        provider="stub",
        usage=CompletionUsage(),
        turn_id=str(uuid.uuid4()),
    )
    bot.invoke = AsyncMock(return_value=reply)

    decision = await bot._llm_route("q", [RoutingType.FREE_LLM], [])

    assert decision is not None
    assert decision.routing_type == RoutingType.FREE_LLM
    assert decision.confidence == pytest.approx(0.9)
    assert bot.invoke.await_count == 1
    (sent_prompt,), sent_kwargs = bot.invoke.await_args
    assert "User query: q" in sent_prompt
    assert "free_llm" in sent_prompt
    assert sent_kwargs == {}

    # (2) Absent invoke returns None without invoking or failing
    class _NoInvokeBot(IntentRouterMixin):
        def __init__(self) -> None:
            self.logger = logging.getLogger("test.no_invoke")
            self.configure_router(IntentRouterConfig(), CapabilityRegistry())

    no_invoke_bot = _NoInvokeBot()
    assert await no_invoke_bot._llm_route("q", [RoutingType.FREE_LLM], []) is None
    assert await no_invoke_bot._invoke_router_llm("q") is None

    # (3) Slow invoke past strategy_timeout_s returns None and logs a warning
    slow_bot = _router_bot(active=False)
    slow_bot.configure_router(IntentRouterConfig(strategy_timeout_s=0.05), CapabilityRegistry())

    async def _slow_invoke(prompt: str) -> Any:
        await asyncio.sleep(0.5)
        return reply

    slow_bot.invoke = _slow_invoke
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        timed_out = await slow_bot._llm_route("q", [RoutingType.FREE_LLM], [])

    assert timed_out is None
    assert any("timed out" in record.message for record in caplog.records)
