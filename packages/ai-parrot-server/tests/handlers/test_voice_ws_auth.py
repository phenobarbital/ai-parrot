"""AuthenticatedVoiceWS handshake, fail-closed paths, and session re-check tests."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from aiohttp import WSMsgType, web
from navigator_session.conf import SESSION_STORAGE

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.core.ws_auth import TokenValidator
from parrot.handlers import voice_ws
from parrot.handlers.voice_ws import AuthenticatedVoiceWS, VoiceWSContext

_DEFAULT = object()


class _PingWS(AuthenticatedVoiceWS):
    """Minimal handler that answers ``ping`` with ``pong``."""

    async def serve(self, ctx: VoiceWSContext) -> None:
        """Run the ping-only test protocol.

        Args:
            ctx: Authenticated voice WebSocket context.
        """
        async for msg in ctx.ws:
            if msg.type == WSMsgType.TEXT and msg.json().get("type") == "ping":
                await ctx.ws.send_json({"type": "pong"})


class _FakeManager:
    """Record agent lookups and return a configured result."""

    def __init__(self, result: Any = _DEFAULT) -> None:
        """Initialize the fake manager.

        Args:
            result: Agent object, ``None``, or exception to raise.
        """
        self.result = object() if result is _DEFAULT else result
        self.calls: list[tuple[str, web.Request]] = []

    async def get_bot(self, agent_id: str, *, request: web.Request) -> Any:
        """Return or raise the configured result.

        Args:
            agent_id: Requested agent identifier.
            request: WebSocket request passed for PBAC evaluation.

        Returns:
            The configured agent object.

        Raises:
            Exception: The configured exception result.
        """
        self.calls.append((agent_id, request))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class _FakeStorage:
    """Record session re-checks and return a configured result."""

    def __init__(self, result: Any = None) -> None:
        """Initialize the fake storage.

        Args:
            result: Session object, ``None``, or exception to raise.
        """
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def load_session(self, **kwargs: Any) -> Any:
        """Return or raise the configured session result.

        Args:
            **kwargs: Session loader arguments recorded for assertions.

        Returns:
            The configured session object.

        Raises:
            Exception: The configured exception result.
        """
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _validator() -> TokenValidator:
    """Return a deterministic validator accepting only ``good``."""
    return TokenValidator(
        validator_func=lambda token: {"user_id": "u1", "username": "ana"} if token == "good" else None
    )


@pytest.fixture(autouse=True)
def _patch_get_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Load each test app's configured initial navigator session."""

    async def fake_get_session(
        request: web.Request,
        userdata: dict[str, Any],
        new: bool = False,
    ) -> Any:
        request.app["get_session_calls"].append((userdata, new))
        result = request.app["initial_session"]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(voice_ws, "get_session", fake_get_session)


def _make_app(
    *,
    manager: _FakeManager | None = None,
    include_manager: bool = True,
    initial_session: Any = _DEFAULT,
    storage: _FakeStorage | None = None,
    auth_timeout: float = 0.2,
    session_recheck_interval: float = 0.0,
) -> web.Application:
    """Build a minimal app for the authenticated voice handler.

    Args:
        manager: Fake manager to expose through the app.
        include_manager: Whether the app includes the manager key.
        initial_session: Value returned by the patched initial session load.
        storage: Fake storage used by the session watcher.
        auth_timeout: First-frame authentication timeout.
        session_recheck_interval: Watcher interval; non-positive disables it.

    Returns:
        Configured aiohttp application.
    """
    fake_storage = storage or _FakeStorage(object())

    @web.middleware
    async def install_storage(request: web.Request, handler: Any) -> web.StreamResponse:
        request[SESSION_STORAGE] = fake_storage
        return await handler(request)

    app = web.Application(middlewares=[install_storage])
    app["initial_session"] = object() if initial_session is _DEFAULT else initial_session
    app["get_session_calls"] = []
    if include_manager:
        app["bot_manager"] = manager or _FakeManager()
    handler = _PingWS(
        token_validator=_validator(),
        auth_timeout=auth_timeout,
        session_recheck_interval=session_recheck_interval,
    )
    app.router.add_get("/ws/test/{agent_id}", handler.handle)
    return app


async def _receive_json(ws: Any) -> dict[str, Any]:
    """Receive one JSON text frame from a test WebSocket."""
    msg = await ws.receive(timeout=1.0)
    assert msg.type == WSMsgType.TEXT
    return msg.json()


async def _assert_closed(ws: Any, code: int, reason: str | None = None) -> None:
    """Assert that the next server frame closes the test WebSocket."""
    msg = await ws.receive(timeout=1.0)
    assert msg.type == WSMsgType.CLOSE
    assert msg.data == code
    if reason is not None:
        assert msg.extra == reason


