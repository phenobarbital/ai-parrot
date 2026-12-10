"""HOTFIX-9c6ba3259c6a-1: internal-LLM-call guard for ask()/ask_stream().

The intent router's LLM fallbacks and the store router's LLM ranking call
``self.invoke()`` while a turn is being prepared. Once ``invoke()`` delegates
to ``ask()``, those internal calls must skip output-mode resolution and
intent routing or they recurse. ``parrot.bots.internal_call`` marks them.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.bots.base import BaseBot
from parrot.bots.internal_call import in_internal_llm_call, internal_llm_call
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.clients.base import AbstractClient
from parrot.models import AIMessage
from parrot.models.outputs import OutputMode
from parrot.models.responses import CompletionUsage
from parrot.registry.capabilities.models import (
    IntentRouterConfig,
    RoutedContext,
    RoutingDecision,
    RoutingTrace,
    RoutingType,
)
from parrot.registry.capabilities.registry import CapabilityRegistry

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
    bot = BaseBot(name="guard-probe", llm=client, memory_type="memory", injection_detection=False, model="stub")
    bot.llm = client
    bot.configure_conversation_memory()
    return bot, client


def _routed(**kwargs: Any) -> RoutedContext:
    """A RoutedContext carrying a decision and a trace by default."""
    kwargs.setdefault("decision", RoutingDecision(routing_type=RoutingType.GRAPH_PAGEINDEX))
    kwargs.setdefault("trace", RoutingTrace())
    return RoutedContext(**kwargs)


# ── AC-1: the guard itself ────────────────────────────────────────────────────


def test_guard_default_and_scope() -> None:
    """AC-1: False by default, True inside the block, False again after it."""
    assert in_internal_llm_call() is False
    with internal_llm_call():
        assert in_internal_llm_call() is True
    assert in_internal_llm_call() is False


def test_guard_resets_on_error() -> None:
    """AC-1: the flag resets even when the guarded block raises."""
    assert in_internal_llm_call() is False
    with pytest.raises(RuntimeError, match="boom"):
        with internal_llm_call():
            assert in_internal_llm_call() is True
            raise RuntimeError("boom")
    assert in_internal_llm_call() is False


def test_guard_nests() -> None:
    """AC-1: nested blocks stay True; the inner exit restores the outer True."""
    assert in_internal_llm_call() is False
    with internal_llm_call():
        assert in_internal_llm_call() is True
        with internal_llm_call():
            assert in_internal_llm_call() is True
        assert in_internal_llm_call() is True
    assert in_internal_llm_call() is False


# ── AC-2/AC-3: ask()/ask_stream() honour the guard ────────────────────────────


@pytest.mark.asyncio
async def test_ask_inside_guard_skips_routing_and_output_mode() -> None:
    """AC-2: inside the guard ask() awaits neither hook; the LLM still runs."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    bot._resolve_output_mode = AsyncMock(return_value=OutputMode.TERMINAL)
    with internal_llm_call():
        response = await bot.ask("q", **_KWARGS)
    bot._resolve_routed_context.assert_not_awaited()
    bot._resolve_output_mode.assert_not_awaited()
    assert client.system_prompts  # the LLM was still called
    assert response.output == "ok"
    assert "routing_decision" not in (response.metadata or {})


@pytest.mark.asyncio
async def test_ask_stream_inside_guard_skips_routing_and_output_mode() -> None:
    """AC-3: same as AC-2 for ask_stream()."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    bot._resolve_output_mode = AsyncMock(return_value=OutputMode.TERMINAL)
    final = None
    with internal_llm_call():
        async for item in bot.ask_stream("q", **_KWARGS):
            final = item
    bot._resolve_routed_context.assert_not_awaited()
    bot._resolve_output_mode.assert_not_awaited()
    assert client.system_prompts  # the LLM was still called
    assert isinstance(final, AIMessage)
    assert "routing_decision" not in (final.metadata or {})


@pytest.mark.asyncio
async def test_ask_inside_guard_ignores_agent_default_output_mode() -> None:
    """AC-4: an agent default mode is not applied inside the guard."""
    bot, client = _bot()
    bot.default_output_mode = OutputMode.TEXT
    bot._apply_default_output_mode = MagicMock(return_value=OutputMode.TEXT)
    with internal_llm_call():
        response = await bot.ask("q", **_KWARGS)
    bot._apply_default_output_mode.assert_not_called()
    assert client.system_prompts  # the LLM was still called
    assert response.output == "ok"


@pytest.mark.asyncio
async def test_internal_call_keeps_the_outer_trace_context() -> None:
    """A nested internal invoke() leaves the outer turn's trace context in place."""
    bot, _ = _bot()
    outer = object()
    bot._current_trace_context = outer
    with internal_llm_call():
        await bot.invoke("q", **_KWARGS)
    assert bot._current_trace_context is outer


@pytest.mark.asyncio
async def test_ask_outside_guard_still_routes() -> None:
    """AC-5: outside the guard ask() awaits _resolve_routed_context once."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    response = await bot.ask("q", **_KWARGS)
    bot._resolve_routed_context.assert_awaited_once()
    assert "ROUTED-MARKER" in client.system_prompts[-1]
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX


# ── AC-6: the router's internal calls enter the guard ─────────────────────────


class _RouterHost(IntentRouterMixin):
    """Smallest IntentRouterMixin host: no bot, just the attributes the LLM paths read."""

    def __init__(self) -> None:
        self._router_active = True
        self._router_config = IntentRouterConfig()
        self._capability_registry = CapabilityRegistry()


@pytest.mark.asyncio
async def test_router_internal_calls_enter_the_guard() -> None:
    """AC-6: _llm_route and _llm_disambiguate_output_mode invoke under the guard."""
    host = _RouterHost()
    seen: list[bool] = []

    async def invoke(prompt: str) -> str:
        seen.append(in_internal_llm_call())
        return '{"routing_type": "free_llm", "confidence": 0.9, "reasoning": "stub", "cascades": []}'

    host.invoke = invoke
    decision = await host._llm_route("q", [RoutingType.FREE_LLM], [])
    assert seen == [True]
    assert decision is not None
    assert decision.routing_type == RoutingType.FREE_LLM
    assert in_internal_llm_call() is False

    seen.clear()

    async def mode_invoke(prompt: str) -> str:
        seen.append(in_internal_llm_call())
        return '{"output_mode": "terminal"}'

    host.invoke = mode_invoke
    choice = await host._llm_disambiguate_output_mode("q", ["terminal", "json"])
    assert seen == [True]
    assert choice == "terminal"
    assert in_internal_llm_call() is False
