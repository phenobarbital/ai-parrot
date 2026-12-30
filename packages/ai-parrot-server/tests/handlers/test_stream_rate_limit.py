"""WebSocket admission and trusted-principal coverage for FEAT-953."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_session.conf import SESSION_ID, SESSION_KEY, SESSION_OBJECT, SESSION_REQUEST_KEY

from parrot.handlers.agent_rate_limit import install_agent_talk_rate_limit, resolve_agent_talk_principal
from parrot.auth.permission import PermissionContext, UserSession
from parrot.handlers.stream import StreamHandler, _StreamConnection

from ..conftest import identify, navigator_pdp


class _StreamingBot:
    """Record actual stream work while yielding one deterministic chunk."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    @asynccontextmanager
    async def session(self, **kwargs: Any) -> AsyncIterator["_StreamingBot"]:
        """Hold no per-turn resources; the handler enters this around every stream."""
        yield self

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Yield one response chunk for the requested prompt."""
        self.calls.append((prompt, kwargs))
        yield "answer"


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

    async def send_json(self, data: dict[str, Any], **kwargs: Any) -> None:
        """Record an observable server frame."""
        self.sent.append(data)

    async def close(self, *, code: int = 1000) -> None:
        """Record the close code."""
        self.closed_with = code

    def exception(self) -> None:
        """Return no transport error for deterministic fixture frames."""
        return None


def _connection(bot: _StreamingBot) -> _StreamConnection:
    """Return the trusted connection ``stream_websocket`` would resolve at the handshake."""
    identity = PermissionContext(session=UserSession(user_id="alice", tenant_id="server-tenant", roles=frozenset()))
    return _StreamConnection(bot=bot, user_id="alice", is_superuser=False, tenant=None, identity=identity)


def _ws_request(app: web.Application) -> web.Request:
    """Build a WebSocket route request for the fixture bot."""
    return make_mocked_request("GET", "/bots/agent/stream/ws", app=app, match_info={"bot_id": "agent"})


def _authorized_ws_request(app: web.Application) -> web.Request:
    """A WebSocket request whose caller may chat with the fixture bot, re-checked on every turn."""
    app["abac"] = navigator_pdp()
    return identify(_ws_request(app), "alice")


def _token_auth(tokens: dict[str, tuple[str | None, dict[str, Any]]]) -> Mock:
    """Return a navigator-auth double whose IdP decodes the given unrevoked tokens."""
    idp = Mock()
    idp.decode_token.side_effect = lambda *, code: tokens[code]
    auth = Mock()
    auth._idp = idp
    auth._token_is_revoked = AsyncMock(return_value=False)
    return auth


@pytest.mark.asyncio
async def test_ws_rate_errors_keep_control_frames_usable(monkeypatch: pytest.MonkeyPatch) -> None:
    """A denied stream sends one 429/503 frame, no stream work; ping and retry remain usable."""
    handler = StreamHandler()
    request = _authorized_ws_request(web.Application())
    bot = _StreamingBot()
    connection = _connection(bot)
    guard = AsyncMock()
    monkeypatch.setattr("parrot.handlers.stream.enforce_agent_talk_rate_limit", guard)
    ids = {"session_id": "s", "turn_id": "t1"}

    rate_cases = (
        (
            web.HTTPTooManyRequests(headers={"Retry-After": "4"}),
            {
                "type": "error",
                "code": "rate_limit_exceeded",
                "status": 429,
                "message": "AgentTalk rate limit exceeded.",
                "retry_after": 4,
                **ids,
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
                **ids,
            },
        ),
    )
    for raised, expected in rate_cases:
        ws = Mock()
        ws.send_json = AsyncMock()
        ws.close = AsyncMock()
        guard.side_effect = raised

        await handler._handle_message(
            ws, {"type": "stream_request", "prompt": "hello", "turn_id": "t1"}, request, connection, "s"
        )

        ws.send_json.assert_awaited_once_with(expected)
        ws.close.assert_not_awaited()
        assert bot.calls == []

        guard.side_effect = None
        await handler._handle_message(ws, {"type": "ping"}, request, connection, "s")
        await handler._handle_message(
            ws, {"type": "stream_request", "prompt": "retry", "turn_id": "t2"}, request, connection, "s"
        )
        frames = [call.args[0] for call in ws.send_json.await_args_list]
        assert frames[-4] == {"type": "pong"}
        assert frames[-3] == {"type": "stream_start", "prompt": "retry", "session_id": "s", "turn_id": "t2"}
        assert frames[-2] == {"type": "content", "data": "answer"}
        assert frames[-1] == {"type": "stream_complete", "session_id": "s", "turn_id": "t2"}
        assert [prompt for prompt, _ in bot.calls] == ["retry"]
        bot.calls.clear()

    for raised, status, code in (
        (web.HTTPUnauthorized(), 401, "rate_limit_identity_required"),
        (web.HTTPForbidden(), 403, "forbidden"),
    ):
        ws = Mock()
        ws.send_json = AsyncMock()
        ws.close = AsyncMock()
        guard.side_effect = raised

        await handler._handle_message(
            ws, {"type": "stream_request", "prompt": "denied", "turn_id": "t1"}, request, connection, "s"
        )

        frame = ws.send_json.await_args.args[0]
        assert frame["type"] == "error"
        assert frame["code"] == code
        assert frame["status"] == status
        assert (frame["session_id"], frame["turn_id"]) == ("s", "t1")
        ws.send_json.assert_awaited_once()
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
    auth = _token_auth(tokens)
    app = web.Application()
    app["auth"] = auth
    app["agent_talk_rate_limiter"] = Mock()
    request = _ws_request(app)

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

    # The auth frame reaches the same check: a switched principal gets auth_error, state intact.
    ws = Mock()
    ws.send_json = AsyncMock()
    connection = _connection(_StreamingBot())
    await handler._handle_message(ws, {"type": "auth", "authorization": "Bearer bob"}, request, connection, "s")
    ws.send_json.assert_awaited_once_with({"type": "auth_error", "message": "Invalid or expired token"})
    assert request["_agent_talk_rate_limit_principal"] == renewed_principal

    auth._idp.decode_token.side_effect = ValueError("invalid token")
    assert await handler._validate_token(request, "invalid") is False
    assert request["_agent_talk_validated_token"] == renewed_context
    assert request["_agent_talk_rate_limit_principal"] == renewed_principal

    disabled_app = web.Application()
    disabled_app["auth"] = auth
    disabled_app["agent_talk_rate_limiter"] = None
    disabled_request = _ws_request(disabled_app)
    auth._idp.decode_token.side_effect = lambda *, code: tokens[code]
    resolver.reset_mock()
    assert await handler._validate_token(disabled_request, "alice-1") is True
    assert "_agent_talk_validated_token" not in disabled_request
    resolver.assert_not_awaited()


@pytest.mark.asyncio
async def test_ws_handshake_token_is_retained_for_the_principal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The route-handler JWT path keeps the validated context when the limiter is enabled."""
    session = {"user_id": "alice"}
    monkeypatch.setattr("parrot.handlers.stream.get_session", AsyncMock(return_value=session))
    auth = _token_auth({"alice": ("tenant-a", {"sub": "alice"})})
    auth.get_session_user = AsyncMock(return_value=SimpleNamespace(id="alice"))
    handler = StreamHandler()

    enabled_app = web.Application()
    enabled_app["auth"] = auth
    enabled_app["agent_talk_rate_limiter"] = Mock()
    enabled_request = _ws_request(enabled_app)
    assert await handler._authenticate_token(enabled_request, "alice") is True
    assert enabled_request["_agent_talk_validated_token"] == ("tenant-a", {"sub": "alice"})
    assert enabled_request.user.id == "alice"

    disabled_app = web.Application()
    disabled_app["auth"] = auth
    disabled_app["agent_talk_rate_limiter"] = None
    disabled_request = _ws_request(disabled_app)
    assert await handler._authenticate_token(disabled_request, "alice") is True
    assert "_agent_talk_validated_token" not in disabled_request


