"""
UserObjectsHandler - Session-Scoped User Object Management
===========================================================
Manages session-scoped ToolManager and DatasetManager instances for users.

Extracted from AgentTalk to reduce complexity and centralize user object
configuration logic.
"""

from __future__ import annotations
import hashlib
import json
import time
from typing import Awaitable, Callable, Dict, Any, List, Mapping, Optional, Sequence, Union, TYPE_CHECKING

from aiohttp import web
from navigator_auth.conf import AUTH_SESSION_OBJECT
from pydantic import BaseModel, TypeAdapter, ValidationError
from navconfig.logging import logging
from ..tools.manager import ToolManager
from ..tools.dataset_manager import DatasetEntry, DatasetManager
from ..tools.dataset_manager.catalog_snapshots import DatasetCachePolicy
from ..tools.dataset_manager.config import DatasourceSpec
from ..tools.dataset_manager.sources import request_scoped_copy
from ..tools.dataset_manager.sources.composite import find_composite
from ..models import ToolConfig
from ..mcp.integration import MCPServerConfig
from parrot.auth.context import _pctx_var
from parrot.auth.oauth2.registry import OAuth2ProviderRegistry
from parrot.auth.oauth2.persistence import list_users_integrations
from parrot.auth.permission import PermissionContext, UserSession
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import CatalogView, DataCatalog
from parrot.datacatalog.confine import applies_filters
from parrot.datacatalog.models import CatalogGrant
from parrot.handlers.agent_catalog import _load_source, bind_source_evaluator, source_allowed
from parrot.handlers.scope import EMPTY_SCOPE, RequestScope, get_scope_resolver
from ..auth.credentials import OAuthCredentialResolver

if TYPE_CHECKING:
    from ..bots.data import PandasAgent
    from ..models.datasets import ExtraQuerySlug


class UnknownDatasetContextError(LookupError):
    """The agent declares no dataset context with the requested name (FEAT-949)."""


