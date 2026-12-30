import contextlib
import os
import base64
import uuid
import importlib
from typing import TYPE_CHECKING, Dict, List, Any, Optional, Union, Callable
import logging
from pathlib import Path
from urllib.parse import urlparse
import asyncio
from navconfig import BASE_DIR, config
from .context import ReadonlyContext
from ..auth.exceptions import AuthorizationRequired
from ..tools.abstract import AbstractTool, ToolResult
from .oauth import (
    InMemoryTokenStore,  # noqa: F401 — public re-export for backward compat
    RedisTokenStore,  # noqa: F401 — public re-export for backward compat
    TokenStore,  # noqa: F401 — public re-export for backward compat
    VaultTokenStore,  # noqa: F401 — public re-export for backward compat
)
from .oauth2_config import MCPOAuth2Config, get_mcp_oauth2_preset

# NOTE: register_mcp_oauth2_provider is imported locally inside factory functions
# (create_oauth_mcp_server, create_netsuite_mcp_server) to avoid a circular
# import: integration → mcp_provider → oauth2_config → mcp.__init__ → integration.
from .client import (
    MCPClientConfig as MCPServerConfig,
    MCPConnectionError,
    MCPRateLimitError,
)

# The transport sessions (`parrot.mcp.transports.*`) and `ChromeManager`
# (`parrot.mcp.chrome`) ship in ai-parrot-server, not in core. They are
# imported lazily — inside `MCPClient.connect()` and `_chrome_manager_for()` —
# so a core-only install (e.g. a project venv with the `ai-parrot` wheel and no
# server package) can still import this module and everything that reaches it
# through `parrot.mcp.__getattr__` (`parrot.bots.abstract`, the `mcp-local`
# toolkits such as `parrot-sdd-coder`). Connecting still needs the server
# package; only then does the ImportError surface, with an install hint.
# QUIC lives behind the optional `ai-parrot-server[mcp]` extra (aioquic), so
# its symbols are resolved lazily — see parrot.mcp._quic. Importing them here
# would make every other transport unusable on a bare install.
from ._quic import quic_attr

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .chrome import ChromeManager

_TRANSPORT_SESSIONS: Dict[str, tuple[str, str]] = {
    "stdio": ("parrot.mcp.transports.stdio", "StdioMCPSession"),
    "http": ("parrot.mcp.transports.http", "HttpMCPSession"),
    "sse": ("parrot.mcp.transports.sse", "SseMCPSession"),
    "unix": ("parrot.mcp.transports.unix", "UnixMCPSession"),
    "websocket": ("parrot.mcp.transports.websocket", "WebSocketMCPSession"),
}


def _transport_session_cls(transport: str) -> type:
    """Resolve a transport's session class from ai-parrot-server, lazily.

    Args:
        transport: One of the keys of `_TRANSPORT_SESSIONS`.

    Returns:
        The session class.

    Raises:
        ImportError: The server package is not installed.
        ValueError: Unknown transport name.
    """
    try:
        module_path, cls_name = _TRANSPORT_SESSIONS[transport]
    except KeyError as exc:
        raise ValueError(f"Unsupported transport: {transport}") from exc
    try:
        module = importlib.import_module(module_path)
    except ImportError as exc:
        raise ImportError(
            f"MCP client transport {transport!r} needs the ai-parrot-server package "
            f"(`pip install ai-parrot-server`): {exc}"
        ) from exc
    return getattr(module, cls_name)


logging.getLogger("MCPClient.chrome-devtools").setLevel(logging.INFO)
logging.getLogger("MCPClient").setLevel(logging.INFO)

# Module-level registry to track ChromeManager instances by port
# This allows proper cleanup during shutdown
_chrome_managers: Dict[int, "ChromeManager"] = {}


def _is_delegated(config: Any) -> bool:
    """Return True when the server authenticates per call via the broker (no bound user_id)."""
    return bool(getattr(config, "inject_broker_credential", False)) and getattr(config, "user_id", None) is None


