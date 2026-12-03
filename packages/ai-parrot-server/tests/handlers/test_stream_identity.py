"""Identity, request isolation, and error framing coverage for StreamHandler."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, AsyncIterator

import pytest
from aiohttp import web

from parrot.core.events.lifecycle.turn_scope import TURN_SCOPE
from parrot.handlers.scope import RequestScope
from parrot.handlers.stream import StreamHandler
from parrot.models.basic import CompletionUsage
from parrot.models.responses import AIMessage

pytestmark = pytest.mark.asyncio


class _Response:
    """In-memory StreamResponse substitute that avoids opening a socket."""

    def __init__(self, *, status: int, reason: str, headers: dict[str, str]) -> None:
        self.status = status
        self.reason = reason
        self.headers = headers
        self.body = bytearray()

    async def prepare(self, request: web.Request) -> None:
        """Match aiohttp's preparation interface."""

    async def write(self, data: bytes) -> None:
        """Capture output bytes."""
        self.body.extend(data)

    async def drain(self) -> None:
        """Match aiohttp's backpressure interface."""

    async def write_eof(self) -> None:
        """Match aiohttp's response finalization interface."""


class _Request(dict[str, Any]):
    """Narrow aiohttp Request double used for direct handler validation."""

    def __init__(self, app: dict[str, Any], payload: Any, user_id: str | None) -> None:
        super().__init__()
        self.app = app
        self.match_info = {"bot_id": "bot"}
        self._payload = payload
        if user_id is not None:
            self.user = SimpleNamespace(id=user_id)

    async def json(self) -> Any:
        """Return the configured JSON payload or reproduce a decode failure."""
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _ScopeResolver:
    """Return a fixed request scope for a test app."""

    def __init__(self, *, superuser: bool = False) -> None:
        self.superuser = superuser

    async def resolve(self, request: web.Request) -> RequestScope:
        """Return the caller scope used by StreamHandler."""
        return RequestScope(
            user_id="authenticated-user",
            tenant="server-tenant",
            groups=frozenset(),
            is_superuser=self.superuser,
        )


class _Bot:
    """Record session and stream arguments while yielding a minimal response."""

    def __init__(self, *, raises: bool = False) -> None:
        self.raises = raises
        self.calls: list[dict[str, Any]] = []
        self.sessions: list[dict[str, Any]] = []

    @asynccontextmanager
    async def session(self, **kwargs: Any) -> AsyncIterator["_Bot"]:
        """Record the trusted session values passed by the handler."""
        self.sessions.append(kwargs)
        yield self

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[Any]:
        """Record the request and yield a final AI message or a safe failure."""
        self.calls.append({"prompt": prompt, **kwargs})
        if self.raises:
            raise RuntimeError("provider secret should never be sent to clients")
        yield "hello"
        yield AIMessage(input=prompt, output="world", model="test", provider="test", usage=CompletionUsage())


class _BotManager:
    """Resolve one test bot through the documented manager methods."""

    def __init__(self, bot: _Bot) -> None:
        self.bot = bot
        self.user_bot_calls = 0

    async def get_user_bot(self, request: web.Request, bot_id: str) -> None:
        """Exercise the normal system-bot fallback path."""
        self.user_bot_calls += 1
        return None

    async def get_bot(self, bot_id: str) -> _Bot | None:
        """Resolve the known bot only."""
        return self.bot if bot_id == "bot" else None


class _WebSocket:
    """Capture JSON frames emitted by the WebSocket message handler."""

    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []

    async def send_json(self, frame: dict[str, Any]) -> None:
        """Record one outbound WebSocket frame."""
        self.frames.append(frame)


def _handler_request(
    payload: Any,
    *,
    superuser: bool = False,
    raises: bool = False,
    user_id: str | None = "authenticated-user",
) -> tuple[StreamHandler, _Request, _Bot, _BotManager]:
    """Build the handler, request, and recording bot for one direct call."""
    bot = _Bot(raises=raises)
    manager = _BotManager(bot)
    app: dict[str, Any] = {
        "bot_manager": manager,
        "scope_resolver": _ScopeResolver(superuser=superuser),
    }
    return StreamHandler(), _Request(app, payload, user_id), bot, manager


