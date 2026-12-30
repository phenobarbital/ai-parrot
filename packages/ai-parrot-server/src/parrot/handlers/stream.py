import asyncio
import contextlib
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, AsyncIterator, Dict, Optional, Set, TYPE_CHECKING

from aiohttp import web
from datamodel.parsers.json import json_encoder, json_decoder  # pylint: disable=E0611 # noqa
from navigator_session import get_session
from navigator_session.conf import SESSION_ID, SESSION_KEY, SESSION_OBJECT, SESSION_REQUEST_KEY, SESSION_STORAGE
from navigator.views import BaseHandler
from navigator_auth.conf import AUTH_MECHANISM_KEY
from parrot.auth.session_identity import resolve_user_id
from parrot.bots import AbstractBot
from parrot.core.ws_auth import validate_navigator_token
from parrot.models.responses import AIMessage
from parrot.outputs import OutputMode
from parrot.core.events.lifecycle import (
    AfterToolCallEvent,
    BeforeToolCallEvent,
    ToolCallFailedEvent,
    get_global_registry,
)
from parrot.core.events.lifecycle.turn_scope import in_turn_scope, turn_scope  # provided by TASK-3402

from .agent_rate_limit import (
    enforce_agent_talk_rate_limit,
    install_agent_talk_rate_limit,
    resolve_agent_talk_principal,
)
from .client_input import sanitize_search_params
from .navigator_access import authorize_protected_action
from .scope import get_scope_resolver, has_installed_resolver
from parrot.handlers.caller_context import with_request_caller
from parrot.tools.manager import protected_dispatch

if TYPE_CHECKING:
    from parrot.auth.permission import PermissionContext

# Identity the last agent:chat check authorized on this request.
_AUTHORIZED_IDENTITY_KEY = "_stream_authorized_identity"

# Session resolved from the WebSocket subprotocol token, kept for the URI policy check.
_WS_TOKEN_SESSION_KEY = "_stream_ws_token_session"

# AgentTalk rate-limit state shared with ``agent_rate_limit`` (FEAT-953).
_RATE_LIMITER_APP_KEY = "agent_talk_rate_limiter"
_RATE_LIMIT_PRINCIPAL_KEY = "_agent_talk_rate_limit_principal"
_RATE_LIMIT_TOKEN_KEY = "_agent_talk_validated_token"
# Request keys navigator-session writes when it loads a session; a rejected reauth must leave them untouched.
_SESSION_REQUEST_KEYS = (SESSION_OBJECT, SESSION_REQUEST_KEY, SESSION_KEY, SESSION_ID)

_STREAM_BODY_KEYS = frozenset(
    {
        "prompt",
        "query",
        "session_id",
        "user_id",
        "message_id",
        "turn_id",
        "search_type",
        "search_kwargs",
        "metric_type",
        "limit",
        "score_threshold",
        "ensemble_config",
        "return_sources",
        "use_vector_context",
        "use_conversation_history",
        "use_tools",
        "output_mode",
        "llm",
        "model",
        "temperature",
        "max_tokens",
    }
)
_ASK_PASSTHROUGH_KEYS = _STREAM_BODY_KEYS - {
    "prompt",
    "query",
    "session_id",
    "user_id",
    "message_id",
    "turn_id",
    "output_mode",
}
# ask_stream keys only a superuser, or any caller of a bot with ``allow_custom_llm is True``, may set.
_LLM_OVERRIDE_ASK_KEYS = ("llm", "model")
_MAX_CLIENT_TOKENS = 32768
_MAX_CLIENT_ID_LENGTH = 128


@dataclass(frozen=True)
class _StreamConnection:
    """Trusted request values shared by one HTTP stream or WS connection."""

    bot: AbstractBot
    user_id: str
    is_superuser: bool
    tenant: str | None
    #: Navigator identity authorized for ``agent:chat``; without it no turn starts.
    identity: Optional["PermissionContext"] = None
    #: Bearer token of the handshake, validated again before each WS turn. Never logged.
    token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class _StreamRequest:
    """Validated request values used to invoke one bot streaming turn."""

    connection: _StreamConnection
    prompt: str
    ask_kwargs: Dict[str, Any]
    session_id: str
    turn_id: str


def _tool_event_frame(event: Any, *, turn_id: str, seq: int) -> Dict[str, Any]:
    """Build the ``tool_event`` SSE frame body for one lifecycle tool event.

    Args:
        event: ``BeforeToolCallEvent`` | ``AfterToolCallEvent`` | ``ToolCallFailedEvent``.
        turn_id: The streamed turn this event belongs to.
        seq: Monotonic per-turn sequence number.

    Returns:
        ``{"type": "tool_event", "data": {...}}`` per spec §3 Module 10.
    """
    data: Dict[str, Any] = {
        "call_id": event.trace_context.span_id,
        "tool_name": event.tool_name,
        "turn_id": turn_id,
        "seq": seq,
        "at": event.timestamp.isoformat(),
    }
    if isinstance(event, BeforeToolCallEvent):
        data.update(event="started", args_summary=dict(event.args_summary or {}))
    elif isinstance(event, AfterToolCallEvent):
        data.update(
            event="finished",
            duration_ms=event.duration_ms,
            result_status=event.result_status,
            result_size_bytes=event.result_size_bytes,
        )
    else:
        data.update(
            event="failed",
            duration_ms=event.duration_ms,
            error_type=event.error_type,
            error_message="Tool execution failed",
        )
    return {"type": "tool_event", "data": data}


def _public_message(message: AIMessage) -> Dict[str, Any]:
    """Serialize a final ``AIMessage`` for a client, hiding raw tool exception text."""
    data = message.to_dict()
    for call in data.get("tool_calls") or []:
        if call.get("error"):
            call["error"] = "Tool execution failed"
    return data


