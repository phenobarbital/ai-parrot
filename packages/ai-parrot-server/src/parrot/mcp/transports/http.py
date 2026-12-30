import asyncio
import hashlib
import json
import ssl
import webbrowser
from collections import OrderedDict
from typing import Dict, Any, Optional, Tuple
from aiohttp import web
import aiohttp

from parrot.mcp.config import MCPServerConfig
from parrot.mcp.transports.base import RemoteMCPServerBase
from parrot.mcp.transports.websocket import PUBLIC_ONLY_ATTR
from parrot.mcp.oauth_server import OAuthRoutesMixin
from parrot.mcp.client import (
    MCPClientConfig,
    MCPConnectionError,
    MCPAuthHandler,
    MCPRateLimitError,
    parse_retry_after,
    raise_for_jsonrpc_error,
)
from parrot.tools.egress import guarded_session

class HttpMCPServer(OAuthRoutesMixin, RemoteMCPServerBase):
    """MCP server using HTTP transport."""

    def __init__(self, config: MCPServerConfig, parent_app: Optional[web.Application] = None):
        super().__init__(config)
        self.app = web.Application()
        self.runner = None
        self.site = None
        self.parent_app = parent_app
        # Route prefix this server answers on. OAuthRoutesMixin._oauth_paths()
        # reads it, so it must exist before any route registration.
        self.base_path = config.base_path or "/"

        if config.enable_oauth:
            self._init_oauth_support()

    async def start(self):
        """Start the HTTP server.

        On a shared (parent) application the routes are registered directly on
        the parent's router at ``base_path``. They used to be registered on
        this server's own router at ``base_path`` *and* then mounted as a
        sub-app at ``base_path`` too, which applied the prefix twice and
        served the endpoint at ``/mcp/mcp`` — inconsistent with
        ``SseMCPServer`` (which always attached directly) and outside the
        auth-middleware exclusion list ``ParrotMCPServer`` registers.
        """
        # On a shared app, attach to the parent's router; standalone servers
        # own self.app. Either way the routes carry the full base_path, so the
        # endpoint is always reachable at exactly base_path.
        target_router = (
            self.parent_app.router if self.parent_app else self.app.router
        )

        # Setup routes
        base_route = self.config.base_path
        if not base_route or base_route == "/":
            base_route = "/"

        self._register_routes(target_router, base_route)

        if self.config.enable_oauth:
            self._add_oauth_routes(target_router)

        self.logger.info(
            "Starting HTTP MCP server on %s:%s", self.config.host, self.config.port
        )

        if self.parent_app:
            self.logger.info("Mounted on the shared application at %s", base_route)
        else:
            # Run standalone
            self.runner = web.AppRunner(self.app)
            await self.runner.setup()

            ssl_context = None
            if self.config.ssl_cert_path and self.config.ssl_key_path:
                ssl_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
                ssl_context.load_cert_chain(
                    certfile=self.config.ssl_cert_path,
                    keyfile=self.config.ssl_key_path
                )
                self.logger.info("Enabled SSL with cert: %s", self.config.ssl_cert_path)
            
            self.site = web.TCPSite(
                self.runner,
                self.config.host,
                self.config.port,
                ssl_context=ssl_context
            )
            await self.site.start()

    def _register_routes(self, router, base_route: str) -> None:
        """Register the transport's HTTP routes.

        Subclasses override this to change the route set without duplicating
        the parent-app/sub-app/standalone mounting logic in ``start()``.

        Args:
            router: The aiohttp router to register routes on.
            base_route: Normalized base path (never empty; ``/`` for root).
        """
        router.add_post(base_route, self._handle_http_request)
        router.add_get(f"{base_route.rstrip('/')}/info", self._handle_info)

    async def stop(self):
        """Stop the HTTP server."""
        if self.runner:
            await self.runner.cleanup()

    async def _handle_http_request(self, request: web.Request) -> web.Response:
        """Handle incoming JSON-RPC over HTTP."""
        try:
            # Check authentication (async to support all auth methods)
            auth_response = await self._authenticate_request(request)
            if auth_response:
                return auth_response

            data = await request.json()
            response = await self._handle_request(data)

            if response:
                # Convert tools to Anthropic format if needed
                if "result" in response and "tools" in response["result"]:
                    # Check User-Agent or header for Anthropic
                    if "Anthropic" in request.headers.get("User-Agent", ""):
                        response["result"] = self._convert_tools_to_anthropic(response["result"])

                return web.json_response(response)
            else:
                return web.Response(status=204)  # No content

        except json.JSONDecodeError:
            return web.json_response(
                {"jsonrpc": "2.0", "error": {"code": -32700, "message": "Parse error"}, "id": None},
                status=400
            )
        except Exception as e:
            self.logger.error("HTTP request error: %s", e)
            return web.json_response(
                {"jsonrpc": "2.0", "error": {"code": -32603, "message": str(e)}, "id": None},
                status=500
            )

    def _convert_tools_to_anthropic(self, mcp_result: Dict[str, Any]) -> Dict[str, Any]:
        """Convert standard MCP tool list to Anthropic-compatible format."""
        # Anthropic expects specific structure, this is a placeholder for logic
        # For now, just return as is or adapt lightly
        return mcp_result

    async def _handle_info(self, request: web.Request) -> web.Response:
        """Return server info."""
        return web.json_response({
            "name": self.config.name,
            "version": self.config.version,
            "transport": "http",
            "tools_count": len(self.tools)
        })

    async def _handle_request(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Handle JSON-RPC request."""
        # This reuses the logic from stdio but returns dict instead of printing
        method = request.get("method")
        params = request.get("params", {})
        request_id = request.get("id")

        try:
            if method == "initialize":
                result = await self.handle_initialize(params)
            elif method == "tools/list":
                result = await self.handle_tools_list(params)
            elif method == "tools/call":
                result = await self.handle_tools_call(params)
            elif method == "resources/list":
                result = await self.handle_resources_list(params)
            elif method == "resources/read":
                result = await self.handle_resources_read(params)
            elif method == "prompts/list":
                result = await self.handle_prompts_list(params)
            elif method == "notifications/initialized":
                return None
            else:
                raise RuntimeError(f"Unknown method: {method}")

            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": result
            }

        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {
                    "code": -32603,
                    "message": str(e)
                }
            }


class HttpMCPSession:
    """MCP session for HTTP/SSE transport using aiohttp."""

    #: Cap on concurrently cached principal partitions (LRU-evicted beyond this).
    MAX_PARTITIONS: int = 256

    def __init__(self, config: MCPClientConfig, logger):
        self.config = config
        self.logger = logger
        self._request_id = 0
        self._session = None
        self._auth_handler = None
        self._initialized = False
        self._base_headers = {}
        # OAuth2 provider (set when config.oauth2 is configured)
        self._oauth2_provider = None
        # Streamable HTTP session state (captured from the initialize
        # response when the server issues them)
        self._mcp_session_id: Optional[str] = None
        self._protocol_version: Optional[str] = None
        # Principal-partitioned MCP sessions (key = sha256(per-call
        # Authorization)[:16]); the default partition (None) uses the fields above.
        # Bounded LRU: a token refresh changes the key, so stale partitions must age out.
        self._partitions: "OrderedDict[str, Dict[str, Optional[str]]]" = OrderedDict()
        self._partition_locks: Dict[str, asyncio.Lock] = {}

    async def _setup_oauth2(self) -> None:
        """Set up MCP SDK OAuth2 provider when config.oauth2 is configured.

        For authorization_code grant: creates OAuthClientProvider with PKCE,
        registers a pending callback, and opens the browser for user auth.
        For client_credentials grant: creates ClientCredentialsOAuthProvider.

        The acquired access token is stored and injected into subsequent
        aiohttp requests as a Bearer Authorization header.
        """
        from parrot.mcp.oauth2_config import MCPOAuth2GrantType
        from parrot.mcp.oauth2_storage import VaultMCPTokenStorage
        from parrot.mcp.oauth2_state import register_pending_callback, deregister_pending_callback
        from mcp.shared.auth import OAuthClientMetadata

        oauth2 = self.config.oauth2
        # user_id is on MCPClientConfig (not MCPOAuth2Config) for per-user token scoping.
        user_id = getattr(self.config, "user_id", None) or "default"
        storage = VaultMCPTokenStorage(
            user_id=user_id,
            server_name=self.config.name,
        )

        if oauth2.grant_type == MCPOAuth2GrantType.CLIENT_CREDENTIALS:
            # Machine-to-machine flow — no browser needed
            from mcp.client.auth.extensions.client_credentials import (
                ClientCredentialsOAuthProvider,
            )
            self._oauth2_provider = ClientCredentialsOAuthProvider(
                server_url=self.config.url,
                storage=storage,
                client_id=oauth2.client_id or "",
                client_secret=oauth2.client_secret or "",
                scopes=" ".join(oauth2.scopes) if oauth2.scopes else None,
            )
            self.logger.debug(
                "OAuth2 client credentials provider configured for %s", self.config.name
            )
        else:
            # Authorization code + PKCE flow
            import secrets
            from mcp.client.auth.oauth2 import OAuthClientProvider

            oauth_state = secrets.token_urlsafe(24)
            callback_event, callback_result = register_pending_callback(oauth_state)

            # Resolve base URL: explicit field → env var → local default.
            import os
            _base = (
                oauth2.redirect_base_url
                or os.environ.get("NAVIGATOR_BASE_URL", "")
                or "http://127.0.0.1:8000"
            )
            redirect_uri = f"{_base.rstrip('/')}{oauth2.redirect_path}"

            async def redirect_handler(url: str) -> None:
                """Open the authorization URL in the user's browser."""
                self.logger.info("OAuth2: opening browser for authorization: %s", url)
                webbrowser.open(url)

            async def callback_handler() -> "Tuple[str, Optional[str]]":
                """Wait for the Navigator callback to receive the auth code."""
                self.logger.debug(
                    "OAuth2: waiting for callback (state=%s)", oauth_state
                )
                try:
                    await asyncio.wait_for(callback_event.wait(), timeout=300.0)
                except asyncio.TimeoutError:
                    # Clean up abandoned state to prevent memory leak in long-running servers.
                    deregister_pending_callback(oauth_state)
                    self.logger.warning(
                        "OAuth2 callback timed out after 300s (state=%s). "
                        "The user may not have completed the browser flow.",
                        oauth_state,
                    )
                    raise
                code = callback_result.get("code", "")
                state = callback_result.get("state")
                return code, state

            client_metadata = OAuthClientMetadata(
                redirect_uris=[redirect_uri],
                grant_types=["authorization_code"],
                response_types=["code"],
                scope=" ".join(oauth2.scopes) if oauth2.scopes else None,
            )

            self._oauth2_provider = OAuthClientProvider(
                server_url=self.config.url,
                client_metadata=client_metadata,
                storage=storage,
                redirect_handler=redirect_handler,
                callback_handler=callback_handler,
                timeout=300.0,
            )
            self.logger.debug(
                "OAuth2 authorization code provider configured for %s", self.config.name
            )

    async def _get_oauth2_token(self) -> Optional[str]:
        """Return the current OAuth2 access token, refreshing if needed.

        Returns:
            Bearer token string, or None if unavailable.
        """
        if self._oauth2_provider is None:
            return None
        try:
            ctx = self._oauth2_provider.context
            if ctx.is_token_valid():
                if ctx.current_tokens:
                    return ctx.current_tokens.access_token
        except Exception as exc:  # noqa: BLE001
            self.logger.debug("OAuth2 token check failed: %s", exc)
        return None

    def _create_http_session(self) -> aiohttp.ClientSession:
        """Create the request session with the destination policy of this client."""
        factory = guarded_session if getattr(self.config, PUBLIC_ONLY_ATTR, False) else aiohttp.ClientSession
        return factory(timeout=aiohttp.ClientTimeout(total=self.config.timeout), headers=self._base_headers)

    async def connect(self):
        """Connect to MCP server via HTTP."""
        try:
            # Set up OAuth2 when configured (FEAT-262)
            if self.config.oauth2:
                await self._setup_oauth2()

            # Setup legacy authentication (skipped when OAuth2 is active)
            elif self.config.auth_type:
                self._auth_handler = MCPAuthHandler(
                    self.config.auth_type,
                    self.config.auth_config
                )
                auth_headers = await self._auth_handler.get_auth_headers()
                self._base_headers.update(auth_headers)

            # Add custom headers
            self._base_headers.update(self.config.headers)

            # Create HTTP session
            self._session = self._create_http_session()

            # Initialize MCP session
            await self._initialize_session()
            self._initialized = True
            self.logger.info("HTTP connection established to %s", self.config.name)

        except Exception as e:
            await self.disconnect()
            raise MCPConnectionError(f"HTTP connection failed: {e}") from e

    async def _initialize_session(self):
        """Initialize MCP session over HTTP."""
        try:
            init_result = await self._send_request("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "clientInfo": {"name": "ai-parrot-mcp-client", "version": "1.0.0"}
            })
            negotiated = (init_result or {}).get("protocolVersion")
            if negotiated:
                self._protocol_version = negotiated

            # Send initialized notification
            await self._send_notification("notifications/initialized")

        except Exception as e:
            raise MCPConnectionError(f"HTTP session initialization failed: {e}") from e

    async def _send_request(
        self,
        method: str,
        params: dict = None,
        *,
        headers: Optional[Dict[str, str]] = None,
        partition: Optional[str] = None,
    ) -> dict:
        """Send JSON-RPC request via HTTP.

        Args:
            method: JSON-RPC method.
            params: Optional JSON-RPC params.
            headers: Per-call headers applied to this request only; a per-call
                ``Authorization`` overrides the OAuth2 provider / token supplier.
            partition: Principal partition key (None = default session).
        """
        if not self._session:
            raise MCPConnectionError("HTTP session not established")

        request_id = self._get_next_id()
        request = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params:
            request["params"] = params

        try:
            self.logger.debug("HTTP sending: %s", json.dumps(request))

            # Build per-request headers, injecting OAuth2 token when available.
            # Accept advertises text/event-stream too — Streamable HTTP
            # servers (e.g. Fireflies) return 406 without it, and both formats
            # are read back (see _read_sse_response).
            req_headers: Dict[str, str] = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
            session_id, protocol_version = self._partition_state(partition)
            if session_id:
                req_headers["Mcp-Session-Id"] = session_id
            if protocol_version:
                req_headers["MCP-Protocol-Version"] = protocol_version
            has_override = bool(headers) and "Authorization" in headers
            if has_override:
                pass  # per-call Authorization wins; provider/supplier not consulted
            elif self._oauth2_provider is not None:
                token = await self._get_oauth2_token()
                if token:
                    req_headers["Authorization"] = f"Bearer {token}"
            elif self.config.token_supplier:
                token = self.config.token_supplier()
                if token:
                    req_headers["Authorization"] = f"Bearer {token}"
            if headers:
                req_headers.update(dict(headers))

            async with self._session.post(
                self.config.url,
                json=request,
                headers=req_headers,
            ) as response:

                if response.status == 429:
                    # Honour the standard HTTP Retry-After header (seconds or
                    # an HTTP-date is uncommon here; we parse the numeric form).
                    retry_after = parse_retry_after(response.headers.get("Retry-After"))
                    raise MCPRateLimitError(
                        "Rate limit exceeded (HTTP 429)"
                        + (f"; retry after {retry_after:.1f}s" if retry_after is not None else ""),
                        retry_after=retry_after,
                    )

                if response.status != 200:
                    raise MCPConnectionError(f"HTTP error: {response.status}")

                # Capture the Streamable HTTP session id issued on initialize
                # and echo it on subsequent requests.
                issued_session = response.headers.get("Mcp-Session-Id")
                if issued_session:
                    if partition is None:
                        self._mcp_session_id = issued_session
                    else:
                        self._partitions.setdefault(partition, {"session_id": None, "protocol_version": None})[
                            "session_id"
                        ] = issued_session

                content_type = response.headers.get("Content-Type", "")
                if "text/event-stream" in content_type:
                    # Streamable HTTP servers may answer a POST with an SSE
                    # stream instead of a JSON body; read it until our own
                    # request id comes back.
                    response_data = await self._read_sse_response(
                        response, request_id
                    )
                else:
                    response_data = await response.json()
                self.logger.debug("HTTP received: %s", json.dumps(response_data))

                if "error" in response_data:
                    # Raises MCPRateLimitError for -32429 (with retry_after) or a
                    # generic MCPConnectionError otherwise.
                    raise_for_jsonrpc_error(response_data["error"])

                return response_data.get("result", {})

        except Exception as e:
            if isinstance(e, MCPConnectionError):
                raise
            raise MCPConnectionError(f"HTTP request failed: {e}") from e

    async def _read_sse_response(
        self, response: aiohttp.ClientResponse, request_id: int
    ) -> Dict[str, Any]:
        """Read a JSON-RPC response out of an SSE POST body.

        Streamable HTTP servers may answer a request-bearing POST with a
        ``text/event-stream`` body instead of ``application/json``. The stream
        carries a JSON-RPC message — or a batch of them — per ``data:``
        field; anything that is not the answer to ``request_id``
        (server-initiated notifications, replies to other requests) is
        skipped.

        Args:
            response: The open aiohttp response with an SSE body.
            request_id: The JSON-RPC id whose response we are waiting for.

        Returns:
            The matching JSON-RPC response object.

        Raises:
            MCPConnectionError: If the stream ends without that response.
        """
        data_lines: list[str] = []

        async for raw_line in response.content:
            line = raw_line.decode("utf-8").rstrip("\r\n")

            if line:
                if line.startswith(":"):
                    continue  # keep-alive comment
                field, _, value = line.partition(":")
                if field == "data":
                    data_lines.append(value[1:] if value.startswith(" ") else value)
                continue

            # Blank line terminates the event — dispatch what we collected.
            if not data_lines:
                continue
            payload = "\n".join(data_lines)
            data_lines = []
            try:
                message = json.loads(payload)
            except json.JSONDecodeError:
                self.logger.debug("Skipping non-JSON SSE payload: %s", payload)
                continue
            self.logger.debug("HTTP received (SSE): %s", payload)
            # A single data: field may carry one message or a batch.
            candidates = message if isinstance(message, list) else [message]
            for candidate in candidates:
                if (
                    isinstance(candidate, dict)
                    and candidate.get("id") == request_id
                ):
                    return candidate

        raise MCPConnectionError(
            f"SSE stream ended without a response to request {request_id}"
        )

    def _partition_state(self, partition: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
        """Return ``(session_id, protocol_version)`` for a partition."""
        if partition is None:
            return self._mcp_session_id, self._protocol_version
        state = self._partitions.get(partition) or {}
        if partition in self._partitions:
            self._partitions.move_to_end(partition)
        return state.get("session_id"), state.get("protocol_version")

    def _evict_partitions(self) -> None:
        """Drop least-recently-used idle partitions beyond ``MAX_PARTITIONS`` (they re-handshake on next use)."""
        for key in list(self._partitions):
            if len(self._partitions) <= self.MAX_PARTITIONS:
                return
            lock = self._partition_locks.get(key)
            if lock is not None and lock.locked():
                continue
            self._partitions.pop(key, None)
            self._partition_locks.pop(key, None)

    @staticmethod
    def _partition_for(headers: Optional[Dict[str, str]]) -> Optional[str]:
        """None = default partition; else a non-reversible key of the per-call Authorization value."""
        auth = (headers or {}).get("Authorization")
        return hashlib.sha256(auth.encode()).hexdigest()[:16] if auth else None

    async def _ensure_partition_initialized(self, partition: Optional[str], headers: Optional[Dict[str, str]]) -> None:
        """Run the MCP handshake once per principal partition."""
        if partition is None or partition in self._partitions:
            return
        lock = self._partition_locks.setdefault(partition, asyncio.Lock())
        async with lock:
            if partition in self._partitions:
                return
            try:
                init_result = await self._send_request(
                    "initialize",
                    {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "clientInfo": {"name": "ai-parrot-mcp-client", "version": "1.0.0"},
                    },
                    headers=headers,
                    partition=partition,
                )
                state = self._partitions.setdefault(partition, {"session_id": None, "protocol_version": None})
                negotiated = (init_result or {}).get("protocolVersion")
                if negotiated:
                    state["protocol_version"] = negotiated
                await self._send_notification("notifications/initialized", headers=headers, partition=partition)
            except Exception:
                # Do not leave a half-initialized partition behind.
                self._partitions.pop(partition, None)
                self._partition_locks.pop(partition, None)
                raise
            self._evict_partitions()
            self.logger.debug("Initialized MCP session for partition %s", partition)

    async def _send_notification(
        self,
        method: str,
        params: dict = None,
        *,
        headers: Optional[Dict[str, str]] = None,
        partition: Optional[str] = None,
    ):
        """Send JSON-RPC notification via HTTP."""
        notification = {"jsonrpc": "2.0", "method": method}
        if params:
            notification["params"] = params

        try:
            self.logger.debug("HTTP notification: %s", json.dumps(notification))

            notif_headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
            session_id, protocol_version = self._partition_state(partition)
            if session_id:
                notif_headers["Mcp-Session-Id"] = session_id
            if protocol_version:
                notif_headers["MCP-Protocol-Version"] = protocol_version
            if headers:
                notif_headers.update(dict(headers))

            async with self._session.post(
                self.config.url,
                json=notification,
                headers=notif_headers,
            ):
                # Notifications don't expect responses
                pass

        except Exception as e:
            self.logger.debug("Notification error (ignored): %s", e)

    def _get_next_id(self):
        self._request_id += 1
        return self._request_id

    async def list_tools(self):
        """List available tools via HTTP."""
        if not self._initialized:
            raise MCPConnectionError("Session not initialized")

        result = await self._send_request("tools/list")
        tools = result.get("tools", [])

        tool_objects = []
        for tool_dict in tools:
            tool_obj = type('MCPTool', (), tool_dict)()
            tool_objects.append(tool_obj)

        return tool_objects

    async def call_tool(self, tool_name: str, arguments: dict, *, headers: Optional[Dict[str, str]] = None):
        """Call a tool via HTTP; per-call ``headers`` apply to this request only."""
        if not self._initialized:
            raise MCPConnectionError("Session not initialized")

        headers = dict(headers) if headers else None
        partition = self._partition_for(headers)
        await self._ensure_partition_initialized(partition, headers)
        result = await self._send_request(
            "tools/call",
            {"name": tool_name, "arguments": arguments},
            headers=headers,
            partition=partition,
        )

        content_items = []
        if "content" in result:
            for item in result["content"]:
                content_obj = type('ContentItem', (), item)()
                content_items.append(content_obj)

        result_obj = type('ToolCallResult', (), {"content": content_items})()
        return result_obj

    async def disconnect(self):
        """Disconnect HTTP session."""
        self._initialized = False

        if self._session:
            await self._session.close()
            self._session = None

        self._auth_handler = None
        self._base_headers.clear()
        self._mcp_session_id = None
        self._protocol_version = None
        self._partitions.clear()
        self._partition_locks.clear()
