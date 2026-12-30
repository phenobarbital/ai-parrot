"""A request's user ToolManager never reaches other callers of the shared agent (issue:76c448c780dd).

The HITL resume path and a model-switching secondary client run with it too (issue:914860494830).
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_MECHANISM_KEY, AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT

from parrot.bots.data import PandasAgent
from parrot.bots.mixins import ModelSwitchingMixin
from parrot.clients.base import AbstractClient
from parrot.handlers import agent as agent_module
from parrot.handlers.agent import AgentTalk
from parrot.handlers.navigator_access import authorize_protected_action
from parrot.handlers.user_objects import UserObjectsHandler
from parrot.tools.context_bound import local_attributes
from parrot.tools.decorators import tool
from parrot.tools.manager import ToolManager
from parrot.tools.spec import agent_tooling_ref

SETTINGS = ("tool_manager", "enable_tools")


class _Client(AbstractClient):
    """A real client class with the provider calls left out."""


_Client.__abstractmethods__ = frozenset()


class _Session(dict):
    """Plain request session storage."""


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
    """A shared agent with a model-switching secondary client."""

    secondary_llm = "openai:secondary-model"


def _switching_agent() -> PandasAgent:
    """A shared agent whose primary and secondary clients both hold its own ToolManager."""
    agent = _SwitchingAgent(name="shared_agent", generate_eda=False, python_repl_execution_mode="inprocess")
    agent._llm = _Client(tool_manager=agent.tool_manager, use_tools=False)
    agent._secondary_client = _Client(tool_manager=agent.tool_manager, use_tools=False)
    agent.enable_tools = False
    return agent


class _Grants:
    """PDP double: allows only the named resources, per action."""

    def __init__(self, grants: dict[str, set[str]]) -> None:
        self.grants = grants

    def check_access(self, ctx: Any, resource_type: Any, resource_name: str, action: str) -> SimpleNamespace:
        """Decide one resource; anything not granted is denied."""
        return SimpleNamespace(allowed=resource_name in self.grants.get(action, set()))


def _authorized_request(agent_name: str, tools: tuple[str, ...] = (), **kwargs: Any) -> Any:
    """A server request with a validated cookie session, tenant membership and per-resource grants."""
    app = web.Application()
    app["abac"] = SimpleNamespace(evaluator=_Grants({"agent:chat": {agent_name}, "tool:execute": set(tools)}))
    request = make_mocked_request(kwargs.pop("method", "POST"), "/api/v1/agents/chat", app=app, **kwargs)
    request["authenticated"] = True
    request[AUTH_MECHANISM_KEY] = "cookie"
    request[SESSION_OBJECT] = {
        "user_id": "user-1",
        AUTH_SESSION_OBJECT: {"user_id": "user-1", "username": "user-1", "programs": ["acme"]},
    }
    return request


def _talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:
    """The narrow AgentTalk POST surface."""
    talk = AgentTalk.__new__(AgentTalk)
    talk.logger = MagicMock(spec=logging.Logger)
    talk._request = _authorized_request("shared_agent", ("user_secret",))
    talk._get_output_format = lambda *_: "json"
    talk._apply_user_toolkit_overrides = AsyncMock(side_effect=lambda _agent, _session, manager: manager)
    talk._speak_text_to_avatar = AsyncMock()
    talk._turn_auth_requirement = MagicMock(return_value=None)
    talk._format_response = MagicMock(return_value=SimpleNamespace(status=200))
    talk._user_objects_handler = UserObjectsHandler()
    monkeypatch.setattr(agent_module, "resolve_request_tenant", AsyncMock(return_value=None))
    return talk


def _request(talk: AgentTalk, agent: PandasAgent, session: _Session, data: dict | None = None) -> Any:
    """One POST turn of a system agent."""
    return talk._run_agent_request(
        agent,
        data=data or {"query": "hello"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=session,
        is_user_bot=False,
    )


def _user_session(agent: PandasAgent) -> tuple[_Session, ToolManager]:
    """A session whose user configured a private tool."""
    manager = ToolManager()
    manager.register_tool(user_secret)
    assert manager.list_tools() == ["user_secret"]
    return _Session({f"{agent_tooling_ref(agent)}_tool_manager": manager}), manager


@pytest.mark.asyncio
async def test_turn_double_grants_only_the_named_resources(monkeypatch: pytest.MonkeyPatch) -> None:
    """The request double authorizes its agent and tool, nothing else, and nothing without context."""
    talk = _talk(monkeypatch)

    context = await authorize_protected_action(talk.request, action="agent:chat", resource_name="shared_agent")
    assert (context.user_id, context.tenant_id) == ("user-1", "acme")
    await authorize_protected_action(talk.request, action="tool:execute", resource_name="user_secret")
    for action, name in (("agent:chat", "other_agent"), ("tool:execute", "other_tool")):
        with pytest.raises(web.HTTPForbidden):
            await authorize_protected_action(talk.request, action=action, resource_name=name)

    talk.request["authenticated"] = False
    with pytest.raises(web.HTTPUnauthorized):
        await authorize_protected_action(talk.request, action="agent:chat", resource_name="shared_agent")


@pytest.mark.asyncio
async def test_user_tool_manager_is_invisible_outside_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """While a turn runs, a caller outside it sees and runs only the agent's own tools."""
    agent = _agent()
    shared, client = agent.tool_manager, agent._llm
    session, user_manager = _user_session(agent)
    entered, release = asyncio.Event(), asyncio.Event()
    inside: list[tuple[Any, ...]] = []

    async def ask(**_: Any) -> str:
        entered.set()
        await release.wait()
        inside.append((agent.tool_manager, agent.enable_tools, client.tool_manager, client.enable_tools))
        return "done"

    agent.ask = ask
    turn = asyncio.create_task(_request(_talk(monkeypatch), agent, session))
    await asyncio.wait_for(entered.wait(), 10)
    try:
        assert agent.tool_manager is shared and client.tool_manager is shared
        assert agent.enable_tools is False and client.enable_tools is False
        assert "user_secret" not in client.tool_manager.list_tools()
        agent.sync_tools()  # a programmatic caller must not pick the user's manager up either
        assert client.tool_manager is shared
    finally:
        release.set()
    await asyncio.wait_for(turn, 10)

    assert inside == [(user_manager, True, user_manager, True)]
    assert agent.tool_manager is shared and client.tool_manager is shared


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
async def test_failed_turn_leaves_the_shared_agent_alone(
    monkeypatch: pytest.MonkeyPatch, failure: type[BaseException]
) -> None:
    """Errors and cancellation end the binding."""
    agent = _agent()
    shared, client = agent.tool_manager, agent._llm
    session, _ = _user_session(agent)
    agent.ask = AsyncMock(side_effect=failure("boom"))

    with pytest.raises(failure):
        await _request(_talk(monkeypatch), agent, session)

    assert agent.tool_manager is shared and client.tool_manager is shared
    assert agent.__dict__["_shared_tool_manager"] is shared and client.__dict__["_tool_manager"] is shared


