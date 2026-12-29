"""`AgentMCPMount` — per-agent Streamable HTTP endpoints (FEAT-477, Module 2).

Builds one :class:`~parrot.mcp.transports.streamable_http.StreamableHttpMCPServer`
per exposed agent at ``{base_path}/{agent_name}``, mirroring the mount pattern
``A2AServer.setup()`` already proves (``a2a/server.py:231``). Each per-agent
server is registered with that agent's exposure set (FEAT-477 TASK-2600) plus
its own ``tool_manager`` tools, minus internal plumbing.

Optionally publishes an aggregate ``/mcp`` endpoint (spec §2 Overview #2)
exposing every agent's tools as ``{agent}__{tool}``. Both name forms resolve
to the same canonical PBAC resource, ``mcp:agent:{name}:tool:{tool}`` — the
aggregate is naming sugar, never its own authorization path. This is
enforced, not just documented: ``_AggregateMCPServer`` runs through the
same ``_guard()``/``PBACGuard`` gate as every per-agent
``_AgentBoundMCPServer`` (see "Identity + PBAC wiring" below) — an
aggregate name never bypasses the per-agent decision.

**OQ5 — agent reload.** Agents are held **by name only** and resolved through
``BotManager.get_bots()`` on every ``tools/list``/``tools/call``. When
``BotManager.reload_agent()`` swaps an agent's instance, the next call
rebuilds that agent's tool registrations rather than serving the exposure
set of a garbage-collected instance.

**Identity + PBAC wiring (FEAT-477 TASK-2610).** TASK-2604/2605 built
principal resolution and PBAC filtering/re-verification (``PBACGuard``,
``resolve_principal``) as standalone, importable pieces, but no task ever
connected them to a live per-agent server — this module is where that
happens: ``_AgentBoundMCPServer`` overrides ``_guard()`` to resolve the
caller into a ``PermissionContext`` and publish it on ``_pctx_var`` (the
same mechanism ``DatasetManager`` uses), then routes ``tools/list``/
``tools/call`` through a ``PBACGuard`` built once per mounted agent.
``AgentMCPMount`` accepts a ``pbac_resolver``/``audit_sink`` (mirroring
TASK-2603's ``policy_filter`` seam) and an ``auth_template`` — an
``MCPServerConfig`` whose auth fields (``auth_method``, ``oauth2_*``,
``api_key_store``) are copied onto every per-agent config, since nothing
upstream of this task ever gave a mount a way to require authentication at
all. ``oauth2_resource_server_url`` is always taken from the mount's own
``AgentMCPMountConfig.resource_server_url`` (RFC 8707 audience scoping is a
*mount*-level concept per the spec's data model) even when the template
carries no OAuth settings of its own.
"""

import logging
import re
from dataclasses import replace
from typing import Any
from urllib.parse import SplitResult, urlsplit

from aiohttp import web
from navigator_auth import conf as auth_conf
from navigator_auth.exclusions import exclude_methods
from parrot.auth.context import _pctx_var
from parrot.handlers.navigator_access import MCP_METADATA_CHALLENGES, _add_mcp_metadata_challenge
from parrot.mcp.agent_resources import ToolPolicyFilter, register_agent_resources
from parrot.mcp.agent_tools import build_exposure_set
from parrot.mcp.config import AgentMCPMountConfig, AuthMethod, MCPServerConfig
from parrot.mcp.oauth_server import WELL_KNOWN_PRM_PATH
from parrot.mcp.principal_guard import (
    AuditSink,
    PBACGuard,
    PBACResolver,
    resolve_principal,
    resource_from_aggregate,
)
from parrot.mcp.server_base import MCPServerBase as _CoreMCPServerBase
from parrot.mcp.transports.streamable_http import StreamableHttpMCPServer

#: Internal plumbing tools that must never be surfaced over MCP, mirroring
#: ``A2AServer._INTERNAL_TOOL_NAMES`` (``a2a/server.py:398``) — they clutter
#: the tool catalog and their auto-generated schema can trip strict clients.
_INTERNAL_TOOL_NAMES = frozenset({"to_json"})

