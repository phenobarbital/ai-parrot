"""Session-scoped MCP configuration for AgentTalk.

A server name alone references a host configuration. Resolve it only after
authorization, never copying the resolved credentials into the session.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from aiohttp import web
from navigator_session.conf import SESSION_STORAGE
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, field_validator

from parrot.mcp.integration import MCPServerConfig, MCPToolProxy
from parrot.mcp.registry import MCPServerRegistry
from parrot.mcp.transports.websocket import PUBLIC_ONLY_ATTR
from parrot.tools.egress import resolve_check
from parrot.tools.manager import ToolManager
from parrot.tools.spec import agent_tooling_ref
from parrot.tools.tooling_policy import (
    TenantToolingRefused,
    ToolingSubject,
    detect_transport,
    get_tenant_tooling_policy,
)

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$")]


class SessionServer(BaseModel):
    """Allow only public endpoints or opaque host names and tool selectors."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True, frozen=True)

    name: Identifier
    url: str | None = None
    allowed_tools: list[Identifier] | None = None
    blocked_tools: list[Identifier] | None = None

    @field_validator("url")
    @classmethod
    def public_endpoint(cls, value: str | None) -> str | None:
        """Require a standard HTTPS endpoint. Custom paths can carry tokens, so use a host reference."""
        if value is None:
            return None
        parsed = HttpUrl(value)
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query is not None
            or parsed.fragment is not None
            or parsed.path.rstrip("/") not in ("", "/mcp", "/sse", "/events")
            or "@" in value
            or any(char.isspace() for char in value)
        ):
            raise ValueError("Unsafe MCP endpoint")
        return str(parsed)


class _Document(BaseModel):
    """Strictly revalidate the entire document after each Navigator load."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    version: Literal["v1"]
    scope: str
    servers: list[SessionServer]


def session_mcp_key(session: Any, agent: Any, user_id: str | None, tenant: str | None) -> str | None:
    """Bind the document to Navigator's own session ID and the server-resolved principal and agent."""
    session_id = getattr(session, "session_id", None)
    ref = agent_tooling_ref(agent)
    if not session_id or not user_id or not ref:
        return None
    identity = json.dumps([session_id, tenant, str(user_id), str(ref)], separators=(",", ":"))
    return "parrot:mcp:" + hashlib.sha256(identity.encode()).hexdigest()


def requested_servers(data: dict[str, Any]) -> list[SessionServer] | None:
    """Read both PATCH shapes without mutation. Nested wins, omission preserves, [] clears."""
    config = data.get("tool_config")
    source = config if isinstance(config, dict) and "mcp_servers" in config else data
    if "mcp_servers" not in source:
        return None
    raw = source["mcp_servers"]
    if isinstance(raw, list):
        try:
            servers = [SessionServer.model_validate(item) for item in raw]
            return list({server.name: server for server in servers}.values())
        except ValidationError:
            pass
    # Do not expose a Pydantic error containing raw request data, even as a chained exception.
    raise ValueError("Invalid MCP configuration. Use public HTTPS endpoints or named host configurations.")


def read_servers(session: Any, key: str | None) -> list[SessionServer]:
    """Ignore missing, stale, malformed, or foreign documents as a unit."""
    if not key or key not in session:
        return []
    try:
        document = _Document.model_validate(session[key])
    except ValidationError:
        return []
    servers = document.servers
    if document.scope != key or len({entry.name for entry in servers}) != len(servers):
        return []
    return servers


def write_servers(session: Any, key: str, updates: list[SessionServer] | None) -> None:
    """Merge by server name and reassign the complete value to trigger Navigator change tracking."""
    if updates is None:
        return
    merged = {server.name: server for server in read_servers(session, key)} if updates else {}
    merged.update({server.name: server for server in updates})
    document = _Document(version="v1", scope=key, servers=list(merged.values()))
    session[key] = document.model_dump(mode="json", exclude_none=True)