async def test_non_superuser_cannot_override_identity_or_server_context(monkeypatch) -> None:
    """Untrusted body identity and server-owned fields never reach ask_stream."""
    handler, request, bot, manager = _handler_request(
        {
            "query": "hello",
            "user_id": "other-user",
            "session_id": "session-a",
            "turn_id": "turn-a",
            "tenant": "client-tenant",
            "system_prompt": "override",
            "permission_context": {"role": "admin"},
            "ctx": "override",
        }
    )
    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Response)

    response = await handler.stream_sse(request)
    frames = [
        json.loads(block[6:]) for block in bytes(response.body).decode().split("\n\n") if block.startswith("data: {")
    ]

    assert response.status == 200
    assert response.headers["X-Session-Id"] == "session-a"
    assert manager.user_bot_calls == 1
    assert bot.calls[0]["prompt"] == "hello"
    assert bot.calls[0]["user_id"] == "authenticated-user"
    assert bot.calls[0]["session_id"] == "session-a"
    assert bot.calls[0]["turn_id"] == "turn-a"
    assert bot.calls[0]["tenant"] == "server-tenant"
    assert not {"system_prompt", "permission_context", "ctx"} & bot.calls[0].keys()
    assert frames[-1]["type"] == "ai_message"
    assert frames[-1]["data"]["session_id"] == "session-a"
    assert bot.sessions[0]["user_id"] == "authenticated-user"
    assert bot.sessions[0]["session_id"] == "session-a"


async def test_superuser_can_supply_user_id_and_generated_session_is_returned(monkeypatch) -> None:
    """A superuser override remains explicit while missing sessions are generated."""
    handler, request, bot, _ = _handler_request({"prompt": "hello", "user_id": "delegated"}, superuser=True)
    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Response)

    response = await handler.stream_ndjson(request)
    body = [json.loads(line) for line in bytes(response.body).decode().splitlines()]

    assert response.status == 200
    assert response.headers["X-Session-Id"] == bot.calls[0]["session_id"]
    assert bot.calls[0]["user_id"] == "delegated"
    assert body[-2]["data"]["session_id"] == response.headers["X-Session-Id"]


async def test_unauthenticated_and_pbac_denied_requests_fail_before_streaming(monkeypatch) -> None:
    """Authentication and PBAC rejections occur before a response is prepared."""
    handler, request, bot, _ = _handler_request({"prompt": "hello"}, user_id=None)
    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Response)
    with pytest.raises(web.HTTPUnauthorized):
        await handler.stream_sse(request)
    assert bot.calls == []

    handler, request, bot, _ = _handler_request({"prompt": "hello"})
    request.app["security"] = object()
    request.app["abac"] = SimpleNamespace(
        _evaluator=SimpleNamespace(check_access=lambda **kwargs: SimpleNamespace(allowed=False))
    )

    async def eval_context(_: web.Request) -> object:
        """Return a PBAC context without requiring a session backend."""
        return object()

    monkeypatch.setattr("parrot.handlers.stream.build_eval_context", eval_context)
    with pytest.raises(web.HTTPForbidden):
        await handler.stream_sse(request)
    assert bot.calls == []


@pytest.mark.parametrize(
    ("method_name", "expected"),
    [
        ("stream_sse", 'data: {"type":"error"'),
        ("stream_ndjson", '"type":"error"'),
        ("stream_chunked", '{"error":"Internal streaming error"'),
    ],
)
async def test_http_stream_errors_are_generic_and_include_turn_identity(
    method_name: str, expected: str, monkeypatch
) -> None:
    """Each HTTP transport emits its public error shape without exception text."""
    handler, request, _, _ = _handler_request(
        {"prompt": "hello", "session_id": "session-error", "turn_id": "turn-error"}, raises=True
    )
    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Response)

    response = await getattr(handler, method_name)(request)
    body = bytes(response.body).decode()

    assert expected in body
    assert "session-error" in body
    assert "turn-error" in body
    assert "provider secret" not in body
    if method_name == "stream_sse":
        assert "data: [DONE]" in body
    if method_name == "stream_ndjson":
        assert '{"done":true}' in body
    if method_name == "stream_chunked":
        assert response.headers["X-Parrot-Stream"] == "chunked-aimessage"