@pytest.mark.asyncio
async def test_secondary_client_runs_the_user_tools_only_inside_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fallback or contrastive call inside the turn uses the user's tools; other callers keep the shared ones."""
    agent = _switching_agent()
    shared, secondary = agent.tool_manager, agent._secondary_client
    session, user_manager = _user_session(agent)
    entered, release = asyncio.Event(), asyncio.Event()
    inside: list[tuple[Any, ...]] = []

    async def ask(**_: Any) -> str:
        entered.set()
        await release.wait()
        inside.append((secondary.tool_manager, secondary.enable_tools))
        return "done"

    agent.ask = ask
    turn = asyncio.create_task(_request(_talk(monkeypatch), agent, session))
    await asyncio.wait_for(entered.wait(), 10)
    try:
        assert secondary.tool_manager is shared and secondary.enable_tools is False
        agent.sync_tools()  # a programmatic caller must not pick the user's manager up either
        assert secondary.tool_manager is shared
    finally:
        release.set()
    await asyncio.wait_for(turn, 10)

    assert inside == [(user_manager, True)]
    assert secondary.tool_manager is shared and secondary.__dict__["_tool_manager"] is shared


@pytest.mark.asyncio
async def test_hitl_resume_runs_with_the_user_tool_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    """The resumed tool loop sees the user's tools, as the suspended turn did, and only inside the request."""
    agent = _agent()
    shared, client = agent.tool_manager, agent._llm
    session, user_manager = _user_session(agent)
    seen: list[tuple[Any, ...]] = []

    async def resume(**_: Any) -> SimpleNamespace:
        seen.append((agent.tool_manager, agent.enable_tools, client.tool_manager, client.enable_tools))
        return SimpleNamespace(status=200)

    talk = _talk(monkeypatch)
    talk._handle_hitl_resume = AsyncMock(side_effect=resume)

    response = await _request(talk, agent, session, {"hitl_response": {"turn_id": "t1", "value": "yes"}})

    assert response.status == 200
    assert seen == [(user_manager, True, user_manager, True)]
    assert agent.tool_manager is shared and client.tool_manager is shared


def test_sync_tools_reaches_every_tool_client() -> None:
    """``sync_tools()`` points the secondary client at the bot's manager along with the primary."""
    agent = _switching_agent()
    private = ToolManager()

    assert agent.tool_clients() == [agent._llm, agent._secondary_client]
    with local_attributes(*[(instance, SETTINGS) for instance in (agent, *agent.tool_clients())]):
        agent.tool_manager = private
        agent.sync_tools()
        assert agent._llm.tool_manager is private and agent._secondary_client.tool_manager is private
    assert agent._secondary_client.tool_manager is agent.tool_manager


@pytest.mark.asyncio
async def test_task_outliving_the_binding_reads_the_shared_value() -> None:
    """A task started inside a request does not keep the user's values after it ends."""
    agent = _agent()
    shared = agent.tool_manager
    private = ToolManager()
    release = asyncio.Event()

    async def later() -> tuple[Any, Any]:
        during = agent.tool_manager
        await release.wait()
        return during, agent.tool_manager

    with local_attributes((agent, SETTINGS), (None, SETTINGS)):
        agent.tool_manager = private
        task = asyncio.create_task(later())
        await asyncio.sleep(0)
    release.set()

    assert await task == (private, shared)


def test_patch_object_and_del_keep_working() -> None:
    """``patch.object`` restores the attributes, inside a binding and outside one."""
    agent = _agent()
    for instance in (agent, agent._llm):
        for name in SETTINGS:
            original = getattr(instance, name)
            with patch.object(instance, name, "patched"):
                assert getattr(instance, name) == "patched"
            assert getattr(instance, name) is original
            with local_attributes((instance, SETTINGS)):
                with patch.object(instance, name, "patched"):
                    assert getattr(instance, name) == "patched"
                assert getattr(instance, name) is original
                del_target = getattr(instance, name)
                delattr(instance, name)
                assert not hasattr(instance, name)
            assert getattr(instance, name) is del_target
    del agent.tool_manager
    assert not hasattr(agent, "tool_manager")


def test_objects_without_the_descriptor_are_restored() -> None:
    """Stand-ins that do not declare the descriptor still get their values back."""
    plain = SimpleNamespace(tool_manager="own")

    with local_attributes((plain, SETTINGS)):
        plain.tool_manager = "user"
        plain.enable_tools = True

    assert vars(plain) == {"tool_manager": "own"}