def resolve_servers(
    servers: list[SessionServer],
    app: Any,
    tenant: str | None,
    user_id: str,
    *,
    writing: bool = False,
) -> list[dict[str, Any]]:
    """Resolve named hosts at use time and drop endpoints no longer permitted by the host."""
    policy = get_tenant_tooling_policy(app)
    subject = ToolingSubject(tenant=tenant, agent_id=None, actor=user_id, phase="write" if writing else "execute")
    result = []
    for server in servers:
        config = server.model_dump(exclude_none=True)
        if tenant is not None or policy.apply_to_global or server.name in policy.mcp_servers or server.url is None:
            try:
                config = policy.resolve_mcp(config, subject=subject)
            except TenantToolingRefused:
                continue
        if config["name"] == server.name:
            result.append(config)
    return result


async def guard_session_destinations(
    configs: list[dict[str, Any]], servers: list[SessionServer], app: Any, tenant: str | None
) -> list[dict[str, Any]]:
    """Check user-chosen URLs after policy resolution and mark them for guarded connections."""
    policy = get_tenant_tooling_policy(app)
    supplied_urls = {server.name: server.url for server in servers}
    admitted = []
    for config in configs:
        name = config["name"]
        url = supplied_urls[name]
        host = policy.mcp_servers.get(name)
        if host is not None:
            user_controls_url = "url" in host.tenant_fields
        else:
            user_controls_url = tenant is None and not policy.apply_to_global
        if url is not None and user_controls_url:
            try:
                await resolve_check(url)
            except (OSError, ValueError):  # Includes EgressBlocked and malformed destinations.
                continue
            config = {**config, PUBLIC_ONLY_ATTR: True}
        admitted.append(config)
    return admitted


def resolve_preference(config: MCPServerConfig, app: Any, tenant: str | None, user_id: str) -> MCPServerConfig | None:
    """Check the factory's actual destination after PBAC and vault hydration, before opening a client."""
    name = config.name
    policy = get_tenant_tooling_policy(app)
    if tenant is None and not policy.apply_to_global and name not in policy.mcp_servers:
        return config
    subject = ToolingSubject(tenant=tenant, agent_id=None, actor=user_id, phase="execute")
    # Keep secrets out of the endpoint check. Any local execution options must still be rejected.
    target = {
        key: value
        for key in ("name", "url", "transport", "command", "args", "env", "socket_path", "base_path", "events_path")
        if (value := getattr(config, key))
    }
    try:
        if name in policy.mcp_servers:
            # Named hosts are authoritative. Never let a factory override their connection settings.
            host = policy.resolve_mcp({"name": name}, subject=subject)
            if host["name"] != name or detect_transport(host) != detect_transport(target):
                return None
            if any(host.get(key) != target.get(key) for key in ("url", "command", "args", "socket_path")):
                return None
            return MCPServerConfig(**host)
        policy.resolve_mcp(target, subject=subject)
    except TenantToolingRefused:
        return None
    return config


async def filter_mcp_servers(
    request: web.Request,
    configs: list,
    *,
    admit: Callable[..., Awaitable[Any]],
    build_context: Callable[[], Awaitable[Any]],
    resource_type: Any,
    logger: logging.Logger,
) -> list:
    """Return only the MCP server configs the current request may connect to.

    Must run before any connection: a config that is not explicitly allowed,
    including one without a usable name, is never returned.

    Args:
        request: The authenticated request; its application holds the PDP.
        configs: MCP server configs (mappings or objects with ``name``).
        admit: Request admission check (``filter_protected_resources``).
        build_context: Builds the PDP evaluation context of the request.
        resource_type: PDP resource type of MCP servers.
        logger: Logger of the caller.

    Returns:
        The explicitly allowed configs.

    Raises:
        web.HTTPUnauthorized: Navigator identity evidence is invalid.
        web.HTTPForbidden: Membership or delegated scope is insufficient.
        web.HTTPServiceUnavailable: The decision could not be evaluated.
    """
    if not configs:
        return configs

    # Admission only (identity, scopes, PDP); MCP servers are their own resource type.
    await admit(request, action="tool:execute", resource_names=())
    try:
        named = []
        for cfg in configs:
            name = cfg.get("name") if isinstance(cfg, dict) else getattr(cfg, "name", None)
            if isinstance(name, str) and name not in ("", "*"):
                named.append((name, cfg))
        if not named:
            return []
        eval_ctx = await build_context()
        if eval_ctx is None:
            raise RuntimeError("Evaluation context is missing")
        evaluator = request.app["abac"].evaluator
        filtered = evaluator.filter_resources(eval_ctx, resource_type, [name for name, _ in named], "tool:execute")
        allowed = filtered.allowed
        if not isinstance(allowed, (list, tuple, set, frozenset)) or not all(isinstance(name, str) for name in allowed):
            raise TypeError("Malformed PDP filter result")
    except Exception as exc:  # noqa: BLE001 - never connect to an unfiltered server
        logger.error("PBAC MCP server filtering failed (fail-closed): %s", type(exc).__name__)
        raise web.HTTPServiceUnavailable(reason="Navigator authorization is temporarily unavailable") from exc

    permitted = [cfg for name, cfg in named if name in allowed]
    if len(permitted) != len(configs):
        logger.info("PBAC filtered %d MCP servers for user", len(configs) - len(permitted))
    return permitted