async def _drain(queue: "asyncio.Queue[Dict[str, Any]]", response: web.StreamResponse) -> None:
    """Write every queued tool_event frame to ``response`` (non-blocking on an empty queue)."""
    while not queue.empty():
        frame = queue.get_nowait()
        await response.write(f"data: {json_encoder(frame)}\n\n".encode("utf-8"))
        await response.drain()


class StreamHandler(BaseHandler):
    """Streaming Endpoints for Parrot LLM Responses.

    Supports:
    - SSE (Server-Sent Events)
    - WebSockets
    - NDJSON
    - Chunked transfer encoding

    FEAT-446: unlike the crew/flow-authoring handlers (which enforce auth
    via the class-level ``@is_authenticated()`` decorator — see
    ``handlers/crew/handler.py`` — a per-view mechanism), these routes
    rely entirely on navigator-auth's GLOBAL auth middleware: closing
    them was done by removing their ``exclude_list`` entries in
    ``configure_routes()`` below, not by adding a decorator. The
    WebSocket route additionally needs
    ``_ws_subprotocol_preauth_middleware`` since the global middleware
    doesn't understand the ``Sec-WebSocket-Protocol`` JWT convention WS
    clients without a session cookie rely on.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.active_connections: Set[web.WebSocketResponse] = set()

    def _get_botmanager(self, request: web.Request):
        """Retrieve the bot manager from the application context."""
        try:
            return request.app["bot_manager"]
        except KeyError as e:
            raise web.HTTPInternalServerError(reason="Bot manager not found in application.") from e

    async def _get_bot(self, request: web.Request) -> AbstractBot:
        """Resolve a user bot before the system bot for ``request``."""
        bot_manager = self._get_botmanager(request)
        bot_id = request.match_info.get("bot_id")
        try:
            bot = await bot_manager.get_user_bot(request, bot_id)
        except Exception as exc:  # noqa: BLE001 - system bot is the documented fallback
            self.logger.warning("Unable to resolve user bot %s: %s", bot_id, exc)
            bot = None
        if bot is None:
            bot = await bot_manager.get_bot(bot_id)
        if bot is None:
            raise web.HTTPNotFound(reason=f"Bot with ID '{bot_id}' not found.")
        return bot

    async def _resolve_connection(self, request: web.Request) -> _StreamConnection:
        """Resolve identity, authorization, tenant, and bot before streaming starts."""
        request_session = getattr(request, "session", None)
        if request_session is None:
            with contextlib.suppress(Exception):
                request_session = await get_session(request)
        user_id = resolve_user_id(request, request_session)
        if user_id is None:
            raise web.HTTPUnauthorized(reason="Authentication is required.")

        identity, is_superuser, tenant = await self._authorize_caller(request)
        return _StreamConnection(
            bot=await self._get_bot(request),
            user_id=user_id,
            is_superuser=is_superuser,
            tenant=tenant,
            identity=identity,
        )

    async def _authorize_caller(self, request: web.Request) -> tuple["PermissionContext", bool, str | None]:
        """Authorize ``agent:chat`` now and return the identity, superuser flag and tenant.

        Args:
            request: The stream request, or the WebSocket handshake request.

        Returns:
            The authorized identity, whether the caller is a superuser, and the
            tenant handed to the bot (``None`` without an installed resolver).

        Raises:
            web.HTTPUnauthorized: Navigator identity evidence is invalid.
            web.HTTPForbidden: Membership, scope or policy denies the agent.
            web.HTTPServiceUnavailable: The PDP or an authorization dependency is unavailable.
        """
        request.pop(_AUTHORIZED_IDENTITY_KEY, None)
        await self._check_pbac_agent_access(request, request.match_info.get("bot_id"))
        identity = request.get(_AUTHORIZED_IDENTITY_KEY)
        if identity is None:
            raise web.HTTPForbidden(reason="Access denied.")
        scope = await get_scope_resolver(request.app).resolve(request)
        tenant = (scope.tenant or None) if has_installed_resolver(request.app) else None
        return identity, scope.is_superuser, tenant

    async def _reload_session(self, request: web.Request) -> bool:
        """Read a cookie session again from storage before a WebSocket turn.

        ``get_session`` returns the object cached on the handshake request, so a logout
        after the handshake is only visible by loading the stored session again.

        Args:
            request: The handshake request.

        Returns:
            False when the stored session is gone or cannot be read; True otherwise, also
            when no session storage is installed (nothing is cached from it then).
        """
        storage = request.get(SESSION_STORAGE)
        if storage is None:
            return True
        try:
            session = await storage.load_session(request=request, new=False, ignore_cookie=True)
        except Exception as exc:  # noqa: BLE001 - an unreadable session never grants a turn
            self.logger.warning("Unable to reload the WebSocket session: %s", type(exc).__name__)
            session = None
        if session is None:
            request.pop(SESSION_OBJECT, None)
            request.pop(SESSION_REQUEST_KEY, None)
            return False
        request[SESSION_OBJECT] = session
        request[SESSION_REQUEST_KEY] = session
        return True

    async def _revalidate_turn(self, request: web.Request, connection: _StreamConnection) -> _StreamConnection:
        """Authorize one WebSocket turn again, never reading identity from the message.

        Args:
            request: The handshake request.
            connection: The values fixed at the handshake.

        Returns:
            The connection carrying this turn's identity and superuser flag.

        Raises:
            web.HTTPForbidden: The subject or tenant no longer matches the handshake,
                or access is denied.
        """
        identity, is_superuser, tenant = await self._authorize_caller(request)
        previous = connection.identity
        if (
            previous is None
            or identity.user_id != previous.user_id
            or identity.tenant_id != previous.tenant_id
            or tenant != connection.tenant
        ):
            raise web.HTTPForbidden(reason="Access denied.")
        return replace(connection, identity=identity, is_superuser=is_superuser)

    async def _check_pbac_agent_access(self, request: web.Request, bot_id: str | None) -> None:
        """Reject before the response is prepared unless ``agent:chat`` is explicitly allowed.

        A missing or failing PDP denies the request. The authorized identity is
        kept on the request for the turn that follows.

        Args:
            request: The stream request, or the WebSocket handshake request.
            bot_id: The agent named by the route.

        Raises:
            web.HTTPUnauthorized: Navigator identity evidence is invalid.
            web.HTTPForbidden: Membership, scope or policy denies the agent.
            web.HTTPServiceUnavailable: The PDP or an authorization dependency is unavailable.
        """
        request[_AUTHORIZED_IDENTITY_KEY] = await authorize_protected_action(
            request, action="agent:chat", resource_name=bot_id
        )

    @staticmethod
    def _client_id(value: Any, name: str) -> str:
        """Return a header-safe, bounded client-supplied id or raise HTTP 400."""
        if not isinstance(value, str) or len(value) > _MAX_CLIENT_ID_LENGTH or not value.isprintable():
            raise web.HTTPBadRequest(reason=f"Invalid {name}.")
        return value

    def _restrict_ask_kwargs(
        self, ask_kwargs: Dict[str, Any], connection: _StreamConnection, bot_id: str | None
    ) -> None:
        """Constrain client-supplied ``ask_stream`` arguments in place."""
        sanitize_search_params(ask_kwargs)
        max_tokens = ask_kwargs.get("max_tokens")
        if max_tokens is not None and (type(max_tokens) is not int or max_tokens <= 0):
            raise web.HTTPBadRequest(reason="Invalid max_tokens.")
        if connection.is_superuser:
            return
        if getattr(connection.bot, "allow_custom_llm", False) is not True:
            for key in _LLM_OVERRIDE_ASK_KEYS:
                if ask_kwargs.pop(key, None) is not None:
                    self.logger.warning("Ignoring client-supplied %s for stream bot %s", key, bot_id)
        ask_kwargs.pop("max_tokens", None)
        if max_tokens is not None:
            ask_kwargs["max_tokens"] = min(max_tokens, _MAX_CLIENT_TOKENS)

    async def _prepare_stream_request(
        self,
        request: web.Request,
        payload: Dict[str, Any],
        *,
        default_session_id: str | None = None,
        connection: _StreamConnection | None = None,
    ) -> _StreamRequest:
        """Build trusted ask_stream arguments from one client payload.

        Body fields are explicitly allowlisted so client input cannot override
        tenant, policy context, or other server-owned request state.
        """
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(reason="Invalid JSON object.")
        connection = connection or await self._resolve_connection(request)
        dropped = set(payload) - _STREAM_BODY_KEYS
        if dropped:
            self.logger.warning("Ignoring unsupported stream request fields: %s", sorted(dropped))

        prompt = payload.get("prompt") or payload.get("query", "")
        if not isinstance(prompt, str) or not prompt.strip():
            raise web.HTTPBadRequest(reason="A non-empty prompt or query is required.")

        body_user_id = payload.get("user_id")
        user_id = connection.user_id
        if body_user_id not in (None, ""):
            if connection.is_superuser:
                user_id = str(body_user_id)
            elif str(body_user_id) != connection.user_id:
                self.logger.warning(
                    "Ignoring client-supplied user_id for stream bot %s", request.match_info.get("bot_id")
                )

        output_mode = payload.get("output_mode", OutputMode.DEFAULT)
        try:
            if not isinstance(output_mode, OutputMode):
                output_mode = OutputMode(str(output_mode).lower())
        except ValueError as exc:
            raise web.HTTPBadRequest(reason="Invalid output_mode.") from exc

        session_id = self._client_id(payload.get("session_id") or default_session_id or uuid.uuid4().hex, "session_id")
        turn_id = self._client_id(payload.get("message_id") or payload.get("turn_id") or uuid.uuid4().hex, "turn_id")
        ask_kwargs = {key: value for key, value in payload.items() if key in _ASK_PASSTHROUGH_KEYS}
        self._restrict_ask_kwargs(ask_kwargs, connection, request.match_info.get("bot_id"))
        ask_kwargs.update(
            output_mode=output_mode,
            user_id=user_id,
            session_id=session_id,
            tenant=connection.tenant,
            turn_id=turn_id,
        )
        return _StreamRequest(
            connection=connection,
            prompt=prompt,
            ask_kwargs=ask_kwargs,
            session_id=session_id,
            turn_id=turn_id,
        )

    async def _session_identity(self, request: web.Request) -> Optional["PermissionContext"]:
        """Identity ``bot.session()`` evaluates instead of the HTTP session (FEAT-1058).

        Default ``None`` (the HTTP session decides, as before). A host subclass that has already
        authorized the caller overrides it. Never derive it from the request body, query string
        or headers.
        """
        return None

    @contextlib.asynccontextmanager
    async def _bot_session(self, request: web.Request, context: _StreamRequest) -> AsyncIterator[None]:
        """Hold ``bot.session()`` for one turn; a PBAC deny on entry becomes HTTP 403.

        Entered before the response is prepared, so a deny never follows stream bytes.
        Every tool dispatched until the turn ends needs ``tool:execute`` for the
        authorized identity.
        """
        identity = context.connection.identity
        if identity is None:
            raise web.HTTPForbidden(reason="Access denied.")

        async def _check_tool(tool_name: str) -> None:
            granted = await authorize_protected_action(request, action="tool:execute", resource_name=tool_name)
            if granted.user_id != identity.user_id or granted.tenant_id != identity.tenant_id:
                raise web.HTTPForbidden(reason="Access denied.")

        entered = False
        try:
            with protected_dispatch(identity, _check_tool):
                async with context.connection.bot.session(
                    request=request,
                    app=request.app,
                    user_id=context.ask_kwargs["user_id"],
                    session_id=context.session_id,
                    authorized_identity=await self._session_identity(request),
                ):
                    entered = True
                    yield
        except web.HTTPUnauthorized as exc:
            if entered:
                raise
            raise web.HTTPForbidden(reason="Access denied.") from exc

    async def _read_json(self, request: web.Request) -> Dict[str, Any]:
        """Read an object-shaped JSON request body or raise HTTP 400."""
        try:
            payload = await request.json()
        except Exception as exc:  # aiohttp's JSON decoder exception varies by content type
            raise web.HTTPBadRequest(reason="Invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(reason="Invalid JSON object.")
        return payload

    @with_request_caller
    async def stream_sse(self, request: web.Request) -> web.StreamResponse:
        """
        Server-Sent Events (SSE) streaming endpoint
        Best for: Unidirectional streaming, HTTP/1.1 compatible
        """
        context = await self._prepare_stream_request(request, await self._read_json(request))
        async with self._bot_session(request, context):
            return await self._send_sse(request, context)

    async def _send_sse(self, request: web.Request, context: _StreamRequest) -> web.StreamResponse:
        """Prepare and write the SSE response for an already authorized turn."""
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
                "X-Accel-Buffering": "no",  # Disable nginx buffering
                "X-Session-Id": context.session_id,
            },
        )
        await response.prepare(request)
        queue: "asyncio.Queue[Dict[str, Any]]" = asyncio.Queue()
        seq = {"n": 0}
        registry = get_global_registry()

        async def _enqueue(event: Any) -> None:
            seq["n"] += 1
            queue.put_nowait(_tool_event_frame(event, turn_id=context.turn_id, seq=seq["n"]))

        # The client chooses turn_id, so it must never isolate events between requests.
        scope_key = uuid.uuid4().hex
        predicate = in_turn_scope(scope_key)
        sub_ids = [
            registry.subscribe(BeforeToolCallEvent, _enqueue, where=predicate),
            registry.subscribe(AfterToolCallEvent, _enqueue, where=predicate),
            registry.subscribe(ToolCallFailedEvent, _enqueue, where=predicate),
        ]
        try:
            ai_message = None
            with turn_scope(scope_key):
                async for chunk in context.connection.bot.ask_stream(context.prompt, **context.ask_kwargs):
                    if isinstance(chunk, AIMessage):
                        ai_message = chunk
                        continue
                    await _drain(queue, response)
                    sse_data = f"data: {json_encoder({'content': chunk})}\n\n"
                    await response.write(sse_data.encode("utf-8"))
                    await response.drain()
            # BeforeToolCallEvent reaches this subscription through TWO nested
            # loop.create_task hops (EventRegistry.emit_nowait schedules the tool's
            # own registry emit(), whose forward-to-global step schedules a second
            # task), while AfterToolCallEvent/ToolCallFailedEvent need only one. A
            # tool whose _execute() has no real await of its own never gives the
            # loop a natural turn between Before/After, so a single sleep(0) can
            # still miss a ToolStarted right before the terminal [DONE] frame --
            # matching session.py's TurnRunner._flush_pending (same race, same fix).
            for _ in range(3):
                await asyncio.sleep(0)
            await _drain(queue, response)

            if ai_message is not None:
                message_data = _public_message(ai_message)
                message_data["session_id"] = context.session_id
                meta_event = f"data: {json_encoder({'type': 'ai_message', 'data': message_data})}\n\n"
                await response.write(meta_event.encode("utf-8"))
                await response.drain()
            await response.write(b"data: [DONE]\n\n")
            await response.drain()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.logger.error("SSE stream error: %s", e, exc_info=True)
            error = {
                "type": "error",
                "data": {
                    "message": "Internal streaming error",
                    "session_id": context.session_id,
                    "turn_id": context.turn_id,
                },
            }
            await response.write(f"data: {json_encoder(error)}\n\n".encode("utf-8"))
            await response.write(b"data: [DONE]\n\n")
        finally:
            for sid in sub_ids:
                registry.unsubscribe(sid)
            with contextlib.suppress(ConnectionResetError):
                await response.write_eof()
        return response

    @with_request_caller
    async def stream_ndjson(self, request: web.Request) -> web.StreamResponse:
        """
        NDJSON (Newline Delimited JSON) streaming endpoint
        Best for: Clients that can parse JSON lines, more flexible than SSE
        """
        context = await self._prepare_stream_request(request, await self._read_json(request))
        async with self._bot_session(request, context):
            return await self._send_ndjson(request, context)

    async def _send_ndjson(self, request: web.Request, context: _StreamRequest) -> web.StreamResponse:
        """Prepare and write the NDJSON response for an already authorized turn."""
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "application/x-ndjson",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
                "X-Session-Id": context.session_id,
            },
        )
        await response.prepare(request)
        try:
            ai_message = None
            async for chunk in context.connection.bot.ask_stream(context.prompt, **context.ask_kwargs):
                if isinstance(chunk, AIMessage):
                    ai_message = chunk
                    continue
                line = (
                    json_encoder({"type": "content", "data": chunk, "timestamp": asyncio.get_event_loop().time()})
                    + "\n"
                )
                await response.write(line.encode("utf-8"))
                await response.drain()

            if ai_message is not None:
                meta_line = (
                    json_encoder(
                        {
                            "type": "ai_message",
                            "data": {**_public_message(ai_message), "session_id": context.session_id},
                        }
                    )
                    + "\n"
                )
                await response.write(meta_line.encode("utf-8"))
                await response.drain()
            await response.write(json_encoder({"done": True}).encode("utf-8") + b"\n")
            await response.drain()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.logger.error("NDJSON stream error: %s", e, exc_info=True)
            error_line = (
                json_encoder(
                    {
                        "type": "error",
                        "error": "Internal streaming error",
                        "session_id": context.session_id,
                        "turn_id": context.turn_id,
                    }
                )
                + "\n"
            )
            await response.write(error_line.encode("utf-8"))
            await response.write(json_encoder({"done": True}).encode("utf-8") + b"\n")
        finally:
            with contextlib.suppress(ConnectionResetError):
                await response.write_eof()
        return response

    @with_request_caller
    async def stream_chunked(self, request: web.Request) -> web.StreamResponse:
        """
        Plain chunked transfer encoding
        Best for: Simple text streaming without special formatting
        """
        context = await self._prepare_stream_request(request, await self._read_json(request))
        async with self._bot_session(request, context):
            return await self._send_chunked(request, context)

    async def _send_chunked(self, request: web.Request, context: _StreamRequest) -> web.StreamResponse:
        """Prepare and write the chunked response for an already authorized turn."""
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Transfer-Encoding": "chunked",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
                "X-Parrot-Stream": "chunked-aimessage",
                "X-Session-Id": context.session_id,
            },
        )
        await response.prepare(request)
        try:
            ai_message = None
            async for chunk in context.connection.bot.ask_stream(context.prompt, **context.ask_kwargs):
                if isinstance(chunk, AIMessage):
                    ai_message = chunk
                    continue
                await response.write(chunk.encode("utf-8"))
                await response.drain()

            if ai_message is not None:
                trailer = {**_public_message(ai_message), "session_id": context.session_id}
                await response.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))
                await response.drain()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.logger.error("Chunked stream error: %s", e, exc_info=True)
            error = {
                "error": "Internal streaming error",
                "session_id": context.session_id,
                "turn_id": context.turn_id,
            }
            await response.write(b"\n\x00" + json_encoder(error).encode("utf-8"))
        finally:
            with contextlib.suppress(ConnectionResetError):
                await response.write_eof()
        return response

    async def stream_websocket(self, request: web.Request) -> web.WebSocketResponse:
        """
        WebSocket endpoint for bidirectional streaming
        Best for: Real-time bidirectional communication, chat applications
        """
        # Extract and validate JWT from Sec-WebSocket-Protocol BEFORE preparing
        # the WS handshake — once prepare() runs we can no longer return 401.
        # Client sends: new WebSocket(url, ["jwt", token])
        # Header received: Sec-WebSocket-Protocol: jwt, <token>
        protocol_header = request.headers.get("Sec-WebSocket-Protocol")
        ws_protocols: tuple = ()
        token: str | None = None

        if protocol_header:
            parts = [p.strip() for p in protocol_header.split(",") if p.strip()]
            if "jwt" in parts:
                parts.remove("jwt")
                if not parts:
                    raise web.HTTPUnauthorized(reason="Missing Token")
                token = parts[0]
                if not await self._authenticate_token(request, token):
                    raise web.HTTPUnauthorized(reason="Invalid or expired Token")
                await self._authorize_subprotocol_uri(request)
                # Advertise 'jwt' as the supported subprotocol; aiohttp will
                # echo it back to the client during the handshake.
                ws_protocols = ("jwt",)

        if token is None:
            # The auth middleware also admits delegated tokens; this socket has no delegated resource.
            token = self._bearer_token(request)
            if token is not None and await self._decode_token_context(request, token) is None:
                raise web.HTTPUnauthorized(reason="Invalid or expired Token")

        connection = await self._resolve_connection(request)
        if token is not None:
            connection = replace(connection, token=token)
        if request.app.get(_RATE_LIMITER_APP_KEY) is not None:
            # Pin the quota principal before the upgrade so a 401/503 can still be returned; no slot is charged.
            await resolve_agent_talk_principal(request)
        default_session_id = uuid.uuid4().hex

        ws = web.WebSocketResponse(
            heartbeat=30.0,  # Send ping every 30s
            max_msg_size=10 * 1024 * 1024,  # 10MB max message size
            protocols=ws_protocols,
        )
        await ws.prepare(request)

        self.active_connections.add(ws)

        try:
            await ws.send_json(
                {"type": "connection", "status": "connected", "message": "WebSocket connection established"}
            )

            async for msg in ws:
                if msg.type == web.WSMsgType.TEXT:
                    # Handle incoming messages
                    data = None
                    try:
                        data = json_decoder(msg.data)
                        if not isinstance(data, dict):
                            raise ValueError("WebSocket messages must be objects")
                        await self._handle_message(ws, data, request, connection, default_session_id)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        self.logger.warning("WebSocket message rejected: %s", exc, exc_info=True)
                        decoded = isinstance(data, dict)
                        turn_id = None
                        if decoded and data.get("turn_id") is not None:
                            with contextlib.suppress(web.HTTPBadRequest):
                                turn_id = self._client_id(data["turn_id"], "turn_id")
                        await ws.send_json(
                            {
                                "type": "error",
                                "message": "Internal streaming error" if decoded else "Invalid JSON",
                                "session_id": default_session_id,
                                "turn_id": turn_id,
                            }
                        )
                elif msg.type == web.WSMsgType.ERROR:
                    # Handle errors
                    self.logger.error("WebSocket error: %s", ws.exception())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.logger.error("WebSocket stream error: %s", exc, exc_info=True)
        finally:
            self.active_connections.discard(ws)
            # The session middleware saves a loaded session when the socket closes,
            # which could overwrite a logout made while it was open. Never persist it.
            request.pop(SESSION_OBJECT, None)
        return ws

    @staticmethod
    def _bearer_token(request: web.Request) -> str | None:
        """Return the handshake's bearer token, or ``None`` for a cookie session.

        Args:
            request: The handshake request.

        Returns:
            The token from the ``Authorization`` header, if any.

        Raises:
            web.HTTPUnauthorized: The request was authenticated by a bearer that cannot be read.
        """
        parts = request.headers.get("Authorization", "").split(None, 1)
        by_bearer = request.get(AUTH_MECHANISM_KEY) == "bearer"
        if len(parts) == 2 and (by_bearer or parts[0].lower() == "bearer"):
            return parts[1].strip()
        if by_bearer:
            raise web.HTTPUnauthorized(reason="Invalid or expired Token")
        return None

    async def _decode_token_context(self, request: web.Request, token: str) -> tuple[str | None, Dict[str, Any]] | None:
        """Validate a token with the active IdP and keep its ``(tenant, payload)`` pair.

        Only the user's own Navigator token is admitted (see
        :func:`~parrot.core.ws_auth.validate_navigator_token`). The tenant is
        the token's unsigned prefix: the rate limiter uses it only to reject a
        contradiction, never to select a quota.

        Args:
            request: The incoming aiohttp request.
            token: The raw JWT.

        Returns:
            The ``(tenant, payload)`` pair, or ``None`` when the token is not admitted.
        """
        return await validate_navigator_token(request, token)

    async def _validate_token(self, request: web.Request, token: str) -> bool:
        """Return True for a valid, unrevoked JWT without touching the request identity.

        Safe to call before the session middleware has run. With rate limiting
        enabled it also retains the validated context for the quota principal,
        and once a principal is pinned it rejects a token for another principal.
        """
        decoded = await self._decode_token_context(request, token)
        if decoded is None:
            return False
        return await self._retain_rate_limit_token(request, decoded)

    async def _retain_rate_limit_token(self, request: web.Request, decoded: tuple[str | None, Dict[str, Any]]) -> bool:
        """Keep a validated token context for the AgentTalk quota principal.

        A no-op when rate limiting is disabled. Before a principal is pinned
        (handshake, preauth middleware) it only retains the context: the
        middleware runs ahead of the session middleware, so ``stream_websocket``
        resolves the principal later. Once pinned, a token may renew the same
        principal but never replace it; a rejected token leaves the previous
        context, principal and navigator-session request keys intact (resolving
        the candidate can load and cache the candidate's session on the request).

        Args:
            request: The request the token was presented on.
            decoded: The IdP-validated ``(tenant, payload)`` pair.

        Returns:
            False when the token resolves to another principal or none at all.
        """
        if request.app.get(_RATE_LIMITER_APP_KEY) is None:
            return True
        previous_principal = request.get(_RATE_LIMIT_PRINCIPAL_KEY)
        if previous_principal is None:
            request[_RATE_LIMIT_TOKEN_KEY] = decoded
            return True

        missing = object()
        previous_token = request.get(_RATE_LIMIT_TOKEN_KEY, missing)
        previous_session = {key: request.get(key, missing) for key in _SESSION_REQUEST_KEYS}
        request[_RATE_LIMIT_TOKEN_KEY] = decoded
        request.pop(_RATE_LIMIT_PRINCIPAL_KEY, None)
        try:
            candidate_principal = await resolve_agent_talk_principal(request)
        except web.HTTPException:
            self._restore_rate_limit_identity(request, previous_token, previous_principal, previous_session, missing)
            return False
        except BaseException:
            self._restore_rate_limit_identity(request, previous_token, previous_principal, previous_session, missing)
            raise
        if candidate_principal != previous_principal:
            self._restore_rate_limit_identity(request, previous_token, previous_principal, previous_session, missing)
            return False
        return True

    @staticmethod
    def _restore_rate_limit_identity(
        request: web.Request,
        previous_token: object,
        previous_principal: object,
        previous_session: Dict[str, object],
        missing: object,
    ) -> None:
        """Restore the trusted token, pinned principal and session keys after rejected reauthentication.

        Args:
            request: The request whose reauthentication was rejected.
            previous_token: The validated token context before the attempt, or ``missing``.
            previous_principal: The principal pinned before the attempt.
            previous_session: Each navigator-session request key mapped to its value
                before the attempt, or to ``missing`` when it was absent.
            missing: Sentinel marking a key that was absent; such a key is removed.
        """
        for key, value in {_RATE_LIMIT_TOKEN_KEY: previous_token, **previous_session}.items():
            if value is missing:
                request.pop(key, None)
            else:
                request[key] = value
        request[_RATE_LIMIT_PRINCIPAL_KEY] = previous_principal

    async def _authenticate_token(self, request: web.Request, token: str) -> bool:
        """Validate a JWT and attach its session user to the request.

        Requires session storage on the request, so it runs inside the
        session middleware. Fails closed.
        """
        decoded = await self._decode_token_context(request, token)
        if decoded is None:
            return False
        _, payload = decoded
        try:
            session = await get_session(request, payload, new=False)
            user = await request.app["auth"].get_session_user(session)
        except Exception as exc:
            self.logger.warning("Unable to resolve the WebSocket token user: %s", exc)
            return False
        if user is None:
            return False
        if not await self._retain_rate_limit_token(request, decoded):
            return False
        request.user = user
        request["user"] = user
        request["authenticated"] = True
        request[_WS_TOKEN_SESSION_KEY] = session
        return True

    async def _authorize_subprotocol_uri(self, request: web.Request) -> None:
        """Evaluate the URI policy for a request authenticated by its subprotocol token.

        The subprotocol adapter feeds native bearer authentication before ABAC.
        This defense-in-depth check uses the session and user resolved by the
        route, also when the global policy middleware is not installed.

        It runs whenever the subprotocol token is used, also when the request
        carries a cookie or an ``Authorization`` header: ``_authenticate_token``
        makes the token's user the request identity, so that is the subject
        the policy must allow.

        It mirrors ``abac_middleware``: a deny raises the PDP's own HTTP error
        (403, or 428 when no policy matches); a ``TypeError`` or ``KeyError``
        from the backend is logged and ignored. A no-op when no policy
        decision point is installed.

        Args:
            request: The request ``_authenticate_token`` just authenticated.

        Raises:
            web.HTTPError: When the URI policy denies the caller.
        """
        authorize = getattr(request.app.get("abac"), "authorize", None)
        if request.app.get("security") is None or authorize is None:
            return
        try:
            await authorize(
                request=request,
                session=request.get(_WS_TOKEN_SESSION_KEY),
                user=getattr(request, "user", None),
            )
        except (TypeError, KeyError) as exc:
            self.logger.warning("ABAC URI check failed for the WebSocket token (ignored): %s", exc)

    @web.middleware
    async def _ws_subprotocol_preauth_middleware(self, request: web.Request, handler):
        """Pre-authenticate the WS route's ``Sec-WebSocket-Protocol`` JWT
        (FEAT-446 code-review fix).

        Browsers cannot set custom headers (e.g. ``Authorization``) on a
        WebSocket upgrade request, so ``stream_websocket()`` has always
        accepted a JWT via ``Sec-WebSocket-Protocol: jwt, <token>`` as an
        alternative. Closing this route's navigator-auth exclusion
        (TASK-2324) put navigator-auth's own ``auth_middleware`` in
        front of every request — it only recognizes an ``Authorization``
        header or a session cookie, has no notion of the subprotocol
        convention, and rejects a WS-only client (no cookie, no
        Authorization header) with 401 before ``stream_websocket()``'s
        own check ever runs.

        Registered ahead of navigator-auth's middleware via
        ``app.middlewares.insert(0, ...)`` in ``configure_routes()``
        (order-independent of when ``AuthHandler.setup()`` runs — insert
        at index 0 always wins the front position at call time). For the
        WS route only, validates the subprotocol token and forwards it as a
        bearer header on a request clone. Native authentication then loads the
        token session and identity before ABAC evaluates URI policies. Never
        mark an identity-free request authenticated: group-scoped policies
        must see the real subject on their first evaluation. The subprotocol
        credential takes precedence over a competing Authorization header,
        matching the route's existing credential precedence.
        A WS request that offers ``jwt`` with a missing or invalid token is
        rejected with 401, even when it also carries a valid cookie or
        Authorization header. Every other route, and a WS request that does
        not offer ``jwt``, is untouched: normal Authorization-header/
        session-cookie enforcement still applies (a browser client with a
        same-origin session cookie authenticates that way instead, unaffected).

        Args:
            request: The incoming aiohttp request.
            handler: The next handler/middleware in the chain.

        Returns:
            The downstream handler's response.
        """
        if (
            request.method == "GET"
            and request.path.endswith("/stream/ws")
            and "Sec-WebSocket-Protocol" in request.headers
        ):
            parts = [p.strip() for p in request.headers["Sec-WebSocket-Protocol"].split(",") if p.strip()]
            if "jwt" in parts:
                parts.remove("jwt")
                if not parts or not await self._validate_token(request, parts[0]):
                    raise web.HTTPUnauthorized(reason="Invalid or expired WebSocket token")
                headers = request.headers.copy()
                headers["Authorization"] = f"Bearer {parts[0]}"
                request = request.clone(headers=headers)
        return await handler(request)

    @with_request_caller
    async def _handle_message(
        self,
        ws: web.WebSocketResponse,
        data: dict,
        request: web.Request,
        connection: _StreamConnection,
        default_session_id: str,
    ):
        """Handle incoming WebSocket messages dispatched by stream_websocket.

        Args:
            ws: The active WebSocket connection for this client session.
            data: Parsed JSON dict from the client. Recognised ``type`` values:

                * ``"stream_request"`` — LLM completion request; ``session_id``,
                  ``query``, optional ``context`` fields. A handshake token is
                  validated again first; if refused, the socket closes with 1008.
                * ``"auth"``        — Authenticate the WebSocket; ``token`` required.
                * ``"ping"``        — Keepalive; replied with ``{"type": "pong"}``.

            request: The originating aiohttp request (carries app context).
            connection: Trusted identity, tenant and bot fixed at the handshake; each
                ``stream_request`` is authorized again against them.
            default_session_id: Connection-local session id used unless overridden.
        """
        msg_type = data.get("type")
        if msg_type == "auth":
            auth_header = data.get("authorization", "")
            token = auth_header.replace("Bearer ", "") if auth_header.startswith("Bearer ") else None

            if await self._validate_token(request, token):
                ws._authenticated = True
                await ws.send_json({"type": "auth_success", "message": "Authentication successful"})
            else:
                await ws.send_json({"type": "auth_error", "message": "Invalid or expired token"})
            return

        if msg_type == "stream_request":
            session_id, turn_id = default_session_id, uuid.uuid4().hex
            try:
                session_id = self._client_id(data.get("session_id") or session_id, "session_id")
                turn_id = self._client_id(data.get("message_id") or data.get("turn_id") or turn_id, "turn_id")
                if connection.token is not None and await self._decode_token_context(request, connection.token) is None:
                    await ws.send_json(
                        {"type": "error", "message": "Access denied", "session_id": session_id, "turn_id": turn_id}
                    )
                    await ws.close(code=1008)
                    return
                if connection.token is None and not await self._reload_session(request):
                    await ws.send_json(
                        {"type": "error", "message": "Access denied", "session_id": session_id, "turn_id": turn_id}
                    )
                    await ws.close(code=1008)
                    return
                if not await self._admit_stream_request(ws, request, session_id, turn_id):
                    return
                connection = await self._revalidate_turn(request, connection)
                context = await self._prepare_stream_request(
                    request,
                    {**{key: value for key, value in data.items() if key != "type"}, "turn_id": turn_id},
                    default_session_id=default_session_id,
                    connection=connection,
                )
                session_id = context.session_id
                async with self._bot_session(request, context):
                    await ws.send_json(
                        {
                            "type": "stream_start",
                            "prompt": context.prompt,
                            "session_id": context.session_id,
                            "turn_id": context.turn_id,
                        }
                    )
                    async for chunk in connection.bot.ask_stream(context.prompt, **context.ask_kwargs):
                        if isinstance(chunk, AIMessage):
                            frame = {
                                "type": "ai_message",
                                "data": {**_public_message(chunk), "session_id": context.session_id},
                            }
                            # AIMessage carries datetimes the stdlib encoder rejects.
                            await ws.send_json(frame, dumps=json_encoder)
                            continue
                        await ws.send_json({"type": "content", "data": chunk})

                await ws.send_json(
                    {"type": "stream_complete", "session_id": context.session_id, "turn_id": context.turn_id}
                )
            except asyncio.CancelledError:
                raise
            except web.HTTPBadRequest as exc:
                await ws.send_json(
                    {"type": "error", "message": exc.reason, "session_id": session_id, "turn_id": turn_id}
                )
            except (web.HTTPUnauthorized, web.HTTPForbidden):
                await ws.send_json(
                    {"type": "error", "message": "Access denied", "session_id": session_id, "turn_id": turn_id}
                )
            except web.HTTPServiceUnavailable:
                await ws.send_json(
                    {
                        "type": "error",
                        "message": "Authorization unavailable",
                        "session_id": session_id,
                        "turn_id": turn_id,
                    }
                )
            except Exception as exc:
                # Private provider/tool failure details belong only in the log;
                # keep the public error correlated without exposing the cause.
                self.logger.error("WebSocket stream error: %s", exc, exc_info=True)
                await ws.send_json(
                    {
                        "type": "error",
                        "message": "Internal streaming error",
                        "session_id": session_id,
                        "turn_id": turn_id,
                    }
                )

        elif msg_type == "ping":
            await ws.send_json({"type": "pong"})

        else:
            await ws.send_json(
                {
                    "type": "error",
                    "message": "Unknown message type",
                    "session_id": default_session_id,
                    "turn_id": None,
                }
            )

    async def _admit_stream_request(
        self, ws: web.WebSocketResponse, request: web.Request, session_id: str, turn_id: str
    ) -> bool:
        """Charge one AgentTalk slot for a ``stream_request`` before any stream work.

        A 429/503 sends one error frame and keeps the socket open for ping and a
        later retry. An identity or authorization denial sends a 401/403 frame
        and closes the socket with code 1008.

        Args:
            ws: The active WebSocket connection.
            request: The originating request, carrying the pinned principal.
            session_id: Session id echoed in the error frame.
            turn_id: Turn id echoed in the error frame.

        Returns:
            True when the request was admitted (or rate limiting is disabled).
        """
        ids = {"session_id": session_id, "turn_id": turn_id}
        try:
            await enforce_agent_talk_rate_limit(request)
        except web.HTTPTooManyRequests as exc:
            await ws.send_json(
                {
                    "type": "error",
                    "code": "rate_limit_exceeded",
                    "status": 429,
                    "message": "AgentTalk rate limit exceeded.",
                    "retry_after": int(exc.headers["Retry-After"]),
                    **ids,
                }
            )
            return False
        except web.HTTPServiceUnavailable:
            await ws.send_json(
                {
                    "type": "error",
                    "code": "rate_limit_unavailable",
                    "status": 503,
                    "message": "AgentTalk rate limit is unavailable.",
                    "retry_after": 1,
                    **ids,
                }
            )
            return False
        except (web.HTTPUnauthorized, web.HTTPForbidden) as exc:
            code = "rate_limit_identity_required" if exc.status == 401 else "forbidden"
            message = "AgentTalk rate limit identity is required." if exc.status == 401 else "Forbidden."
            await ws.send_json({"type": "error", "code": code, "status": exc.status, "message": message, **ids})
            await ws.close(code=1008)
            return False
        return True

    async def broadcast(self, message: dict):
        """Broadcast message to all connected clients"""
        for ws in self.active_connections:
            try:
                await ws.send_json(message)
            except Exception as e:
                self.logger.error("Error broadcasting to client: %s", e)

    def configure_routes(self, app: web.Application):
        """Configure routes for streaming endpoints.

        FEAT-446 (TASK-2324): these four routes used to self-exclude from
        navigator-auth's middleware (via ``exclude_list.append(...)``),
        making every bot stream anonymous. The excludes are intentionally
        removed — navigator-auth's auth middleware now enforces
        authentication on all four routes (it raises
        ``web.HTTPUnauthorized`` for unauthenticated callers; see
        ``navigator_auth/middlewares/abstract.py``). This is a breaking
        change by design (spec §7 "Known Risks / Gotchas").

        Code-review fix: also registers
        ``_ws_subprotocol_preauth_middleware`` ahead of navigator-auth's
        own auth middleware, so the WS route's pre-existing
        ``Sec-WebSocket-Protocol: jwt, <token>`` auth convention (for
        clients that can't rely on a session cookie or an
        ``Authorization`` header on a WS upgrade) still works now that
        the route is no longer excluded — see that method's docstring.

        FEAT-953: installs the opt-in AgentTalk rate limiter before the routes.
        """
        install_agent_talk_rate_limit(app)

        # sse endpoint
        app.router.add_post("/bots/{bot_id}/stream/sse", self.stream_sse)
        # ndjson endpoint
        app.router.add_post("/bots/{bot_id}/stream/ndjson", self.stream_ndjson)
        # chunked endpoint
        app.router.add_post("/bots/{bot_id}/stream/chunked", self.stream_chunked)
        # websocket endpoint
        app.router.add_get("/bots/{bot_id}/stream/ws", self.stream_websocket)

        # Code-review fix: insert at index 0 so this always runs before
        # navigator-auth's auth_middleware, regardless of whether
        # AuthHandler.setup(app) was called before or after this method
        # (AuthHandler.setup() only ever appends to app.middlewares).
        if self._ws_subprotocol_preauth_middleware not in app.middlewares:
            app.middlewares.insert(0, self._ws_subprotocol_preauth_middleware)