class MCPToolProxy(AbstractTool):
    """Proxy tool that wraps an individual MCP tool."""

    def __init__(
        self,
        mcp_tool_def: Dict[str, Any],
        mcp_client: "MCPClient",
        server_name: str,
        require_confirmation: Union[bool, Callable[[str, Dict], bool]] = False,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.mcp_tool_def = mcp_tool_def
        self.mcp_client = mcp_client
        self.server_name = server_name
        self.require_confirmation = require_confirmation
        # Declare the broker provider so AbstractTool.execute resolves the per-call credential.
        self.credential_provider = getattr(mcp_client.config, "credential_provider", None)

        self.name = f"mcp_{server_name}_{mcp_tool_def['name']}"
        self.description = mcp_tool_def.get("description", f"MCP tool: {mcp_tool_def['name']}")
        self.input_schema = mcp_tool_def.get("inputSchema", {})
        self._patch_missing_required()
        self._patch_missing_items(self.input_schema)
        self._patch_alphavantage_tools()
        self.logger = logging.getLogger(f"MCPTool.{self.name}")

    def _patch_missing_required(self):
        """
        Heuristically add 'required' field to schema if missing.
        Many MCP servers (like chrome-devtools) fail to specify required fields,
        causing LLMs to treat all arguments as optional.
        """
        if "parameters" in self.input_schema:
            target = self.input_schema["parameters"]
        else:
            target = self.input_schema

        if target.get("type") == "object" and "required" not in target:
            properties = target.get("properties", {})
            required = []

            # List of keys that are almost always required if present
            likely_required = {
                "url",
                "selector",
                "query",
                "code",
                "script",
                "expression",
                "type",
                "id",
                "nodeId",
                "method",
                "params",
                "name",
                "text",
            }

            required.extend(key for key in properties if key in likely_required)

            if required:
                target["required"] = required

    def _patch_missing_items(self, schema: Dict[str, Any]):
        """
        Recursively ensure 'array' types have 'items' field.
        Google GenAI requires 'items' for all array parameters.
        """
        if not isinstance(schema, dict):
            return

        # If type is array, ensure items exists
        if schema.get("type") == "array" and "items" not in schema:
            # Default to string items if unknown
            schema["items"] = {"type": "string"}

        # Recurse into properties
        if "properties" in schema:
            for prop in schema["properties"].values():
                self._patch_missing_items(prop)

        # Recurse into items if it exists and is a dict (nested arrays)
        if "items" in schema and isinstance(schema["items"], dict):
            self._patch_missing_items(schema["items"])

    def _patch_alphavantage_tools(self):
        """
        Special handling for AlphaVantage wrapper tools to inject Enums.
        """
        # Only apply to 'alphavantage' server (normalized name)
        if "alphavantage" not in self.server_name.lower():
            return

        tool_name = self.mcp_tool_def.get("name", "")

        # Only patch TOOL_CALL wrapper
        if tool_name == "TOOL_CALL":
            try:
                # Late import to avoid circular dependency
                from ..finance.enums import AlphaVantageFunctions

                # Get the schema properties
                input_schema = self.input_schema or {}
                props = input_schema.get("properties", {})

                # Find the parameter that likely takes the function name
                # Usually it's 'function', 'name', or 'tool'
                target_param = None
                for candidate in ["function", "name", "tool", "tool_name"]:
                    if candidate in props:
                        target_param = candidate
                        break

                if target_param:
                    # Inject the Enum values
                    enum_values = [e.value for e in AlphaVantageFunctions]
                    props[target_param]["enum"] = enum_values
                    props[target_param]["type"] = "string"

                    # Update description to guide the LLM
                    current_desc = props[target_param].get("description", "")
                    new_desc = (
                        f"{current_desc} "
                        f"Must be one of the valid AlphaVantage function names. "
                        f"See AlphaVantageFunctions enum for full list."
                    ).strip()
                    props[target_param]["description"] = new_desc

                    self.logger.info(f"Patched AlphaVantage TOOL_CALL schema with {len(enum_values)} enum values")

            except ImportError:
                self.logger.warning("Could not import AlphaVantageFunctions enum for patching")
            except Exception as e:
                self.logger.error(f"Error patching AlphaVantage tools: {e}")

    def validate_args(self, **kwargs) -> Dict[str, Any]:
        """
        Bypass Pydantic validation for MCP tools.
        Return raw kwargs so AbstractTool.execute uses original arguments.
        """
        return kwargs

    async def _should_require_confirmation(self, args: Dict[str, Any]) -> bool:
        """Determine if confirmation is needed for this execution.

        Args:
            args: Tool arguments

        Returns:
            True if confirmation should be requested
        """
        if isinstance(self.require_confirmation, bool):
            return self.require_confirmation
        elif callable(self.require_confirmation):
            # Call predicate function
            result = self.require_confirmation(self.mcp_tool_def["name"], args)
            # Handle both sync and async callables
            return await result if asyncio.iscoroutine(result) else result
        return False

    async def _execute(self, **kwargs) -> ToolResult:
        """Execute the MCP tool with context and confirmation support.

        Args:
            **kwargs: Tool arguments, may include _readonly_context

        Returns:
            ToolResult with execution status and output
        """
        # Extract context if provided
        context: Optional["ReadonlyContext"] = kwargs.pop("_readonly_context", None)
        # Strip injected context keys (user_id, session_id, etc.) that the
        # base client merges from _tool_context — MCP servers only accept
        # the parameters declared in their input schema.
        schema_props = (self.input_schema.get("properties") or {}).keys()
        if schema_props:
            kwargs = {k: v for k, v in kwargs.items() if k in schema_props}
        try:
            if await self._should_require_confirmation(kwargs):
                self.logger.info(f"Tool {self.name} requires confirmation with args: {kwargs}")
                # For now, we'll skip confirmation but log it

            # Get headers (including dynamic ones from context)
            headers = await self.mcp_client.config.get_headers(context)
            if _is_delegated(self.mcp_client.config) and "Authorization" not in headers:
                raise AuthorizationRequired(
                    tool_name=self.name,
                    message=f"No delegated credential available for MCP server {self.server_name!r}",
                    provider=self.mcp_client.config.credential_provider or "unknown",
                )

            result = await self.mcp_client.call_tool(self.mcp_tool_def["name"], kwargs, headers=headers)

            result_text = self._extract_result_text(result)

            return ToolResult(
                status="success",
                result=result_text,
                metadata={
                    "server": self.server_name,
                    "tool": self.mcp_tool_def["name"],
                    "transport": self.mcp_client.config.transport,
                    "mcp_response_type": type(result).__name__,
                    "user_id": context.user_id if context else None,
                    "organization_id": context.organization_id if context else None,
                    "request_id": context.conversation_id if context else None,
                },
            )

        except AuthorizationRequired:
            raise  # ToolManager turns this into status='authorization_required'
        except Exception as e:
            self.logger.error(
                "Error executing MCP tool %s on server %s: %s", self.name, self.server_name, type(e).__name__
            )
            return ToolResult(
                status="error",
                result=None,
                error=str(e),
                metadata={
                    "server": self.server_name,
                    "tool": self.mcp_tool_def["name"],
                    "user_id": context.user_id if context else None,
                },
            )

    def _extract_result_text(self, result) -> str:
        """Extract text content from MCP response."""
        if hasattr(result, "content") and result.content:
            content_parts = []
            for item in result.content:
                # For dynamically created classes, attributes are on the class, not instance
                # type('X', (), dict)() puts dict items as class attributes
                item_attrs = {k: v for k, v in type(item).__dict__.items() if not k.startswith("_")}
                self.logger.debug(f"ContentItem attributes: {list(item_attrs.keys())}")

                # Handle images (base64 blob)
                blob = item_attrs.get("data") or item_attrs.get("blob")
                mime_type = item_attrs.get("mimeType")

                if blob and mime_type and mime_type.startswith("image/"):
                    try:
                        # Generate safe filename
                        ext = mime_type.split("/")[-1] if "/" in mime_type else "bin"
                        filename = f"genmedia_{uuid.uuid4()}.{ext}"

                        # Ensure directory exists
                        save_dir = BASE_DIR.joinpath("static", "generated")
                        save_dir.mkdir(parents=True, exist_ok=True)

                        filepath = save_dir.joinpath(filename)

                        # Decode and save
                        img_data = base64.b64decode(blob)
                        with open(filepath, "wb") as f:
                            f.write(img_data)

                        content_parts.append(f"Image generated and saved to: {filepath}")
                        self.logger.info(f"Saved generated image to {filepath}")
                        continue  # Skip text extraction for this item
                    except Exception as e:
                        self.logger.error(f"Failed to save generated image: {e}")
                        content_parts.append(f"Error saving image: {str(e)}")

                if hasattr(item, "text"):
                    content_parts.append(item.text)
                elif isinstance(item, dict):
                    content_parts.append(item.get("text", str(item)))
                else:
                    content_parts.append(str(item))
            return "\n".join(content_parts) if content_parts else str(result)
        return str(result)

    def get_tool_schema(self) -> Dict[str, Any]:
        """
        Override to return the MCP tool schema directly.
        MCP provides the full schema in inputSchema, which corresponds to the 'parameters' field.
        """
        return {"name": self.name, "description": self.description, "parameters": self.input_schema}


class MCPClient:
    """Complete MCP client with stdio and HTTP transport support."""

    def __init__(self, config: MCPServerConfig, tool_name_prefix: Optional[str] = None):
        self.tool_name_prefix = tool_name_prefix or config.tool_name_prefix or f"mcp_{config.name}"
        self.config = config
        self.logger = logging.getLogger(f"MCPClient.{config.name}")
        self._session = None
        self._connected = False
        self._available_tools = []

    @property
    def is_connected(self) -> bool:
        """Whether the client holds a live session; ``disconnect`` clears it."""
        return self._connected

    def _detect_transport(self) -> str:
        """Auto-detect transport type."""
        if self.config.transport != "auto":
            return self.config.transport

        if self.config.socket_path:
            return "unix"
        if self.config.url:
            # Check if URL looks like SSE endpoint
            if "events" in self.config.url or "sse" in self.config.url:
                return "sse"
            else:
                return "http"
        elif self.config.command:
            return "stdio"
        else:
            raise ValueError("Cannot auto-detect transport. " "Please specify socket_path, url, or command.")

    async def connect(self):
        """Connect to MCP server using appropriate transport."""
        if self._connected:
            return

        transport = self._detect_transport()

        try:
            if transport in _TRANSPORT_SESSIONS:
                self._session = _transport_session_cls(transport)(self.config, self.logger)
            elif transport == "quic":
                quic_session_cls = quic_attr("QuicMCPSession")
                self._session = quic_session_cls(self.config, self.logger)
            else:
                raise ValueError(f"Unsupported transport: {transport}")

            await self._session.connect()
            self._available_tools = await self._session.list_tools()
            self._connected = True

            self.logger.info(
                f"Connected to MCP server {self.config.name} "
                f"via {transport} with {len(self._available_tools)} tools"
            )

        except (Exception, asyncio.CancelledError) as e:
            # The remote error text may carry credentials: log the type only.
            self.logger.error("Failed to connect to MCP server %s: %s", self.config.name, type(e).__name__)
            await self._close_failed_session()
            raise

    async def _close_failed_session(self) -> None:
        """Close a session that never reached the connected state, without masking the original error."""
        session, self._session = self._session, None
        self._available_tools = []
        if session is None:
            return
        try:
            await session.disconnect()
        except Exception as e:  # noqa: BLE001 - the connection error is the one to propagate
            self.logger.debug("Error closing MCP server %s: %s", self.config.name, type(e).__name__)

    async def _call_session(self, tool_name: str, arguments: Dict[str, Any], headers: Optional[Dict[str, str]]) -> Any:
        """Dispatch one call; delegated mode requires and forwards per-call headers (http only)."""
        if not _is_delegated(self.config):
            return await self._session.call_tool(tool_name, arguments)
        if self._detect_transport() != "http":
            raise MCPConnectionError("delegated MCP auth requires the http transport")
        if not headers or "Authorization" not in headers:
            raise AuthorizationRequired(
                tool_name=tool_name,
                message=f"No delegated credential available for MCP server {self.config.name!r}",
                provider=self.config.credential_provider or "unknown",
            )
        return await self._session.call_tool(tool_name, arguments, headers=dict(headers))

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any], headers: Optional[Dict[str, str]] = None):
        """Call an MCP tool.

        Rate-limit responses (``-32429``) are retried with the server-suggested
        ``retryAfter`` delay (or an exponential fallback), up to
        ``rate_limit_max_retries``. A suggested wait longer than
        ``rate_limit_max_wait`` fails fast instead of blocking the agent loop —
        the error is surfaced so the caller can move on rather than hammering a
        throttled server.
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")

        max_retries = getattr(self.config, "rate_limit_max_retries", 2)
        max_wait = getattr(self.config, "rate_limit_max_wait", 60.0)
        base_delay = getattr(self.config, "rate_limit_base_delay", 1.0)

        attempt = 0
        while True:
            try:
                return await self._call_session(tool_name, arguments, headers)
            except MCPRateLimitError as exc:
                delay = exc.retry_after if exc.retry_after is not None else base_delay * (2**attempt)
                if attempt >= max_retries or delay > max_wait:
                    self.logger.warning(
                        "Rate limit on tool '%s'; not retrying " "(attempt %d/%d, suggested wait %.1fs, cap %.1fs): %s",
                        tool_name,
                        attempt + 1,
                        max_retries + 1,
                        delay,
                        max_wait,
                        exc,
                    )
                    raise
                self.logger.info(
                    "Rate limited on tool '%s'; backing off %.1fs before retry %d/%d",
                    tool_name,
                    delay,
                    attempt + 1,
                    max_retries,
                )
                await asyncio.sleep(delay)
                attempt += 1

    async def get_available_tools(self) -> List[Dict[str, Any]]:
        """Get raw available tools from server."""
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")

        tools = []
        for tool in self._available_tools:
            tool_dict = {
                "name": getattr(tool, "name", "unknown"),
                "description": getattr(tool, "description", ""),
                "inputSchema": getattr(tool, "inputSchema", {}),
            }
            tools.append(tool_dict)
        return tools

    def get_tools_for_context(self, context: Optional["ReadonlyContext"] = None) -> List[Dict[str, Any]]:
        """Get tools, filtered by context.

        If a context is provided, tools will be filtered based on the
        context's scopes and roles. Tools may specify required scopes
        in their metadata.

        Args:
            context: Optional ReadonlyContext for filtering

        Returns:
            List of tool dictionaries accessible to the context

        Example:
            >>> from parrot.mcp.context import ReadonlyContext
            >>> ctx = ReadonlyContext(
            ...     agent_id="my-agent",
            ...     scopes=["read:data", "write:data"]
            ... )
            >>> tools = client.get_tools_for_context(ctx)
        """
        all_tools = self.get_available_tools()

        if not context:
            return all_tools

        return [t for t in all_tools if self._can_access(t, context)]

    async def get_tools(self, context: Optional["ReadonlyContext"] = None) -> List[MCPToolProxy]:
        """Get tools filtered by configuration and context.

        Filtering precedence:
        1. tool_filter (new dynamic filtering) - highest priority
        2. allowed_tools / blocked_tools (legacy) - fallback
        3. No filter - all tools

        Args:
            context: Optional ReadonlyContext for context-aware decisions

        Returns:
            List of MCPToolProxy objects that are available

        Example:
            >>> # Get all tools
            >>> tools = await client.get_tools()
            >>>
            >>> # Get tools filtered by context
            >>> ctx = ReadonlyContext(user_id="user123", roles=["admin"])
            >>> admin_tools = await client.get_tools(context=ctx)
        """
        available = await self.get_available_tools()

        # Apply tool_filter if configured
        if self.config.tool_filter:
            available = self._filter_tools(available, context)
        # Fallback to legacy allowed_tools/blocked_tools
        elif self.config.allowed_tools or self.config.blocked_tools:
            available = self._filter_tools_legacy(available)

        return available

    def _filter_tools(
        self, tools: List[Dict[str, Any]], context: Optional["ReadonlyContext"] = None
    ) -> List[Dict[str, Any]]:
        """Apply dynamic tool_filter predicate.

        Args:
            tools: List of tool definitions from server
            context: Optional execution context

        Returns:
            Filtered tool definitions
        """
        if isinstance(self.config.tool_filter, list):
            # Simple allowlist of tool names
            tool_names = self.config.tool_filter
            return [t for t in tools if t["name"] in tool_names]

        elif callable(self.config.tool_filter):
            # Dynamic predicate function
            # Create temporary MCPToolProxy objects for filtering
            filtered = []
            for tool_dict in tools:
                # Create a minimal tool object for the predicate
                tool = self._create_temp_tool_for_filtering(tool_dict)

                # Call predicate with tool and context
                if self.config.tool_filter(tool, context):
                    filtered.append(tool_dict)

            return filtered

        return tools

    def _filter_tools_legacy(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Apply legacy allowed_tools/blocked_tools filtering.

        Args:
            tools: List of tool definitions

        Returns:
            Filtered tool definitions
        """
        tool_names = [t["name"] for t in tools]

        # Apply allowed_tools filter
        if self.config.allowed_tools:
            tool_names = [n for n in tool_names if n in self.config.allowed_tools]

        # Apply blocked_tools filter
        if self.config.blocked_tools:
            tool_names = [n for n in tool_names if n not in self.config.blocked_tools]

        return [t for t in tools if t["name"] in tool_names]

    def _create_temp_tool_for_filtering(self, tool_dict: Dict[str, Any]) -> MCPToolProxy:
        """Create temporary MCPToolProxy for predicate evaluation.

        This creates a minimal tool object just for the predicate to examine.
        """
        return MCPToolProxy(mcp_tool_def=tool_dict, mcp_client=self, server_name=self.config.name)

    def _is_tool_selected(self, tool: MCPToolProxy, context: Optional["ReadonlyContext"] = None) -> bool:
        """Check if a tool should be available.

        This is a helper for use in MCPToolManager.

        Args:
            tool: MCPToolProxy to evaluate
            context: Optional ReadonlyContext

        Returns:
            True if tool should be available
        """
        # If tool_filter is configured, use it
        if self.config.tool_filter:
            if isinstance(self.config.tool_filter, list):
                return tool.mcp_tool_def["name"] in self.config.tool_filter
            elif callable(self.config.tool_filter):
                return self.config.tool_filter(tool, context)

        # Fallback to legacy filters
        if self.config.allowed_tools and tool.mcp_tool_def["name"] not in self.config.allowed_tools:
            return False

        if self.config.blocked_tools and tool.mcp_tool_def["name"] in self.config.blocked_tools:
            return False

        return True

    def _can_access(self, tool: Dict[str, Any], context: "ReadonlyContext") -> bool:
        """Check if context has access to tool based on scopes/roles.

        Tool metadata may include:
        - requiredScopes: List of scopes, any of which grants access
        - requiredRoles: List of roles, any of which grants access

        If neither is specified, the tool is accessible to all.

        Args:
            tool: Tool dictionary with name, description, inputSchema
            context: ReadonlyContext with user scopes and roles

        Returns:
            True if the context has access to the tool
        """
        # Check tool metadata for required scopes
        input_schema = tool.get("inputSchema", {})
        metadata = input_schema.get("metadata", {})

        required_scopes = metadata.get("requiredScopes", [])
        required_roles = metadata.get("requiredRoles", [])

        # If no requirements specified, allow access
        if not required_scopes and not required_roles:
            return True

        # Check if context has any required scope
        if required_scopes and any(scope in context.scopes for scope in required_scopes):
            return True

        # Check if context has any required role
        if required_roles and any(role in context.roles for role in required_roles):
            return True

        # No matching permissions
        self.logger.debug(
            f"Tool '{tool.get('name')}' not accessible to context "
            f"(required scopes: {required_scopes}, roles: {required_roles})"
        )
        return False

    async def disconnect(self):
        """Disconnect from MCP server."""
        if not self._connected:
            return

        self._connected = False

        if self._session:
            await self._session.disconnect()
            self._session = None

        self._available_tools = []
        self.logger.info(f"Disconnected from {self.config.name}")

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.disconnect()