_ACCOUNT_ID = re.compile(r"[A-Za-z0-9_-]+")
_HOST_NAME = re.compile(r"[A-Za-z0-9.-]+")
_WEBSOCKET_SCHEMES = frozenset({"ws", "wss", "http", "https"})


def valid_account_id(slug: str, params: dict[str, Any]) -> bool:
    """Whether a NetSuite account ID is safe inside a host name. Other servers have none to check.

    Must run before the factory, which builds URLs from it and registers them.
    """
    if slug != "netsuite":
        return True
    return _ACCOUNT_ID.fullmatch(str(params.get("account_id", ""))) is not None


def declared_params(slug: str, params: dict[str, Any]) -> dict[str, Any]:
    """Keep only the parameters the catalog declares for *slug*.

    Factories forward extra keywords into the client config (``command``, ``args``, ``env``, ``transport``), and a
    saved preference can hold them. A slug outside the catalog is returned unchanged.
    """
    descriptor = MCPServerRegistry().get_server(slug)
    if descriptor is None:
        return params
    names = {parameter.name for parameter in descriptor.params}
    return {key: value for key, value in params.items() if key in names}


def _quic_url(host: Any) -> str | None:
    """Express a QUIC host as a URL, or ``None`` when it is neither a plain name nor an IP literal."""
    if not isinstance(host, str) or "%" in host:
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return f"https://{host}" if _HOST_NAME.fullmatch(host) else None
    return f"https://[{host}]" if ip.version == 6 else f"https://{host}"


async def admit_destination(slug: str, params: dict[str, Any], config: MCPServerConfig) -> bool:
    """Refuse a user-chosen destination that is not public, and bind an admitted websocket to public addresses.

    Operator-registered configurations must not be passed here. The QUIC and Chrome checks resolve the
    name once; only the websocket transport also guards redirects and the addresses it connects to.

    Args:
        slug: Registry slug of the server.
        params: Factory parameters.
        config: The factory's result, built from those parameters.

    Returns:
        ``False`` when the destination is internal, malformed or cannot be resolved.
    """
    try:
        if slug == "websocket":
            url = config.url
            if not isinstance(url, str) or urlparse(url).scheme not in _WEBSOCKET_SCHEMES:
                return False
            await resolve_check(url)
            setattr(config, PUBLIC_ONLY_ATTR, True)
        elif slug == "quic":
            url = _quic_url(getattr(config.quic_config, "host", None))
            if url is None:
                return False
            await resolve_check(url)
        elif slug == "chrome-devtools":
            catalog = MCPServerRegistry().get_server(slug).params
            default = next(param.default for param in catalog if param.name == "browser_url")
            url = params.get("browser_url", default)
            if url != default:
                await resolve_check(url)
    except (OSError, ValueError):  # EgressBlocked is an OSError
        return False
    return True


_ACTIVATOR_TENANT = "_activator_tenant"


def bind_activator_tenant(config: MCPServerConfig, tenant: str | None) -> None:
    """Record the tenant activating *config*. It travels with the registry ``adopt_clients`` shares."""
    setattr(config, _ACTIVATOR_TENANT, tenant)


def activator_tenant(config: MCPServerConfig) -> str | None:
    """Return the tenant that activated *config*, or ``None`` when none was recorded."""
    return getattr(config, _ACTIVATOR_TENANT, None)