class UserObjectsHandler:
    """
    Manages session-scoped ToolManager and DatasetManager instances.

    Provides centralized logic for:
    - Creating and retrieving session-scoped ToolManager instances
    - Creating and retrieving session-scoped DatasetManager instances
    - Copying agent configurations to user-specific instances

    Usage:
        handler = UserObjectsHandler(logger=my_logger)
        tool_manager, mcp_servers = await handler.configure_tool_manager(
            data, request_session, agent_name="my-agent"
        )
        dataset_manager = await handler.configure_dataset_manager(
            request_session, agent, agent_name="my-agent"
        )
    """

    def __init__(self, logger: logging.Logger = None):
        """
        Initialize UserObjectsHandler.

        Args:
            logger: Optional logger instance. If not provided, creates one.
        """
        self.logger = logger or logging.getLogger(__name__)

    def get_session_key(self, agent_name: str, manager_type: str) -> str:
        """
        Generate session key for a manager type.

        Args:
            agent_name: Name of the agent (can be None or empty)
            manager_type: Type of manager (e.g., 'tool_manager', 'dataset_manager')

        Returns:
            Session key string like '{agent_name}_{manager_type}' or just '{manager_type}'
        """
        prefix = f"{agent_name}_" if agent_name else ""
        return f"{prefix}{manager_type}"

    def get_dataset_session_key(self, agent_name: str, context: Optional[str] = None) -> str:
        """Return the default DatasetManager key, suffixed for a dataset context when given."""
        key = self.get_session_key(agent_name, "dataset_manager")
        return f"{key}:{context}" if context else key

    def dataset_rollback(self, session: Any, agent_name: str) -> Callable[[], None]:
        """Capture the pointer, reassigned slug records and warm registries touched by a mixed PATCH."""
        pointer = self.get_session_key(agent_name, "dataset_context")
        base = self.get_dataset_session_key(agent_name)

        def keys() -> set[str]:
            return {
                key for key in session if key in (pointer, base, f"{base}_query_slugs") or key.startswith(f"{base}:")
            }

        previous = {key: session[key] for key in keys()}
        # Catalog synchronization changes fingerprints, hidden entries and retry queues
        # together. Keep the indexes consistent without copying user frames or live sources.
        indexes = {
            "_datasets",
            "_inherited_names",
            "_catalog_applied",
            "_policy_hidden",
            "_pending_descriptors",
            "_snapshot_seeds",
            "_file_entries",
            "_filter_defs",
            "df_guide",
        }
        catalogs = []
        semantic_slots = []
        for manager in previous.values():
            if not isinstance(manager, DatasetManager):
                continue
            state = {
                name: value.copy() if isinstance(value, (dict, set, list)) else value
                for name, value in vars(manager).items()
                if name in indexes or name.startswith("_semantic_")
            }
            catalogs.append((manager, state))
            for alias in manager._semantic_bindings:
                entry = manager._datasets.get(alias) or manager._policy_hidden.get(alias)
                if entry is not None:
                    semantic_slots.append((entry, entry._frame_slots.copy(), entry._semantic_published.copy()))

        def restore() -> None:
            # A rejected Navigator save has already disabled middleware retries.
            dirty = session.is_changed
            for key in keys() - previous.keys():
                session.pop(key, None)
            session.update(previous)
            for manager, state in catalogs:
                # The catalog fingerprint index is created lazily on the first sync.
                vars(manager).pop("_catalog_applied", None)
                vars(manager).update(state)
            for entry, slots, published in semantic_slots:
                entry._frame_slots = slots
                entry._semantic_published = published
            session.is_changed = dirty

        return restore

    def get_active_dataset_context(self, request_session: Any, agent_name: str) -> Optional[str]:
        """Return the session's last activated dataset context for an agent, if present."""
        if request_session is None:
            return None
        value = request_session.get(self.get_session_key(agent_name, "dataset_context"))
        return value if isinstance(value, str) and value else None

    def set_active_dataset_context(self, request_session: Any, agent_name: str, context: Optional[str]) -> None:
        """Set an agent's active dataset context, removing the pointer when context is None."""
        if request_session is None:
            return
        key = self.get_session_key(agent_name, "dataset_context")
        if context is None:
            request_session.pop(key, None)
        else:
            request_session[key] = context

    @staticmethod
    def _resolve_data_catalog(agent_dm: Any) -> Optional[DataCatalog]:
        """Return the normalized ``DataCatalog`` configured on ``agent_dm``, if any."""
        if agent_dm is None:
            return None
        raw_catalog = getattr(agent_dm, "data_catalog", None)
        if raw_catalog is None:
            return None
        if isinstance(raw_catalog, DataCatalog):
            return raw_catalog
        if isinstance(raw_catalog, (CatalogGrant, dict)):
            return DataCatalog.from_config(raw_catalog)
        return None

    @staticmethod
    def new_session_dataset_manager(agent_dm: Any) -> DatasetManager:
        """Build an empty session DatasetManager that keeps the agent manager's settings and guards.

        Dataset tool calls of a request are served by the session manager (FEAT-949), so it must enforce the
        same policy, data-plane guards, catalog configuration, and query slug loader as the agent's manager.

        Args:
            agent_dm: The agent's DatasetManager, or ``None``.

        Returns:
            A new DatasetManager with an empty dataset registry.
        """
        catalog = UserObjectsHandler._resolve_data_catalog(agent_dm)
        session_dm = DatasetManager(
            df_prefix=getattr(agent_dm, "df_prefix", "df"),
            generate_guide=getattr(agent_dm, "generate_guide", False),
            include_summary_stats=getattr(agent_dm, "include_summary_stats", False),
            auto_detect_types=getattr(agent_dm, "auto_detect_types", True),
            policy_guard=getattr(agent_dm, "_policy_guard", None),
            dataplane_guard=getattr(agent_dm, "_dataplane_guard", None),
            usage_rules=getattr(agent_dm, "_usage_rules", None),
            expose_admin_tools=getattr(agent_dm, "expose_admin_tools", False),
            data_catalog=catalog,
        )
        query_loader = getattr(agent_dm, "_query_loader", None)
        if query_loader is not None:
            session_dm.set_query_loader(query_loader)
        if isinstance(agent_dm, DatasetManager):
            session_dm._redis_owner = agent_dm
        return session_dm

    def _query_slugs_key(self, agent_name: str, context: Optional[str]) -> str:
        """Return the session key of the user-added query slugs of one catalog."""
        return f"{self.get_dataset_session_key(agent_name, context)}_query_slugs"

    def remember_query_slug(
        self,
        request_session: Any,
        agent_name: str,
        context: Optional[str],
        name: str,
        slug: str,
        description: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a user-added query slug as plain session data.

        Session DatasetManagers are in-memory objects the session storage does not persist; this record is
        what lets a rebuilt catalog get the slug back on a later request.
        """
        if request_session is None:
            return
        key = self._query_slugs_key(agent_name, context)
        records = dict(request_session.get(key) or {})
        records[name] = {"slug": slug, "description": description or "", "metadata": dict(metadata or {})}
        request_session[key] = records  # reassigned so the session is marked changed

    def forget_query_slug(self, request_session: Any, agent_name: str, context: Optional[str], name: str) -> None:
        """Drop the record of a user-added query slug, if any."""
        if request_session is None:
            return
        key = self._query_slugs_key(agent_name, context)
        records = dict(request_session.get(key) or {})
        if records.pop(name, None) is not None:
            request_session[key] = records

    def restore_query_slugs(
        self, dataset_manager: DatasetManager, request_session: Any, agent_name: str, context: Optional[str] = None
    ) -> None:
        """Re-register the recorded user-added query slugs on a freshly built catalog."""
        if request_session is None:
            return
        records = request_session.get(self._query_slugs_key(agent_name, context)) or {}
        for name, record in records.items():
            if dataset_manager.get_dataset_entry(name) is not None or name in dataset_manager._datasets:
                continue
            try:
                dataset_manager.add_query(
                    name,
                    record["slug"],
                    description=record.get("description", ""),
                    metadata=dict(record.get("metadata") or {}),
                )
            except Exception as exc:  # noqa: BLE001 - one bad record must not lose the rest of the catalog.
                self.logger.warning("Could not restore query slug dataset '%s' (%s)", name, type(exc).__name__)

    async def _add_mcp_servers_to_tool_manager(self, tool_manager: ToolManager, mcp_configs: list) -> None:
        """
        Add MCP servers directly to a ToolManager instance.

        Args:
            tool_manager: ToolManager instance to configure
            mcp_configs: List of MCP server configurations
        """
        for config_dict in mcp_configs:
            try:
                config = MCPServerConfig(
                    name=config_dict.get("name"),
                    url=config_dict.get("url"),
                    auth_type=config_dict.get("auth_type"),
                    auth_config=config_dict.get("auth_config", {}),
                    headers=config_dict.get("headers", {}),
                    allowed_tools=config_dict.get("allowed_tools"),
                    blocked_tools=config_dict.get("blocked_tools"),
                )
                tools = await tool_manager.add_mcp_server(config)
                self.logger.info("Added MCP server '%s' with %s tools to ToolManager", config.name, len(tools))
            except Exception as e:
                self.logger.error("Failed to add MCP server to ToolManager: %s", e)

    async def configure_tool_manager(
        self,
        data: Dict[str, Any],
        request_session: Any,
        agent_name: str = None,
        user_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> tuple[Union[ToolManager, None], List[Dict[str, Any]]]:
        """
        Configure a ToolManager from request payload or session.

        This method handles:
        1. Extracting tool configuration from request data
        2. Creating or retrieving existing ToolManager from session
        3. Registering ordinary tools and returning MCP configs for caller-owned authorization
        4. Persisting the ToolManager back to session
        5. Cold-session hydration from DocumentDB when user_id and agent_id
           are provided and no ToolManager exists in the session.

        Args:
            data: Request body data (will be mutated - tool_config, tools,
                  mcp_servers keys will be popped)
            request_session: Session object for storing/retrieving ToolManager
            agent_name: Agent name used to namespace the session key
            user_id: Authenticated user identifier used for cold-session
                hydration (optional; hydration skipped when absent).
            agent_id: Agent identifier retained for caller compatibility
                (optional; hydration skipped when absent).

        Returns:
            Tuple of (ToolManager or None, remaining mcp_servers list)

        Raises:
            ValueError: If tool_config is not a valid object or configuration is invalid
        """
        session_key = self.get_session_key(agent_name, "tool_manager")
        config_key = self.get_session_key(agent_name, "tool_config")

        tool_config_payload = data.pop("tool_config", None)
        tools_payload = data.pop("tools", None)
        mcp_servers = data.pop("mcp_servers", [])
        tool_manager = None

        if tool_config_payload is not None or tools_payload is not None:
            if tool_config_payload is not None and not isinstance(tool_config_payload, dict):
                raise ValueError("tool_config must be an object.")

            config_payload = {}
            if isinstance(tool_config_payload, dict):
                config_payload.update(tool_config_payload)
            if tools_payload is not None:
                config_payload["tools"] = tools_payload
            # AgentTalk owns authorization, secret validation and the client lifetime.
            mcp_servers = config_payload.pop("mcp_servers", mcp_servers)

            try:
                tool_config = ToolConfig(**config_payload)
            except ValidationError as exc:
                raise ValueError(f"Invalid tool configuration: {exc}") from exc

            # Check if there's an existing tool_manager in session to extend
            if request_session is not None:
                existing_tm = request_session.get(session_key)
                # Note: Use 'is not None' because ToolManager.__bool__
                # returns False when empty (no tools registered)
                if existing_tm is not None and isinstance(existing_tm, ToolManager):
                    tool_manager = existing_tm
                else:
                    tool_manager = ToolManager(debug=True)
            else:
                tool_manager = ToolManager(debug=True)

            if tool_config.tools:
                tool_manager.register_tools(tool_config.tools)

            if request_session is not None:
                request_session[session_key] = tool_manager
                request_session[config_key] = tool_config.model_dump(exclude={"mcp_servers"})

            return tool_manager, mcp_servers

        if request_session:
            tool_manager = request_session.get(session_key)

        # Cold-session hydration: re-add OAuth toolkits that were persisted in
        # DocumentDB but are missing from the (empty/new) session.
        if tool_manager is None and user_id and agent_id:
            tool_manager = await self._hydrate_oauth_toolkits(user_id, agent_id, session_key, request_session)

        if tool_manager is None and not (user_id and agent_id):
            self.logger.warning(
                "Skipping OAuth toolkit hydration: missing %s",
                "user_id" if not user_id else "agent_id",
            )

        return tool_manager, mcp_servers

    async def _hydrate_oauth_toolkits(
        self,
        user_id: str,
        agent_id: str,
        session_key: str,
        request_session: Any,
    ) -> Optional[ToolManager]:
        """Re-populate OAuth toolkits from DocumentDB on a cold session.

        Reads active principal connection rows for *user_id* and registers each
        provider toolkit via the provider's
        :meth:`~parrot.integrations.oauth2.registry.OAuth2Provider.toolkit_factory`.

        The resulting :class:`~parrot.tools.manager.ToolManager` is persisted
        back to *request_session* under *session_key* so subsequent requests
        benefit from the warm session.

        Returns:
            A populated :class:`~parrot.tools.manager.ToolManager`, or ``None``
            if DocumentDB returned no active connections or an error occurred.
        """
        try:
            connections = [row for row in await list_users_integrations(user_id) if row.status == "active"]
            if not connections:
                return None

            tool_manager = ToolManager(debug=True)
            registry = OAuth2ProviderRegistry()
            for row in connections:
                provider = registry.get(row.provider)
                if provider is None:
                    self.logger.warning(
                        "Unknown OAuth provider %r in principal connections " "(user=%s agent=%s) — skipping",
                        row.provider,
                        user_id,
                        agent_id,
                    )
                    continue
                toolkit_factory = provider.toolkit_factory
                if toolkit_factory is None:
                    self.logger.warning(
                        "OAuth provider %r has no toolkit factory (user=%s agent=%s) — skipping",
                        row.provider,
                        user_id,
                        agent_id,
                    )
                    continue
                # The connection provider is the toolkit name for hydration.
                if tool_manager.get_tool(row.provider) is not None:
                    continue
                resolver = OAuthCredentialResolver(provider.manager)
                toolkit = toolkit_factory(resolver)
                if toolkit is None:
                    self.logger.warning(
                        "OAuth provider %r toolkit factory returned None (user=%s agent=%s) — skipping",
                        row.provider,
                        user_id,
                        agent_id,
                    )
                    continue
                tool_manager.register_toolkit(toolkit)
                self.logger.debug(
                    "Hydrated toolkit %r for user=%s agent=%s",
                    row.provider,
                    user_id,
                    agent_id,
                )

            if request_session is not None:
                request_session[session_key] = tool_manager

            return tool_manager
        except Exception:  # noqa: BLE001
            self.logger.exception(
                "Failed to hydrate OAuth toolkits for user=%s agent=%s — " "proceeding without hydration",
                user_id,
                agent_id,
            )
            return None

    async def configure_dataset_manager(
        self,
        request_session: Any,
        agent: "PandasAgent",
        agent_name: str = None,
        context: Optional[str] = None,
        *,
        request: Optional[Any] = None,
        scope: Optional[RequestScope] = None,
        permission_context: Optional[Any] = None,
    ) -> DatasetManager:
        """
        Get or create a session-scoped DatasetManager for the user.

        When the agent's DatasetManager configures ``data_catalog``, this resolves the trusted
        server :class:`RequestScope` (via ``scope``, ``get_scope_resolver(request.app)``; anonymous
        without either), builds a per-caller :class:`CallerScope`, and hydrates a
        session-owned DatasetManager from ``view.datasources()`` via
        ``_register_context_datasources`` before any context-profile rejection. The shared
        agent manager is never mutated.

        Otherwise, this method handles:
        1. Delegating declared dataset contexts to ``_configure_context_dataset_manager``
        2. Checking for an existing DatasetManager in session
        3. Creating a new DatasetManager and copying agent entries if not found
        4. Persisting the DatasetManager to session

        Args:
            request_session: Session object for storing/retrieving DatasetManager
            agent: PandasAgent instance that may have a DatasetManager with datasets
            agent_name: Agent name used to namespace the session key.
                        If not provided, uses agent.name
            context: Optional dataset context name. Builds or returns that context's
                DatasetManager when supplied (or partitions a catalog-hydrated session key).
            request: Optional aiohttp request used to resolve ``RequestScope`` via
                ``get_scope_resolver(request.app)``.
            scope: Optional already-resolved trusted server ``RequestScope``.
            permission_context: Optional ``PermissionContext`` forwarded to
                ``CallerScope.from_request_scope`` for PBAC clearance resolution.

        Returns:
            DatasetManager instance (either existing from session or newly created)

        Raises:
            UnknownDatasetContextError: If the agent has no ``data_catalog`` and does not
                declare the requested context.
        """
        agent_dm = getattr(agent, "_dataset_manager", None)
        catalog = self._resolve_data_catalog(agent_dm)
        if catalog is not None:
            return await self._configure_catalog_dataset_manager(
                request_session,
                agent,
                agent_name,
                context,
                catalog,
                request=request,
                scope=scope,
                permission_context=permission_context,
            )

        if context is not None:
            return await self._configure_context_dataset_manager(request_session, agent, agent_name, context)

        session_key = self.get_session_key(agent_name or getattr(agent, "name", None), "dataset_manager")

        # Check for existing DatasetManager in session
        if request_session is not None:
            existing_dm = request_session.get(session_key)
            if existing_dm and isinstance(existing_dm, DatasetManager):
                # Offer datasets the agent gained since this catalog was built; removed ones stay removed.
                self.inherit_agent_state(existing_dm, getattr(agent, "_dataset_manager", None), self._share_entry)
                self.logger.debug("Using existing DatasetManager from session: %s", session_key)
                return existing_dm

        # Create new DatasetManager inheriting config from the agent's DM
        agent_dm = getattr(agent, "_dataset_manager", None)
        user_dm = self.new_session_dataset_manager(agent_dm)
        self.logger.debug("Created new DatasetManager for session: %s", session_key)

        # Copy ALL dataset entries from agent's DatasetManager — including
        # unloaded table sources.  Only copying loaded DataFrames (the old
        # behaviour) caused fetch_dataset on table sources to operate on the
        # original DM while the sync callback read from the user DM, leading
        # to missing variables in the REPL namespace.
        self.inherit_agent_state(user_dm, agent_dm, self._share_entry)

        self.restore_query_slugs(user_dm, request_session, agent_name or getattr(agent, "name", None))

        # Save to session
        if request_session is not None:
            request_session[session_key] = user_dm
            self.logger.debug("Saved DatasetManager to session: %s", session_key)

        return user_dm

    @staticmethod
    def _share_entry(name: str, entry: DatasetEntry) -> DatasetEntry:
        """Return the entry a default chat catalog holds for one of the agent's datasets."""
        # Share the same DatasetEntry reference — the entry holds a source object (TableSource,
        # InMemorySource, …) and optionally a loaded DataFrame, so fetches see the same cache/source.
        if not getattr(entry.source, "self_governed", False):
            return entry
        # FEAT-880: never share a governed entry or its rows across sessions.
        return UserObjectsHandler._copy_without_frame(name, entry, request_scoped_copy(entry.source))

    @staticmethod
    def _copy_without_frame(name: str, entry: DatasetEntry, source: Any) -> DatasetEntry:
        """Return a session-owned copy of ``entry`` that reads ``source`` and holds no rows yet."""
        return DatasetEntry(
            name=name,
            description=entry.description,
            source=source,
            metadata=dict(entry.metadata or {}),
            is_active=entry.is_active,
            auto_detect_types=entry.auto_detect_types,
            cache_ttl=entry.cache_ttl,
            no_cache=entry.no_cache,
            computed_columns=list(entry._computed_columns),
            usage_guidance={k: list(v) for k, v in (entry.usage_guidance or {}).items()},
            protected=entry.protected,
        )

    def inherit_agent_state(
        self,
        dataset_manager: DatasetManager,
        agent_dm: Optional[DatasetManager],
        copy_entry: Callable[[str, DatasetEntry], DatasetEntry],
    ) -> None:
        """Give a default session catalog the agent's datasets, filter definitions and files.

        Context catalogs never call this: they hold only what their profile and the user add.

        Args:
            dataset_manager: The default session catalog.
            agent_dm: The agent's DatasetManager, if any.
            copy_entry: Builds the session entry for one agent dataset.
        """
        if agent_dm is None:
            return
        for name, entry in list((getattr(agent_dm, "_datasets", None) or {}).items()):
            if name in dataset_manager._inherited_names:
                continue
            dataset_manager._inherited_names.add(name)
            if name in dataset_manager._datasets:
                continue
            try:
                composite = find_composite(entry.source)
                if composite is not None:
                    # Components (and any joined rows) must come from this catalog, after its policy.
                    source = dataset_manager._make_source(composite.rebind(dataset_manager))
                    dataset_manager._datasets[name] = self._copy_without_frame(name, entry, source)
                else:
                    dataset_manager._datasets[name] = copy_entry(name, entry)
                self.logger.debug("Copied dataset entry '%s' from agent to user DatasetManager", name)
            except Exception as exc:  # noqa: BLE001 - one uncopyable entry must not drop the others.
                self.logger.warning("Failed to clone dataset '%s' from agent: %s", name, exc)
        for attribute in ("_filter_defs", "_file_entries"):
            own = getattr(dataset_manager, attribute)
            for key, value in dict(getattr(agent_dm, attribute, None) or {}).items():
                own.setdefault(key, value)

    async def _resolve_request_scope(
        self,
        request_session: Any,
        *,
        request: Optional[Any] = None,
        scope: Optional[RequestScope] = None,
    ) -> RequestScope:
        """Resolve a trusted server ``RequestScope`` for session catalog hydration."""
        if scope is not None:
            return scope
        if request is not None:
            try:
                return await get_scope_resolver(getattr(request, "app", None)).resolve(request)
            except web.HTTPException:
                raise
            except Exception as exc:  # noqa: BLE001 - fail closed to anonymous scope on resolver error
                self.logger.warning(
                    "Could not resolve request scope for catalog hydration (%s); defaulting to anonymous",
                    type(exc).__name__,
                )
                return EMPTY_SCOPE
        # Only the host's resolver decides who the caller is; without a request, public entries only.
        return EMPTY_SCOPE

    @staticmethod
    def _extract_roles_from_mapping(mapping: Any) -> set[str]:
        """Extract non-empty string role names from a session-like mapping."""
        roles: set[str] = set()
        if mapping is None or not hasattr(mapping, "get"):
            return roles
        try:
            raw_roles = mapping.get("roles")
            if isinstance(raw_roles, (list, tuple, set, frozenset)):
                roles.update(r for r in raw_roles if isinstance(r, str) and r)
            userinfo = mapping.get(AUTH_SESSION_OBJECT)
            if isinstance(userinfo, dict):
                nested_roles = userinfo.get("roles")
                if isinstance(nested_roles, (list, tuple, set, frozenset)):
                    roles.update(r for r in nested_roles if isinstance(r, str) and r)
        except Exception:  # noqa: BLE001 - fail closed without leaking session backend errors
            pass
        return roles

    @classmethod
    def _build_permission_context(
        cls,
        resolved_scope: RequestScope,
        request_session: Any,
        *,
        request: Optional[Any] = None,
        permission_context: Optional[Any] = None,
    ) -> Optional[PermissionContext]:
        """Build or reuse a ``PermissionContext`` aligned with ``resolved_scope``."""
        if permission_context is not None:
            return permission_context
        if not resolved_scope.user_id:
            return None

        roles: set[str] = set()
        user = getattr(request, "user", None) if request is not None else None
        if user is not None:
            raw_user_roles = getattr(user, "roles", None)
            if isinstance(raw_user_roles, (list, tuple, set, frozenset)):
                roles.update(r for r in raw_user_roles if isinstance(r, str) and r)

        if request is not None and hasattr(request, "get"):
            try:
                roles.update(cls._extract_roles_from_mapping(request.get("NAV_SESSION")))
            except Exception:  # noqa: BLE001 - fail closed on non-mapping request doubles
                pass

        roles.update(cls._extract_roles_from_mapping(request_session))

        if not roles:
            ambient = _pctx_var.get()
            if ambient is not None:
                ambient_session = getattr(ambient, "session", None)
                if ambient_session is not None and getattr(ambient_session, "user_id", None) == resolved_scope.user_id:
                    return ambient

        tenant_id = resolved_scope.tenant or (
            next(iter(sorted(resolved_scope.tenants))) if resolved_scope.tenants else resolved_scope.user_id
        )
        return PermissionContext(
            session=UserSession(
                user_id=resolved_scope.user_id,
                tenant_id=tenant_id,
                roles=frozenset(roles),
                metadata={
                    "groups": sorted(resolved_scope.groups),
                    "programs": sorted(resolved_scope.tenants),
                },
            ),
            channel="http",
        )

    def _catalog_session_key(
        self,
        agent_name: Optional[str],
        context: Optional[str],
        caller: CallerScope,
        effective_tenants: frozenset[str],
    ) -> str:
        """Return a session key partitioned by agent, context, caller identity, roles and tenants."""
        base_key = self.get_dataset_session_key(agent_name, context)
        pctx = caller.permission_context
        pctx_session = getattr(pctx, "session", None) if pctx is not None else None
        pctx_roles = getattr(pctx_session, "roles", ()) if pctx_session is not None else ()
        roles = sorted(set(caller.roles) | {r for r in pctx_roles if isinstance(r, str) and r})
        payload = json.dumps(
            [
                caller.user_id,
                caller.active_tenant,
                sorted(effective_tenants),
                sorted(caller.groups),
                roles,
                caller.is_superuser,
            ],
            separators=(",", ":"),
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
        return f"{base_key}:catalog:{digest}"

    async def _configure_catalog_dataset_manager(
        self,
        request_session: Any,
        agent: "PandasAgent",
        agent_name: Optional[str],
        context: Optional[str],
        catalog: DataCatalog,
        *,
        request: Optional[Any] = None,
        scope: Optional[RequestScope] = None,
        permission_context: Optional[Any] = None,
    ) -> DatasetManager:
        """Build or reuse a session DatasetManager hydrated from a configured DataCatalog.

        Resolves the trusted server ``RequestScope``, adapts it via
        ``CallerScope.from_request_scope``, and registers ``view.datasources()`` on a
        session-owned manager using ``_register_context_datasources`` so query slugs stay lazy
        and failing descriptors are isolated and retried on subsequent calls. With an enabled
        public snapshot policy, the view's query slugs register unprotected through the trusted
        replay so the agent can seed them from shared snapshots (FEAT-1034).

        Session catalog replay alone cannot detect model or policy reloads. After ordinary
        synchronization, semantic aliases are rebound with the current request context,
        revoked entries are cleared, and old frames are revalidated before the session is
        exposed (FEAT-1049, AC5).
        """
        name = agent_name or getattr(agent, "name", None)
        agent_dm = getattr(agent, "_dataset_manager", None)
        resolved_scope = await self._resolve_request_scope(request_session, request=request, scope=scope)
        pctx = self._build_permission_context(
            resolved_scope,
            request_session,
            request=request,
            permission_context=permission_context,
        )
        caller = CallerScope.from_request_scope(resolved_scope, pctx=pctx)
        grant_tenant = catalog.grant.tenant if catalog.grant is not None else None
        effective_tenants = caller.effective_tenants(grant_tenant)
        canonical_agent_id = self._canonical_catalog_agent_id(request, name)
        association_caller = self._narrow_association_caller(caller, effective_tenants)
        evaluator = self._catalog_source_evaluator(request)
        context_label = context or "data_catalog"
        session_key = self._catalog_session_key(name, context, caller, effective_tenants)

        catalog_keys: dict[tuple[str, str | None, str], set[str]] = {}
        if association_caller is not None and canonical_agent_id:
            try:
                _, shared_tables = await catalog._load_slug_keys()
                for kind, source_tenant, slug, tenant_key in shared_tables:
                    catalog_keys.setdefault((kind, source_tenant, slug), set()).add(tenant_key)
            except Exception:  # noqa: BLE001 - association replay fails closed on unavailable guard metadata.
                self.logger.warning("Catalog association confinement lookup failed", exc_info=True)
                association_caller = None

        async def can_read(entry: Any) -> bool:
            """Authorize and confine one association against its current source definition."""
            if association_caller is None or not canonical_agent_id:
                return False
            association = (entry.metadata or {}).get("catalog_association")
            if not isinstance(association, Mapping):
                return False
            source_tenant = entry.source_tenant
            origin = "public" if source_tenant is None else source_tenant
            source_kind = "public" if source_tenant is None else "tenant"
            tenant = association_caller.active_tenant
            if tenant is None:
                return False
            with bind_source_evaluator(evaluator):
                if (
                    await source_allowed(
                        association_caller,
                        origin,
                        entry.payload.slug,
                        agent_id=canonical_agent_id,
                        attach=False,
                    )
                    is not True
                ):
                    return False
            record, failed = await _load_source(entry.payload.slug, source_kind, tenant)
            if failed or record is None:
                return False
            if association.get("reference") == "private":
                return getattr(record, "program_slug", None) == tenant
            if entry.tenant not in (None, getattr(record, "program_slug", None)):
                return False
            requires_confinement = entry.tenant_key is not None or bool(
                catalog_keys.get(("query_slug", source_tenant, entry.payload.slug))
            )
            return not requires_confinement or bool(getattr(record, "is_multiquery", False) or applies_filters(record))

        resolve_started = time.perf_counter()
        try:
            with bind_source_evaluator(evaluator):
                view = await catalog.resolve_for_agent(caller, canonical_agent_id, can_read)
        finally:
            from parrot.observability.turn import current_turn_recorder

            recorder = current_turn_recorder()
            if recorder is not None:
                recorder.add("catalog_resolution_ms", (time.perf_counter() - resolve_started) * 1000)
        descriptors = view.datasources()
        trusted_slugs = self._trusted_catalog_slugs(agent, agent_dm, view)

        user_dm = request_session.get(session_key) if request_session is not None else None
        if not isinstance(user_dm, DatasetManager):
            user_dm = self.new_session_dataset_manager(agent_dm)
        await self._sync_catalog_datasources(user_dm, descriptors, context_label, trusted_slugs=trusted_slugs)
        self._bind_associated_catalog_entries(
            user_dm, descriptors, catalog, association_caller, canonical_agent_id, can_read
        )

        # FEAT-1049, AC5: Rebind semantic aliases after per-session catalog sync.
        # Copy trusted host references and validated declarations into the private manager,
        # then rebind with the current request context. Clear revoked aliases and revalidate
        # old frames before the session is exposed.
        await self._reconcile_semantic_aliases(user_dm, agent_dm, caller)

        if request_session is not None:
            request_session[session_key] = user_dm
        return user_dm

    @staticmethod
    def _canonical_catalog_agent_id(request: Optional[Any], fallback: Optional[str]) -> Optional[str]:
        """Return the route's canonical registry identifier, preserving direct-call compatibility."""
        match_info = getattr(request, "match_info", None)
        route_agent_id = match_info.get("agent_id") if match_info is not None else None
        return route_agent_id if isinstance(route_agent_id, str) and route_agent_id else fallback

    @staticmethod
    def _narrow_association_caller(caller: CallerScope, effective_tenants: frozenset[str]) -> Optional[CallerScope]:
        """Return the single active membership required by the source authorization contract."""
        if len(effective_tenants) != 1:
            return None
        (tenant,) = effective_tenants
        return CallerScope(
            user_id=caller.user_id,
            tenants=frozenset({tenant}),
            active_tenant=tenant,
            groups=caller.groups,
            roles=caller.roles,
            is_superuser=caller.is_superuser,
            permission_context=caller.permission_context,
        )

    @staticmethod
    def _catalog_source_evaluator(request: Optional[Any]) -> Any:
        """Return the request application's configured strict source evaluator, if any."""
        app = getattr(request, "app", None)
        abac = app.get("abac") if app is not None else None
        return getattr(abac, "_evaluator", None) or getattr(abac, "evaluator", None)

    def _bind_associated_catalog_entries(
        self,
        dataset_manager: DatasetManager,
        descriptors: Sequence[Any],
        catalog: DataCatalog,
        caller: Optional[CallerScope],
        agent_id: Optional[str],
        can_read: Callable[[Any], Awaitable[bool]],
    ) -> None:
        """Bind fresh reader checks to the protected association entries in one session manager."""
        if caller is None or not agent_id:
            return
        # Only what the catalog sync registered: a failed entry, or a user's own dataset under
        # the same name, has nothing to guard and must not fail the request.
        applied = getattr(dataset_manager, "_catalog_applied", {})
        for descriptor in descriptors:
            entry = dataset_manager._datasets.get(descriptor.name)
            if descriptor.name not in applied or entry is None or not entry.protected:
                continue
            association = (getattr(descriptor, "metadata", None) or {}).get("catalog_association")
            association_id = association.get("association_id") if isinstance(association, Mapping) else None
            if not association_id:
                continue

            async def checker(
                binding: Any, *, name: str = descriptor.name, applied: str = descriptor.model_dump_json()
            ) -> bool:
                """Require the same association, unchanged, to remain visible to the current session reader."""

                async def this_one(entry: Any) -> bool:
                    # Each dataset checks only its own source, so lookups grow linearly.
                    association = (entry.metadata or {}).get("catalog_association") or {}
                    return association.get("association_id") == binding and await can_read(entry)

                view = await catalog.resolve_for_agent(caller, agent_id, this_one)
                if not any(
                    entry.exposed_name == name
                    and (entry.entry.metadata or {}).get("catalog_association", {}).get("association_id") == binding
                    for entry in view.entries
                ):
                    return False
                # A changed definition (a tightened permanent filter, for one) hides the frame loaded under
                # the old one until the next reconcile registers the new descriptor.
                return any(item.name == name and item.model_dump_json() == applied for item in view.datasources())

            dataset_manager.bind_associated_dataset(descriptor.name, association_id, checker)

    @staticmethod
    def _trusted_catalog_slugs(agent: Any, agent_dm: Any, view: CatalogView) -> Optional[Dict[str, str]]:
        """Map exposed names to catalog entry ids of the view's query slugs when snapshots are enabled.

        Public snapshot adoption skips protected entries, so with an enabled snapshot policy the
        server-resolved query slugs register lazily and unprotected, as ``DatasetManager.load_catalog``
        does (FEAT-1034). Provenance comes from the resolved view, never from descriptor metadata.
        The policy is the agent manager's explicit one first, then the agent default (an explicit
        disable wins); the session manager receives it only when the agent adopts snapshots.

        Args:
            agent: The agent serving the request.
            agent_dm: The agent's DatasetManager, or ``None``.
            view: The catalog view resolved for the trusted caller.

        Returns:
            The trusted mapping, or ``None`` to keep the protected registration of every query slug.
        """
        policy = getattr(agent_dm, "dataset_cache_policy", None)
        if policy is None:
            policy = getattr(agent, "dataset_cache_policy", None)
        if not isinstance(policy, DatasetCachePolicy) or not policy.enabled:
            return None
        return {
            resolved.exposed_name: resolved.entry.entry_id
            for resolved in view.entries
            if resolved.entry.payload.kind == "query_slug"
            and resolved.entry.entry_id
            and "catalog_association" not in (resolved.entry.metadata or {})
        }

    async def _sync_catalog_datasources(
        self,
        dataset_manager: DatasetManager,
        descriptors: Sequence[Any],
        context: str,
        *,
        trusted_slugs: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Make a session manager match the caller's current catalog view.

        Datasets whose entry was revoked or changed are dropped, new and previously failed ones are
        registered, and a dataset the user removed or added under the same name is left alone.
        ``trusted_slugs`` (from :meth:`_trusted_catalog_slugs`) selects the query slugs that register
        unprotected for public snapshot adoption.
        """
        current = {descriptor.name: descriptor.model_dump_json() for descriptor in descriptors}
        applied: Dict[str, str] = getattr(dataset_manager, "_catalog_applied", {})
        for name, fingerprint in list(applied.items()):
            if current.get(name) != fingerprint:
                dataset_manager._datasets.pop(name, None)
                dataset_manager._policy_hidden.pop(name, None)
                del applied[name]

        pending = [d for d in descriptors if d.name not in applied and d.name not in dataset_manager._datasets]
        failed: List[Any] = []
        if pending:
            registered = await self._register_context_datasources(
                dataset_manager, pending, context, failed, trusted_slugs=trusted_slugs
            )
            applied.update({name: current[name] for name in registered if name in current})
            self.logger.debug("Catalog datasets registered for '%s': %s", context, registered)
        dataset_manager._catalog_applied = applied
        dataset_manager._pending_descriptors = failed

    async def _reconcile_semantic_aliases(
        self,
        session_dm: DatasetManager,
        agent_dm: Any,
        caller: CallerScope,
    ) -> None:
        """Reconcile semantic aliases after per-session catalog sync (FEAT-1049, AC5).

        Copies trusted host references and validated declarations into the private manager,
        then rebinds with the current request context. Clears revoked aliases and revalidates
        old frames before the session is exposed.

        Args:
            session_dm: The session DatasetManager to reconcile.
            agent_dm: The agent's DatasetManager, or ``None``.
            caller: The authenticated caller scope for live authorization checks.
        """
        if not isinstance(agent_dm, DatasetManager):
            return

        # Copy the host-owned toolkit and connection mapping from the agent manager.
        # A reused session must also forget a toolkit the agent no longer has.
        toolkit = agent_dm._semantic_toolkit
        if toolkit is not None:
            session_dm.set_semantic_toolkit(toolkit, connections=agent_dm._semantic_connections)
        else:
            session_dm._semantic_toolkit = None

        # Mirror the agent's validated declarations exactly, so a removed one is also removed here.
        declared = {
            alias: session_dm._semantic_requirement_copy(requirement)
            for alias, requirement in agent_dm._semantic_requirements.items()
        }
        session_dm._semantic_aliases.difference_update(set(session_dm._semantic_requirements) - set(declared))
        session_dm._semantic_aliases.update(declared)
        session_dm._semantic_requirements = declared

        # Rebind with the current request caller, even when no physical descriptor changed: this
        # drops revoked or undeclared aliases and never replaces a user or catalog dataset.
        if declared or session_dm._semantic_bindings:
            await session_dm._bind_semantic_datasets(caller)

    async def _configure_context_dataset_manager(
        self, request_session: Any, agent: "PandasAgent", agent_name: Optional[str], context: str
    ) -> DatasetManager:
        """Return a context's session DatasetManager, creating it from its profile once.

        Raises:
            UnknownDatasetContextError: If the agent does not declare the requested context.
        """
        name = agent_name or getattr(agent, "name", None)
        agent_dm = getattr(agent, "_dataset_manager", None)
        profiles = getattr(agent_dm, "contexts", None) or {}
        if context not in profiles:
            raise UnknownDatasetContextError(f"Agent '{name}' declares no dataset context '{context}'.")

        session_key = self.get_dataset_session_key(name, context)
        if request_session is not None:
            existing = request_session.get(session_key)
            if isinstance(existing, DatasetManager):
                if existing._pending_descriptors:
                    # Retry only what failed, keeping whatever the user changed in this catalog.
                    pending = [d for d in existing._pending_descriptors if d.name not in existing._datasets]
                    failed: List[Any] = []
                    await self._register_context_datasources(existing, pending, context, failed)
                    existing._pending_descriptors = failed
                return existing

        user_dm = self.new_session_dataset_manager(agent_dm)
        registered = await self._register_context_datasources(
            user_dm, profiles[context], context, user_dm._pending_descriptors
        )
        self.restore_query_slugs(user_dm, request_session, name, context)
        self.logger.debug(
            "Built DatasetManager for context '%s' (%d datasets): %s", context, len(registered), session_key
        )
        if request_session is not None:
            request_session[session_key] = user_dm
        return user_dm

    async def _register_context_datasources(
        self,
        dataset_manager: DatasetManager,
        profile: Sequence[Any],
        context: str,
        failed: Optional[List[Any]] = None,
        *,
        trusted_slugs: Optional[Mapping[str, str]] = None,
    ) -> List[str]:
        """Register a context profile, retaining query slugs as lazy DatasetManager entries.

        Args:
            dataset_manager: The context catalog being built.
            profile: Datasource descriptors of the context.
            context: Context name, for logging.
            failed: When supplied, receives every valid descriptor that did not register, to retry later.
                Invalid descriptors are permanent failures and are not collected.
            trusted_slugs: Exposed name to catalog entry id of a server-resolved view. A query slug
                whose name and ``catalog_entry_id`` both match registers lazily and unprotected so a
                public snapshot can seed it (FEAT-1034); every other query slug stays protected.

        Returns:
            The names registered.
        """
        adapter = TypeAdapter(DatasourceSpec)
        registered: List[str] = []
        for raw in profile:
            descriptor_name = raw.get("name") if isinstance(raw, dict) else getattr(raw, "name", None)
            descriptor = None
            try:
                descriptor = raw if isinstance(raw, BaseModel) else adapter.validate_python(raw)
                descriptor_name = descriptor.name
                entry_id = (descriptor.metadata or {}).get("catalog_entry_id")
                if (
                    descriptor.kind == "query_slug"
                    and trusted_slugs is not None
                    and entry_id
                    and trusted_slugs.get(descriptor.name) == entry_id
                ):
                    # FEAT-1034: unprotected and lazy, still catalog-confined by bind_catalog_source.
                    replayed = await dataset_manager._replay_datasources([descriptor], trusted_slugs=trusted_slugs)
                    registered.extend(replayed)
                    if not replayed and failed is not None:
                        failed.append(descriptor)
                elif descriptor.kind == "query_slug":
                    dataset_manager.add_query(
                        descriptor.name,
                        descriptor.slug,
                        description=descriptor.description,
                        metadata=descriptor.metadata,
                        is_active=descriptor.is_active,
                        permanent_filter=descriptor.permanent_filter,
                    )
                    dataset_manager.bind_catalog_source(descriptor.name, descriptor.metadata)
                    registered.append(descriptor.name)
                else:
                    replayed = await dataset_manager.replay_datasources([descriptor])
                    registered.extend(replayed)
                    # replay_datasources reports an isolated failure by leaving the name out.
                    if not replayed and failed is not None:
                        failed.append(descriptor)
            except Exception as exc:  # noqa: BLE001 - malformed individual descriptors are isolated by design.
                self.logger.warning(
                    "Dataset context '%s': skipped '%s' (%s)", context, descriptor_name, type(exc).__name__
                )
                if failed is not None and descriptor is not None:
                    failed.append(descriptor)
        return registered

    def add_query_slugs(
        self,
        dataset_manager: DatasetManager,
        query_slugs: Sequence["ExtraQuerySlug"],
        request_session: Any = None,
        agent_name: str = "",
        context: Optional[str] = None,
    ) -> tuple[List[str], List[str]]:
        """Add query slugs without replacing existing dataset entries.

        Args:
            dataset_manager: The catalog receiving the slugs.
            query_slugs: Validated slugs to add.
            request_session: When supplied, added slugs are recorded so a rebuilt catalog keeps them.
            agent_name: Agent that owns the catalog.
            context: Dataset context of the catalog, ``None`` for the default one.

        Returns:
            A pair of the added and skipped dataset names, respectively.
        """
        added: List[str] = []
        skipped: List[str] = []
        for item in query_slugs:
            name = item.dataset_name
            if dataset_manager.get_dataset_entry(name) is not None or name in dataset_manager._datasets:
                skipped.append(name)
                continue
            dataset_manager.add_query(name, item.slug, description=item.description)
            self.remember_query_slug(request_session, agent_name, context, name, item.slug, item.description)
            added.append(name)
        return added, skipped