async def test_invalid_json_and_output_mode_are_rejected_before_streaming(monkeypatch) -> None:
    """Bad request bodies do not call the bot or start an HTTP stream."""
    handler, invalid_json_request, bot, _ = _handler_request(ValueError("bad JSON"))
    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Response)
    with pytest.raises(web.HTTPBadRequest):
        await handler.stream_sse(invalid_json_request)
    assert bot.calls == []

    handler, invalid_mode_request, bot, _ = _handler_request({"prompt": "hello", "output_mode": "invalid"})
    with pytest.raises(web.HTTPBadRequest):
        await handler.stream_sse(invalid_mode_request)
    assert bot.calls == []


async def test_websocket_turn_uses_connection_session_and_generic_error() -> None:
    """WebSocket turns retain the handshake identity and never expose exceptions."""
    handler, request, bot, _ = _handler_request({})
    connection = await handler._resolve_connection(request)
    ws = _WebSocket()

    await handler._handle_message(
        ws,
        {"type": "stream_request", "prompt": "hello", "turn_id": "ws-turn"},
        request,
        connection,
        "connection-session",
    )

    assert ws.frames[0] == {
        "type": "stream_start",
        "prompt": "hello",
        "session_id": "connection-session",
        "turn_id": "ws-turn",
    }
    assert ws.frames[-1] == {"type": "stream_complete", "session_id": "connection-session", "turn_id": "ws-turn"}
    assert bot.calls[0]["user_id"] == "authenticated-user"
    assert bot.calls[0]["session_id"] == "connection-session"

    error_handler, error_request, _, _ = _handler_request({}, raises=True)
    error_connection = await error_handler._resolve_connection(error_request)
    error_ws = _WebSocket()
    await error_handler._handle_message(
        error_ws,
        {"type": "stream_request", "prompt": "hello", "session_id": "ws-error", "turn_id": "ws-turn"},
        error_request,
        error_connection,
        "connection-session",
    )

    assert error_ws.frames[-1] == {
        "type": "error",
        "message": "Internal streaming error",
        "session_id": "ws-error",
        "turn_id": "ws-turn",
    }


class _Auth:
    """navigator-auth double exposing only what the WebSocket JWT path uses."""

    def __init__(self, *, revoked: bool = False, user: Any = None) -> None:
        self.revoked = revoked
        self.user = user
        self._idp = SimpleNamespace(decode_token=lambda code: (None, {"user_id": "token-user"}))

    async def _token_is_revoked(self, payload: dict[str, Any]) -> bool:
        """Report the configured revocation state."""
        return self.revoked

    async def get_session_user(self, session: Any) -> Any:
        """Return the configured session user."""
        return self.user


async def test_ws_preauth_validation_does_not_require_session_storage(monkeypatch) -> None:
    """The preauth middleware runs before the session middleware, so it must not load a session."""

    async def no_storage(*args: Any, **kwargs: Any) -> Any:
        """Reproduce navigator-session without installed storage."""
        raise RuntimeError("Missing Configuration of Session Storage")

    monkeypatch.setattr("parrot.handlers.stream.get_session", no_storage)
    handler, request, _, _ = _handler_request({}, user_id=None)
    request.app["auth"] = _Auth()

    assert await handler._validate_token(request, "token") is True
    assert not hasattr(request, "user")


@pytest.mark.parametrize(
    ("revoked", "has_user", "expected"), [(False, True, True), (True, True, False), (False, False, False)]
)
async def test_ws_token_authentication_fails_closed(revoked: bool, has_user: bool, expected: bool, monkeypatch) -> None:
    """Only an unrevoked token with a resolvable session user attaches an identity."""

    async def session(*args: Any, **kwargs: Any) -> dict[str, Any]:
        """Return a loaded session."""
        return {}

    monkeypatch.setattr("parrot.handlers.stream.get_session", session)
    handler, request, _, _ = _handler_request({}, user_id=None)
    request.app["auth"] = _Auth(revoked=revoked, user=SimpleNamespace(id="token-user") if has_user else None)

    assert await handler._authenticate_token(request, "token") is expected
    assert hasattr(request, "user") is expected


