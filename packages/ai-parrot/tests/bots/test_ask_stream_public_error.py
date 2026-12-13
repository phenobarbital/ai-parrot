"""FEAT-973 M6 — BaseBot.ask_stream lets a PublicAgentError out of the model stream."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pytest

from parrot.auth.credentials import CredentialRequired
from parrot.auth.exceptions import AuthorizationRequired
from parrot.bots.base import BaseBot
from parrot.clients.base import AbstractClient
from parrot.core.events.lifecycle.events import InvokeFailedEvent
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.exceptions import PublicAgentError, typed_reply_errors
from parrot.memory import InMemoryConversation
from parrot.memory.hydration import HydrationUnavailableError, SessionDeletedError
from parrot.models import AIMessage


class _RaisingStreamClient(AbstractClient):
    """Offline client: ask_stream yields "par", "tial", then raises ``self.error``."""

    client_type = "stub"
    supported_models = ["stub"]

    def __init__(self, error: BaseException, **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self.error = error

    async def get_client(self) -> "_RaisingStreamClient":
        return self

    async def _ensure_client(self) -> "_RaisingStreamClient":
        return self

    async def ask_stream(self, prompt: str, **kwargs: Any):
        yield "par"
        yield "tial"
        raise self.error

    async def ask(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def resume(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def invoke(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError


class _SpyMemory(InMemoryConversation):
    """Records add_turn calls (pattern: tests/unit/bots/test_entry_points_budget.py)."""

    def __init__(self) -> None:
        super().__init__()
        self.add_turn_calls: List[Dict[str, Any]] = []

    async def add_turn(self, user_id, session_id, turn, chatbot_id=None, *, compaction=None):
        self.add_turn_calls.append({"turn": turn, "compaction": compaction})
        await super().add_turn(user_id, session_id, turn, chatbot_id=chatbot_id, compaction=compaction)


async def _make_bot(client: AbstractClient, memory: Optional[InMemoryConversation] = None) -> BaseBot:
    bot = BaseBot(name="public-error-probe", llm=client, memory_type="memory", injection_detection=False)
    await bot.configure()
    bot.conversation_memory = memory if memory is not None else InMemoryConversation()
    bot._register_recovery_tool()
    return bot


async def test_ask_stream_public_error_propagates():
    err = PublicAgentError("Quota exhausted", code="quota_exhausted", status=429)
    bot = await _make_bot(_RaisingStreamClient(err))
    emitted: List[Any] = []
    real_emit = bot.events.emit

    async def _spy(event, *a, **kw):
        emitted.append(event)
        return await real_emit(event, *a, **kw)

    bot.events.emit = _spy
    items: List[Any] = []
    with pytest.raises(PublicAgentError) as info:
        async for item in bot.ask_stream("q", user_id="u", session_id="s"):
            items.append(item)
    assert info.value is err
    assert items == ["par", "tial"]
    assert not any(isinstance(i, AIMessage) for i in items)
    assert sum(isinstance(e, InvokeFailedEvent) for e in emitted) == 1


async def test_ask_stream_public_error_saves_partial_turn():
    mem = _SpyMemory()
    err = PublicAgentError("Quota exhausted", code="quota_exhausted")
    bot = await _make_bot(_RaisingStreamClient(err), mem)
    with pytest.raises(PublicAgentError):
        async for _ in bot.ask_stream("q", user_id="u", session_id="s"):
            pass
    assert len(mem.add_turn_calls) == 1
    turn = mem.add_turn_calls[0]["turn"]
    assert turn.assistant_response == "partial"
    assert turn.error == "Quota exhausted"


def _typed_instances() -> List[BaseException]:
    return [
        SessionDeletedError("x"),
        HydrationUnavailableError("x"),
        AuthorizationRequired("tool", "msg"),
        CredentialRequired("prov", "http://u", "oauth"),
        HumanInteractionInterrupt("prompt"),
    ]


def test_typed_instances_cover_typed_reply_errors():
    assert {type(i) for i in _typed_instances()} == set(typed_reply_errors())


@pytest.mark.parametrize("index", range(5))
async def test_ask_stream_typed_error_wrapping_public_keeps_fallback(index):
    typed = _typed_instances()[index]
    typed.__cause__ = PublicAgentError("p", code="c")
    bot = await _make_bot(_RaisingStreamClient(typed))
    items = [item async for item in bot.ask_stream("q", user_id="u", session_id="s")]
    assert isinstance(items[-1], AIMessage)
    assert items[-1].finish_reason == "error"


async def test_ask_stream_ordinary_error_fallback_unchanged():
    bot = await _make_bot(_RaisingStreamClient(RuntimeError("stream died")))
    items = [item async for item in bot.ask_stream("q", user_id="u", session_id="s")]
    assert isinstance(items[-1], AIMessage)
    assert items[-1].finish_reason == "error"