#: Fixed path for the optional aggregate endpoint (spec §2 Overview #2:
#: "an optional aggregate `/mcp`"). Not derived from `AgentMCPMountConfig.
#: base_path` — it is a distinct, well-known mount point that happens to
#: coincide with the tool-level `MCPServerConfig` default, which is exactly
#: why a base_path collision must be rejected when both are active.
_AGGREGATE_BASE_PATH = "/mcp"

#: Reserved key for the aggregate server in `AgentMCPMount._servers`. Not a
#: valid agent name (agent names are validated against containing "__", so
#: this can never collide with a real per-agent entry).
_AGGREGATE_KEY = "__aggregate__"
_DISCOVERY_AUTH = frozenset({AuthMethod.BEARER, AuthMethod.OAUTH2_EXTERNAL})


def _literal_path(path: str) -> bool:
    """Check that routers, proxies, and exclusions see the same literal path."""
    return bool(re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)+", path)) and {".", ".."}.isdisjoint(path.split("/"))


def _discovery_uri(value: str | None, setting: str) -> SplitResult:
    """Parse an unambiguous HTTPS URI without logging the configured value."""
    try:
        parts = urlsplit(value or "")
        port = parts.port
        if (
            value
            and all(33 <= ord(char) <= 126 for char in value)
            and parts.scheme == "https"
            and parts.hostname
            and re.fullmatch(r"[A-Za-z0-9.\[\]:-]+", parts.netloc)
            and (port is None or port > 0)
            and not parts.netloc.endswith(":")
            and "?" not in value
            and "#" not in value
            and (not parts.path.rstrip("/") or _literal_path(parts.path.removesuffix("/")))
            and not parts.path.endswith("//")
        ):
            return parts
    except ValueError:
        pass
    raise ValueError(f"{setting} must be an unambiguous HTTPS URI")


class _AggregateToolProxy:
    """Read-only proxy that renames a tool for the aggregate endpoint.

    Delegates every attribute *except* ``name`` to the wrapped tool, so
    ``MCPToolAdapter``/``RemoteMCPServerBase.register_tool`` see a tool
    identical to the original except for its MCP-visible name. Both the
    per-agent name and this aggregate name resolve to the same canonical
    PBAC resource (see :meth:`AgentMCPMount.canonical_resource`).
    """

    def __init__(self, tool: Any, aggregate_name: str) -> None:
        self._tool = tool
        self.name = aggregate_name

    def __getattr__(self, item: str) -> Any:
        return getattr(self._tool, item)


class _CoreDispatchProxy:
    """Exposes a server's `.tools` + the CORE, un-overridden `handle_tools_call`.

    `PBACGuard.tools_call()` invokes `server.handle_tools_call(params)` to
    actually run a permitted call. If `PBACGuard` were built with
    `server=<the _AgentBoundMCPServer instance>` directly, that call would
    re-enter `_AgentBoundMCPServer.handle_tools_call` — which itself
    delegates to the same `PBACGuard` — recursing forever. This proxy
    gives `PBACGuard` the `.tools` dict it needs to filter/re-verify
    against, plus a `handle_tools_call` bound to
    `parrot.mcp.server_base.MCPServerBase`'s core implementation
    (`adapter = self.tools[name]; return await adapter.execute(...)`),
    bypassing any subclass override.
    """

    def __init__(self, server: StreamableHttpMCPServer) -> None:
        self._server = server

    @property
    def tools(self) -> dict[str, Any]:
        return self._server.tools

    async def handle_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        return await _CoreMCPServerBase.handle_tools_call(self._server, params)


