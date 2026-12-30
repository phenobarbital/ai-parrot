"""Authenticated, agent-scoped voice WebSockets (FEAT-941).

Base class for ``/ws/transcribe/{agent_id}`` and ``/ws/speak/{agent_id}``: JWT from the ``jwt`` subprotocol (or a
first ``auth`` frame), navigator session loaded from the token payload, agent resolved with PBAC, and a watcher
that closes the socket when the session ends. Every step fails closed.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional

from aiohttp import WSMsgType, web
from aiohttp.http import WS_CLOSED_MESSAGE
from navconfig.logging import logging
from navigator_session import get_session
from navigator_session.conf import SESSION_OBJECT, SESSION_STORAGE
from pydantic import BaseModel, ConfigDict

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.core.ws_auth import AuthenticatedUser, TokenValidator

JWT_SUBPROTOCOL: str = "jwt"
WS_CLOSE_BAD_REQUEST, WS_CLOSE_UNAUTHORIZED, WS_CLOSE_FORBIDDEN, WS_CLOSE_NOT_FOUND, WS_CLOSE_UNAVAILABLE = (
    4400,
    4401,
    4403,
    4404,
    4503,
)


#: Request key holding the credential of this one connection.
_TOKEN_KEY = "parrot.voice_ws_token"
#: Client frames that start no new turn; any other text frame revalidates the credential first.
_PASSIVE_FRAMES = ("ping", "cancel", "cancel_recording", "end_session", "speak_append", "speak_end")


class _GuardedWebSocket(web.WebSocketResponse):
    """WebSocket that runs ``turn_guard`` before handing a turn-starting frame to the reader."""

    turn_guard: Optional[Callable[[], Awaitable[bool]]] = None

    async def receive(self, timeout: Optional[float] = None) -> Any:
        """Receive the next frame, reporting the socket closed when the guard refuses it."""
        msg = await super().receive(timeout)
        if self.turn_guard is None or msg.type != WSMsgType.TEXT:
            return msg
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError):
            data = None
        if isinstance(data, dict) and data.get("type") in _PASSIVE_FRAMES:
            return msg
        if await self.turn_guard():
            return msg
        await self.close(code=WS_CLOSE_UNAUTHORIZED, message=b"token_revoked")
        return WS_CLOSED_MESSAGE


class _MalformedHandshake(Exception):
    """The first frame was not a well-formed ``auth`` frame (close 4400)."""


class VoiceWSContext(BaseModel):
    """What a voice socket knows after the handshake."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    ws: Any
    user: Any
    agent: Any
    agent_id: str
    session_id: str


