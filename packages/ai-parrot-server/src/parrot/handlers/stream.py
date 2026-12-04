from typing import Any, Dict, Set
import asyncio
import logging
import uuid
from aiohttp import web
from datamodel.parsers.json import json_encoder, json_decoder  # pylint: disable=E0611 # noqa
from navigator.views import BaseHandler
from parrot.bots import AbstractBot
from parrot.models.responses import AIMessage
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

logger = logging.getLogger(__name__)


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
            error_message=event.error_message,
        )
    return {"type": "tool_event", "data": data}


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
        """Retrieve the bot instance based on bot_id from the request."""
        bot_manager = self._get_botmanager(request)
        bot_id = request.match_info.get("bot_id")
        bot = await bot_manager.get_bot(bot_id)
        if bot is None:
            raise web.HTTPNotFound(reason=f"Bot with ID '{bot_id}' not found.")
        return bot

    def _extract_stream_params(self, payload: Dict[str, Any], *extra_ignored_keys: str):
        """Split incoming payload into prompt and kwargs for ask_stream."""
        ignored_keys = {"prompt", *extra_ignored_keys}
        prompt = payload.get("prompt", "")
        kwargs = {k: v for k, v in payload.items() if k not in ignored_keys}
        return prompt, kwargs

    async def stream_sse(self, request: web.Request) -> web.StreamResponse:
        """
        Server-Sent Events (SSE) streaming endpoint
        Best for: Unidirectional streaming, HTTP/1.1 compatible
        """
        data = await request.json()
        prompt, ask_kwargs = self._extract_stream_params(data)
        bot = await self._get_bot(request)
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
                "X-Accel-Buffering": "no",  # Disable nginx buffering
            },
        )
        await response.prepare(request)
        turn_id = str(uuid.uuid4())
        queue: "asyncio.Queue[Dict[str, Any]]" = asyncio.Queue()
        seq = {"n": 0}
        registry = get_global_registry()

        async def _enqueue(event: Any) -> None:
            seq["n"] += 1
            queue.put_nowait(_tool_event_frame(event, turn_id=turn_id, seq=seq["n"]))

        predicate = in_turn_scope(turn_id)
        sub_ids = [
            registry.subscribe(BeforeToolCallEvent, _enqueue, where=predicate),
            registry.subscribe(AfterToolCallEvent, _enqueue, where=predicate),
            registry.subscribe(ToolCallFailedEvent, _enqueue, where=predicate),
        ]
        try:
            ai_message = None
            with turn_scope(turn_id):
                async for chunk in bot.ask_stream(prompt, **ask_kwargs):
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
                meta_event = f"data: {json_encoder({'type': 'ai_message', 'data': ai_message.to_dict()})}\n\n"
                await response.write(meta_event.encode("utf-8"))
                await response.drain()
            await response.write(b"data: [DONE]\n\n")
            await response.drain()
        except asyncio.CancelledError as e:
            raise web.HTTPInternalServerError(reason="Client disconnected during streaming.") from e
        except Exception as e:
            logger.error("SSE stream error: %s", e, exc_info=True)
            await response.write(b"error: Internal streaming error\n\n")
        finally:
            for sid in sub_ids:
                registry.unsubscribe(sid)
            await response.write_eof()
        return response

    async def stream_ndjson(self, request: web.Request) -> web.StreamResponse:
        """
        NDJSON (Newline Delimited JSON) streaming endpoint
        Best for: Clients that can parse JSON lines, more flexible than SSE
        """
        data = await request.json()
        prompt, ask_kwargs = self._extract_stream_params(data)
        bot = await self._get_bot(request)
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "application/x-ndjson",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
            },
        )
        await response.prepare(request)
        try:
            ai_message = None
            async for chunk in bot.ask_stream(prompt, **ask_kwargs):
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
                            "data": ai_message.to_dict(),
                        }
                    )
                    + "\n"
                )
                await response.write(meta_line.encode("utf-8"))
                await response.drain()
            await response.write(json_encoder({"done": True}).encode("utf-8") + b"\n")
            await response.drain()
        except asyncio.CancelledError as e:
            raise web.HTTPInternalServerError(reason="Client disconnected during streaming.") from e
        except Exception as e:
            logger.error("NDJSON stream error: %s", e, exc_info=True)
            error_line = json_encoder({"error": "Internal streaming error"}) + "\n"
            await response.write(error_line.encode("utf-8"))
        finally:
            await response.write_eof()
        return response

    async def stream_chunked(self, request: web.Request) -> web.StreamResponse:
        """
        Plain chunked transfer encoding
        Best for: Simple text streaming without special formatting
        """
        data = await request.json()
        prompt, ask_kwargs = self._extract_stream_params(data)
        bot = await self._get_bot(request)
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Transfer-Encoding": "chunked",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
            },
        )
        await response.prepare(request)
        try:
            ai_message = None
            async for chunk in bot.ask_stream(prompt, **ask_kwargs):
                if isinstance(chunk, AIMessage):
                    ai_message = chunk
                    continue
                await response.write(chunk.encode("utf-8"))
                await response.drain()

            if ai_message is not None:
                separator = b"\n\x00"
                await response.write(separator + json_encoder(ai_message.to_dict()).encode("utf-8"))
                await response.drain()
        except asyncio.CancelledError as e:
            raise web.HTTPInternalServerError(reason="Client disconnected during streaming.") from e
        except Exception as e:
            logger.error("Chunked stream error: %s", e, exc_info=True)
            await response.write(b"\n[ERROR]: Internal streaming error\n")
        finally:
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

        if protocol_header:
            parts = [p.strip() for p in protocol_header.split(",") if p.strip()]
            if "jwt" in parts:
                parts.remove("jwt")
                if not parts:
                    raise web.HTTPUnauthorized(reason="Missing Token")
                token = parts[0]
                if not await self._validate_token(request, token):
                    raise web.HTTPUnauthorized(reason="Invalid or expired Token")
                # Advertise 'jwt' as the supported subprotocol; aiohttp will
                # echo it back to the client during the handshake.
                ws_protocols = ("jwt",)

        if request.app.get("agent_talk_rate_limiter") is not None:
            await resolve_agent_talk_principal(request)

        ws = web.WebSocketResponse(
            heartbeat=30.0,  # Send ping every 30s
            max_msg_size=10 * 1024 * 1024,  # 10MB max message size
            protocols=ws_protocols,
        )
        await ws.prepare(request)

        self.active_connections.add(ws)
        bot = await self._get_bot(request)

        try:
            await ws.send_json(
                {"type": "connection", "status": "connected", "message": "WebSocket connection established"}
            )

            async for msg in ws:
                if msg.type == web.WSMsgType.TEXT:
                    # Handle incoming messages
                    try:
                        data = json_decoder(msg.data)
                    except Exception:
                        await ws.send_json({"type": "error", "message": "Invalid JSON"})
                        continue
                    if not isinstance(data, dict):
                        await ws.send_json({"type": "error", "message": "Invalid message format"})
                        continue
                    try:
                        await self._handle_message(ws, data, bot, request)
                    except Exception:
                        # A bad frame must not tear the socket down; no exception text leaves the server.
                        self.logger.exception("Error handling WebSocket message")
                        await ws.send_json({"type": "error", "message": "Invalid message format"})
                elif msg.type == web.WSMsgType.ERROR:
                    # Handle errors
                    self.logger.error("WebSocket error: %s", ws.exception())
        except Exception as e:
            raise web.HTTPInternalServerError(reason="Error occurred during WebSocket communication.") from e
        finally:
            self.active_connections.discard(ws)
        return ws

    async def _validate_token(self, request: web.Request, token: str) -> bool:
        """Validate a JWT against the navigator-auth handler bound to the app.

        navigator_auth.AuthHandler registers itself on the aiohttp application
        as ``app[<app_name>]`` (default ``"auth"``). We resolve that handler
        and call its IdP's ``decode_token`` — which raises on invalid/expired
        tokens and returns ``(tenant, payload)`` on success.
        """
        if not token:
            return False
        auth = request.app.get("auth")
        if auth is None:
            self.logger.warning("navigator-auth is not registered on this app — " "cannot validate WebSocket token.")
            return False
        idp = getattr(auth, "_idp", None)
        if idp is None or not hasattr(idp, "decode_token"):
            self.logger.warning("navigator-auth IdP missing decode_token — " "cannot validate WebSocket token.")
            return False
        try:
            tenant, payload = idp.decode_token(code=token)
        except Exception as exc:
            self.logger.warning("WebSocket token validation failed: %s", exc)
            return False
        if not payload:
            return False
        if request.app.get("agent_talk_rate_limiter") is None:
            return True

        previous_principal = request.get("_agent_talk_rate_limit_principal")
        if previous_principal is None:
            # Handshake: only retain the context. The preauth middleware runs ahead of the
            # session middleware, so the principal is resolved later by ``stream_websocket``.
            request["_agent_talk_validated_token"] = (tenant, payload)
            return True

        missing = object()
        previous_token = request.get("_agent_talk_validated_token", missing)
        request["_agent_talk_validated_token"] = (tenant, payload)
        request.pop("_agent_talk_rate_limit_principal", None)
        try:
            candidate_principal = await resolve_agent_talk_principal(request)
        except web.HTTPException:
            self._restore_rate_limit_identity(request, previous_token, previous_principal, missing)
            return False
        if candidate_principal != previous_principal:
            self._restore_rate_limit_identity(request, previous_token, previous_principal, missing)
            return False
        return True

    @staticmethod
    def _restore_rate_limit_identity(
        request: web.Request,
        previous_token: object,
        previous_principal: object,
        missing: object,
    ) -> None:
        """Restore the trusted token and pinned principal after rejected reauthentication."""
        if previous_token is missing:
            request.pop("_agent_talk_validated_token", None)
        else:
            request["_agent_talk_validated_token"] = previous_token
        request["_agent_talk_rate_limit_principal"] = previous_principal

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
        WS route only, validates the subprotocol token with the exact
        same check ``stream_websocket()`` performs; on success it marks
        ``request["authenticated"] = True``, which navigator-auth's
        ``verify_exceptions()`` treats as "already authenticated" and
        skips its own check — matching the pattern navigator-auth's own
        ``auth_middleware`` uses for a valid ``Authorization`` header.
        Every other route, and a WS request without a valid subprotocol
        token, is untouched: normal Authorization-header/session-cookie
        enforcement still applies (a browser client with a same-origin
        session cookie authenticates that way instead, unaffected).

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
                if parts and await self._validate_token(request, parts[0]):
                    request["authenticated"] = True
        return await handler(request)

    async def _handle_message(
        self,
        ws: web.WebSocketResponse,
        data: dict,
        bot: AbstractBot,
        request: web.Request,
    ):
        """Handle incoming WebSocket messages dispatched by stream_websocket.

        Args:
            ws: The active WebSocket connection for this client session.
            data: Parsed JSON dict from the client. Recognised ``type`` values:

                * ``"stream_request"`` — LLM completion request; ``session_id``,
                  ``query``, optional ``context`` fields.
                * ``"auth"``        — Authenticate the WebSocket; ``token`` required.
                * ``"ping"``        — Keepalive; replied with ``{"type": "pong"}``.

            bot: The AbstractBot instance bound to this agent session.
            request: The originating aiohttp request (carries app context).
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
                    }
                )
                return
            except web.HTTPServiceUnavailable:
                await ws.send_json(
                    {
                        "type": "error",
                        "code": "rate_limit_unavailable",
                        "status": 503,
                        "message": "AgentTalk rate limit is unavailable.",
                        "retry_after": 1,
                    }
                )
                return
            except (web.HTTPUnauthorized, web.HTTPForbidden) as exc:
                code = "rate_limit_identity_required" if exc.status == 401 else "forbidden"
                message = "AgentTalk rate limit identity is required." if exc.status == 401 else "Forbidden."
                await ws.send_json({"type": "error", "code": code, "status": exc.status, "message": message})
                await ws.close(code=1008)
                return

            prompt, ask_kwargs = self._extract_stream_params(data, "type")

            # Send acknowledgment
            await ws.send_json({"type": "stream_start", "prompt": prompt})

            try:
                async for chunk in bot.ask_stream(prompt, **ask_kwargs):
                    if isinstance(chunk, AIMessage):
                        await ws.send_json({"type": "ai_message", "data": chunk.to_dict()})
                        continue
                    await ws.send_json({"type": "content", "data": chunk})

                await ws.send_json({"type": "stream_complete"})

            except Exception as e:
                await ws.send_json({"type": "error", "message": str(e)})

        elif msg_type == "ping":
            await ws.send_json({"type": "pong"})

        else:
            await ws.send_json({"type": "error", "message": f"Unknown message type: {msg_type}"})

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
