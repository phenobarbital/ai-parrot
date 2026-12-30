import asyncio
import json
import uuid
import contextlib
import logging
from typing import Dict, Any, Optional
from aiohttp import web
from aiohttp_sse_client import client as sse_client
from parrot.mcp.config import MCPServerConfig
from parrot.mcp.transports.base import RemoteMCPServerBase
from parrot.mcp.oauth_server import OAuthRoutesMixin
from parrot.mcp.client import MCPClientConfig, MCPConnectionError
from parrot.mcp.transports.http import HttpMCPSession
from parrot.mcp.transports.websocket import PUBLIC_ONLY_ATTR
from parrot.tools.egress import guarded_session

# Reduce noisy logging from aiohttp_sse_client
logging.getLogger("aiohttp_sse_client.client").setLevel(logging.WARNING)


class SseMCPServer(OAuthRoutesMixin, RemoteMCPServerBase):
    """MCP server using SSE transport compatible with ChatGPT and OpenAI MCP clients."""

    def __init__(self, config: MCPServerConfig, parent_app: Optional[web.Application] = None):
        super().__init__(config)
        self.app = parent_app or web.Application()
        self.base_path = config.base_path or "/mcp"
        self.events_path = config.events_path or f"{self.base_path.rstrip('/')}/events"
        self._init_oauth_support()
        self.runner = None
        self.site = None
        self.sessions: Dict[str, asyncio.Queue] = {}
        self._session_owners: Dict[str, str] = {}
        self._external_setup = parent_app is not None
        self.app.router.add_post(self.base_path, self._handle_http_request)
        # Alias GET on base path to the SSE stream for clients that connect at /mcp
        self.app.router.add_get(self.base_path, self._handle_sse, allow_head=True)
        self.app.router.add_get(self.events_path, self._handle_sse, allow_head=True)
        # self.app.router.add_get("/", self._handle_info, allow_head=True)
        if self.oauth_server:
            self.oauth_server.register_routes(self.app)

    async def start(self):
        """Start the SSE MCP server."""
        if self._external_setup:
            self.logger.info("SSE MCP server using existing aiohttp application")
            return

        self.logger.info(
            f"Starting SSE MCP server on {self.config.host}:{self.config.port}"
        )

        self.runner = web.AppRunner(self.app)
        await self.runner.setup()

        self.site = web.TCPSite(
            self.runner,
            self.config.host,
            self.config.port
        )
        await self.site.start()

        self.logger.info("SSE MCP server started at http://%s:%s", self.config.host, self.config.port)
        self.logger.info(
            "MCP endpoints: "
            f"events at http://{self.config.host}:{self.config.port}{self.events_path}, "
            f"requests at http://{self.config.host}:{self.config.port}{self.base_path}"
        )

    async def stop(self):
        """Stop the SSE server."""
        if not self._external_setup:
            if self.site:
                await self.site.stop()
            if self.runner:
                await self.runner.cleanup()

        # Clear any pending sessions
        for session_id, queue in list(self.sessions.items()):
            with contextlib.suppress(Exception):
                queue.put_nowait(None)
            self.sessions.pop(session_id, None)

        self.logger.info("SSE MCP server stopped")

    async def _handle_info(self, request: web.Request) -> web.Response:
        auth_response = await self._authenticate_request(request)
        if auth_response:
            return auth_response

        info = {
            "name": self.config.name,
            "version": self.config.version,
            "description": self.config.description,
            "transport": "sse",
            "endpoint": self.events_path,
            "tools": list(self.tools.keys()),
            "tool_count": len(self.tools)
        }
        return web.json_response(info)

    def _get_session_id(self, request: web.Request) -> str:
        return request.headers.get("X-Session-Id") or request.query.get("session") or str(uuid.uuid4())

    async def _handle_sse(self, request: web.Request) -> web.StreamResponse:
        auth_response = await self._authenticate_request(request)
        if auth_response:
            return auth_response

        session_id = self._get_session_id(request)
        owner = self._session_owner(request)
        if self._session_owners.get(session_id, owner) != owner:
            self.logger.warning("Refusing a live session id presented by another principal")
            session_id = str(uuid.uuid4())
        queue: asyncio.Queue = asyncio.Queue()
        self.sessions[session_id] = queue
        self._session_owners[session_id] = owner
        self.logger.info("SSE client connected: %s", session_id)

        response = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Session-Id": session_id,
            },
        )

        try:
            await response.prepare(request)
            # Send endpoint event (Standard MCP)
            await response.write(self._format_sse_event(self.base_path, event="endpoint"))
            # Send connection event (Legacy/Compat)
            await response.write(
                self._format_sse_event({"type": "connected", "session": session_id}, event="connection")
            )

            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                    if message is None:
                        break
                    await response.write(self._format_sse_event(message))
                except asyncio.TimeoutError:
                    try:
                        await response.write(b": keep-alive\n\n")
                    except (ConnectionResetError, ConnectionError, OSError):
                        self.logger.info(
                            f"SSE client disconnected (keep-alive failed): {session_id}"
                        )
                        break
                except (ConnectionResetError, ConnectionError, OSError):
                    self.logger.info(
                        f"SSE client disconnected (write failed): {session_id}"
                    )
                    break
        except (asyncio.CancelledError, ConnectionResetError, ConnectionError):
            self.logger.info("SSE client disconnected: %s", session_id)
        finally:
            # A reconnection may already have replaced this entry: never remove the new one.
            if self.sessions.get(session_id) is queue:
                self.sessions.pop(session_id)
                self._session_owners.pop(session_id, None)
            with contextlib.suppress(Exception):
                await response.write_eof()

        return response

    def _format_sse_event(self, payload: Any, event: str = "message") -> bytes:
        data = json.dumps(payload)
        return f"event: {event}\ndata: {data}\n\n".encode("utf-8")

    async def _push_to_session(self, session_id: Optional[str], message: Dict[str, Any]):
        if not session_id:
            return
        if queue := self.sessions.get(session_id):
            try:
                queue.put_nowait(message)
            except Exception as e:
                self.logger.warning("Failed to enqueue SSE message for %s: %s", session_id, e)

    async def _handle_http_request(self, request: web.Request) -> web.Response:
        try:
            auth_response = await self._authenticate_request(request)
            if auth_response:
                return auth_response

            data = await request.json()
            method = data.get("method")
            params = data.get("params", {})
            request_id = data.get("id")
            session_id = request.headers.get("X-Session-Id") or request.query.get("session")
            owner = self._session_owner(request)
            if self._session_owners.get(session_id, owner) != owner:
                self.logger.warning("Refusing a request for another principal's session")
                return web.json_response({"error": "forbidden"}, status=403)
            # The only stream this response may reach: one opened while the request runs is another caller's.
            queue = self.sessions.get(session_id)

            self.logger.info("SSE HTTP request: %s (session %s)", method, session_id or 'none')

            try:
                if method == "initialize":
                    result = await self.handle_initialize(params)
                elif method == "tools/list":
                    result = await self.handle_tools_list(params)
                elif method == "notifications/initialized":
                    # This is a notification, no response needed
                    self.logger.info("Client initialization complete")
                    return web.Response(status=204)  # No Content
                elif method == "tools/call":
                    result = await self.handle_tools_call(params)
                elif method == "resources/list":
                    result = await self.handle_resources_list(params)
                elif method == "resources/read":
                    result = await self.handle_resources_read(params)
                elif method == "prompts/list":
                    result = await self.handle_prompts_list(params)
                elif method and method.startswith("notifications/"):
                    # MCP notifications are fire-and-forget; acknowledge silently
                    self.logger.debug("Received notification: %s", method)
                    return web.Response(status=204)
                else:
                    raise RuntimeError(
                        f"Unknown method: {method}"
                    )

                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": result
                }

            except Exception as e:
                self.logger.error("Error handling %s: %s", method, e)
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {
                        "code": -32603,
                        "message": str(e)
                    }
                }

            if queue is not None and self.sessions.get(session_id) is queue:
                await self._push_to_session(session_id, response)
            return web.json_response(response)

        except Exception as e:
            self.logger.error("SSE HTTP request error: %s", e)
            return web.json_response(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {
                        "code": -32700,
                        "message": "Parse error",
                    }
                },
            )


