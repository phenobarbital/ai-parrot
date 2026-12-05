"""FEAT-971 — AfterInvokeEvent / InvokeFailedEvent carry the turn's question, response and turn id.

TASK-6117 adds the helper tests; TASK-6118 (success paths) and TASK-6119 (failure paths) extend this
module with the bot-path tests driven by the ``make_bot`` fixture (tests/unit/bots/conftest.py:318).
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from navigator_eventbus.lifecycle.registry import EventRegistry
from navigator_eventbus.lifecycle.trace import TraceContext
from parrot.bots.base import _TERMINAL_DISPATCHES, _emit_terminal, _invoke_content
from parrot.core.events.lifecycle.events import AfterInvokeEvent
from parrot.models import AIMessage, CompletionUsage

_ASK_KWARGS = {"use_conversation_history": False, "use_tools": False, "use_vector_context": False}


def _msg(**kwargs: Any) -> AIMessage:
    """An AIMessage with the stub defaults the bot fixtures use."""
    base = {"input": "q", "output": "a", "model": "stub", "provider": "stub", "usage": CompletionUsage()}
    base.update(kwargs)
    return AIMessage(**base)


class _Exploding:
    """A message whose attribute reads raise."""

    @property
    def response(self) -> str:
        raise RuntimeError("boom")

    @property
    def output(self) -> str:
        raise RuntimeError("boom")

    @property
    def turn_id(self) -> str:
        raise RuntimeError("boom")


def test_invoke_content_never_raises() -> None:
    """AC6: unreadable attributes yield None; a None message keeps question; text wins over response."""
    assert _invoke_content("q", _Exploding())["response"] is None
    assert _invoke_content("q", _Exploding(), "t") == {"question": "q", "response": None, "turn_id": None}
    assert _invoke_content("q", None) == {"question": "q", "response": None, "turn_id": None}
    assert _invoke_content(None, None) == {"question": None, "response": None, "turn_id": None}
    assert _invoke_content("q", None, "x")["response"] == "x"
    assert _invoke_content("q", _msg(response="wrapper"), "persisted")["response"] == "persisted"
    assert _invoke_content("q", _msg(response="wrapper"))["response"] == "wrapper"
    assert _invoke_content("q", _msg(response=None, output="plain"))["response"] == "plain"

    class _BadStr:
        def __str__(self) -> str:
            raise ValueError("no")

    assert _invoke_content(_BadStr(), None)["question"] is None
    content = _invoke_content("q", _msg(turn_id="t"))
    event = AfterInvokeEvent(trace_context=TraceContext.new_root(), **content)
    assert event.question == "q" and event.turn_id == "t"


def test_invoke_content_structured_output_is_none() -> None:
    """AC21/AC25 (helper half of test_structured_output_never_on_event)."""
    assert _invoke_content("q", _msg(output={"secret": "s3cr3t"}, response=None), "x")["response"] is None
    assert _invoke_content("q", _msg(output={"secret": "s3cr3t"}, response=None))["response"] is None

    class _Frame:
        def to_string(self) -> str:
            return "s3cr3t"

    class _Holder:
        output = _Frame()
        response = None
        turn_id = None

    assert _invoke_content("q", _Holder(), "s3cr3t")["response"] is None
    assert _invoke_content("q", _msg(), "x", has_text=False)["response"] is None
    assert _invoke_content("q", None, "x", has_text=False)["response"] is None


def test_invoke_content_empty_text_is_authoritative() -> None:
    """AC28 (helper half of test_persisted_empty_text_is_authoritative)."""
    assert _invoke_content("q", _msg(response="wrapper"), "")["response"] == ""


@pytest.mark.asyncio
async def test_emit_terminal_completes_dispatch_when_caller_cancelled() -> None:
    """AC26 (helper level): cancelling the caller does not truncate the dispatch."""
    registry = EventRegistry(forward_to_global=False)
    gate = asyncio.Event()
    received: list[Any] = []

    async def blocker(event: Any) -> None:
        await gate.wait()

    async def recorder(event: Any) -> None:
        await gate.wait()
        received.append(event)

    registry.subscribe(AfterInvokeEvent, blocker)
    registry.subscribe(AfterInvokeEvent, recorder)
    event = AfterInvokeEvent(trace_context=TraceContext.new_root(), question="q")
    caller = asyncio.ensure_future(_emit_terminal(registry, event))
    await asyncio.sleep(0.05)
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    assert received == []
    assert len(_TERMINAL_DISPATCHES) == 1
    gate.set()
    await asyncio.gather(*list(_TERMINAL_DISPATCHES))
    assert received == [event]
    await asyncio.sleep(0)
    assert not _TERMINAL_DISPATCHES