class _AgentBoundMCPServer(StreamableHttpMCPServer):
    """Per-agent server that re-resolves its agent before every dispatch.

    Overrides the two JSON-RPC handlers that enumerate/execute tools so
    that a stale exposure set (bound, via `AgentMethodTool`'s weak
    reference, to an agent instance `reload_agent()` already cleaned up)
    is rebuilt against the live instance first (OQ5). Also resolves the
    caller's identity in `_guard()` and routes both handlers through a
    `PBACGuard` (TASK-2610 wiring — see module docstring).
    """

    def __init__(
        self,
        config: MCPServerConfig,
        mount: "AgentMCPMount",
        agent_name: str,
        parent_app: web.Application | None = None,
    ) -> None:
        super().__init__(config, parent_app=parent_app)
        self._mount = mount
        self._agent_name = agent_name
        self._pbac_guard = PBACGuard(
            agent_name,
            _CoreDispatchProxy(self),
            resolver=mount._pbac_resolver,
            audit_sink=mount._audit_sink,
            mount_config=mount._config,
        )

    async def _guard(self, request: web.Request) -> web.Response | None:
        """Auth (inherited) + principal resolution, published on `_pctx_var`.

        Publishes for the remainder of this request's dispatch tree —
        `asyncio.create_task()` (used by `_track()` for JSON-RPC dispatch)
        copies the current `contextvars.Context` at creation time, so
        `handle_tools_list`/`handle_tools_call` (invoked from tasks spawned
        after this returns) see the published `PermissionContext` without
        any signature changes down that call chain. Not reset in a
        `finally` here: aiohttp handles each inbound request as its own
        task with a fresh copy of the app-level context, so there is no
        request-to-request leakage to guard against.
        """
        error = await super()._guard(request)
        if error:
            return error
        resolved = await resolve_principal(request, self._mount._config, audit_hook=self._mount._audit_sink)
        if isinstance(resolved, web.Response):
            if resolved.status == 401 and self._mount_metadata_url is not None:
                _add_mcp_metadata_challenge(resolved, self._mount_metadata_url)
            return resolved
        _pctx_var.set(resolved)
        return None

    async def handle_tools_list(self, params: dict[str, Any]) -> dict[str, Any]:
        self._mount._ensure_current(self._agent_name)
        pctx = _pctx_var.get()
        if pctx is None:
            # No principal published — deny-by-default rather than fall
            # through to the unfiltered core listing.
            return {"tools": []}
        return await self._pbac_guard.tools_list(params, pctx)

    async def handle_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        self._mount._ensure_current(self._agent_name)
        pctx = _pctx_var.get()
        if pctx is None:
            return {
                "content": [{"type": "text", "text": "No authenticated principal for this call"}],
                "isError": True,
            }
        return await self._pbac_guard.tools_call(params, pctx)


class _AggregateMCPServer(StreamableHttpMCPServer):
    """Aggregate server publishing every configured agent's tools.

    Rebuilds its full tool set (across all configured agents) before every
    dispatch — the multi-agent analogue of `_AgentBoundMCPServer`'s OQ5
    rebuild, since the aggregate has no single owning agent to diff against.

    **Security note (post-review fix):** the aggregate is documented as
    "naming sugar, never its own authorization path" — that promise only
    holds if this server enforces identity/PBAC exactly like a per-agent
    `_AgentBoundMCPServer` does. It now does: `_guard()` resolves the
    caller and publishes `_pctx_var` the same way, and `tools_list`/
    `tools_call` route through a `PBACGuard` whose `resource_resolver` is
    `resource_from_aggregate` — so an aggregate name `{agent}__{tool}`
    re-verifies against the *same* canonical resource
    (`mcp:agent:{agent}:tool:{tool}`) the equivalent per-agent call would,
    never a separate, unguarded access path.
    """

    def __init__(
        self,
        config: MCPServerConfig,
        mount: "AgentMCPMount",
        parent_app: web.Application | None = None,
    ) -> None:
        super().__init__(config, parent_app=parent_app)
        self._mount = mount
        self._pbac_guard = PBACGuard(
            _AGGREGATE_KEY,
            _CoreDispatchProxy(self),
            resolver=mount._pbac_resolver,
            audit_sink=mount._audit_sink,
            mount_config=mount._config,
            resource_resolver=resource_from_aggregate,
        )

    async def _guard(self, request: web.Request) -> web.Response | None:
        """Auth (inherited) + principal resolution, published on `_pctx_var`.

        See `_AgentBoundMCPServer._guard` — identical mechanism, applied
        to the aggregate so it is never an unguarded bypass of the
        per-agent mounts' identity/PBAC enforcement.
        """
        error = await super()._guard(request)
        if error:
            return error
        resolved = await resolve_principal(request, self._mount._config, audit_hook=self._mount._audit_sink)
        if isinstance(resolved, web.Response):
            if resolved.status == 401 and self._mount_metadata_url is not None:
                _add_mcp_metadata_challenge(resolved, self._mount_metadata_url)
            return resolved
        _pctx_var.set(resolved)
        return None

    async def handle_tools_list(self, params: dict[str, Any]) -> dict[str, Any]:
        self._mount._rebuild_aggregate(self)
        pctx = _pctx_var.get()
        if pctx is None:
            return {"tools": []}
        return await self._pbac_guard.tools_list(params, pctx)

    async def handle_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        self._mount._rebuild_aggregate(self)
        pctx = _pctx_var.get()
        if pctx is None:
            return {
                "content": [{"type": "text", "text": "No authenticated principal for this call"}],
                "isError": True,
            }
        return await self._pbac_guard.tools_call(params, pctx)