# Convenience functions for different server types
def create_local_mcp_server(
    name: str, script_path: Union[str, Path], interpreter: str = "python", **kwargs
) -> MCPServerConfig:
    """Create configuration for local stdio MCP server."""
    script_path = Path(script_path)
    if not script_path.exists():
        raise FileNotFoundError(f"MCP server script not found: {script_path}")

    return MCPServerConfig(name=name, command=interpreter, args=[str(script_path)], transport="stdio", **kwargs)


def create_http_mcp_server(
    name: str,
    url: str,
    auth_type: Optional[str] = None,
    auth_config: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    **kwargs,
) -> MCPServerConfig:
    """Create configuration for HTTP MCP server."""
    return MCPServerConfig(
        name=name,
        url=url,
        transport="http",
        auth_type=auth_type,
        auth_config=auth_config or {},
        headers=headers or {},
        **kwargs,
    )


def create_oauth_mcp_server(
    *,
    name: str,
    url: str,
    user_id: Optional[str] = None,
    oauth2: Optional[MCPOAuth2Config] = None,
    credential_provider: Optional[str] = None,
    # Legacy backward-compat params — used when oauth2 is None:
    client_id: Optional[str] = None,
    auth_url: Optional[str] = None,
    token_url: Optional[str] = None,
    scopes: Optional[list] = None,
    client_secret: Optional[str] = None,
    headers: Optional[dict] = None,
    **kwargs,
) -> MCPServerConfig:
    """Create an MCP server configuration with OAuth2 authorization code flow.

    Accepts either a ready-built :class:`~parrot.mcp.oauth2_config.MCPOAuth2Config`
    or individual legacy parameters for backward compatibility.

    Args:
        name: Server name / registry key.
        url: MCP server base URL.
        user_id: Optional user identifier. ``None`` selects delegated mode: the
            per-call broker credential is injected and ``credential_provider`` is required.
        credential_provider: Broker provider for delegated mode.
        oauth2: Pre-built OAuth2 configuration.  When ``None``, a config is
            constructed from the legacy ``client_id`` / ``auth_url`` / etc. params.
        client_id: OAuth2 client ID (used when ``oauth2`` is ``None``).
        auth_url: Authorization endpoint (used when ``oauth2`` is ``None``).
        token_url: Token endpoint (used when ``oauth2`` is ``None``).
        scopes: OAuth2 scopes (used when ``oauth2`` is ``None``).
        client_secret: OAuth2 client secret (used when ``oauth2`` is ``None``).
        headers: Extra HTTP headers for every MCP request.
        **kwargs: Additional :class:`~parrot.mcp.client.MCPClientConfig` fields.

    Returns:
        :class:`~parrot.mcp.client.MCPClientConfig` ready for use with
        :class:`~parrot.mcp.transports.http.HttpMCPSession`.
    """
    if user_id is None and not credential_provider:
        raise ValueError("delegated MCP server requires credential_provider")
    if oauth2 is None:
        oauth2 = MCPOAuth2Config(
            client_id=client_id,
            client_secret=client_secret,
            auth_url=auth_url or "",
            token_url=token_url or "",
            scopes=scopes or [],
        )

    cfg = MCPServerConfig(
        name=name,
        transport="http",
        url=url,
        headers=headers or {"Content-Type": "application/json"},
        auth_type="oauth2",
        oauth2=oauth2,
        **kwargs,
    )
    if user_id is None:
        cfg.inject_broker_credential = True
        cfg.credential_provider = credential_provider
    # Register the provider so it can be discovered (local import avoids circular dep)
    from parrot.auth.oauth2.mcp_provider import register_mcp_oauth2_provider  # noqa: PLC0415

    register_mcp_oauth2_provider(server_name=name, config=oauth2)
    return cfg


