"""FEAT-970 M2 — ask_stream fills AIMessage.data from the last successful tool result."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from parrot.bots.base import BaseBot
from parrot.clients.base import AbstractClient
from parrot.memory import InMemoryConversation
from parrot.memory.compaction.models import ContextBudget
from parrot.models import AIMessage
from parrot.models.basic import ToolCall
from parrot.models.responses import CompletionUsage


def _call(name: str, result: Any = None, error: Optional[str] = None) -> ToolCall:
    return ToolCall(id=name, name=name, arguments={}, result=result, error=error)


class _Client(AbstractClient):
    """Offline stub whose final streamed AIMessage carries the configured tool calls."""

    client_type = "recording"
    supported_models = ["stub"]

    def __init__(self, tool_calls: List[ToolCall], data: Any = None, **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self._tool_calls = tool_calls
        self._data = data

    async def get_client(self) -> "_Client":
        return self

    async def _ensure_client(self) -> "_Client":
        return self

    def _response(self, prompt: str) -> AIMessage:
        return AIMessage(
            input=prompt, output="reply", model="stub", provider="stub",
            usage=CompletionUsage(), turn_id=str(uuid.uuid4()),
            tool_calls=list(self._tool_calls), data=self._data,
        )

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        return self._response(prompt)

    async def ask_stream(self, prompt: str, **kwargs: Any):
        yield "partial text "
        yield self._response(prompt)

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]):
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any):
        raise NotImplementedError


async def _final_message(
    tool_calls: List[ToolCall], *, data: Any = None, return_sources: bool = True
) -> AIMessage:
    bot = BaseBot(
        name="stream-data-probe",
        llm=_Client(tool_calls, data=data),
        memory_type="memory",
        injection_detection=False,
        context_budget=ContextBudget(window=50_000),
    )
    await bot.configure()
    bot.conversation_memory = InMemoryConversation()
    final: Optional[AIMessage] = None
    async for item in bot.ask_stream(
        "q", user_id="u", session_id="s", use_vector_context=False, return_sources=return_sources
    ):
        if isinstance(item, AIMessage):
            final = item
    assert final is not None
    return final


async def test_ask_stream_fills_data_from_last_tool_result() -> None:
    """Two successful tool calls, data=None -> data is the sanitized result of the last one (AC7)."""
    final = await _final_message([_call("a", {"n": 1}), _call("b", {"n": 2})])
    assert final.data == {"n": 2}


async def test_ask_stream_keeps_existing_data() -> None:
    """data already set -> unchanged (AC8)."""
    final = await _final_message([_call("a", {"n": 1})], data={"own": True})
    assert final.data == {"own": True}


async def test_ask_stream_no_fill_without_return_sources() -> None:
    """return_sources=False -> data stays None (AC9)."""
    final = await _final_message([_call("a", {"n": 1})], return_sources=False)
    assert final.data is None


async def test_ask_stream_no_fill_without_tool_calls() -> None:
    """No tool call -> data stays None (AC9)."""
    final = await _final_message([])
    assert final.data is None


async def test_ask_stream_skips_failed_tool_calls() -> None:
    """Last call has error -> previous successful call's result is used (AC7)."""
    final = await _final_message([_call("a", {"n": 1}), _call("b", {"n": 2}, error="boom")])
    assert final.data == {"n": 1}
