"""FEAT-1003 M4 — AgentTalk passes the server-resolved PermissionContext to every bot turn."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web

import parrot.handlers.agent as agent_module
from parrot.auth.permission import PermissionContext, UserSession

from .test_agenttalk_sse_stream import _post_handler
from .test_dataset_context_profiles import _pandas_agent, _post_talk

_SERVER_IDENTITY = PermissionContext(
    session=UserSession(user_id="user-1", tenant_id="demo-company", roles=frozenset({"employee"})),
    channel="http",
)


async def _call_post(talk: object, agent: object, data: dict[str, object]) -> object:
    """Drive the narrow AgentTalk POST continuation used by the identity tests."""
    return await talk._post_with_agent(
        agent,
        data=data,
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session={},
        is_user_bot=True,
    )


@pytest.mark.asyncio
async def test_agenttalk_passes_caller_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ask, follow-up, and stream turns receive the same server-resolved identity."""

    ask_agent = _pandas_agent()
    ask_talk = _post_talk(monkeypatch)
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(return_value=_SERVER_IDENTITY))
    ask_talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)
    await _call_post(ask_talk, ask_agent, {"query": "ask"})
    assert ask_agent.ask.await_args.kwargs["permission_context"] is _SERVER_IDENTITY

    followup_agent = _pandas_agent()
    followup_agent.followup = AsyncMock(return_value=SimpleNamespace(response="done"))
    followup_talk = _post_talk(monkeypatch)
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(return_value=_SERVER_IDENTITY))
    followup_talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)
    await _call_post(
        followup_talk,
        followup_agent,
        {"query": "follow up", "turn_id": "turn-1", "data": {"answer": "prior"}},
    )
    assert followup_agent.followup.await_args.kwargs["permission_context"] is _SERVER_IDENTITY

    stream_talk, stream_bot = _post_handler(
        monkeypatch,
        {"query": "stream", "stream": True},
        accept="text/event-stream",
    )
    stream_talk._turn_context = _SERVER_IDENTITY
    stream_talk._check_pbac_agent_access = AsyncMock(return_value=None)
    await stream_talk.post()
    assert stream_bot.calls[-1]["permission_context"] is _SERVER_IDENTITY


@pytest.mark.asyncio
async def test_agenttalk_ignores_body_permission_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """A body-supplied identity cannot replace the server-resolved identity."""
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(return_value=_SERVER_IDENTITY))
    talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)

    await _call_post(talk, agent, {"query": "ask", "permission_context": {"user_id": "attacker"}})

    assert agent.ask.await_args.kwargs["permission_context"] is _SERVER_IDENTITY


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [web.HTTPForbidden(), web.HTTPServiceUnavailable()])
async def test_agenttalk_identity_failure_stops_turn(monkeypatch: pytest.MonkeyPatch, error: web.HTTPException) -> None:
    """A denied or unavailable authorization cannot reach the bot."""
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(side_effect=error))
    with pytest.raises(type(error)):
        await _call_post(talk, agent, {"query": "ask"})
    agent.ask.assert_not_awaited()
