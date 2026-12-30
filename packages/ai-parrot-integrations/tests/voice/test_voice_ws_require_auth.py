"""``/ws/voice`` with ``require_auth=True``: the handler is the only gate.

Hosts exclude ``/ws/voice`` from the global auth middleware (a browser cannot
send ``Authorization`` on a WebSocket handshake), so the handler must refuse
anonymous sockets itself: no session (Gemini Live on the server's
credentials), no impersonation through the legacy ``?user_id=`` query, no raw
audio, and no idling past ``auth_timeout``.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from aiohttp import web

from parrot.core import ws_auth
from parrot.core.ws_auth import AuthenticatedUser
from parrot.voice.handler import WS_CLOSE_UNAUTHENTICATED, VoiceChatHandler, WebSocketConnection

AUTH_TIMEOUT = 0.3


class _Validator:
    """Any token is a user named after it, except ``"bad"``."""

    async def validate(self, token: str) -> Optional[AuthenticatedUser]:
        if not token or token == "bad":
            return None
        return AuthenticatedUser(user_id=token, username=token)


@pytest.fixture
async def voice_app(aiohttp_client):
    handler = VoiceChatHandler(
        require_auth=True,
        token_validator=_Validator(),
        auth_timeout=AUTH_TIMEOUT,
    )
    app = web.Application()
    handler.setup_routes(app, include_health=False, include_static=False)
    client = await aiohttp_client(app)
    return client, handler


async def _frame(ws: Any) -> Dict[str, Any]:
    msg = await ws.receive(timeout=2)
    assert msg.type == aiohttp.WSMsgType.TEXT, msg
    return json.loads(msg.data)


async def test_anonymous_cannot_start_a_session_as_another_user(voice_app) -> None:
    client, handler = voice_app
    ws = await client.ws_connect("/ws/voice?user_id=victim")

    connected = await _frame(ws)
    assert connected["type"] == "connected"
    assert connected["authenticated"] is False
    assert connected["require_auth"] is True

    await ws.send_json({"type": "start_session", "config": {}})
    reply = await _frame(ws)
    assert reply["type"] == "auth_required"

    connection = handler.connections[connected["session_id"]]
    assert connection.session_active is False
    assert connection.bot is None
    await ws.close()


async def test_anonymous_binary_audio_is_ignored(voice_app) -> None:
    client, handler = voice_app
    ws = await client.ws_connect("/ws/voice")
    connected = await _frame(ws)

    await ws.send_bytes(b"\x00\x01" * 160)
    await ws.send_json({"type": "ping"})
    assert (await _frame(ws))["type"] == "pong"

    connection = handler.connections[connected["session_id"]]
    assert connection.is_recording is False
    assert connection.audio_buffer == b""
    await ws.close()


async def test_unauthenticated_socket_is_closed_after_auth_timeout(voice_app) -> None:
    client, _handler = voice_app
    ws = await client.ws_connect("/ws/voice")
    await _frame(ws)  # connected

    msg = await ws.receive(timeout=AUTH_TIMEOUT + 2)
    assert msg.type == aiohttp.WSMsgType.CLOSE
    assert ws.close_code == WS_CLOSE_UNAUTHENTICATED


async def test_invalid_token_does_not_authenticate(voice_app) -> None:
    client, _handler = voice_app
    ws = await client.ws_connect("/ws/voice")
    await _frame(ws)  # connected

    await ws.send_json({"type": "auth", "token": "bad"})
    assert (await _frame(ws))["type"] == "auth_error"

    msg = await ws.receive(timeout=AUTH_TIMEOUT + 2)
    assert msg.type == aiohttp.WSMsgType.CLOSE
    assert ws.close_code == WS_CLOSE_UNAUTHENTICATED


async def test_subprotocol_token_authenticates_and_survives_the_timeout(voice_app) -> None:
    client, handler = voice_app
    ws = await client.ws_connect("/ws/voice?user_id=victim", protocols=("jwt", "alice"))

    connected = await _frame(ws)
    assert connected["authenticated"] is True
    assert (await _frame(ws))["type"] == "auth_success"

    await asyncio.sleep(AUTH_TIMEOUT * 2)
    await ws.send_json({"type": "ping"})
    assert (await _frame(ws))["type"] == "pong"
    # The token, not the query string, decides who the socket acts as.
    assert handler.connections[connected["session_id"]].user_id == "alice"
    await ws.close()


async def test_auth_message_within_the_window_keeps_the_socket(voice_app) -> None:
    client, handler = voice_app
    ws = await client.ws_connect("/ws/voice")
    connected = await _frame(ws)

    await ws.send_json({"type": "auth", "token": "bob"})
    assert (await _frame(ws))["type"] == "auth_success"

    await asyncio.sleep(AUTH_TIMEOUT * 2)
    await ws.send_json({"type": "ping"})
    assert (await _frame(ws))["type"] == "pong"
    assert handler.connections[connected["session_id"]].user_id == "bob"
    await ws.close()


class _RevocableValidator(_Validator):
    """Injected one-argument validator that can withdraw every token."""

    revoked = False

    async def validate(self, token: str) -> Optional[AuthenticatedUser]:
        return None if self.revoked else await super().validate(token)


async def _closed_as_unauthenticated(ws: Any) -> None:
    assert (await _frame(ws))["type"] == "auth_error"
    msg = await ws.receive(timeout=2)
    assert msg.type == aiohttp.WSMsgType.CLOSE
    assert ws.close_code == WS_CLOSE_UNAUTHENTICATED


@pytest.mark.parametrize(
    "turn",
    [
        {"type": "start_session", "config": {}},
        {"type": "start_recording"},
        {"type": "stop_recording"},
        {"type": "audio_data", "data": "AAA="},
        {"type": "send_text", "text": "hi"},
        b"\x00\x01",
    ],
    ids=["start_session", "start_recording", "stop_recording", "audio_data", "send_text", "binary"],
)
async def test_voice_turn_rechecks_revocation(voice_app, turn: Any) -> None:
    client, handler = voice_app
    handler.token_validator = validator = _RevocableValidator()
    ws = await client.ws_connect("/ws/voice", protocols=("jwt", "alice"))
    connected = await _frame(ws)
    assert (await _frame(ws))["type"] == "auth_success"
    connection = handler.connections[connected["session_id"]]

    validator.revoked = True
    if isinstance(turn, bytes):
        await ws.send_bytes(turn)
    else:
        await ws.send_json(turn)

    await _closed_as_unauthenticated(ws)
    assert connection.authenticated is False
    assert connection.bot is None
    assert connection.is_recording is False


@pytest.mark.parametrize(
    ("url", "protocols"),
    [("/ws/voice?token=alice", ("jwt", "bad")), ("/ws/voice?token=bad", ())],
    ids=["protocol_not_rescued_by_query", "query"],
)
async def test_rejected_handshake_token_is_final(voice_app, url: str, protocols: tuple) -> None:
    client, handler = voice_app
    handler.require_auth = False
    ws = await client.ws_connect(url, protocols=protocols)

    await _closed_as_unauthenticated(ws)
    assert handler.connections == {}


async def test_another_users_token_cannot_take_over_the_socket(voice_app) -> None:
    client, _handler = voice_app
    ws = await client.ws_connect("/ws/voice", protocols=("jwt", "alice"))
    await _frame(ws)  # connected
    await _frame(ws)  # auth_success

    await ws.send_json({"type": "auth", "token": "mallory"})
    await _closed_as_unauthenticated(ws)


async def test_default_validator_receives_the_connection_request(aiohttp_client, monkeypatch) -> None:
    seen: list = []

    async def fake_navigator(request: web.Request, token: str):
        seen.append((request.path, token))
        return None, {"user_id": "u1", "username": "ana"}

    monkeypatch.setattr(ws_auth, "validate_navigator_token", fake_navigator)
    handler = VoiceChatHandler(require_auth=True)
    app = web.Application()
    handler.setup_routes(app, include_health=False, include_static=False)
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws/voice")
    await _frame(ws)  # connected
    await ws.send_json({"type": "auth", "token": "frame"})

    assert (await _frame(ws))["type"] == "auth_success"
    assert seen == [("/ws/voice", "frame")]
    await ws.close()


@pytest.mark.parametrize("msg_type", ["start_recording", "stop_recording"])
async def test_broadcast_turn_rechecks_revocation(msg_type: str) -> None:
    handler = VoiceChatHandler(require_auth=True, token_validator=_RevocableValidator())
    handler.token_validator.revoked = True
    connection = WebSocketConnection(
        ws=AsyncMock(closed=False),
        session_id="s1",
        authenticated=True,
        user=AuthenticatedUser(user_id="alice", username="alice"),
        token="alice",
    )
    service = AsyncMock()

    await handler._handle_broadcast_message(service, MagicMock(connection=connection), {"type": msg_type})

    connection.ws.close.assert_awaited_once_with(code=WS_CLOSE_UNAUTHENTICATED, message=b"unauthorized")
    assert service.mock_calls == []