async def test_ws_auth_message_cannot_rebind_the_handshake_identity() -> None:
    """A mid-connection auth message validates the token but never replaces the user."""
    handler, request, _, _ = _handler_request({})
    request.app["auth"] = _Auth(user=SimpleNamespace(id="other-user"))
    connection = await handler._resolve_connection(request)
    ws = _WebSocket()

    await handler._handle_message(ws, {"type": "auth", "authorization": "Bearer token"}, request, connection, "s")

    assert ws.frames == [{"type": "auth_success", "message": "Authentication successful"}]
    assert request.user.id == "authenticated-user"


async def test_ws_error_frame_repeats_the_generated_turn_id() -> None:
    """Without a client turn id, the error frame carries the one announced in stream_start."""
    handler, request, bot, _ = _handler_request({}, raises=True)
    connection = await handler._resolve_connection(request)
    ws = _WebSocket()

    await handler._handle_message(ws, {"type": "stream_request", "prompt": "hello"}, request, connection, "s")

    assert ws.frames[-1]["turn_id"] == ws.frames[0]["turn_id"] == bot.calls[0]["turn_id"]
    assert ws.frames[-1]["turn_id"]


async def test_chunked_trailer_carries_the_session_id(monkeypatch) -> None:
    """The final chunked ai_message reports the session used for the turn."""
    handler, request, _, _ = _handler_request({"prompt": "hello", "session_id": "chunked-session"})
    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Response)

    response = await handler.stream_chunked(request)

    trailer = json.loads(bytes(response.body).split(b"\n\x00", 1)[1])
    assert trailer["session_id"] == "chunked-session"


async def test_control_characters_in_session_id_are_rejected() -> None:
    """A session id that cannot be echoed in a header is a client error."""
    handler, request, bot, _ = _handler_request({"prompt": "hello", "session_id": "a\r\nb"})

    with pytest.raises(web.HTTPBadRequest):
        await handler.stream_sse(request)
    assert bot.calls == []


class _DenyingBot(_Bot):
    """Reproduce ``AbstractBot.session`` denying access on entry."""

    @asynccontextmanager
    async def session(self, **kwargs: Any) -> AsyncIterator["_Bot"]:
        """Raise the PBAC denial before yielding."""
        raise web.HTTPUnauthorized(reason="policy detail")
        yield self


@pytest.mark.parametrize("method_name", ["stream_sse", "stream_ndjson", "stream_chunked"])
async def test_session_pbac_denial_is_403_before_any_response(method_name: str, monkeypatch) -> None:
    """A deny raised by bot.session() never follows a prepared stream."""
    handler, request, _, manager = _handler_request({"prompt": "hello"})
    manager.bot = _DenyingBot()
    prepared: list[bool] = []

    class _Tracking(_Response):
        async def prepare(self, request: web.Request) -> None:
            """Record that the stream was started."""
            prepared.append(True)

    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Tracking)

    with pytest.raises(web.HTTPForbidden):
        await getattr(handler, method_name)(request)
    assert prepared == []
    assert manager.bot.calls == []


async def test_websocket_session_pbac_denial_sends_access_denied() -> None:
    """A denied WebSocket turn is never started and reports no policy detail."""
    handler, request, _, manager = _handler_request({})
    manager.bot = _DenyingBot()
    connection = await handler._resolve_connection(request)
    ws = _WebSocket()

    await handler._handle_message(
        ws, {"type": "stream_request", "prompt": "hello", "turn_id": "t"}, request, connection, "s"
    )

    assert ws.frames == [{"type": "error", "message": "Access denied", "session_id": "s", "turn_id": "t"}]


async def test_client_turn_id_never_becomes_the_event_isolation_key(monkeypatch) -> None:
    """Two requests reusing one client turn_id run under distinct server-side scopes."""
    scopes: list[str | None] = []

    class _ScopeBot(_Bot):
        async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[Any]:
            """Record the correlation scope active during the turn."""
            scopes.append(TURN_SCOPE.get())
            yield "ok"

    monkeypatch.setattr("parrot.handlers.stream.web.StreamResponse", _Response)
    for _ in range(2):
        handler, request, _, manager = _handler_request({"prompt": "hello", "turn_id": "1"})
        manager.bot = _ScopeBot()
        await handler.stream_sse(request)

    assert len(set(scopes)) == 2
    assert "1" not in scopes