# ---------------------------------------------------------------------------
# NetSuite MCP server factory
# ---------------------------------------------------------------------------

NETSUITE_MCP_URL = (
    "https://{account_id}.suitetalk.api.netsuite.com" "/services/mcp/v1/suiteapp/com.netsuite.mcpstandardtools"
)
NETSUITE_AUTH_URL = "https://{account_id}.app.netsuite.com/app/login/oauth2/authorize.nl"
NETSUITE_TOKEN_URL = "https://{account_id}.suitetalk.api.netsuite.com" "/services/rest/auth/oauth2/v1/token"
NETSUITE_SCOPES = ["mcp"]


def create_netsuite_mcp_server(
    *,
    account_id: str,
    client_id: str,
    user_id: Optional[str] = None,
    name: str = "netsuite",
    headers: Optional[Dict[str, Any]] = None,
    credential_provider: Optional[str] = None,
) -> MCPServerConfig:
    """Create a NetSuite MCP server configuration using OAuth2 Authorization Code + PKCE.

    Constructs NetSuite-specific auth/token URLs from the given ``account_id``
    and uses the NetSuite preset from :mod:`parrot.mcp.oauth2_config` for the
    full OAuth2 flow.  Scope is fixed to ``["mcp"]`` as required by the
    NetSuite AI Connector.

    Args:
        account_id: NetSuite account ID (e.g. ``"4984231"``).
        client_id: OAuth2 client ID from the NetSuite integration record.
        user_id: Caller's user identifier used to scope token storage.
        name: Server name used as the registry key (default ``"netsuite"``).
            Override when connecting two NetSuite accounts simultaneously
            (e.g. ``"netsuite-sandbox"``).
        headers: Extra HTTP headers to include with every MCP request.

    Returns:
        :class:`~parrot.mcp.client.MCPClientConfig` configured for NetSuite.

    Example:
        >>> from parrot.mcp.integration import create_netsuite_mcp_server
        >>> cfg = create_netsuite_mcp_server(
        ...     account_id="4984231",
        ...     client_id="my-client-id",
        ...     user_id="user@co.com",
        ... )
    """
    if user_id is None and not credential_provider:
        raise ValueError("delegated MCP server requires credential_provider")
    url = NETSUITE_MCP_URL.format(account_id=account_id)
    auth_url = NETSUITE_AUTH_URL.format(account_id=account_id)
    token_url = NETSUITE_TOKEN_URL.format(account_id=account_id)

    # Build OAuth2 config from the NetSuite preset, overriding account-specific URLs
    preset = get_mcp_oauth2_preset("netsuite")
    if preset is not None:
        oauth2 = MCPOAuth2Config(
            client_id=client_id,
            auth_url=auth_url,
            token_url=token_url,
            scopes=preset.scopes,
            grant_type=preset.grant_type,
        )
    else:
        oauth2 = MCPOAuth2Config(
            client_id=client_id,
            auth_url=auth_url,
            token_url=token_url,
            scopes=NETSUITE_SCOPES,
        )

    cfg = MCPServerConfig(
        name=name,
        transport="http",
        url=url,
        headers=headers or {"Content-Type": "application/json"},
        auth_type="oauth2",
        oauth2=oauth2,
    )
    if user_id is None:
        cfg.inject_broker_credential = True
        cfg.credential_provider = credential_provider
    # Register the provider so it can be discovered (local import avoids circular dep)
    from parrot.auth.oauth2.mcp_provider import register_mcp_oauth2_provider  # noqa: PLC0415

    register_mcp_oauth2_provider(server_name=name, config=oauth2)
    return cfg


def create_netsuite_m2m_mcp_server(
    *,
    account_id: str,
    client_id: str,
    certificate_id: str,
    private_key_path: str,
    name: str = "netsuite",
    token_store: Optional[TokenStore] = None,
    headers: Optional[Dict[str, Any]] = None,
) -> MCPServerConfig:
    """Create a NetSuite MCP server using OAuth2 Client Credentials (M2M) with certificate.

    This is the machine-to-machine variant — no browser login required.
    Authentication uses a JWT ``client_assertion`` signed with the private key
    whose matching X.509 certificate was uploaded to the NetSuite Integration Record.

    Args:
        account_id: NetSuite account ID (e.g. ``"4984231"``).
        client_id: OAuth2 client ID from the NetSuite integration record.
        certificate_id: Certificate ID shown in NetSuite after uploading the
            public certificate (Mapping Key field).
        private_key_path: Path to a PEM-encoded RSA private key file.
        name: Server name (default ``"netsuite"``).
        token_store: Optional :class:`~parrot.mcp.oauth.TokenStore`.
        headers: Extra HTTP headers.

    Returns:
        :class:`MCPServerConfig` configured for NetSuite M2M.

    Example:
        >>> cfg = create_netsuite_m2m_mcp_server(
        ...     account_id="4984231",
        ...     client_id="abc...",
        ...     certificate_id="XYZ123",
        ...     private_key_path="/path/to/private.pem",
        ... )
    """
    from .oauth import NetSuiteM2MAuth

    url = NETSUITE_MCP_URL.format(account_id=account_id)
    token_url = NETSUITE_TOKEN_URL.format(account_id=account_id)

    m2m = NetSuiteM2MAuth(
        client_id=client_id,
        certificate_id=certificate_id,
        private_key_path=private_key_path,
        account_id=account_id,
        token_url=token_url,
        scopes=NETSUITE_SCOPES,
        token_store=token_store,
    )

    cfg = MCPServerConfig(
        name=name,
        transport="http",
        url=url,
        headers=headers or {"Content-Type": "application/json"},
        auth_type="oauth",
        auth_config={
            "grant_type": "client_credentials",
            "token_url": token_url,
            "scopes": NETSUITE_SCOPES,
            "client_id": client_id,
            "certificate_id": certificate_id,
        },
        token_supplier=m2m.token_supplier,
    )
    cfg._ensure_oauth_token = m2m.ensure_token
    return cfg


