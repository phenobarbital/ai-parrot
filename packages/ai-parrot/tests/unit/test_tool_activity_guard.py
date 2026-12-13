"""Unit tests for the <tool-activity> anti-mimicry guard and stream turn_id forwarding."""

from __future__ import annotations

from typing import Any, List

import pytest

from parrot.bots.base import BaseBot
from parrot.bots.data import PandasAgent
from parrot.bots.prompts.segments import CacheableSegment
from parrot.memory import HistoryMessage, InMemoryConversation
from parrot.models.responses import AIMessage, CompletionUsage


class _RecordingStreamClient:
    """Offline async client capturing prompt, system_prompt, and kwargs."""

    def __init__(self) -> None:
        self.calls: List[dict[str, Any]] = []

    async def __aenter__(self) -> "_RecordingStreamClient":
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        self.calls.append({"method": "ask", "prompt": prompt, **kwargs})
        return AIMessage(
            input=prompt,
            output="ok",
            response="ok",
            model="stub",
            provider="stub",
            usage=CompletionUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any):
        self.calls.append({"method": "ask_stream", "prompt": prompt, **kwargs})
        yield "ok"
        yield AIMessage(
            input=prompt,
            output="ok",
            response="ok",
            model="stub",
            provider="stub",
            turn_id=kwargs.get("turn_id"),
            usage=CompletionUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )


def _flatten_prompt(system_prompt: Any) -> str:
    if isinstance(system_prompt, list):
        return "\n".join(seg.text if isinstance(seg, CacheableSegment) else str(seg) for seg in system_prompt)
    return str(system_prompt or "")


@pytest.mark.asyncio
async def test_tool_activity_guard_injected_when_history_contains_tool_activity() -> None:
    """BaseBot.ask, BaseBot.ask_stream, and PandasAgent.ask add the guard only when history has <tool-activity>."""
    history_with_activity = [
        HistoryMessage(role="user", content="prev question"),
        HistoryMessage(
            role="assistant",
            content="Previous answer.\n\n<tool-activity>\n- python_repl_pandas ok 0.0s\n</tool-activity>",
        ),
    ]
    clean_history = [
        HistoryMessage(role="user", content="prev question"),
        HistoryMessage(role="assistant", content="Plain previous answer."),
    ]

    # 1. BaseBot.ask() and BaseBot.ask_stream()
    client = _RecordingStreamClient()
    bot = BaseBot(name="guard-probe", llm="google:gemini-3.6-flash", injection_detection=False)
    bot._llm = client
    bot.conversation_memory = InMemoryConversation()

    async def render_with_activity(_hist: Any):
        return history_with_activity, None

    async def render_clean(_hist: Any):
        return clean_history, None

    bot.render_context_history = render_with_activity
    await bot.ask("amount of payroll", user_id="u1", session_id="s1")
    assert "NEVER write `<tool-activity>`" in _flatten_prompt(client.calls[-1]["system_prompt"])

    streamed = [
        item
        async for item in bot.ask_stream(
            "amount of payroll",
            user_id="u1",
            session_id="s1",
            turn_id="client-turn-123",
        )
    ]
    assert "NEVER write `<tool-activity>`" in _flatten_prompt(client.calls[-1]["system_prompt"])
    assert client.calls[-1]["turn_id"] == "client-turn-123"
    assert isinstance(streamed[-1], AIMessage)
    assert streamed[-1].turn_id == "client-turn-123"

    bot.render_context_history = render_clean
    await bot.ask("amount of payroll", user_id="u1", session_id="s1")
    assert "NEVER write `<tool-activity>`" not in _flatten_prompt(client.calls[-1]["system_prompt"])

    # 2. PandasAgent.ask() with prompt_caching=True (CacheableSegment list)
    pandas_client = _RecordingStreamClient()
    agent = PandasAgent(
        name="guard-pandas-probe",
        llm="google:gemini-3.6-flash",
        injection_detection=False,
        prompt_caching=True,
    )
    agent._llm = pandas_client
    agent.conversation_memory = InMemoryConversation()
    agent.render_context_history = render_with_activity

    await agent.ask(
        "amount of payroll",
        user_id="u1",
        session_id="s1",
        use_tools=False,
        return_structured=False,
    )
    sys_prompt = pandas_client.calls[-1]["system_prompt"]
    assert isinstance(sys_prompt, list)
    assert "NEVER write `<tool-activity>`" in _flatten_prompt(sys_prompt)
