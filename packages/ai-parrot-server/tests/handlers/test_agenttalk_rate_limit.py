"""HTTP admission boundaries for FEAT-953."""

from __future__ import annotations

import json
from inspect import unwrap
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from parrot.auth.permission import build_principal_context
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from parrot.handlers.agent import AgentTalk


def _handler(*, data: dict[str, Any] | None = None, match_info: dict[str, Any] | None = None) -> AgentTalk:
    """Build the narrow AgentTalk POST surface without application middleware."""
    handler = object.__new__(AgentTalk)
    handler._request = make_mocked_request(
        "POST",
        "/api/v1/agents/chat/agent",
        app=web.Application(),
        match_info=match_info if match_info is not None else {"agent_id": "agent"},
    )
    handler.query_parameters = Mock(return_value={})
    handler._check_pbac_agent_access = AsyncMock(return_value=None)
    handler._turn_context = build_principal_context("trusted-user", channel="http", tenant_id="acme")
    handler.handle_upload = AsyncMock(return_value=({}, data if data is not None else {"query": "hello"}))
    handler._get_user_session = AsyncMock(return_value=("trusted-user", "session"))
    handler._resolve_bot = AsyncMock(return_value=(web.Response(status=202), False))
    handler._run_agent_request = Mock()
    handler.error = Mock(return_value=web.Response(status=404))
    handler.json_response = Mock(side_effect=lambda body, status=200: web.json_response(body, status=status))
    return handler


def _rate_limit_error(status: int, error: str, retry_after: int | None = None) -> web.HTTPException:
    """Build the exact shared guard error shape to confirm it passes through unchanged."""
    payload: dict[str, object] = {
        "error": error,
        "message": "AgentTalk rate limit exceeded." if status == 429 else "AgentTalk rate limit is unavailable.",
    }
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        payload["retry_after"] = retry_after
        headers["Retry-After"] = str(retry_after)
    exception_type = {401: web.HTTPUnauthorized, 429: web.HTTPTooManyRequests, 503: web.HTTPServiceUnavailable}[status]
    return exception_type(text=json.dumps(payload), content_type="application/json", headers=headers)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error", "retry_after"),
    [(401, "rate_limit_identity_required", None), (429, "rate_limit_exceeded", 7), (503, "rate_limit_unavailable", 1)],
)
async def test_http_rejects_before_upload_or_dispatch(
    monkeypatch: pytest.MonkeyPatch, status: int, error: str, retry_after: int | None
) -> None:
    """429/503/401 cannot reach upload, agent work, resume, background task or streaming."""
    handler = _handler(data={"query": "forged", "user_id": "forged-user", "tenant": "forged-tenant"})
    rejection = _rate_limit_error(status, error, retry_after)
    guard = AsyncMock(side_effect=rejection)
    monkeypatch.setattr("parrot.handlers.agent.enforce_agent_talk_rate_limit", guard)

    with pytest.raises(type(rejection)) as raised:
        await unwrap(AgentTalk.post)(handler)

    assert raised.value.text == rejection.text
    assert raised.value.content_type == "application/json"
    assert raised.value.headers["Cache-Control"] == "no-store"
    if retry_after is None:
        assert "Retry-After" not in raised.value.headers
    else:
        assert raised.value.headers["Retry-After"] == str(retry_after)
    assert json.loads(raised.value.text)["error"] == error
    guard.assert_awaited_once_with(handler.request)
    handler.handle_upload.assert_not_awaited()
    handler._get_user_session.assert_not_awaited()
    handler._resolve_bot.assert_not_awaited()
    handler._run_agent_request.assert_not_called()


@pytest.mark.asyncio
async def test_http_post_accounting_and_pbac_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every authorized POST attempt is charged once; pre-guard PBAC denial is uncharged."""
    guard = AsyncMock()
    monkeypatch.setattr("parrot.handlers.agent.enforce_agent_talk_rate_limit", guard)

    modes = (
        ({"query": "json"}, {"agent_id": "agent"}),
        ({"query": "multipart"}, {"agent_id": "agent"}),
        ({"query": "stream", "stream": True}, {"agent_id": "agent"}),
        ({"query": "method"}, {"agent_id": "agent", "method_name": "refresh_data"}),
        ({"query": "background", "method_name": "refresh_data", "background": True}, {"agent_id": "agent"}),
        ({"query": "upload-only"}, {"agent_id": "agent"}),
        ({"hitl_response": {"turn_id": "turn", "value": "yes"}}, {"agent_id": "agent"}),
    )
    for data, match_info in modes:
        handler = _handler(data=data, match_info=match_info)
        response = await unwrap(AgentTalk.post)(handler)
        assert response.status == 202
        guard.assert_awaited_once_with(handler.request)
        handler.handle_upload.assert_awaited_once()
        handler._resolve_bot.assert_awaited_once()
        guard.reset_mock()

    malformed = _handler()
    malformed.handle_upload = AsyncMock(side_effect=web.HTTPUnsupportedMediaType())
    malformed.request.json = AsyncMock(side_effect=web.HTTPBadRequest(text="malformed"))
    with pytest.raises(web.HTTPBadRequest):
        await unwrap(AgentTalk.post)(malformed)
    guard.assert_awaited_once_with(malformed.request)
    guard.reset_mock()

    unknown = _handler()
    unknown._resolve_bot = AsyncMock(return_value=(None, False))
    response = await unwrap(AgentTalk.post)(unknown)
    assert response.status == 404
    guard.assert_awaited_once_with(unknown.request)
    guard.reset_mock()

    denied = _handler()
    denied._check_pbac_agent_access = AsyncMock(return_value=web.Response(status=403))
    response = await unwrap(AgentTalk.post)(denied)
    assert response.status == 403
    guard.assert_not_awaited()
    denied.handle_upload.assert_not_awaited()


@pytest.mark.asyncio
async def test_http_success_and_uncovered_methods_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled/admitted output is unchanged and GET/PATCH do not consume quota."""
    guard = AsyncMock()
    monkeypatch.setattr("parrot.handlers.agent.enforce_agent_talk_rate_limit", guard)

    handler = _handler(data={"query": "hello", "stream": True})
    response = web.json_response({"answer": "ok"}, headers={"X-Agent-Format": "chunked"})

    async def continuation() -> web.Response:
        """Return the pre-existing downstream response without altering its format."""
        return response

    handler._resolve_bot = AsyncMock(return_value=(Mock(hitl_journal=None), False))
    handler._run_agent_request = Mock(return_value=continuation())
    assert await unwrap(AgentTalk.post)(handler) is response
    assert response.headers["X-Agent-Format"] == "chunked"
    assert json.loads(response.body) == {"answer": "ok"}
    guard.assert_awaited_once_with(handler.request)
    guard.reset_mock()

    get_handler = _handler()
    get_response = web.json_response({"message": "AgentTalk"})
    get_handler.json_response = Mock(return_value=get_response)
    assert await unwrap(AgentTalk.get)(get_handler) is get_response
    guard.assert_not_awaited()

    patch_handler = _handler(match_info={})
    patch_response = web.Response(status=400)
    patch_handler.error = Mock(return_value=patch_response)
    assert await unwrap(AgentTalk.patch)(patch_handler) is patch_response
    guard.assert_not_awaited()