class AgentMCPMount:
    """Mounts one MCP endpoint per configured agent on a shared aiohttp app.

    Args:
        bot_manager: The `BotManager` whose agents are exposed. Held by
            reference and queried by name on every call (`get_bots()`) —
            never a cached agent instance (OQ5).
        config: The `AgentMCPMountConfig` describing which agents to mount,
            under which base path, and whether the aggregate is enabled.
        policy_filter: Optional `(agent_name, tool_name) -> bool` (or
            awaitable) hook used to filter the per-agent tool-catalog
            resource (TASK-2603) by the calling principal's policy — the
            same decision path as `tools/list`. `None` (default) means
            everything is visible.
        pbac_resolver: Optional `(pctx, resource, required_permissions) ->
            bool` PBAC resolver (the `PBACPermissionResolver.can_execute`
            shape) enforcing `tools/list`/`tools/call` (TASK-2605). `None`
            (default) denies every call (deny-by-default).
        audit_sink: Optional callback invoked with every `tools/call`
            decision and every principal-resolution failure. `None`
            (default) only logs.
        auth_template: Optional `MCPServerConfig` whose auth-related
            fields (`auth_method`, `oauth2_*`, `api_key_store`,
            `api_key_header`) are copied onto every per-agent
            `MCPServerConfig` this mount builds — nothing upstream of this
            mount otherwise has a way to require authentication on it.
            `oauth2_resource_server_url` is always taken from `config
            .resource_server_url` regardless (RFC 8707 audience scoping
            is mount-level, not template-level). `None` (default) mounts
            with `AuthMethod.NONE`, matching `MCPServerConfig`'s own
            default.
    """

    def __init__(
        self,
        bot_manager: Any,
        config: AgentMCPMountConfig,
        policy_filter: ToolPolicyFilter | None = None,
        pbac_resolver: PBACResolver | None = None,
        audit_sink: AuditSink | None = None,
        auth_template: MCPServerConfig | None = None,
    ) -> None:
        self._bots = bot_manager
        self._config = config
        self._policy_filter = policy_filter
        self._pbac_resolver = pbac_resolver
        self._audit_sink = audit_sink
        self._auth_template = auth_template
        self._servers: dict[str, StreamableHttpMCPServer] = {}
        #: Last-seen `id()` of each agent instance, used to detect a
        #: `reload_agent()` swap without holding a strong reference to the
        #: agent (OQ5 — "never hold the agent object across calls").
        self._last_agent_id: dict[str, int] = {}
        self.logger = logging.getLogger("Parrot.MCP.AgentMount")

    def _build_server_config(self, name: str, path: str) -> MCPServerConfig:
        """Build the per-agent `MCPServerConfig` for `name` at `path`.

        Copies auth fields from `self._auth_template` (if given) so the
        mount can actually require authentication, then overrides
        `oauth2_resource_server_url` with this mount's own
        `resource_server_url` — audience scoping is mount-level (spec §2
        Data Models), never inherited from a shared template.

        Args:
            name: Configured agent name.
            path: The full route path this agent's server answers on.

        Returns:
            The `MCPServerConfig` for that agent's `_AgentBoundMCPServer`.
        """
        base = self._auth_template or MCPServerConfig()
        return replace(
            base,
            name=f"agent-mcp-mount-{name}",
            base_path=path,
            oauth2_resource_server_url=self._config.resource_server_url,
        )

    def setup(self, app: web.Application) -> web.Application:
        """Register one endpoint per configured agent (plus the optional
        aggregate) on `app`.

        Args:
            app: The shared aiohttp application to mount onto.

        Returns:
            The same `app`, for chaining (matches `BotManager.setup()`'s
            own return convention).

        Raises:
            ValueError: If an agent name contains the aggregate separator
                `__`, a discovery URI is ambiguous, or a mount collides
                with another route or configured transport.
        """
        for name in self._config.agents:
            if "__" in name:
                raise ValueError(f"agent name {name!r} contains the aggregate separator '__'")
        mounts = [(name, f"{self._config.base_path}/{name}") for name in self._config.agents]
        if self._config.aggregate_enabled:
            mounts.append((_AGGREGATE_KEY, _AGGREGATE_BASE_PATH))
        template = self._auth_template or MCPServerConfig()
        auth_method = template.auth_method
        claimed_urls = set(app.get(MCP_METADATA_CHALLENGES, {}).values())
        claimed_paths: set[str] = set()
        configs: list[tuple[str, MCPServerConfig, str | None]] = []

        public_base = None
        issuer = template.oauth2_issuer_url
        if mounts and auth_method in _DISCOVERY_AUTH:
            resource = _discovery_uri(self._config.resource_server_url, "resource_server_url")
            if auth_method == AuthMethod.BEARER:
                issuer = issuer or auth_conf.AUTH_ISSUER_URL
                if not resource.path.endswith(_AGGREGATE_BASE_PATH):
                    raise ValueError("Navigator resource_server_url must end in /mcp")
                proxy_prefix = resource.path.removesuffix(_AGGREGATE_BASE_PATH)
            else:
                if resource.path.endswith("/"):
                    raise ValueError(
                        "External resource_server_url must use its canonical path without a trailing slash"
                    )
                suffixes = [_AGGREGATE_BASE_PATH, *(path for _, path in mounts)]
                suffix = max((path for path in suffixes if resource.path.endswith(path)), key=len, default="")
                proxy_prefix = resource.path.removesuffix(suffix) if suffix else ""
            _discovery_uri(issuer, "OAuth discovery issuer")
            public_base = f"{resource.scheme}://{resource.netloc}"

        for name, path in mounts:
            is_aggregate = name == _AGGREGATE_KEY
            server_config = self._build_server_config("aggregate" if is_aggregate else name, path)
            route_paths = [path, f"{path.rstrip('/')}/info"]
            metadata_url = None
            if public_base is not None:
                if not _literal_path(path) or (not is_aggregate and "/" in name):
                    raise ValueError("MCP mount requires a canonical literal route path")
                public_path = path if path.startswith(f"{proxy_prefix}/") else f"{proxy_prefix}{path}"
                public_resource = f"{public_base}{public_path}"
                metadata_url = f"{public_resource}{WELL_KNOWN_PRM_PATH}"
                if metadata_url in claimed_urls:
                    raise ValueError("MCP protected-resource metadata URL collides with another mount")
                claimed_urls.add(metadata_url)
                route_paths.append(f"{path}{WELL_KNOWN_PRM_PATH}")
                server_config.oauth2_issuer_url = issuer
                if auth_method == AuthMethod.BEARER:
                    server_config.oauth2_resource_server_url = public_resource
            for route_path in route_paths:
                if route_path in claimed_paths:
                    raise ValueError(f"agent mount path {route_path!r} collides with another mount route")
                self._reject_if_path_claimed(app, route_path)
                claimed_paths.add(route_path)
            configs.append((name, server_config, metadata_url))

        for name, server_config, metadata_url in configs:
            path = server_config.base_path
            server: StreamableHttpMCPServer
            if name == _AGGREGATE_KEY:
                server = _AggregateMCPServer(server_config, mount=self, parent_app=app)
                self._rebuild_aggregate(server)
            else:
                server = _AgentBoundMCPServer(server_config, mount=self, agent_name=name, parent_app=app)
                self._register_agent_tools(server, name)
                self._last_agent_id[name] = id(self._bots.get_bots()[name])
            if server.external_oauth is not None:
                server.external_oauth._cache_enabled = False
            if metadata_url is not None:
                server._mount_metadata_url = metadata_url
                server.register_mount_metadata(app.router)
                exclude_methods(app, f"{path}{WELL_KNOWN_PRM_PATH}", ["GET"])
                app.setdefault(MCP_METADATA_CHALLENGES, {}).update({path: metadata_url, f"{path}/info": metadata_url})
            server._register_routes(app.router, path)
            self._servers[name] = server

        return app

    def _resolve(self, name: str) -> Any:
        """Resolve `name` to its live agent instance (OQ5 — never cached).

        Args:
            name: Configured agent name.

        Returns:
            The current agent instance from `BotManager.get_bots()`.
        """
        return self._ensure_current(name)

    def _ensure_current(self, name: str) -> Any:
        """Resolve `name` and rebuild its registrations if it changed.

        Args:
            name: Configured agent name.

        Returns:
            The current agent instance.
        """
        agent = self._bots.get_bots()[name]
        if self._last_agent_id.get(name) != id(agent):
            server = self._servers.get(name)
            if server is not None:
                self._register_agent_tools(server, name, agent=agent)
            self._last_agent_id[name] = id(agent)
        return agent

    def _effective_policy_filter(self) -> ToolPolicyFilter | None:
        """Resolve the tool-catalog resource's filter (post-review fix).

        An explicit `policy_filter` always wins. Otherwise, when a real
        `pbac_resolver` is configured, derive one from it via
        `_policy_filter_from_pbac` so the tool-catalog resource is
        filtered by the *same* PBAC decision `tools/list` uses — without
        this, following the docs' own "Minimal mount" example (which
        wires `pbac_resolver` but never mentions `policy_filter`) left the
        catalog listing every tool to every authenticated principal
        regardless of PBAC scope, contradicting its own advertised
        description ("Policy-filtered tool catalog...", `agent_resources
        .py`). `None` only when neither is configured — matches
        `register_agent_resources`'s own documented "everything visible"
        stub behavior.

        Returns:
            The filter to pass to `register_agent_resources`.
        """
        if self._policy_filter is not None:
            return self._policy_filter
        if self._pbac_resolver is not None:
            return self._policy_filter_from_pbac
        return None

    async def _policy_filter_from_pbac(self, agent_name: str, tool_name: str) -> bool:
        """Bridge the tool-catalog resource's `(agent_name, tool_name) ->
        bool` filter to the real `pbac_resolver`.

        Resource reads (`resources/read`) happen within the same guarded
        request cycle as `tools/list`/`tools/call` — `_guard()` already
        published the caller's `PermissionContext` on `_pctx_var` before
        any handler runs. Deny-by-default when it is somehow unset.

        Args:
            agent_name: Configured agent name.
            tool_name: Candidate tool name.

        Returns:
            Whether the calling principal (from `_pctx_var`) may see
            `tool_name` per `pbac_resolver`.
        """
        pctx = _pctx_var.get()
        if pctx is None or self._pbac_resolver is None:
            return False
        resource = self.canonical_resource(agent_name, tool_name)
        result = self._pbac_resolver(pctx, resource, set())
        if hasattr(result, "__await__"):
            return bool(await result)
        return bool(result)

    def _register_agent_tools(self, server: StreamableHttpMCPServer, name: str, agent: Any = None) -> None:
        """(Re)register `name`'s exposure set plus its own tools onto `server`.

        Args:
            server: The per-agent `StreamableHttpMCPServer` to populate.
            name: Configured agent name.
            agent: The already-resolved agent instance, if the caller has
                one; resolved from `BotManager.get_bots()` otherwise.
        """
        if agent is None:
            agent = self._bots.get_bots()[name]
        server.tools.clear()
        exposure_set = build_exposure_set(agent)
        for tool in exposure_set:
            server.register_tool(tool)
        tool_manager = getattr(agent, "tool_manager", None)
        if tool_manager is not None:
            for tool_name in tool_manager.list_tools():
                if tool_name in _INTERNAL_TOOL_NAMES:
                    continue
                own_tool = tool_manager.get_tool(tool_name)
                if own_tool is not None:
                    server.register_tool(own_tool)
        # FEAT-477 TASK-2603: identity card, tool catalog, KB descriptors.
        # Re-registering overwrites the same three URIs with handlers
        # closing over the (possibly new, post-OQ5-rebuild) `agent`.
        register_agent_resources(
            server,
            name,
            agent,
            exposure_names=[tool.name for tool in exposure_set],
            policy_filter=self._effective_policy_filter(),
        )

    def _rebuild_aggregate(self, server: StreamableHttpMCPServer) -> None:
        """Rebuild the aggregate server's tool set from every configured agent.

        Args:
            server: The aggregate `StreamableHttpMCPServer`.
        """
        server.tools.clear()
        for name in self._config.agents:
            agent = self._ensure_current(name)
            for tool in build_exposure_set(agent):
                server.register_tool(_AggregateToolProxy(tool, f"{name}__{tool.name}"))
            tool_manager = getattr(agent, "tool_manager", None)
            if tool_manager is not None:
                for tool_name in tool_manager.list_tools():
                    if tool_name in _INTERNAL_TOOL_NAMES:
                        continue
                    own_tool = tool_manager.get_tool(tool_name)
                    if own_tool is not None:
                        server.register_tool(_AggregateToolProxy(own_tool, f"{name}__{tool_name}"))

    def canonical_resource(self, agent_name: str, tool_name: str) -> str:
        """Build the canonical PBAC resource string for `agent_name`/`tool_name`.

        Args:
            agent_name: Configured agent name.
            tool_name: Tool name as registered (per-agent form).

        Returns:
            The canonical resource string, `mcp:agent:{name}:tool:{tool}`.
        """
        return f"mcp:agent:{agent_name}:tool:{tool_name}"

    def canonical_resource_from_aggregate(self, aggregate_name: str) -> str:
        """Resolve an aggregate `{agent}__{tool}` name to its canonical resource.

        Args:
            aggregate_name: A name published on the aggregate endpoint, of
                the form `{agent}__{tool}`.

        Returns:
            The same canonical resource string `canonical_resource` would
            produce for the equivalent per-agent name — both forms are
            naming sugar over one authorization path.

        Raises:
            ValueError: If `aggregate_name` does not contain the `__`
                separator.
        """
        agent_name, sep, tool_name = aggregate_name.partition("__")
        if not sep:
            raise ValueError(f"{aggregate_name!r} is not an aggregate name " "('{agent}__{tool}' expected)")
        return self.canonical_resource(agent_name, tool_name)

    def _reject_if_path_claimed(self, app: web.Application, path: str) -> None:
        """Raise if `path` is already claimed by an existing route/transport.

        Checks both routes already registered on `app.router` (e.g. an
        `A2AServer` or an already-started transport) and, when present,
        `app["parrot_mcp_server"]`'s configured (not-yet-started)
        transports — `ParrotMCPServer.setup()` defers its own route
        registration to `on_startup`, so a not-yet-started conflicting
        transport would otherwise go undetected (`parrot_server.py:121`,
        `_check_base_path_conflicts`).

        Args:
            path: The full route path this mount is about to claim.

        Raises:
            ValueError: If `path` collides with an existing or configured
                route.
        """
        claimed = {route.resource.canonical for route in app.router.routes() if route.resource is not None}
        parrot_mcp_server = app.get("parrot_mcp_server")
        if parrot_mcp_server is not None:
            default_base_path = MCPServerConfig().base_path
            for transport_config in getattr(parrot_mcp_server, "transport_configs", {}).values():
                if not getattr(transport_config, "enabled", True):
                    continue
                claimed.add(transport_config.base_path or default_base_path)
        if path in claimed:
            raise ValueError(
                f"agent mount path {path!r} collides with an existing MCP "
                "route or transport; give the mount a distinct base_path"
            )


__all__ = ["AgentMCPMount"]