def create_unix_mcp_server(name: str, socket_path: str, **kwargs) -> MCPServerConfig:
    """Create a Unix socket MCP server configuration.

    Args:
        name: Server name
        socket_path: Path to Unix socket
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig configured for Unix socket transport

    Example:
        >>> config = create_unix_mcp_server(
        ...     "workday",
        ...     "/tmp/parrot-mcp-workday.sock"
        ... )
        >>> async with MCPClient(config) as client:
        ...     tools = await client.list_tools()
    """
    return MCPServerConfig(name=name, transport="unix", socket_path=socket_path, **kwargs)


def create_websocket_mcp_server(
    name: str,
    url: str,
    auth_type: Optional[str] = None,
    auth_config: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    **kwargs,
) -> MCPServerConfig:
    """Create a WebSocket MCP server configuration.

    Args:
        name: Server name
        url: WebSocket URL (ws:// or wss://)
        auth_type: Authentication type ("bearer", "api_key", "oauth", or None)
        auth_config: Authentication configuration dict
        headers: Additional HTTP headers for WebSocket upgrade
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig configured for WebSocket transport

    Example:
        >>> config = create_websocket_mcp_server(
        ...     "my-ws-server",
        ...     "ws://localhost:8766/mcp/ws",
        ...     auth_type="bearer",
        ...     auth_config={"token": "my-secret-token"}
        ... )
        >>> async with MCPClient(config) as client:
        ...     tools = await client.list_tools()
    """
    return MCPServerConfig(
        name=name,
        url=url,
        transport="websocket",
        auth_type=auth_type,
        auth_config=auth_config or {},
        headers=headers or {},
        **kwargs,
    )


def create_api_key_mcp_server(
    name: str, url: str, api_key: str, header_name: str = "X-API-Key", use_bearer_prefix: bool = False, **kwargs
) -> MCPServerConfig:
    """Create configuration for API key authenticated MCP server.

    Args:
        name: Unique name for the MCP server
        url: Base URL of the MCP server
        api_key: API key for authentication
        header_name: Header name for the API key (default: "X-API-Key")
        use_bearer_prefix: If True, prepend "Bearer " to the API key value (default: False)
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig instance
    """
    return create_http_mcp_server(
        name=name,
        url=url,
        auth_type="api_key",
        auth_config={"api_key": api_key, "header_name": header_name, "use_bearer_prefix": use_bearer_prefix},
        **kwargs,
    )


def create_fireflies_mcp_server(
    *, api_key: Optional[str] = None, api_base: str = "https://api.fireflies.ai/mcp", **kwargs
) -> MCPServerConfig:
    """Create configuration for Fireflies MCP server using stdio transport.

    Fireflies MCP requires using npx mcp-remote as a command-line proxy.

    The API key is resolved with the following precedence:
      1. Explicit ``api_key`` argument.
      2. ``FIREFLIES_API_KEY`` environment variable (via ``navconfig.config``).
      3. ``ValueError`` if neither is available.

    Args:
        api_key: Fireflies API key (optional; falls back to FIREFLIES_API_KEY env var)
        api_base: Base URL of the Fireflies MCP endpoint
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig instance configured for stdio transport

    Raises:
        ValueError: When no API key is available from argument or environment.
    """
    api_key = api_key or config.get("FIREFLIES_API_KEY")
    if not api_key:
        raise ValueError("FIREFLIES_API_KEY is required")
    return MCPServerConfig(
        name="fireflies",
        command="npx",
        args=["mcp-remote", api_base, "--header", f"Authorization: Bearer {api_key}"],
        transport="stdio",
        **kwargs,
    )


def create_chrome_devtools_mcp_server(
    browser_url: str = "http://127.0.0.1:9222",
    name: str = "chrome-devtools",
    headless: bool = False,
    user_data_dir: Optional[str] = None,
    channel: Optional[str] = None,
    viewport: Optional[str] = None,
    executable_path: Optional[str] = None,
    isolated: bool = False,
    no_usage_statistics: bool = True,
    auto_connect: bool = False,
    **kwargs,
) -> MCPServerConfig:
    """Create configuration for Chrome DevTools MCP server.

    This MCP server connects to a Chrome instance running with known remote debugging port.
    It automatically installs the chrome-devtools-mcp package using npx.

    This factory is a pure config builder: it does **not** start Chrome.
    To start (or reuse) a managed local Chrome behind ``browser_url``, use
    :func:`ensure_chrome_running` or
    ``MCPEnabledMixin.add_chrome_devtools_mcp_server(ensure_running=True)``.

    Args:
        browser_url: URL where Chrome is listening for devtools protocol.
        name: Server name.
        headless: Run Chrome without UI (default: False — visible).
        user_data_dir: Path to Chrome user data directory (profile).
        channel: Chrome channel — "stable", "beta", "dev", "canary".
        viewport: Initial viewport size, e.g. "1280x720".
        executable_path: Path to custom Chrome executable.
        isolated: Use temporary user-data-dir, cleaned up on close.
        no_usage_statistics: Opt out of Google usage statistics.
        auto_connect: Auto-connect to locally running Chrome (144+).
        **kwargs: Additional MCPServerConfig parameters.

    Returns:
        MCPServerConfig configured for Chrome DevTools.
    """
    args = ["-y", "chrome-devtools-mcp@latest", f"--browser-url={browser_url}"]
    if headless:
        args.append("--headless")
    if user_data_dir:
        args.append(f"--user-data-dir={user_data_dir}")
    if channel:
        args.append(f"--channel={channel}")
    if viewport:
        args.append(f"--viewport={viewport}")
    if executable_path:
        args.append(f"--executable-path={executable_path}")
    if isolated:
        args.append("--isolated")
    if no_usage_statistics:
        args.append("--no-usage-statistics")
    if auto_connect:
        args.append("--auto-connect")

    return MCPServerConfig(name=name, command="npx", args=args, transport="stdio", **kwargs)


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "::1")


async def ensure_chrome_running(
    browser_url: str,
    headless: bool = False,
) -> Optional["ChromeManager"]:
    """Start (or reuse) the managed local Chrome behind ``browser_url``.

    Only loopback hosts are managed. For a remote ``browser_url`` the caller
    is expected to run the browser itself and ``None`` is returned without
    touching the registry. Managers are cached per port in
    ``_chrome_managers`` so repeated calls reuse the same process and
    ``MCPEnabledMixin.shutdown()`` can stop it.

    A Chrome that fails to become ready is logged as a warning, not raised:
    the MCP connection that follows will surface the failure.

    Args:
        browser_url: URL where Chrome is (or should be) listening for the
            DevTools protocol, e.g. ``http://127.0.0.1:9222``.
        headless: Launch Chrome without a visible window when it has to be
            started.

    Returns:
        The ``ChromeManager`` for the port, or ``None`` when the host is not
        local.
    """
    port = 9222
    is_local = True
    try:
        parsed = urlparse(browser_url)
        port = parsed.port or 9222
        is_local = (parsed.hostname or "localhost") in _LOCAL_HOSTS
    except Exception:  # noqa: BLE001 - unparseable URL: assume local, as before
        is_local = True

    if not is_local:
        return None

    manager = _chrome_managers.get(port)
    if manager is None:
        from .chrome import ChromeManager  # server-only; see module header

        manager = ChromeManager(port=port)
        _chrome_managers[port] = manager

    if not await manager.start(headless=headless):
        logging.getLogger("MCPEnabledMixin").warning(
            "Chrome on port %s did not become ready; the DevTools MCP " "connection may fail",
            port,
        )
    return manager


