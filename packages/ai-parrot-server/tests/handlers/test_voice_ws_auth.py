"""AuthenticatedVoiceWS handshake, fail-closed paths, and session re-check tests."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from aiohttp import WSMsgType, web
from navigator_session import get_session as navigator_get_session
from navigator_session.conf import SESSION_ID, SESSION_KEY, SESSION_STORAGE
from navigator_session.middleware import session_middleware
from navigator_session.storages import redis as redis_storage

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.core import ws_auth
from parrot.core.ws_auth import AuthenticatedUser, TokenValidator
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
    "first_frame", ["{not json", "[1]", '{"type": "ping"}', "1" * 5000], ids=["syntax", "array", "type", "huge_int"]
)
async def test_voice_ws_malformed_handshake_closes_4400(aiohttp_client: Any, first_frame: str) -> None:
    """A first frame that is not an ``auth`` object is a malformed handshake, not a failed login."""
    client = await aiohttp_client(_make_app())
    ws = await client.ws_connect("/ws/test/guide")
    await ws.send_str(first_frame)

    await _assert_closed(ws, voice_ws.WS_CLOSE_BAD_REQUEST, "malformed_handshake")


async def test_voice_ws_broken_agent_closes_explicitly(aiohttp_client: Any) -> None:
    """An agent that fails to load never ends the socket with a normal close code."""
    client = await aiohttp_client(_make_app(manager=_FakeManager(RuntimeError("configure failed"))))
    ws = await client.ws_connect("/ws/test/guide", protocols=("jwt", "good"))

    await _assert_closed(ws, voice_ws.WS_CLOSE_UNAVAILABLE, "agent_unavailable")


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


@pytest.mark.parametrize("recheck_interval", [0.02, 30.0], ids=["watcher_closes", "client_closes_first"])
async def test_voice_ws_never_resurrects_a_logged_out_session(
    aiohttp_client: Any,
    monkeypatch: pytest.MonkeyPatch,
    recheck_interval: float,
) -> None:
    """With the real session middleware and storage, a closing socket must not write the session back."""
    database: dict[str, str] = {}
    writes: list[str] = []

    class _MemoryRedis:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def get(self, key: str) -> str | None:
            return database.get(key)

        async def set(self, key: str, value: str, expire: int | None = None) -> None:
            writes.append(key)
            database[key] = value

        async def delete(self, key: str) -> None:
            database.pop(key, None)

    monkeypatch.setattr(redis_storage.aioredis, "Redis", _MemoryRedis)
    monkeypatch.setattr(voice_ws, "get_session", navigator_get_session)  # undo the autouse fake
    storage = redis_storage.RedisStorage()
    database["session:S1"] = storage._encoder({SESSION_KEY: "ana", SESSION_ID: "S1"})
    app = web.Application(middlewares=[session_middleware(web.Application(), storage)])
    app["bot_manager"] = _FakeManager()
    validator = TokenValidator(validator_func=lambda token: {"user_id": "u1", SESSION_ID: "S1", SESSION_KEY: "ana"})
    handler = _PingWS(token_validator=validator, session_recheck_interval=recheck_interval)
    app.router.add_get("/ws/test/{agent_id}", handler.handle)
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/ws/test/guide", protocols=("jwt", "good"))
    assert (await _receive_json(ws))["type"] == "connected"
    assert (await _receive_json(ws))["type"] == "auth_success"

    database.pop("session:S1")  # logout
    if recheck_interval < 1:
        await _assert_closed(ws, voice_ws.WS_CLOSE_UNAUTHORIZED, "session_expired")
    await ws.close()
    await asyncio.sleep(0.1)

    assert "session:S1" not in database
    assert writes == []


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


class _RevocableValidator:
    """One-argument injected validator whose verdict can be withdrawn."""

    def __init__(self) -> None:
        self.verdict: Any = "u1"
        self.calls: list[str] = []

    async def validate(self, token: str) -> AuthenticatedUser | None:
        self.calls.append(token)
        if isinstance(self.verdict, Exception):
            raise self.verdict
        if self.verdict is None or token != "good":
            return None
        return AuthenticatedUser(user_id=self.verdict, username="ana")


async def _revocable_client(aiohttp_client: Any, validator: Any, interval: float = 0.0) -> Any:
    """Serve the ping handler with a given validator and a session that stays live."""

    @web.middleware
    async def install_storage(request: web.Request, handler: Any) -> web.StreamResponse:
        request[SESSION_STORAGE] = _FakeStorage(object())
        return await handler(request)

    app = web.Application(middlewares=[install_storage])
    app["initial_session"] = object()
    app["get_session_calls"] = []
    app["bot_manager"] = _FakeManager()
    handler = _PingWS(token_validator=validator, session_recheck_interval=interval)
    app.router.add_get("/ws/test/{agent_id}", handler.handle)
    return await aiohttp_client(app)


@pytest.mark.parametrize("channel", ["subprotocol", "first_message"])
@pytest.mark.parametrize("verdict", [None, RuntimeError("idp down"), "u2"], ids=["revoked", "idp_error", "other_user"])
async def test_ws_revocation_is_final(aiohttp_client: Any, channel: str, verdict: Any) -> None:
    """A new turn rechecks the token once and closes; pings do not."""
    validator = _RevocableValidator()
    client = await _revocable_client(aiohttp_client, validator)
    protocols = ("jwt", "good") if channel == "subprotocol" else ()
    ws = await client.ws_connect("/ws/test/guide", protocols=protocols)
    if not protocols:
        await ws.send_json({"type": "auth", "token": "good"})
    await _receive_handshake(ws)

    validator.verdict = verdict
    await ws.send_json({"type": "ping"})
    assert await _receive_json(ws) == {"type": "pong"}
    await ws.send_json({"type": "speak"})
    await _assert_closed(ws, voice_ws.WS_CLOSE_UNAUTHORIZED, "token_revoked")
    assert validator.calls == ["good", "good"]


async def test_ws_watcher_closes_a_revoked_token(aiohttp_client: Any) -> None:
    """An idle socket is closed when its token is revoked, even with a live session."""
    validator = _RevocableValidator()
    client = await _revocable_client(aiohttp_client, validator, interval=0.02)
    ws = await client.ws_connect("/ws/test/guide", protocols=("jwt", "good"))
    await _receive_handshake(ws)

    validator.verdict = None
    await _assert_closed(ws, voice_ws.WS_CLOSE_UNAUTHORIZED, "token_revoked")


async def test_ws_default_validator_receives_the_connection_request(
    aiohttp_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stock validator reaches the IdP with the request of each channel; its refusal closes."""
    seen: list[tuple[str, str]] = []

    async def fake_navigator(request: web.Request, token: str) -> None:
        seen.append((request.path, token))

    monkeypatch.setattr(ws_auth, "validate_navigator_token", fake_navigator)
    client = await _revocable_client(aiohttp_client, None)
    ws = await client.ws_connect("/ws/test/guide", protocols=("jwt", "header"))
    await _assert_closed(ws, voice_ws.WS_CLOSE_UNAUTHORIZED, "unauthorized")
    ws = await client.ws_connect("/ws/test/guide")
    await ws.send_json({"type": "auth", "token": "frame"})
    await _assert_closed(ws, voice_ws.WS_CLOSE_UNAUTHORIZED, "unauthorized")

    assert seen == [("/ws/test/guide", "header"), ("/ws/test/guide", "frame")]