@pytest.mark.asyncio
async def test_ws_principal_is_pinned_before_the_upgrade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enabled: the principal resolves before ``ws.prepare``; a failure returns HTTP and opens no socket."""
    handler = StreamHandler()
    bot = _StreamingBot()
    monkeypatch.setattr(handler, "_resolve_connection", AsyncMock(return_value=_connection(bot)))

    enabled_app = web.Application()
    enabled_app["agent_talk_rate_limiter"] = Mock()
    resolver = AsyncMock(side_effect=web.HTTPUnauthorized())
    monkeypatch.setattr("parrot.handlers.stream.resolve_agent_talk_principal", resolver)
    socket_factory = Mock()
    monkeypatch.setattr("parrot.handlers.stream.web.WebSocketResponse", socket_factory)
    with pytest.raises(web.HTTPUnauthorized):
        await handler.stream_websocket(_ws_request(enabled_app))
    socket_factory.assert_not_called()

    resolver.reset_mock(side_effect=True)
    socket = _FakeWebSocket([])
    monkeypatch.setattr("parrot.handlers.stream.web.WebSocketResponse", lambda **kwargs: socket)
    request = _ws_request(enabled_app)
    assert await handler.stream_websocket(request) is socket
    resolver.assert_awaited_once_with(request)
    assert socket.prepared_with is request

    resolver.reset_mock()
    disabled_app = web.Application()
    disabled_app["agent_talk_rate_limiter"] = None
    socket = _FakeWebSocket([])
    await handler.stream_websocket(_ws_request(disabled_app))
    resolver.assert_not_awaited()


@pytest.mark.asyncio
async def test_ws_invalid_and_control_frames_are_free(monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON scalars/invalid/unknown/auth/ping/handshake never consume chat quota."""
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    guard = AsyncMock()
    monkeypatch.setattr("parrot.handlers.stream.enforce_agent_talk_rate_limit", guard)
    bot = _StreamingBot()
    app = web.Application()
    handler = StreamHandler()
    handler.configure_routes(app)
    monkeypatch.setattr(handler, "_resolve_connection", AsyncMock(return_value=_connection(bot)))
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
            data=json.dumps({"type": "stream_request", "prompt": "hello", "session_id": "session", "turn_id": "t"}),
        ),
    ]
    socket = _FakeWebSocket(messages)
    monkeypatch.setattr("parrot.handlers.stream.web.WebSocketResponse", lambda **kwargs: socket)
    request = _authorized_ws_request(app)

    result = await handler.stream_websocket(request)

    assert result is socket
    assert socket.prepared_with is request
    default_session_id = socket.sent[1]["session_id"]
    assert socket.sent == [
        {"type": "connection", "status": "connected", "message": "WebSocket connection established"},
        {"type": "error", "message": "Invalid JSON", "session_id": default_session_id, "turn_id": None},
        {"type": "error", "message": "Invalid JSON", "session_id": default_session_id, "turn_id": None},
        {"type": "error", "message": "Unknown message type", "session_id": default_session_id, "turn_id": None},
        {"type": "auth_error", "message": "Invalid or expired token"},
        {"type": "pong"},
        {"type": "stream_start", "prompt": "hello", "session_id": "session", "turn_id": "t"},
        {"type": "content", "data": "answer"},
        {"type": "stream_complete", "session_id": "session", "turn_id": "t"},
    ]
    guard.assert_awaited_once_with(request)
    assert [(prompt, kwargs["session_id"]) for prompt, kwargs in bot.calls] == [("hello", "session")]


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
    """Preauth runs ahead of the session middleware, so it must accept a valid JWT without it.

    It forwards the subprotocol token as a bearer header on a request clone and never marks a request
    authenticated itself: native authentication downstream loads the identity (TASK-6014).
    """
    app = web.Application()
    app["auth"] = _token_auth({"token": ("tenant-a", {"sub": "alice"})})
    app["redis"] = Mock()
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "true")
    install_agent_talk_rate_limit(app)
    request = make_mocked_request(
        "GET", "/bots/agent/stream/ws", app=app, headers={"Sec-WebSocket-Protocol": "jwt, token"}
    )
    downstream = AsyncMock(return_value=web.Response())

    await StreamHandler()._ws_subprotocol_preauth_middleware(request, downstream)

    downstream.assert_awaited_once()
    forwarded = downstream.await_args.args[0]
    assert forwarded is not request
    assert forwarded.headers["Authorization"] == "Bearer token"
    assert "authenticated" not in request
    assert "authenticated" not in forwarded
    assert forwarded["_agent_talk_validated_token"] == ("tenant-a", {"sub": "alice"})
    # Downstream of the session middleware the session loads normally (here: no session yet).
    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", AsyncMock(return_value=None))
    principal = await resolve_agent_talk_principal(forwarded)
    # The IdP-returned tenant is the unsigned token prefix, so it never becomes the quota tenant.
    assert (principal.tenant, principal.user_id) == (None, "alice")