def create_obscura_mcp_server(
    *,
    binary_path: Optional[str] = None,
    name: str = "obscura",
    port: int = 9222,
    stealth: bool = False,
    allow_private_network: bool = False,
    env: Optional[Dict[str, str]] = None,
    **kwargs: Any,
) -> MCPServerConfig:
    """Create configuration for the native Obscura MCP server.

    This is Obscura's own ``obscura mcp`` stdio server exposing its
    native browser tool schema — a separate capability from Chrome
    DevTools MCP (:func:`create_chrome_devtools_mcp_server`), which
    remains available and unaffected.

    Unlike Chrome DevTools MCP (which attaches to a *separately*
    launched Chrome via ``--browser-url``), Obscura's native MCP mode is
    self-contained: the ``obscura mcp`` subprocess manages its own
    browser engine directly and is spawned/supervised by the MCP
    transport layer (``StdioMCPSession``) itself. This factory is
    therefore a pure config builder — like
    :func:`create_chrome_devtools_mcp_server`, it does **not** start or
    supervise anything. Process supervision for the separate CDP
    (``obscura serve``) mode used by :class:`PlaywrightDriver` is
    :class:`parrot.mcp.obscura.ObscuraProcessManager`'s job and is
    unrelated to this native MCP configuration.

    Args:
        binary_path: Path to (or ``PATH``-resolvable name of) the
            Obscura binary. Defaults to ``"obscura"`` (resolved via
            ``PATH`` by the stdio transport at connect time).
        name: Server name.
        port: CDP port Obscura's native MCP mode should use internally.
        stealth: Enable Obscura's stealth mode.
        allow_private_network: Enable ``--allow-private-network``. Must
            not be enabled silently in general deployments.
        env: Additional environment variables for the stdio subprocess.
        **kwargs: Additional MCPServerConfig parameters.

    Returns:
        MCPServerConfig configured for the native Obscura MCP server.
    """
    command = binary_path or "obscura"
    args = ["mcp", "--port", str(port)]
    if stealth:
        args.append("--stealth")
    if allow_private_network:
        args.append("--allow-private-network")

    return MCPServerConfig(name=name, command=command, args=args, env=env, transport="stdio", **kwargs)


def create_google_maps_mcp_server(name: str = "google-maps", **kwargs) -> MCPServerConfig:
    """Create configuration for Google Maps MCP server.

    This MCP server connects to Google Maps Platform.
    It automatically installs the @googlemaps/code-assist-mcp package using npx.

    Args:
        name: Server name
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig configured for Google Maps
    """
    return MCPServerConfig(
        name=name, command="npx", args=["-y", "@googlemaps/code-assist-mcp@latest"], transport="stdio", **kwargs
    )


def create_perplexity_mcp_server(
    api_key: str, *, name: str = "perplexity", timeout_ms: int = 600000, **kwargs
) -> MCPServerConfig:
    """Create configuration for Perplexity MCP server.

    The Perplexity MCP server provides 4 tools:
    - perplexity_search: Direct web search via Search API
    - perplexity_ask: Conversational AI with sonar-pro model
    - perplexity_research: Deep research with sonar-deep-research
    - perplexity_reason: Advanced reasoning with sonar-reasoning-pro

    Args:
        api_key: Perplexity API key (get from perplexity.ai/account/api)
        name: Server name for tool prefixing
        timeout_ms: Request timeout (default 600000ms for deep research)
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig configured for Perplexity

    Example:
        >>> config = create_perplexity_mcp_server(
        ...     api_key=os.environ["PERPLEXITY_API_KEY"]
        ... )
        >>> await agent.add_mcp_server(config)
    """
    return MCPServerConfig(
        name=name,
        transport="stdio",
        command="npx",
        args=["-y", "@perplexity-ai/mcp-server"],
        env={
            "PERPLEXITY_API_KEY": api_key or os.environ.get("PERPLEXITY_API_KEY"),
            "PERPLEXITY_TIMEOUT_MS": str(timeout_ms),
        },
        startup_delay=3.0,  # npx needs time to fetch/start
        **kwargs,
    )


def create_quic_mcp_server(
    name: str, host: str, port: int, cert_path: Optional[str] = None, serialization: str = "msgpack", **kwargs
) -> MCPServerConfig:
    """Create configuration for QUIC MCP server.

    Args:
        name: Server name
        host: Server hostname
        port: Server port
        cert_path: Path to TLS certificate (optional for client if trusted)
        serialization: Serialization format ("msgpack" or "json")
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig configured for QUIC transport
    """
    serialization_format = quic_attr("SerializationFormat")
    quic_fmt = serialization_format.MSGPACK
    if serialization.lower() == "json":
        quic_fmt = serialization_format.JSON

    quic_conf = quic_attr("QuicMCPConfig")(
        host=host,
        port=port,
        cert_path=cert_path,
        serialization=quic_fmt,
        # Default efficient settings
        enable_0rtt=True,
        enable_webtransport=True,
    )

    return MCPServerConfig(name=name, transport="quic", quic_config=quic_conf, **kwargs)


def create_alphavantage_mcp_server(
    api_key: Optional[str] = None, name: str = "alphavantage", **kwargs
) -> MCPServerConfig:
    """Create configuration for AlphaVantage MCP server.

    Args:
        api_key: AlphaVantage API key (defaults to ALPHAVANTAGE_API_KEY env var)
        name: Server name
        **kwargs: Additional MCPServerConfig parameters

    Returns:
        MCPServerConfig for AlphaVantage
    """
    api_key = api_key or config.get("ALPHAVANTAGE_API_KEY")
    if not api_key:
        raise ValueError("ALPHAVANTAGE_API_KEY is required")

    url = f"https://mcp.alphavantage.co/mcp?apikey={api_key}"

    # AlphaVantage uses streamable HTTP (not SSE), allow override
    transport = kwargs.pop("transport", "http")

    return MCPServerConfig(name=name, url=url, transport=transport, **kwargs)


