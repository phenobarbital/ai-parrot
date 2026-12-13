"""HOTFIX-9c6ba3259c6a-2: BaseBot.invoke() delegates to ask().

``invoke()`` is a thin wrapper over ``self.ask``: it pins
``use_vector_context=False`` / ``return_sources=False``, maps
``response_model`` onto ``structured_output``, binds the caller identity,
routes like ``ask()`` (unless inside ``internal_llm_call()``), emits the
invoke lifecycle events and persists structured turns through the shared
output pipeline.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional
from unittest.mock import AsyncMock

import pytest
from pydantic import BaseModel

from parrot.bots.base import BaseBot
from parrot.bots.internal_call import internal_llm_call
from parrot.clients.base import AbstractClient
from parrot.core.events.lifecycle.events import AfterInvokeEvent, BeforeInvokeEvent, InvokeFailedEvent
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
    bot = BaseBot(name="invoke-probe", llm=client, memory_type="memory", injection_detection=False, model="stub")
    bot.llm = client
    bot.configure_conversation_memory()
    return bot, client


def _routed(**kwargs: Any) -> RoutedContext:
    """A RoutedContext carrying a decision and a trace by default."""
    kwargs.setdefault("decision", RoutingDecision(routing_type=RoutingType.GRAPH_PAGEINDEX))
    kwargs.setdefault("trace", RoutingTrace())
    return RoutedContext(**kwargs)


def _record(bot: Any) -> list:
    """Subscribe a recorder to the invoke events of ``bot``; returns the live list."""
    events: list = []

    async def _capture(event: Any) -> None:
        events.append(event)

    for cls in (BeforeInvokeEvent, AfterInvokeEvent, InvokeFailedEvent):
        bot.events.subscribe(cls, _capture)
    return events


@pytest.mark.asyncio
async def test_invoke_delegates_once_with_lean_defaults() -> None:
    """AC-1/AC-2: ask is awaited once, its result returned unchanged, defaults pinned."""
    bot, _ = _bot()
    sentinel = object()
    bot.ask = AsyncMock(return_value=sentinel)

    result = await bot.invoke("q", session_id="s", user_id="u")

    assert result is sentinel
    bot.ask.assert_awaited_once()
    args, kwargs = bot.ask.await_args
    assert args == ("q",)
    assert kwargs["session_id"] == "s"
    assert kwargs["user_id"] == "u"
    assert kwargs["use_conversation_history"] is True
    assert kwargs["use_vector_context"] is False
    assert kwargs["return_sources"] is False
    assert kwargs["permission_context"] is None
    assert "structured_output" not in kwargs


@pytest.mark.asyncio
async def test_invoke_caller_overrides_defaults() -> None:
    """AC-2: the caller's use_vector_context / return_sources win over the pins."""
    bot, _ = _bot()
    bot.ask = AsyncMock(return_value=object())

    await bot.invoke("q", use_vector_context=True, return_sources=True)

    _, kwargs = bot.ask.await_args
    assert kwargs["use_vector_context"] is True
    assert kwargs["return_sources"] is True


@pytest.mark.asyncio
async def test_invoke_maps_response_model() -> None:
    """AC-3: response_model reaches ask as structured_output."""

    class M(BaseModel):
        answer: str

    bot, _ = _bot()
    bot.ask = AsyncMock(return_value=object())

    await bot.invoke("q", response_model=M)

    _, kwargs = bot.ask.await_args
    assert kwargs["structured_output"] is M


@pytest.mark.asyncio
async def test_invoke_explicit_structured_output_wins() -> None:
    """AC-3: an explicit structured_output= keyword beats response_model."""

    class M(BaseModel):
        answer: str

    class N(BaseModel):
        other: str

    bot, _ = _bot()
    bot.ask = AsyncMock(return_value=object())

    await bot.invoke("q", response_model=M, structured_output=N)

    _, kwargs = bot.ask.await_args
    assert kwargs["structured_output"] is N


