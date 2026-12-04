"""WebSocket admission and trusted-principal coverage for FEAT-953."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from parrot.handlers.agent_rate_limit import install_agent_talk_rate_limit, resolve_agent_talk_principal
from parrot.handlers.stream import StreamHandler


class _StreamingBot:
    """Record actual stream work while yielding one deterministic chunk."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Yield one response chunk for the requested prompt."""
        self.calls.append((prompt, kwargs))
        yield "answer"


class _BotManager:
    """Return the one bot used by the real WebSocket route tests."""

    def __init__(self, bot: _StreamingBot) -> None:
        self.bot = bot

    async def get_bot(self, bot_id: str) -> _StreamingBot | None:
        """Resolve the fixture bot by its stable identifier."""
        return self.bot if bot_id == "agent" else None


class _FakeWebSocket:
    """Exercise the full handler loop without opening a sandbox-prohibited network socket."""

    def __init__(self, messages: list[SimpleNamespace], **kwargs: Any) -> None:
        self.messages = messages
        self.options = kwargs
        self.sent: list[dict[str, Any]] = []
        self.prepared_with: web.Request | None = None
        self.closed_with: int | None = None

    def __aiter__(self) -> AsyncIterator[SimpleNamespace]:
        """Yield the predetermined client frames."""

        async def messages() -> AsyncIterator[SimpleNamespace]:
            for message in self.messages:
                yield message

        return messages()

    async def prepare(self, request: web.Request) -> None:
        """Record that identity checks completed before the handshake."""
        self.prepared_with = request

    async def send_json(self, data: dict[str, Any]) -> None:
        """Record an observable server frame."""
        self.sent.append(data)

    async def close(self, *, code: int = 1000) -> None:
        """Record the close code."""
        self.closed_with = code

    def exception(self) -> None:
        """Return no transport error for deterministic fixture frames."""
        return None


@pytest.mark.asyncio
async def test_ws_rate_errors_keep_control_frames_usable(monkeypatch: pytest.MonkeyPatch) -> None:
    """A denied stream sends one 429/503 frame, no stream work; ping and retry remain usable."""
    handler = StreamHandler()
    request = make_mocked_request("GET", "/bots/agent/stream/ws", app=web.Application())
    bot = _StreamingBot()
    guard = AsyncMock()
    monkeypatch.setattr("parrot.handlers.stream.enforce_agent_talk_rate_limit", guard)

    rate_cases = (
        (
            web.HTTPTooManyRequests(headers={"Retry-After": "4"}),
            {
                "type": "error",
                "code": "rate_limit_exceeded",
                "status": 429,
                "message": "AgentTalk rate limit exceeded.",
                "retry_after": 4,
            },
        ),
        (
            web.HTTPServiceUnavailable(),
            {
                "type": "error",
                "code": "rate_limit_unavailable",
                "status": 503,
                "message": "AgentTalk rate limit is unavailable.",
                "retry_after": 1,
            },
        ),
    )
    for raised, expected in rate_cases:
        ws = Mock()
        ws.send_json = AsyncMock()
        ws.close = AsyncMock()
        guard.side_effect = raised

        await handler._handle_message(ws, {"type": "stream_request", "prompt": "hello"}, bot, request)

        ws.send_json.assert_awaited_once_with(expected)
        ws.close.assert_not_awaited()
        assert bot.calls == []

        guard.side_effect = None
        await handler._handle_message(ws, {"type": "ping"}, bot, request)
        await handler._handle_message(ws, {"type": "stream_request", "prompt": "retry"}, bot, request)
        assert ws.send_json.await_args_list[-4].args[0] == {"type": "pong"}
        assert ws.send_json.await_args_list[-3].args[0] == {"type": "stream_start", "prompt": "retry"}
        assert ws.send_json.await_args_list[-1].args[0] == {"type": "stream_complete"}
        bot.calls.clear()

    for raised, status, code in (
        (web.HTTPUnauthorized(), 401, "rate_limit_identity_required"),
        (web.HTTPForbidden(), 403, "forbidden"),
    ):
        ws = Mock()
        ws.send_json = AsyncMock()
        ws.close = AsyncMock()
        guard.side_effect = raised

        await handler._handle_message(ws, {"type": "stream_request", "prompt": "denied"}, bot, request)

        frame = ws.send_json.await_args.args[0]
        assert frame["type"] == "error"
        assert frame["code"] == code
        assert frame["status"] == status
        ws.close.assert_awaited_once_with(code=1008)
        assert bot.calls == []