# Extension for BaseAgent
class MCPEnabledMixin:
    """Mixin to add complete MCP capabilities to agents."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._mcp_initialized = True

    async def add_mcp_server(self, config: MCPServerConfig) -> List[str]:
        """Add an MCP server with full feature support."""
        return await self.tool_manager.add_mcp_server(config)

    async def add_local_mcp_server(
        self, name: str, script_path: Union[str, Path], interpreter: str = "python", **kwargs
    ) -> List[str]:
        """Add a local stdio MCP server."""
        config = create_local_mcp_server(name, script_path, interpreter, **kwargs)
        return await self.add_mcp_server(config)

    async def add_http_mcp_server(
        self,
        name: str,
        url: str,
        auth_type: Optional[str] = None,
        auth_config: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> List[str]:
        """Add an HTTP MCP server."""
        config = create_http_mcp_server(name, url, auth_type, auth_config, headers, **kwargs)
        return await self.add_mcp_server(config)

    async def add_api_key_mcp_server(
        self, name: str, url: str, api_key: str, header_name: str = "X-API-Key", **kwargs
    ) -> List[str]:
        """Add an MCP server with API key auth."""
        config = create_api_key_mcp_server(name, url, api_key, header_name, **kwargs)
        return await self.add_mcp_server(config)

    async def add_oauth_mcp_server(
        self,
        name: str,
        url: str,
        user_id: Optional[str] = None,
        oauth2: Optional[MCPOAuth2Config] = None,
        credential_provider: Optional[str] = None,
        # Legacy backward-compat params:
        client_id: Optional[str] = None,
        auth_url: Optional[str] = None,
        token_url: Optional[str] = None,
        scopes: Optional[List[str]] = None,
        client_secret: Optional[str] = None,
        **kwargs,
    ) -> List[str]:
        """Add an MCP server with OAuth2 authorization code support.

        Accepts either a ready-built :class:`~parrot.mcp.oauth2_config.MCPOAuth2Config`
        (via the ``oauth2`` parameter) or individual parameters for backward
        compatibility.

        Args:
            name: Server name / registry key.
            url: MCP server base URL.
            user_id: User identifier for token storage scoping.
            oauth2: Pre-built OAuth2 configuration.
            client_id: OAuth2 client ID (legacy).
            auth_url: Authorization endpoint (legacy).
            token_url: Token endpoint (legacy).
            scopes: OAuth2 scopes (legacy).
            client_secret: OAuth2 client secret (legacy).
            **kwargs: Extra :class:`~parrot.mcp.client.MCPClientConfig` fields.

        Returns:
            List of registered MCP tool names.
        """
        config = create_oauth_mcp_server(
            name=name,
            url=url,
            user_id=user_id,
            oauth2=oauth2,
            credential_provider=credential_provider,
            client_id=client_id,
            client_secret=client_secret,
            auth_url=auth_url,
            token_url=token_url,
            scopes=scopes,
            **kwargs,
        )
        return await self.add_mcp_server(config)

    async def add_perplexity_mcp_server(self, api_key: str, name: str = "perplexity", **kwargs) -> List[str]:
        """Add a Perplexity MCP server capability."""
        config = create_perplexity_mcp_server(api_key, name=name, **kwargs)
        return await self.add_mcp_server(config)

    async def add_fireflies_mcp_server(self, api_key: Optional[str] = None, **kwargs) -> List[str]:
        """Add Fireflies.ai MCP server capability.

        The API key is resolved with the following precedence:
          1. Explicit ``api_key`` argument.
          2. ``FIREFLIES_API_KEY`` environment variable (via ``navconfig.config``).
          3. ``ValueError`` if neither is available.

        Args:
            api_key: Fireflies API key (optional; falls back to FIREFLIES_API_KEY env var)
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names

        Example:
            >>> tools = await agent.add_fireflies_mcp_server(
            ...     api_key="your-fireflies-api-key"
            ... )
            >>> # Or rely on FIREFLIES_API_KEY env var:
            >>> tools = await agent.add_fireflies_mcp_server()
        """
        config = create_fireflies_mcp_server(api_key=api_key, **kwargs)
        return await self.add_mcp_server(config)

    async def add_chrome_devtools_mcp_server(
        self,
        browser_url: str = "http://127.0.0.1:9222",
        name: str = "chrome-devtools",
        headless: bool = False,
        user_data_dir: Optional[str] = None,
        channel: Optional[str] = None,
        viewport: Optional[str] = None,
        executable_path: Optional[str] = None,
        isolated: bool = False,
        no_usage_statistics: bool = True,
        auto_connect: bool = False,
        ensure_running: bool = True,
        **kwargs,
    ) -> List[str]:
        """Add Chrome DevTools MCP server capability.

        Args:
            browser_url: URL where Chrome is listening for devtools protocol.
            name: Server name.
            headless: Run Chrome without UI.
            user_data_dir: Path to Chrome profile directory.
            channel: Chrome channel (stable/beta/dev/canary).
            viewport: Initial viewport size, e.g. "1280x720".
            executable_path: Path to custom Chrome executable.
            isolated: Use temporary profile.
            no_usage_statistics: Opt out of Google telemetry.
            auto_connect: Auto-connect to local Chrome (144+).
            ensure_running: Start (or reuse) a managed local Chrome behind
                ``browser_url`` before connecting, via
                :func:`ensure_chrome_running`. Only applies to loopback
                hosts and is skipped when ``auto_connect`` is set. Pass
                ``False`` when the browser is managed externally.
            **kwargs: Additional MCPServerConfig parameters.

        Returns:
            List of registered tool names.
        """
        if ensure_running and not auto_connect:
            await ensure_chrome_running(browser_url, headless=headless)
        config = create_chrome_devtools_mcp_server(
            browser_url=browser_url,
            name=name,
            headless=headless,
            user_data_dir=user_data_dir,
            channel=channel,
            viewport=viewport,
            executable_path=executable_path,
            isolated=isolated,
            no_usage_statistics=no_usage_statistics,
            auto_connect=auto_connect,
            **kwargs,
        )
        return await self.add_mcp_server(config)

    async def add_obscura_mcp_server(
        self,
        binary_path: Optional[str] = None,
        name: str = "obscura",
        port: int = 9222,
        stealth: bool = False,
        allow_private_network: bool = False,
        env: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> List[str]:
        """Add the native Obscura MCP server capability.

        Registers Obscura's own ``obscura mcp`` stdio tool schema — a
        separate capability from Chrome DevTools MCP
        (:meth:`add_chrome_devtools_mcp_server`), which remains available
        and unaffected.

        Args:
            binary_path: Path to (or ``PATH``-resolvable name of) the
                Obscura binary.
            name: Server name.
            port: CDP port Obscura's native MCP mode should use internally.
            stealth: Enable Obscura's stealth mode.
            allow_private_network: Enable ``--allow-private-network``.
            env: Additional environment variables for the stdio subprocess.
            **kwargs: Additional MCPServerConfig parameters.

        Returns:
            List of registered tool names.
        """
        config = create_obscura_mcp_server(
            binary_path=binary_path,
            name=name,
            port=port,
            stealth=stealth,
            allow_private_network=allow_private_network,
            env=env,
            **kwargs,
        )
        return await self.add_mcp_server(config)

    async def add_google_maps_mcp_server(self, name: str = "google-maps", **kwargs) -> List[str]:
        """Add Google Maps MCP server capability.

        Args:
            name: Server name
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names
        """
        config = create_google_maps_mcp_server(name=name, **kwargs)
        return await self.add_mcp_server(config)

    async def add_quic_mcp_server(
        self, name: str, host: str, port: int, cert_path: Optional[str] = None, **kwargs
    ) -> List[str]:
        """Add a QUIC/HTTP3 MCP server connection."""
        config = create_quic_mcp_server(name, host, port, cert_path, **kwargs)
        return await self.add_mcp_server(config)

    async def add_websocket_mcp_server(
        self,
        name: str,
        url: str,
        auth_type: Optional[str] = None,
        auth_config: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ) -> List[str]:
        """Add a WebSocket MCP server connection.

        Args:
            name: Server name
            url: WebSocket URL (ws:// or wss://)
            auth_type: Authentication type ("bearer", "api_key", "oauth")
            auth_config: Authentication configuration
            headers: Additional headers for WebSocket upgrade
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names

        Example:
            >>> await agent.add_websocket_mcp_server(
            ...     "my-ws-server",
            ...     "ws://localhost:8766/mcp/ws",
            ...     auth_type="bearer",
            ...     auth_config={"token": "my-token"}
            ... )
        """
        config = create_websocket_mcp_server(name, url, auth_type, auth_config, headers, **kwargs)
        return await self.add_mcp_server(config)

    async def remove_mcp_server(self, server_name: str):
        await self.tool_manager.remove_mcp_server(server_name)

    async def reconfigure_mcp_server(self, config: MCPServerConfig) -> List[str]:
        """Reconfigure an existing MCP server with new configuration.

        Args:
            config: New MCPServerConfig with updated parameters

        Returns:
            List of registered tool names
        """
        return await self.tool_manager.reconfigure_mcp_server(config)

    async def reconfigure_fireflies_mcp_server(self, api_key: str, **kwargs) -> List[str]:
        """Reconfigure Fireflies MCP server with a new API key.

        This is useful in multi-user scenarios where each user provides their own
        Fireflies API key. The method will disconnect the existing connection and
        reconnect with the new credentials.

        Args:
            api_key: New Fireflies API key
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names

        Example:
            >>> # Initial setup with user 1's API key
            >>> await agent.add_fireflies_mcp_server(api_key="user1-api-key")

            >>> # Later, reconfigure with user 2's API key
            >>> await agent.reconfigure_fireflies_mcp_server(api_key="user2-api-key")
        """
        config = create_fireflies_mcp_server(api_key=api_key, **kwargs)
        return await self.reconfigure_mcp_server(config)

    async def reconfigure_perplexity_mcp_server(self, api_key: str, name: str = "perplexity", **kwargs) -> List[str]:
        """Reconfigure Perplexity MCP server with a new API key.

        Useful for updating the API key without restarting the agent.

        Args:
            api_key: New Perplexity API key
            name: Server name (default: "perplexity")
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names
        """
        config = create_perplexity_mcp_server(api_key, name=name, **kwargs)
        return await self.reconfigure_mcp_server(config)

    def list_mcp_servers(self) -> List[str]:
        return self.tool_manager.list_mcp_servers()

    def get_openai_mcp_tools(self, server_names: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Get OpenAI-compatible MCP definitions for registered servers.

        Args:
            server_names: Optional list of server names to filter by

        Returns:
            List of tool definitions in valid OpenAI MCP format
        """
        return self.tool_manager.get_openai_mcp_definitions(server_names)

    async def add_alphavantage_mcp_server(
        self, api_key: Optional[str] = None, name: str = "alphavantage", **kwargs
    ) -> List[str]:
        """Add AlphaVantage MCP server capability.

        Args:
            api_key: AlphaVantage API key
            name: Server name (default: "alphavantage")
            **kwargs: Additional MCPServerConfig parameters

        Returns:
            List of registered tool names
        """
        config = create_alphavantage_mcp_server(api_key, name=name, **kwargs)
        return await self.add_mcp_server(config)

    async def add_netsuite_mcp_server(
        self,
        account_id: str,
        client_id: str,
        user_id: Optional[str] = None,
        credential_provider: Optional[str] = None,
        **kwargs,
    ) -> List[str]:
        """Add NetSuite MCP server capability via OAuth2 Authorization Code + PKCE.

        Constructs the NetSuite MCP configuration from the given credentials and
        registers it with this agent. Scope is fixed to ``["mcp"]``.

        Args:
            account_id: NetSuite account ID (e.g. ``"4984231"``).
            client_id: OAuth2 client ID from the NetSuite integration record.
            user_id: Caller's user identifier for token storage scoping.
            **kwargs: Additional keyword arguments forwarded to
                :func:`create_netsuite_mcp_server` (e.g. ``token_store``,
                ``redirect_host``, ``redirect_port``).

        Returns:
            List of registered tool names from the NetSuite MCP server.

        Example:
            >>> tools = await agent.add_netsuite_mcp_server(
            ...     account_id="4984231",
            ...     client_id="my-client-id",
            ...     user_id="user@co.com",
            ... )
        """
        config = create_netsuite_mcp_server(
            account_id=account_id,
            client_id=client_id,
            user_id=user_id,
            credential_provider=credential_provider,
            **kwargs,
        )
        return await self.add_mcp_server(config)

    async def add_netsuite_m2m_mcp_server(
        self,
        account_id: str,
        client_id: str,
        certificate_id: str,
        private_key_path: str,
        **kwargs,
    ) -> List[str]:
        """Add NetSuite MCP server via OAuth2 Client Credentials (M2M) with certificate.

        No browser login is needed — the agent authenticates using a JWT
        signed with the provided private key.

        Args:
            account_id: NetSuite account ID (e.g. ``"4984231"``).
            client_id: OAuth2 client ID from the NetSuite integration record.
            certificate_id: Mapping Key from the uploaded certificate in NetSuite.
            private_key_path: Path to a PEM-encoded RSA private key file.
            **kwargs: Forwarded to :func:`create_netsuite_m2m_mcp_server`.

        Returns:
            List of registered tool names.

        Example:
            >>> tools = await agent.add_netsuite_m2m_mcp_server(
            ...     account_id="4984231",
            ...     client_id="abc...",
            ...     certificate_id="XYZ123",
            ...     private_key_path="/path/to/private.pem",
            ... )
        """
        cfg = create_netsuite_m2m_mcp_server(
            account_id=account_id,
            client_id=client_id,
            certificate_id=certificate_id,
            private_key_path=private_key_path,
            **kwargs,
        )
        if hasattr(cfg, "_ensure_oauth_token"):
            await cfg._ensure_oauth_token()
        return await self.add_mcp_server(cfg)

    async def add_genmedia_mcp_servers(self, **kwargs) -> Dict[str, List[str]]:
        """
        Add all Google GenMedia MCP servers.

        Available servers:
        - mcp-avtool-go
        - mcp-chirp3-go
        - mcp-gemini-go
        - mcp-imagen-go
        - mcp-lyria-go
        - mcp-veo-go
        """
        project_id = config.get("PROJECT_ID")
        location = config.get("LOCATION", "us-central1")

        if not project_id:
            self.logger.warning("PROJECT_ID not found in config. GenMedia servers might fail.")

        servers = ["mcp-avtool-go", "mcp-chirp3-go", "mcp-gemini-go", "mcp-imagen-go", "mcp-lyria-go", "mcp-veo-go"]

        results = {}

        for server_bin in servers:
            try:
                # Remove 'mcp-' prefix and '-go' suffix for the name if desired,
                # or just use the binary name. Let's use a cleaner name.
                name = server_bin.replace("mcp-", "").replace("-go", "")

                server_config = MCPServerConfig(
                    name=name,
                    command=server_bin,  # Binary name in PATH
                    args=[],
                    transport="stdio",
                    env={
                        "MCP_SERVER_REQUEST_TIMEOUT": "55000",
                        "PROJECT_ID": project_id,  # Will be filtered if None by StdioMCPSession
                        "LOCATION": location,
                    },
                )

                tools = await self.add_mcp_server(server_config)
                results[name] = tools
            except Exception as e:
                self.logger.error("Failed to add GenMedia server %s: %s", server_bin, type(e).__name__)
                results[name] = []

        return results

    async def setup_mcp_servers(self, configurations: List[MCPServerConfig]) -> None:
        """
        Setup multiple MCP servers during initialization.

        This is useful for configuring an agent with multiple MCP servers
        at once, typically during agent creation or from configuration files.

        Args:
            configurations: List of MCPServerConfig objects
        """
        for server_config in configurations:
            try:
                tools = await self.add_mcp_server(server_config)
                # Check for logger, fallback to print if not available
                if hasattr(self, "logger"):
                    self.logger.info(f"Added MCP server '{server_config.name}' with tools: {tools}")
            except Exception as e:
                if hasattr(self, "logger"):
                    self.logger.error("Failed to add MCP server '%s': %s", server_config.name, type(e).__name__)

    async def shutdown(self, **kwargs):
        if hasattr(self, "tool_manager") and hasattr(self.tool_manager, "disconnect_all_mcp"):
            await self.tool_manager.disconnect_all_mcp()

        # Stop any Chrome instances we started
        for port, manager in list(_chrome_managers.items()):
            try:
                await manager.stop()
            except Exception as e:
                logging.getLogger("MCPEnabledMixin").warning(f"Failed to stop Chrome on port {port}: {e}")
        _chrome_managers.clear()

        if hasattr(super(), "shutdown"):
            await super().shutdown(**kwargs)


# ---------------------------------------------------------------------------
# MCP HTTP handshake validator (FEAT-149)
# ---------------------------------------------------------------------------


class MCPValidationError(Exception):
    """Raised when an MCP HTTP server fails the handshake validation check.

    Attributes:
        message: Human-readable description of the failure.
    """


async def validate_mcp_http(config: "MCPServerConfig") -> None:
    """Validate that an MCP HTTP server is reachable and lists its tools.

    Connects to the MCP server described by *config*, retrieves the tool
    listing once, then disconnects.  On any failure the client is always
    disconnected before the exception propagates.

    Args:
        config: An :class:`MCPServerConfig` (``MCPClientConfig``) instance
            describing the target MCP HTTP server (URL, auth, etc.).

    Raises:
        MCPValidationError: When the server is unreachable, times out, or
            returns an unexpected tool-listing response.
    """
    client = MCPClient(config)
    try:
        await client.connect()
        tools = await client.get_available_tools()
        if not isinstance(tools, list):
            raise MCPValidationError(
                f"MCP handshake failed for {getattr(config, 'url', config)!r}: "
                "unexpected tool listing response (expected list)"
            )
    except MCPValidationError:
        raise
    except Exception as exc:
        raise MCPValidationError(f"MCP handshake failed for {getattr(config, 'url', config)!r}: {exc}") from exc
    finally:
        with contextlib.suppress(Exception):
            await client.disconnect()


# Backwards compatibility: these QUIC symbols used to be re-exported from this
# module. Resolve them on attribute access so the import above can stay lazy.
_QUIC_REEXPORTS = ("QuicMCPSession", "QuicMCPConfig", "SerializationFormat")


def __getattr__(name: str):
    """Resolve the lazily re-exported QUIC symbols and ``ChromeManager`` (PEP 562)."""
    if name in _QUIC_REEXPORTS:
        return quic_attr(name)
    if name == "ChromeManager":
        # server-only; see module header — imported on access, never at load.
        from .chrome import ChromeManager

        return ChromeManager
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
