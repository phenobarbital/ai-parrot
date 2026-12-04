"""A Telegram user's ToolManager never reaches other callers of the singleton agent (issue:517dcf1af2aa).

A model-switching secondary client follows the user's ToolManager only inside the message (issue:914860494830).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

pytest.importorskip("aiogram")

from parrot.bots.data import PandasAgent  # noqa: E402
from parrot.bots.mixins import ModelSwitchingMixin  # noqa: E402
from parrot.clients.base import AbstractClient  # noqa: E402
from parrot.integrations.telegram.auth import TelegramUserSession  # noqa: E402
from parrot.integrations.telegram.models import TelegramAgentConfig  # noqa: E402
from parrot.integrations.telegram.wrapper import TelegramAgentWrapper  # noqa: E402
from parrot.tools.decorators import tool  # noqa: E402
from parrot.tools.manager import ToolManager  # noqa: E402


class _Client(AbstractClient):
    """A real client class with the provider calls left out."""


_Client.__abstractmethods__ = frozenset()


@tool
async def user_secret() -> str:
    """Return the user's secret."""
    return "s3cr3t"


def _agent() -> PandasAgent:
    """A shared agent with a real LLM client holding its own ToolManager."""
    agent = PandasAgent(name="shared_agent", generate_eda=False, python_repl_execution_mode="inprocess")
    agent._llm = _Client(tool_manager=agent.tool_manager, use_tools=False)
    agent.enable_tools = False
    return agent


class _SwitchingAgent(ModelSwitchingMixin, PandasAgent):
    """A singleton agent with a model-switching secondary client."""


def _call(agent: PandasAgent, manager: ToolManager, timeout: float = 10) -> Any:
    """One singleton-mode message through a wrapper shell without aiogram resources."""
    wrapper = object.__new__(TelegramAgentWrapper)
    wrapper.config = TelegramAgentConfig(name="finance", chatbot_id="finance", singleton_agent=True)
    wrapper.config.agent_timeout = timeout
    wrapper.agent = agent
    wrapper.logger = MagicMock()
    wrapper._bot_id = "42"
    wrapper._agent_lock = asyncio.Lock()
    wrapper._resolve_agent_for_request = AsyncMock(return_value=(agent, manager))
    session = TelegramUserSession(telegram_id=99, telegram_username="alice")
    return wrapper._invoke_agent(session, "revenue", memory=SimpleNamespace())


def _user_manager() -> ToolManager:
    """The user's private ToolManager."""
    manager = ToolManager()
    manager.register_tool(user_secret)
    assert manager.list_tools() == ["user_secret"]
    return manager


@pytest.mark.asyncio
async def test_user_tool_manager_is_invisible_outside_the_message() -> None:
    """While the agent answers, a caller outside the message keeps the agent's own tools."""
    agent = _agent()
    shared, client, manager = agent.tool_manager, agent._llm, _user_manager()
    entered, release = asyncio.Event(), asyncio.Event()
    inside: list[tuple[Any, ...]] = []

    async def ask(*_: Any, **__: Any) -> str:
        entered.set()
        await release.wait()
        inside.append((agent.tool_manager, agent.enable_tools, client.tool_manager, client.enable_tools))
        return "done"

    agent.ask = ask
    turn = asyncio.create_task(_call(agent, manager))
    await asyncio.wait_for(entered.wait(), 10)
    try:
        assert agent.tool_manager is shared and client.tool_manager is shared
        assert agent.enable_tools is False and client.enable_tools is False
    finally:
        release.set()

    assert (await asyncio.wait_for(turn, 10))[0] == "done"
    assert inside == [(manager, True, manager, True)]
    assert agent.tool_manager is shared and client.tool_manager is shared
    assert agent.enable_tools is False and client.enable_tools is False


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
async def test_failed_message_leaves_the_shared_agent_alone(failure: type[BaseException]) -> None:
    """Errors and cancellation end the binding."""
    agent = _agent()
    shared, client = agent.tool_manager, agent._llm
    agent.ask = AsyncMock(side_effect=failure("boom"))

    with pytest.raises(failure):
        await _call(agent, _user_manager())

    assert agent.tool_manager is shared and client.tool_manager is shared
    assert agent.enable_tools is False and client.enable_tools is False


@pytest.mark.asyncio
async def test_timed_out_message_leaves_the_shared_agent_alone() -> None:
    """The agent timeout ends the binding too."""
    agent = _agent()
    shared, client = agent.tool_manager, agent._llm

    async def hang(*_: Any, **__: Any) -> None:
        await asyncio.Event().wait()

    agent.ask = hang

    with pytest.raises(asyncio.TimeoutError):
        await _call(agent, _user_manager(), timeout=0.05)

    assert agent.tool_manager is shared and client.tool_manager is shared


@pytest.mark.asyncio
async def test_secondary_client_follows_the_user_tools_only_inside_the_message() -> None:
    """The secondary client runs the user's tools for this message and keeps the agent's own for other callers."""
    agent = _SwitchingAgent(name="shared_agent", generate_eda=False, python_repl_execution_mode="inprocess")
    agent._llm = _Client(tool_manager=agent.tool_manager, use_tools=False)
    secondary = agent._secondary_client = _Client(tool_manager=agent.tool_manager, use_tools=False)
    agent.enable_tools = False
    shared, manager = agent.tool_manager, _user_manager()
    entered, release = asyncio.Event(), asyncio.Event()
    inside: list[Any] = []

    async def ask(*_: Any, **__: Any) -> str:
        entered.set()
        await release.wait()
        inside.append(secondary.tool_manager)
        return "done"

    agent.ask = ask
    turn = asyncio.create_task(_call(agent, manager))
    await asyncio.wait_for(entered.wait(), 10)
    try:
        assert secondary.tool_manager is shared
    finally:
        release.set()

    assert (await asyncio.wait_for(turn, 10))[0] == "done"
    assert inside == [manager]
    assert secondary.tool_manager is shared and secondary.__dict__["_tool_manager"] is shared