@pytest.mark.asyncio
async def test_ws_trusted_identity_and_reauth(monkeypatch: pytest.MonkeyPatch) -> None:
    """Validated JWT context is pinned, same-principal renewal works and switching rolls back."""
    tokens = {
        "alice-1": ("tenant-a", {"sub": "alice", "generation": 1}),
        "alice-2": ("tenant-a", {"sub": "alice", "generation": 2}),
        "bob": ("tenant-a", {"sub": "bob"}),
    }
    idp = Mock()
    idp.decode_token.side_effect = lambda *, code: tokens[code]
    auth = Mock()
    auth._idp = idp
    app = web.Application()
    app["auth"] = auth
    app["agent_talk_rate_limiter"] = Mock()
    request = make_mocked_request("GET", "/bots/agent/stream/ws", app=app)

    async def resolve(request_to_resolve: web.Request) -> tuple[str | None, str]:
        tenant, payload = request_to_resolve["_agent_talk_validated_token"]
        principal = (tenant, payload["sub"])
        request_to_resolve["_agent_talk_rate_limit_principal"] = principal
        return principal

    resolver = AsyncMock(side_effect=resolve)
    monkeypatch.setattr("parrot.handlers.stream.resolve_agent_talk_principal", resolver)
    handler = StreamHandler()

    assert await handler._validate_token(request, "alice-1") is True
    assert "_agent_talk_rate_limit_principal" not in request
    resolver.assert_not_awaited()
    await resolve(request)  # what stream_websocket does before the upgrade
    assert request["_agent_talk_rate_limit_principal"] == ("tenant-a", "alice")
    assert await handler._validate_token(request, "alice-2") is True
    renewed_context = request["_agent_talk_validated_token"]
    renewed_principal = request["_agent_talk_rate_limit_principal"]

    assert await handler._validate_token(request, "bob") is False
    assert request["_agent_talk_validated_token"] == renewed_context
    assert request["_agent_talk_rate_limit_principal"] == renewed_principal

    idp.decode_token.side_effect = ValueError("invalid token")
    assert await handler._validate_token(request, "invalid") is False
    assert request["_agent_talk_validated_token"] == renewed_context
    assert request["_agent_talk_rate_limit_principal"] == renewed_principal

    disabled_app = web.Application()
    disabled_app["auth"] = auth
    disabled_app["agent_talk_rate_limiter"] = None
    disabled_request = make_mocked_request("GET", "/bots/agent/stream/ws", app=disabled_app)
    idp.decode_token.side_effect = lambda *, code: tokens[code]
    resolver.reset_mock()
    assert await handler._validate_token(disabled_request, "alice-1") is True
    assert "_agent_talk_validated_token" not in disabled_request
    resolver.assert_not_awaited()

    enabled_app = web.Application()
    enabled_app["agent_talk_rate_limiter"] = Mock()
    enabled_request = make_mocked_request("GET", "/bots/agent/stream/ws", app=enabled_app)
    resolver.side_effect = web.HTTPUnauthorized()
    socket_factory = Mock()
    monkeypatch.setattr("parrot.handlers.stream.web.WebSocketResponse", socket_factory)
    with pytest.raises(web.HTTPUnauthorized):
        await handler.stream_websocket(enabled_request)
    socket_factory.assert_not_called()