class SseMCPSession(HttpMCPSession):
    """MCP session using SSE (Server-Sent Events) for transport."""

    def __init__(self, config: MCPClientConfig, logger):
        super().__init__(config, logger)
        self._sse_task = None
        self._session_id = str(uuid.uuid4())
        self._sse_ready = asyncio.Event()

    async def connect(self):
        """Connect to MCP server via SSE + HTTP."""
        public_only = getattr(self.config, PUBLIC_ONLY_ATTR, False)
        try:
            # 1. Setup headers (auth etc) - reusing logic from HttpMCPSession
            # We need to manually trigger auth setup if we want headers for SSE connection
            if self.config.auth_type:
                from parrot.mcp.client import MCPAuthHandler
                self._auth_handler = MCPAuthHandler(
                    self.config.auth_type,
                    self.config.auth_config
                )
                auth_headers = await self._auth_handler.get_auth_headers()
                self._base_headers.update(auth_headers)

            self._base_headers.update(self.config.headers)
            
            # Add Session ID to headers for correlation
            self._base_headers["X-Session-Id"] = self._session_id

            # 2. Start SSE Listener
            if public_only:
                self._sse_ready.clear()
            self._sse_task = asyncio.create_task(self._listen_sse())
            
            # Wait for connection to be ready
            try:
                await asyncio.wait_for(self._sse_ready.wait(), timeout=self.config.timeout)
            except asyncio.TimeoutError:
                self.logger.warning("Timeout waiting for SSE connection ready, proceeding anyway")

            # 3. Create HTTP session for POST requests
            self._session = self._create_http_session()

            # 4. Initialize MCP
            await self._initialize_session()
            self._initialized = True
            self.logger.info("SSE connection established to %s (session %s)", self.config.name, self._session_id)

        except asyncio.CancelledError:
            if public_only:
                await self.disconnect()
            raise
        except Exception as e:
            await self.disconnect()
            raise MCPConnectionError(f"SSE connection failed: {e}") from e

    async def _listen_sse(self):
        """Listen for SSE events."""
        events_url = self.config.events_path
        if not events_url:
            events_url = self.config.url
        
        public_only = getattr(self.config, PUBLIC_ONLY_ATTR, False)
        if not public_only:
            self.logger.debug("Connecting to SSE endpoint: %s", events_url)

        try:
            async with contextlib.AsyncExitStack() as stack:
                if public_only:
                    # The listener owns a separate session so POST timeouts do not cut off the event stream.
                    session = await stack.enter_async_context(guarded_session())
                    source = sse_client.EventSource(events_url, headers=self._base_headers.copy(), session=session)
                else:
                    source = sse_client.EventSource(events_url, headers=self._base_headers)
                event_source = await stack.enter_async_context(source)
                self._sse_ready.set()
                
                async for event in event_source:
                    try:
                        if event.type == 'error':
                            if public_only:
                                self.logger.error("SSE stream reported an error")
                            else:
                                self.logger.error("SSE Error: %s", event.data)
                            continue
                            
                        if event.type == 'connection':
                            if not public_only:
                                self.logger.debug("SSE Connection event: %s", event.data)
                            continue

                        if event.type == 'message':
                            await self._handle_sse_message(event.data)
                            
                    except Exception as e:
                        self.logger.error("Error processing SSE event: %s", type(e).__name__ if public_only else e)

        except asyncio.CancelledError:
            self.logger.debug("SSE listener cancelled")
        except Exception as e:
            self.logger.error("SSE connection error: %s", type(e).__name__ if public_only else e)

    async def _handle_sse_message(self, data: str):
        """Handle incoming JSON-RPC message from SSE."""
        try:
            message = json.loads(data)
            
            if "method" in message and "id" not in message:
                self.logger.info("Received notification: %s", message['method'])
            elif "method" in message and "id" in message:
                 self.logger.info("Received server request: %s", message['method'])
            
        except json.JSONDecodeError:
            self.logger.error("Failed to decode SSE message")

    async def disconnect(self):
        """Disconnect SSE session."""
        if self._sse_task:
            self._sse_task.cancel()
            try:
                await self._sse_task
            except asyncio.CancelledError:
                pass
            self._sse_task = None
            
        await super().disconnect()