class AuthenticatedVoiceWS:
    """Base for agent-scoped voice WebSockets (see spec section 3, Module 3)."""

    _logger_name: str = "Parrot.AuthenticatedVoiceWS"

    def __init__(
        self,
        *,
        token_validator: Optional[TokenValidator] = None,
        auth_timeout: float = 10.0,
        max_msg_size: int = 4 * 1024 * 1024,
        session_recheck_interval: float = 30.0,
    ) -> None:
        """Initialize the authenticated WebSocket base.

        Args:
            token_validator: Validator for the JWT carried by the handshake or auth frame.
            auth_timeout: Wall-clock seconds allowed for first-frame authentication.
            max_msg_size: Maximum accepted WebSocket frame size in bytes.
            session_recheck_interval: Seconds between session checks; non-positive disables checks.
        """
        self.token_validator = token_validator or TokenValidator(allow_anonymous=False)
        self.auth_timeout = auth_timeout
        self.max_msg_size = max_msg_size
        self.session_recheck_interval = session_recheck_interval
        self.logger = logging.getLogger(self._logger_name)

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        """Authenticate the request, enforce agent PBAC, and serve the socket.

        Args:
            request: Incoming aiohttp WebSocket request.

        Returns:
            The prepared WebSocket response after the connection ends.
        """
        token = self._protocol_token(request)
        ws = _GuardedWebSocket(
            heartbeat=30.0,
            max_msg_size=self.max_msg_size,
            protocols=(JWT_SUBPROTOCOL,) if token else (),
        )
        await ws.prepare(request)
        watcher: Optional[asyncio.Task] = None
        try:
            try:
                user = await self._authenticate(ws, token, request)
            except _MalformedHandshake:
                await ws.close(code=WS_CLOSE_BAD_REQUEST, message=b"malformed_handshake")
                return ws
            if user is None:
                await ws.close(code=WS_CLOSE_UNAUTHORIZED, message=b"unauthorized")
                return ws

            try:
                session = await get_session(request, user.raw_payload, new=False)
            except Exception as exc:  # noqa: BLE001 - any session failure must fail closed
                self.logger.warning(
                    "Voice WebSocket session load failed for user %s (%s)",
                    user.user_id,
                    type(exc).__name__,
                )
                session = None
            if session is None:
                await ws.close(code=WS_CLOSE_UNAUTHORIZED, message=b"session_required")
                return ws

            manager = request.app.get("bot_manager")
            if manager is None:
                await ws.close(code=WS_CLOSE_UNAVAILABLE, message=b"bot_manager_unavailable")
                return ws

            agent_id = request.match_info.get("agent_id", "")
            try:
                agent = await manager.get_bot(agent_id, request=request)
            except AgentAccessDenied:
                self.logger.info("Voice WebSocket access denied for user %s and agent %s", user.user_id, agent_id)
                await ws.close(code=WS_CLOSE_FORBIDDEN, message=b"forbidden")
                return ws
            except Exception as exc:  # noqa: BLE001 - a broken agent must close explicitly, never normally
                self.logger.warning("Voice WebSocket could not load agent %s (%s)", agent_id, type(exc).__name__)
                await ws.close(code=WS_CLOSE_UNAVAILABLE, message=b"agent_unavailable")
                return ws
            if agent is None:
                await ws.close(code=WS_CLOSE_NOT_FOUND, message=b"agent_not_found")
                return ws

            session_id = str(uuid.uuid4())
            ctx = VoiceWSContext(
                ws=ws,
                user=user,
                agent=agent,
                agent_id=agent_id,
                session_id=session_id,
            )
            await self._send_frame(
                ws,
                {
                    "type": "connected",
                    "session_id": session_id,
                    "authenticated": True,
                },
            )
            await self._send_frame(
                ws,
                {
                    "type": "auth_success",
                    "user": {
                        "user_id": user.user_id,
                        "username": user.username,
                    },
                },
            )
            ws.turn_guard = lambda: self._token_still_valid(request, user)
            if self.session_recheck_interval > 0:
                watcher = asyncio.create_task(self._watch_session(request, ws, user))
            await self.serve(ctx)
        finally:
            if watcher is not None:
                watcher.cancel()
                await asyncio.wait([watcher])  # does not swallow our own cancellation
            # The socket only reads the session. Left on the request, the (already "changed") object would be saved
            # by navigator-session's middleware after we return, reviving a logged-out or expired session.
            request.pop(SESSION_OBJECT, None)
            request.pop(_TOKEN_KEY, None)
            if not ws.closed:
                await ws.close()
        return ws

    async def serve(self, ctx: VoiceWSContext) -> None:
        """Run the subclass message loop.

        Args:
            ctx: Authenticated voice WebSocket context.

        Raises:
            NotImplementedError: When a subclass has not implemented its protocol.
        """
        raise NotImplementedError("AuthenticatedVoiceWS subclasses implement serve()")

    async def send_error(self, ws: Any, code: str, message: str, **extra: Any) -> None:
        """Send a structured error frame without raising for a closed socket.

        Args:
            ws: WebSocket-like object with ``send_json`` and ``closed``.
            code: Stable machine-readable error code.
            message: Human-readable error message.
            **extra: Additional error fields.
        """
        await self._send_frame(ws, {"type": "error", "code": code, "message": message, **extra})

    async def _send_frame(self, ws: Any, payload: Dict[str, Any]) -> bool:
        """Send one JSON frame, returning false when the socket has vanished.

        Args:
            ws: WebSocket-like object with ``send_json`` and ``closed``.
            payload: JSON-serializable frame payload.

        Returns:
            ``True`` when the frame was sent, otherwise ``False``.
        """
        if ws.closed:
            return False
        try:
            await ws.send_json(payload)
        except (ConnectionResetError, RuntimeError):
            return False
        return True

    @staticmethod
    def _protocol_token(request: web.Request) -> Optional[str]:
        """Extract the token from ``Sec-WebSocket-Protocol: jwt, <token>``.

        Args:
            request: Incoming aiohttp request.

        Returns:
            The first non-``jwt`` protocol value, or ``None``.
        """
        parts = [part.strip() for part in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if part.strip()]
        if JWT_SUBPROTOCOL not in parts:
            return None
        tokens = [part for part in parts if part != JWT_SUBPROTOCOL]
        return tokens[0] if tokens else None

    async def _authenticate(
        self,
        ws: web.WebSocketResponse,
        token: Optional[str],
        request: web.Request,
    ) -> Optional[AuthenticatedUser]:
        """Validate a protocol token or wait for a first-frame token.

        Args:
            ws: Prepared WebSocket response.
            token: Token extracted from the WebSocket subprotocols, if any.
            request: Upgrade request of this connection; the presented token is kept on it.

        Returns:
            The authenticated user, or ``None`` on an invalid token, closure, or timeout.

        Raises:
            _MalformedHandshake: The first text frame is not a JSON ``auth`` object.
        """
        if token:
            request[_TOKEN_KEY] = token
            return await self._validate_token(token, request)

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.auth_timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return None
            try:
                msg = await asyncio.wait_for(ws.receive(), timeout=remaining)
            except (asyncio.TimeoutError, StopAsyncIteration):
                return None

            if msg.type == WSMsgType.BINARY:
                continue
            if msg.type != WSMsgType.TEXT:
                return None
            try:
                data = json.loads(msg.data)
            except (ValueError, TypeError):
                raise _MalformedHandshake from None
            if not isinstance(data, dict) or data.get("type") != "auth":
                raise _MalformedHandshake
            token = str(data.get("token", ""))
            request[_TOKEN_KEY] = token
            return await self._validate_token(token, request)

    async def _validate_token(self, token: str, request: web.Request) -> Optional[AuthenticatedUser]:
        """Validate a credential with exactly one backend; a rejection or failure is final.

        The stock ``TokenValidator`` needs the connection's request to reach the Navigator IdP.
        Injected validators keep their one-argument ``validate(token)`` contract.

        Args:
            token: Raw credential presented by the client.
            request: Upgrade request of the connection presenting it.

        Returns:
            The authenticated user, or ``None``.
        """
        validator = self.token_validator
        try:
            if getattr(type(validator), "validate", None) is TokenValidator.validate:
                return await validator.validate(token, request=request)
            return await validator.validate(token)
        except Exception as exc:  # noqa: BLE001 - a failing validator never admits
            self.logger.warning("Voice WebSocket token validation failed (%s)", type(exc).__name__)
            return None

    async def _token_still_valid(self, request: web.Request, user: AuthenticatedUser) -> bool:
        """Tell whether the connection's token is still admitted for the same user.

        Args:
            request: Upgrade request holding the connection's token.
            user: User authenticated at the handshake.

        Returns:
            ``False`` when the token is revoked, unverifiable or names another user.
        """
        token = request.get(_TOKEN_KEY)
        current = await self._validate_token(token, request) if token else None
        return current is not None and current.user_id == user.user_id

    async def _watch_session(
        self,
        request: web.Request,
        ws: web.WebSocketResponse,
        user: AuthenticatedUser,
    ) -> None:
        """Close the socket when its navigator session disappears or its token is revoked.

        Args:
            request: Request holding navigator-session storage state.
            ws: Prepared WebSocket response.
            user: Authenticated user whose session must remain live.
        """
        while not ws.closed:
            await asyncio.sleep(self.session_recheck_interval)
            storage = request.get(SESSION_STORAGE)
            try:
                session = (
                    await storage.load_session(
                        request=request,
                        userdata=user.raw_payload,
                        new=False,
                        ignore_cookie=True,
                    )
                    if storage is not None
                    else None
                )
            except Exception as exc:  # noqa: BLE001 - any storage failure must fail closed
                self.logger.warning(
                    "Voice WebSocket session re-check failed for user %s (%s)",
                    user.user_id,
                    type(exc).__name__,
                )
                session = None
            if session is None:
                self.logger.info("Voice WebSocket session ended for user %s", user.user_id)
                await ws.close(code=WS_CLOSE_UNAUTHORIZED, message=b"session_expired")
                return
            if not await self._token_still_valid(request, user):
                self.logger.info("Voice WebSocket token no longer admitted for user %s", user.user_id)
                await ws.close(code=WS_CLOSE_UNAUTHORIZED, message=b"token_revoked")
                return