@pytest.mark.asyncio
async def test_ws_invalid_and_control_frames_are_free(monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON scalars/invalid/unknown/auth/ping/handshake never consume chat quota."""
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    guard = AsyncMock()
    monkeypatch.setattr("parrot.handlers.stream.enforce_agent_talk_rate_limit", guard)
    bot = _StreamingBot()
    app = web.Application()
    app["bot_manager"] = _BotManager(bot)
    handler = StreamHandler()
    handler.configure_routes(app)
    messages = [
        SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps(1)),
        SimpleNamespace(type=web.WSMsgType.TEXT, data="{"),
        SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps({"type": "unknown"})),
        SimpleNamespace(
            type=web.WSMsgType.TEXT,
            data=json.dumps({"type": "auth", "authorization": "Bearer invalid"}),
        ),
        SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps({"type": "ping"})),
        SimpleNamespace(
            type=web.WSMsgType.TEXT,
            data=json.dumps({"type": "stream_request", "prompt": "hello", "session_id": "session"}),
        ),
    ]
    socket = _FakeWebSocket(messages)
    monkeypatch.setattr("parrot.handlers.stream.web.WebSocketResponse", lambda **kwargs: socket)
    request = make_mocked_request("GET", "/bots/agent/stream/ws", app=app, match_info={"bot_id": "agent"})

    result = await handler.stream_websocket(request)

    assert result is socket
    assert socket.prepared_with is request
    assert socket.sent == [
        {"type": "connection", "status": "connected", "message": "WebSocket connection established"},
        {"type": "error", "message": "Invalid message format"},
        {"type": "error", "message": "Invalid JSON"},
        {"type": "error", "message": "Unknown message type: unknown"},
        {"type": "auth_error", "message": "Invalid or expired token"},
        {"type": "pong"},
        {"type": "stream_start", "prompt": "hello"},
        {"type": "content", "data": "answer"},
        {"type": "stream_complete"},
    ]
    guard.assert_awaited_once_with(request)
    assert bot.calls == [("hello", {"session_id": "session"})]


def test_limiter_installation_and_disabled_compatibility(monkeypatch: pytest.MonkeyPatch) -> None:
    """Routes retain middleware and existing endpoints; disabled setup needs no Redis."""
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    app = web.Application()
    handler = StreamHandler()
    handler.configure_routes(app)
    assert app["agent_talk_rate_limiter"] is None
    assert app.middlewares[0] == handler._ws_subprotocol_preauth_middleware
    routes = {(route.method, route.resource.canonical) for route in app.router.routes()}
    assert ("POST", "/bots/{bot_id}/stream/sse") in routes
    assert ("POST", "/bots/{bot_id}/stream/ndjson") in routes
    assert ("POST", "/bots/{bot_id}/stream/chunked") in routes
    assert ("GET", "/bots/{bot_id}/stream/ws") in routes

    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "true")
    with pytest.raises(RuntimeError, match=r"requires app\['redis'\]"):
        StreamHandler().configure_routes(web.Application())

    enabled_app = web.Application()
    enabled_app["redis"] = Mock()
    install_agent_talk_rate_limit(enabled_app)
    installed = enabled_app["agent_talk_rate_limiter"]
    install_agent_talk_rate_limit(enabled_app)
    assert enabled_app["agent_talk_rate_limiter"] is installed


@pytest.mark.asyncio
async def test_ws_preauth_does_not_need_session_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Preauth runs ahead of the session middleware, so it must accept a valid JWT without it."""
    idp = Mock()
    idp.decode_token.return_value = ("tenant-a", {"sub": "alice"})
    app = web.Application()
    app["auth"] = SimpleNamespace(_idp=idp)
    app["redis"] = Mock()
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "true")
    install_agent_talk_rate_limit(app)
    request = make_mocked_request(
        "GET", "/bots/agent/stream/ws", app=app, headers={"Sec-WebSocket-Protocol": "jwt, token"}
    )

    await StreamHandler()._ws_subprotocol_preauth_middleware(request, AsyncMock(return_value=web.Response()))

    assert request["authenticated"] is True
    assert request["_agent_talk_validated_token"] == ("tenant-a", {"sub": "alice"})
    # Downstream of the session middleware the session loads normally (here: no session yet).
    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", AsyncMock(return_value=None))
    principal = await resolve_agent_talk_principal(request)
    # The IdP-returned tenant is the unsigned token prefix, so it never becomes the quota tenant.
    assert (principal.tenant, principal.user_id) == (None, "alice")


@pytest.mark.asyncio
async def test_ws_dispatch_error_keeps_socket_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frame whose handling raises yields a fixed error and later frames are still served."""
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    app = web.Application()
    app["bot_manager"] = _BotManager(_StreamingBot())
    handler = StreamHandler()
    handler.configure_routes(app)
    socket = _FakeWebSocket(
        [
            SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps({"type": "auth", "authorization": 1})),
            SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps({"type": "ping"})),
        ]
    )
    monkeypatch.setattr("parrot.handlers.stream.web.WebSocketResponse", lambda **kwargs: socket)
    request = make_mocked_request("GET", "/bots/agent/stream/ws", app=app, match_info={"bot_id": "agent"})

    await handler.stream_websocket(request)

    assert socket.sent[1:] == [{"type": "error", "message": "Invalid message format"}, {"type": "pong"}]
