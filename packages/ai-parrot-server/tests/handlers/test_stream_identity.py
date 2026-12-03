"""Identity, request isolation, and error framing coverage for StreamHandler."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, AsyncIterator

import pytest
from aiohttp import web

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