@pytest.mark.asyncio
async def test_invoke_binds_and_restores_identity() -> None:
    """AC-4: inside the hook the ambient context is the passed one; restored after."""
    bot, _ = _bot()
    marker = object()
    seen: list[Any] = []

    async def hook(question: str) -> None:
        seen.append(ambient_permission_context())
        return None

    bot._resolve_routed_context = hook
    bind_ambient_permission_context("outer")
    await bot.invoke("q", permission_context=marker, **_KWARGS)
    assert seen == [marker]
    assert ambient_permission_context() == "outer"


@pytest.mark.asyncio
async def test_invoke_uses_routed_context() -> None:
    """AC-5: routed context reaches the system prompt; retrieval never runs; metadata attached."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    bot._build_vector_context = AsyncMock(return_value=("VECTOR-MARKER", {}))
    response = await bot.invoke("q", **_KWARGS)
    bot._build_vector_context.assert_not_awaited()
    assert "ROUTED-MARKER" in client.system_prompts[-1]
    assert "VECTOR-MARKER" not in client.system_prompts[-1]
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
    assert "routing_trace" in response.metadata


@pytest.mark.asyncio
async def test_invoke_direct_reply_skips_llm() -> None:
    """AC-5: a direct reply returns the zero-token intent-router message, no LLM call."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(direct_reply="Which one?"))
    response = await bot.invoke("q", **_KWARGS)
    assert client.system_prompts == []
    assert response.provider == "intent-router"
    assert response.usage.total_tokens == 0
    assert response.output == "Which one?"
    assert response.metadata["routing_decision"]["routing_type"] == RoutingType.GRAPH_PAGEINDEX
    assert "routing_trace" in response.metadata


@pytest.mark.asyncio
async def test_invoke_inside_internal_guard_never_routes() -> None:
    """AC-6: inside internal_llm_call() the routing hook is never awaited."""
    bot, client = _bot()
    bot._resolve_routed_context = AsyncMock(return_value=_routed(context="ROUTED-MARKER"))
    with internal_llm_call():
        response = await bot.invoke("q", **_KWARGS)
    bot._resolve_routed_context.assert_not_awaited()
    assert client.system_prompts  # the LLM was still called
    assert response.output == "ok"
    assert "routing_decision" not in (response.metadata or {})


@pytest.mark.asyncio
async def test_invoke_emits_invoke_events() -> None:
    """AC-7: one BeforeInvokeEvent and one AfterInvokeEvent per invoke() turn."""
    bot, _ = _bot()
    events = _record(bot)
    await bot.invoke("q", **_KWARGS)
    before = [e for e in events if isinstance(e, BeforeInvokeEvent)]
    after = [e for e in events if isinstance(e, AfterInvokeEvent)]
    failed = [e for e in events if isinstance(e, InvokeFailedEvent)]
    assert len(before) == 1
    assert len(after) == 1
    assert failed == []


@pytest.mark.asyncio
async def test_invoke_failure_emits_failed_event() -> None:
    """AC-7: a failing client emits exactly one InvokeFailedEvent."""
    bot, _ = _bot()

    async def boom(prompt: str, **kwargs: Any) -> AIMessage:
        raise RuntimeError("client down")

    bot._llm.ask = boom
    events = _record(bot)
    with pytest.raises(RuntimeError, match="client down"):
        await bot.invoke("q", **_KWARGS)
    failed = [e for e in events if isinstance(e, InvokeFailedEvent)]
    assert len(failed) == 1
    assert [e for e in events if isinstance(e, AfterInvokeEvent)] == []


@pytest.mark.asyncio
async def test_invoke_structured_turn_is_persisted() -> None:
    """AC-8: a response_model turn passes the output pipeline and is persisted."""

    class M(BaseModel):
        answer: str

    bot, client = _bot()

    async def structured(prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        return AIMessage(
            input=prompt,
            output=M(answer="structured"),
            response="structured answer",
            model="stub",
            provider="stub",
            usage=CompletionUsage(),
            turn_id=str(uuid.uuid4()),
        )

    client.ask = structured
    response = await bot.invoke("q", user_id="u", session_id="s", response_model=M, use_tools=False)
    assert isinstance(response.output, M)
    history = await bot.conversation_memory.get_history("u", "s", chatbot_id=bot.memory_key_id)
    assert history is not None
    assert len(history.turns) == 1