async def connect_server(manager: ToolManager, config: MCPServerConfig) -> list[str]:
    """Let registration settle before cancellation unwinds the owning request's cleanup stack.

    ToolManager registers its client only after connect() and handles ordinary exceptions
    itself. Cancelling it during that first await would leave an untracked client.
    """
    pending = asyncio.create_task(manager.add_mcp_server(config))
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        await asyncio.gather(pending, return_exceptions=True)
        raise


async def save_changes(request: web.Request, response: web.Response, session: Any, changes: dict[str, Any]) -> None:
    """Commit a PATCH once. Navigator returns None on success and False on a stale or rejected write."""
    storage = request.get(SESSION_STORAGE)
    if storage is None:
        raise web.HTTPServiceUnavailable(reason="Session storage is unavailable")
    previous = {key: session[key] for key in changes if key in session}
    committed = False
    try:
        session.update(changes)
        committed = await storage.save_session(request, response, session) is not False
    except Exception:
        committed = False
    finally:
        if not committed:
            for key in changes:
                if key in previous:
                    session[key] = previous[key]
                else:
                    session.pop(key, None)
        # Never let middleware replay a rejected write or repeat an acknowledged one.
        session.is_changed = False
    if not committed:
        raise web.HTTPServiceUnavailable(reason="MCP session update was not saved")
    for key, value in changes.items():
        await adopt_clients(previous.get(key), value)


async def adopt_clients(previous: Any, current: Any) -> None:
    """Hand the clients owned by a stored ToolManager to the manager replacing it.

    Both managers keep one registry and lock, so every client is still closed exactly once, including
    one that finishes connecting on the previous manager. Does nothing unless both are ToolManagers.
    """
    if not isinstance(previous, ToolManager) or not isinstance(current, ToolManager) or previous is current:
        return
    current._mcp_clients = previous._mcp_clients
    current._mcp_configs = previous._mcp_configs
    current._mcp_lock = previous._mcp_lock
    # Copy before awaiting, so a cancelled wait loses nothing already registered. add_mcp_server holds the
    # lock across connect and registration: copy again under it to pick up servers still connecting.
    _copy_proxies(previous, current)
    async with previous._mcp_lock:
        _copy_proxies(previous, current)


def _copy_proxies(previous: ToolManager, current: ToolManager) -> None:
    """Register on *current* the proxies of the owned servers it does not have yet."""
    registered = set(current.list_tools())
    for name in previous.list_mcp_servers():
        for tool in previous.get_mcp_tools(name):
            if tool.name not in registered:
                current.register_tool(tool)


def _is_caller_proxy(manager: ToolManager, shared: ToolManager | None, name: str) -> bool:
    """Whether *name* is an MCP proxy the caller added, not one inherited from the shared agent."""
    tool = manager.get_tool(name)
    return isinstance(tool, MCPToolProxy) and (shared is None or tool is not shared.get_tool(name))


def session_manager(base: ToolManager, shared: ToolManager | None, *, clone: bool = False) -> ToolManager:
    """Drop disconnected caller proxies copied by ToolManager.clone without closing inherited clients."""
    stale = [
        name
        for name in base.list_tools()
        if _is_caller_proxy(base, shared, name) and not base.get_tool(name).mcp_client.is_connected
    ]
    if clone or stale or base is shared or any(base.list_mcp_servers()):
        base = base.clone()
        for name in stale:
            base.unregister_tool(name)
    return base


def shadow_servers(manager: ToolManager, shared: ToolManager | None, names: set[str]) -> None:
    """Remove the caller's inherited proxies of *names* from a request clone, closing nothing."""
    for name in manager.list_tools():
        if _is_caller_proxy(manager, shared, name) and manager.get_tool(name).server_name in names:
            manager.unregister_tool(name)


def inherited_names(manager: ToolManager | None) -> set[str]:
    """Reserve shared clients and proxies, including those inherited by clones without a client registry."""
    if manager is None:
        return set()
    names = set(manager.list_mcp_servers())
    names.update(tool.server_name for tool in manager.get_tools() if isinstance(tool, MCPToolProxy))
    return names
