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


def _patch_identity(
    monkeypatch: pytest.MonkeyPatch,
    *,
    result: object = _SERVER_IDENTITY,
    error: Exception | None = None,
) -> None:
    """Patch the resolver and builder on the handler module, as resolve_request_tenant is patched."""
    monkeypatch.setattr(
        agent_module,
        "get_scope_resolver",
        lambda app: SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace())),
    )
    monkeypatch.setattr(agent_module, "permission_context_for", AsyncMock(return_value=result, side_effect=error))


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
    _patch_identity(monkeypatch)

    ask_agent = _pandas_agent()
    ask_talk = _post_talk(monkeypatch)
    ask_talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)
    await _call_post(ask_talk, ask_agent, {"query": "ask"})
    assert ask_agent.ask.await_args.kwargs["permission_context"] is _SERVER_IDENTITY

    followup_agent = _pandas_agent()
    followup_agent.followup = AsyncMock(return_value=SimpleNamespace(response="done"))
    followup_talk = _post_talk(monkeypatch)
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
    await stream_talk.post()
    assert stream_bot.calls[-1]["permission_context"] is _SERVER_IDENTITY


@pytest.mark.asyncio
async def test_agenttalk_ignores_body_permission_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """A body-supplied identity cannot replace the server-resolved identity."""
    _patch_identity(monkeypatch)
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)

    await _call_post(talk, agent, {"query": "ask", "permission_context": {"user_id": "attacker"}})

    assert agent.ask.await_args.kwargs["permission_context"] is _SERVER_IDENTITY


@pytest.mark.asyncio
async def test_agenttalk_identity_failure_is_anonymous(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unexpected identity failures fail closed, while HTTP denials propagate."""
    _patch_identity(monkeypatch, error=RuntimeError("identity backend unavailable"))
    agent = _pandas_agent()
    talk = _post_talk(monkeypatch)
    talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)

    await _call_post(talk, agent, {"query": "ask"})

    assert agent.ask.await_args.kwargs["permission_context"] is None
    talk.logger.warning.assert_any_call(
        "Caller identity for agent %s could not be resolved; continuing as anonymous",
        agent.name,
        exc_info=True,
    )

    _patch_identity(monkeypatch, error=web.HTTPForbidden())
    denied_agent = _pandas_agent()
    denied_talk = _post_talk(monkeypatch)
    denied_talk._user_objects_handler.configure_dataset_manager = AsyncMock(return_value=None)
    with pytest.raises(web.HTTPForbidden):
        await _call_post(denied_talk, denied_agent, {"query": "ask"})