@pytest.mark.asyncio
@pytest.mark.parametrize("pinned_with_session", [False, True])
async def test_ws_rejected_reauth_restores_session_keys(
    monkeypatch: pytest.MonkeyPatch, pinned_with_session: bool
) -> None:
    """A rejected principal switch leaves navigator-session's request keys exactly as they were.

    Resolving the candidate loads and caches the candidate's session on the request. Without the
    restore, the other user's session stays cached and the next same-principal renewal is rejected.
    """
    session_keys = (SESSION_OBJECT, SESSION_REQUEST_KEY, SESSION_KEY, SESSION_ID)
    tokens = {
        "alice-1": (None, {"user_id": "alice", "generation": 1}),
        "alice-2": (None, {"user_id": "alice", "generation": 2}),
        "bob": (None, {"user_id": "bob"}),
    }
    stored = {"alice": {"user_id": "alice"}, "bob": {"user_id": "bob"}}
    if not pinned_with_session:
        del stored["alice"]  # the handshake finds no session for alice

    async def get_session(
        request_to_load: web.Request, userdata: dict[str, Any] | None = None, new: bool = False
    ) -> dict[str, Any] | None:
        """Mirror navigator-session: return the cached session, else load the token user's and cache it."""
        session = request_to_load.get(SESSION_OBJECT)
        if session is None and userdata is not None:
            user = userdata["user_id"]
            session = stored.get(user)
            if session is not None:
                request_to_load[SESSION_OBJECT] = session
                request_to_load[SESSION_REQUEST_KEY] = session
                request_to_load[SESSION_KEY] = f"identity-{user}"
                request_to_load[SESSION_ID] = f"sid-{user}"
        return session

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", get_session)
    monkeypatch.setattr("parrot.handlers.scope.get_session", get_session)
    app = web.Application()
    app["auth"] = _token_auth(tokens)
    app["redis"] = Mock()
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "true")
    install_agent_talk_rate_limit(app)
    request = _ws_request(app)
    handler = StreamHandler()

    assert await handler._validate_token(request, "alice-1") is True
    pinned = await resolve_agent_talk_principal(request)  # what stream_websocket does before the upgrade
    assert pinned.user_id == "alice"
    before = {key: request.get(key) for key in session_keys}
    assert all(value is None for value in before.values()) is not pinned_with_session

    assert await handler._validate_token(request, "bob") is False

    assert {key: request.get(key) for key in session_keys} == before
    assert all((key in request) is (before[key] is not None) for key in session_keys)
    assert request["_agent_talk_rate_limit_principal"] == pinned
    assert await handler._validate_token(request, "alice-2") is True
    assert request["_agent_talk_rate_limit_principal"] == pinned


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["rejected", "cancelled"])
@pytest.mark.parametrize("existing", [False, True])
async def test_ws_failed_reauth_restores_overwritten_identity(
    monkeypatch: pytest.MonkeyPatch, existing: bool, outcome: str
) -> None:
    """A rejected or cancelled reauth that overwrote the session keys restores them exactly.

    Keys that existed get their previous values back, keys that did not are removed. The token context and
    pinned principal are restored too, and a cancellation still propagates.
    """
    session_keys = (SESSION_OBJECT, SESSION_REQUEST_KEY, SESSION_KEY, SESSION_ID)
    tokens = {"alice": (None, {"user_id": "alice"}), "bob": (None, {"user_id": "bob"})}
    app = web.Application()
    app["auth"] = _token_auth(tokens)
    app["redis"] = Mock()
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "true")
    install_agent_talk_rate_limit(app)
    request = _ws_request(app)
    handler = StreamHandler()
    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", AsyncMock(return_value=None))
    monkeypatch.setattr("parrot.handlers.scope.get_session", AsyncMock(return_value=None))
    assert await handler._validate_token(request, "alice") is True
    pinned = await resolve_agent_talk_principal(request)
    trusted_context = request["_agent_talk_validated_token"]
    alice_session = {"user_id": "alice"}
    if existing:
        for key in session_keys:
            request[key] = alice_session if key in (SESSION_OBJECT, SESSION_REQUEST_KEY) else f"alice-{key}"
    before = {key: request[key] for key in session_keys if key in request}
    bob_session = {"user_id": "bob"}

    async def overwriting_load(request_to_load: web.Request, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Load bob's session over whatever is cached, then return it or get cancelled."""
        for key in session_keys:
            request_to_load[key] = bob_session if key in (SESSION_OBJECT, SESSION_REQUEST_KEY) else f"bob-{key}"
        if outcome == "cancelled":
            raise asyncio.CancelledError
        return bob_session

    async def cached_session(request_to_load: web.Request, *args: Any, **kwargs: Any) -> Any:
        """Return whatever session is cached on the request, as navigator-session does."""
        return request_to_load.get(SESSION_OBJECT)

    monkeypatch.setattr("parrot.handlers.agent_rate_limit.get_session", overwriting_load)
    monkeypatch.setattr("parrot.handlers.scope.get_session", cached_session)

    if outcome == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await handler._validate_token(request, "bob")
    else:
        assert await handler._validate_token(request, "bob") is False

    assert {key: request[key] for key in session_keys if key in request} == before
    assert request["_agent_talk_validated_token"] == trusted_context
    assert request["_agent_talk_rate_limit_principal"] == pinned


@pytest.mark.asyncio
async def test_ws_dispatch_error_keeps_socket_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frame whose handling raises yields a fixed error and later frames are still served."""
    monkeypatch.setenv("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false")
    app = web.Application()
    handler = StreamHandler()
    handler.configure_routes(app)
    monkeypatch.setattr(handler, "_resolve_connection", AsyncMock(return_value=_connection(_StreamingBot())))
    socket = _FakeWebSocket(
        [
            SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps({"type": "auth", "authorization": 1})),
            SimpleNamespace(type=web.WSMsgType.TEXT, data=json.dumps({"type": "ping"})),
        ]
    )
    monkeypatch.setattr("parrot.handlers.stream.web.WebSocketResponse", lambda **kwargs: socket)

    await handler.stream_websocket(_ws_request(app))

    error, pong = socket.sent[1:]
    assert error == {
        "type": "error",
        "message": "Internal streaming error",
        "session_id": error["session_id"],
        "turn_id": None,
    }
    assert pong == {"type": "pong"}