async def _receive_handshake(ws: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Receive the connected and authentication-success frames."""
    connected = await _receive_json(ws)
    authenticated = await _receive_json(ws)
    assert connected["type"] == "connected"
    assert connected["authenticated"] is True
    assert authenticated == {
        "type": "auth_success",
        "user": {"user_id": "u1", "username": "ana"},
    }
    return connected, authenticated


async def test_voice_ws_subprotocol_echoes_jwt_only(aiohttp_client: Any) -> None:
    """The handshake selects ``jwt`` without echoing the credential."""
    client = await aiohttp_client(_make_app())
    ws = await client.ws_connect("/ws/test/guide", protocols=("jwt", "good"))

    assert ws.protocol == "jwt"
    selected_protocol = ws._response.headers.get("Sec-WebSocket-Protocol", "")
    assert selected_protocol == "jwt"
    assert "good" not in selected_protocol
    await _receive_handshake(ws)
    await ws.close()


async def test_voice_ws_first_message_auth_and_timeout(aiohttp_client: Any) -> None:
    """Binary frames are dropped before auth and one wall-clock timeout applies."""
    client = await aiohttp_client(_make_app(auth_timeout=0.2))
    ws = await client.ws_connect("/ws/test/guide")
    await ws.send_bytes(b"not-auth")
    await ws.send_json({"type": "auth", "token": "good"})
    await _receive_handshake(ws)
    await ws.close()

    timeout_client = await aiohttp_client(_make_app(auth_timeout=0.05))
    timed_out = await timeout_client.ws_connect("/ws/test/guide")
    await _assert_closed(timed_out, voice_ws.WS_CLOSE_UNAUTHORIZED)


@pytest.mark.parametrize(
    ("case", "expected_code", "manager_called"),
    [
        ("invalid_token", voice_ws.WS_CLOSE_UNAUTHORIZED, False),
        ("missing_session", voice_ws.WS_CLOSE_UNAUTHORIZED, False),
        ("session_error", voice_ws.WS_CLOSE_UNAUTHORIZED, False),
        ("access_denied", voice_ws.WS_CLOSE_FORBIDDEN, True),
        ("missing_agent", voice_ws.WS_CLOSE_NOT_FOUND, True),
        ("missing_manager", voice_ws.WS_CLOSE_UNAVAILABLE, False),
    ],
)
async def test_voice_ws_fail_closed(
    aiohttp_client: Any,
    case: str,
    expected_code: int,
    manager_called: bool,
) -> None:
    """Every authentication, session, manager, and PBAC failure closes explicitly."""
    manager_result: Any = object()
    if case == "access_denied":
        manager_result = AgentAccessDenied("guide")
    elif case == "missing_agent":
        manager_result = None
    manager = _FakeManager(manager_result)
    initial_session: Any = object()
    if case == "missing_session":
        initial_session = None
    elif case == "session_error":
        initial_session = RuntimeError("storage unavailable")
    app = _make_app(
        manager=manager,
        include_manager=case != "missing_manager",
        initial_session=initial_session,
    )
    client = await aiohttp_client(app)
    token = "bad" if case == "invalid_token" else "good"
    ws = await client.ws_connect("/ws/test/guide", protocols=("jwt", token))

    await _assert_closed(ws, expected_code)
    assert bool(manager.calls) is manager_called
    if manager_called:
        assert manager.calls[0][0] == "guide"
    if case in {"missing_session", "session_error"}:
        assert manager.calls == []


async def test_voice_ws_session_recheck_closes_on_logout(aiohttp_client: Any) -> None:
    """The watcher fails closed, preserves live sessions, and can be disabled."""
    for result in (None, RuntimeError("redis unavailable")):
        storage = _FakeStorage(result)
        client = await aiohttp_client(_make_app(storage=storage, session_recheck_interval=0.02))
        ws = await client.ws_connect("/ws/test/guide", protocols=("jwt", "good"))
        await _receive_handshake(ws)
        await _assert_closed(ws, voice_ws.WS_CLOSE_UNAUTHORIZED, "session_expired")
        assert len(storage.calls) == 1
        assert storage.calls[0]["new"] is False
        assert storage.calls[0]["ignore_cookie"] is True

    live_storage = _FakeStorage(object())
    live_client = await aiohttp_client(_make_app(storage=live_storage, session_recheck_interval=0.02))
    live_ws = await live_client.ws_connect("/ws/test/guide", protocols=("jwt", "good"))
    await _receive_handshake(live_ws)
    await asyncio.sleep(0.08)
    await live_ws.send_json({"type": "ping"})
    assert await _receive_json(live_ws) == {"type": "pong"}
    assert live_storage.calls
    await live_ws.close()

    disabled_storage = _FakeStorage(None)
    disabled_client = await aiohttp_client(_make_app(storage=disabled_storage, session_recheck_interval=0.0))
    disabled_ws = await disabled_client.ws_connect("/ws/test/guide", protocols=("jwt", "good"))
    await _receive_handshake(disabled_ws)
    await asyncio.sleep(0.08)
    await disabled_ws.send_json({"type": "ping"})
    assert await _receive_json(disabled_ws) == {"type": "pong"}
    assert disabled_storage.calls == []
    await disabled_ws.close()
