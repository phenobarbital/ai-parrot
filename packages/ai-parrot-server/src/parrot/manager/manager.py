"""
Chatbot Manager.

Tool for instanciate, managing and interacting with Chatbot through APIs.
"""

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Type, Optional, Tuple, List, TYPE_CHECKING
import importlib.util
from importlib import import_module
from pathlib import Path
import contextlib
import weakref
import mimetypes
import os
import posixpath
import time
import asyncio
import copy
from aiohttp import web
from pydantic import BaseModel, Field
from datamodel.exceptions import ValidationError  # pylint: disable=E0611 # noqa

# Navigator:
from navconfig.logging import logging

# FEAT-153: PBAC agent-access enforcement
from ..auth.agent_guard import enforce_agent_access, AgentAccessDenied  # noqa: F401
from ..auth.session_profile import UserdataConfig

# FEAT-598: default data-plane guard wiring (TASK-3805)
from ..auth.pbac import setup_dataplane_guard
from asyncdb.exceptions import NoDataFound

# FEAT-133: reranker + parent-searcher factories
from ..rerankers.factory import create_reranker
from ..stores.parents.factory import create_parent_searcher
from ..exceptions import ConfigError, ParrotError
from ..bots.abstract import AbstractBot
from ..auth.context import UserContext
from .scoped import BotScope, ScopedBotCache, ScopedBotEntry
from ..bots.basic import BasicBot
from ..bots.chatbot import Chatbot
from ..bots.agent import BasicAgent
from ..handlers.chat import ChatHandler, BotHandler
from ..handlers.agent import AgentTalk
from ..handlers.agent_catalog import AgentCatalogHandler
from ..handlers.a2ui import A2UIHandler
from ..handlers.connection_events import ConnectionEventsHandler
from ..handlers.channel_links import ChannelLinksHandler
from ..handlers.connections import ConnectionsHandler
from ..handlers.integrations import IntegrationsHandler
from ..handlers.infographic import InfographicTalk
from ..handlers.agents.data import DataAnalystHandler
from ..handlers.agents.factory import AgentFactoryHandler
from ..handlers.print_pdf import PrintPDFHandler
from ..handlers.datasets import DatasetManagerHandler
from ..handlers.infographic_recipes import RecipeHandler
from ..handlers.ui_surfaces import UISurfacesHandler
from ..handlers.metric_definitions import MetricDefinitionsHandler
from parrot.handlers.datacatalog import DataCatalogHandler, register_catalog_clearance
from ..handlers.database import (
    DatabaseDriversHandler,
    DatabaseFormatsHandler,
    DatabaseIntentsHandler,
    DatabaseRolesHandler,
    DatabaseSchemasHandler,
)
from ..handlers.chat_interaction import ChatInteractionHandler
from ..handlers.csp import build_report_csp_headers
from ..storage import (
    ChatStorage,
    ArtifactStore,
    build_conversation_backend,
    build_overflow_store,
)
from ..storage.turn_bus import (
    TurnPersistence,
    TurnPersistenceNotConfigured,
    setup_turn_persistence,
    shutdown_turn_persistence,
)
from ..storage.hydration import ChatStorageHydrationSource
from ..memory.hydration import LocalSequenceAllocator, RedisSequenceAllocator
from ..handlers import ChatbotHandler
from ..handlers.bots import ToolList
from ..handlers.config_handler import BotConfigHandler
from ..handlers.testing_handler import BotConfigTestHandler
from ..handlers.dashboard_handler import (
    DashboardHandler,
    DashboardTabHandler,
    _ensure_dashboard_indexes,
)
from ..handlers.models import BotModel, UserBotModel

# Per-user bot HTTP handler (PUT/PATCH/GET/DELETE)
from ..handlers.agents.users import UserAgentHandler

# FEAT-149: Ephemeral user agent handler + tool catalog
from ..handlers.agents.ephemeral import EphemeralUserAgentHandler
from ..handlers.tools_catalog import ToolCatalogHandler
from ..handlers.prompt import PromptTunerHandler
from ..handlers.stream import StreamHandler
from ..handlers.knowledge import AgentKnowledgeHandler
from ..registry import agent_registry, AgentRegistry, BotConfigStorage
from ..registry.registry import AgentKind

# Crew:
from ..bots.flows.crew import AgentCrew
from ..bots.flows.crew.credentials import get_crew_google_api_key
from ..models.crew_definition import CrewDefinition
from ..handlers.crew.handler import CrewHandler
from ..handlers.crew.execution_handler import CrewExecutionHandler
from ..handlers.crew.execution_history_handler import CrewExecutionHistoryHandler
from ..handlers.crew.tool_catalog import CrewToolCatalogHandler
from ..handlers.crew.special_nodes import CrewSpecialNodeCatalogHandler
from ..handlers.crew.redis_persistence import CrewRedis
from ..handlers.crew.postgres_persistence import CrewPostgres
from ..handlers.crew.definition_storage import CrewDefinitionStorage, CrewStorageConflict, CrewStorageUnavailable
from ..handlers.flows.checkpoints import FlowCheckpointHandler
from parrot.bots.flows.core.checkpoint.recovery import get_recovery_service
from ..openapi.config import setup_swagger
from ..conf import (
    AGENT_TALK_SCOPED_AGENTS,
    AGENT_TALK_SCOPED_IDLE_TTL,
    AGENT_TALK_SCOPED_MAX_PER_USER,
    BOT_CLEANUP_TIMEOUT,
    CREW_DEFINITION_MIGRATION,
    CREW_DEFINITION_STORAGE,
    ENABLE_CREWS,
    ENABLE_DATABASE_BOTS,
    ENABLE_DASHBOARDS,
    ENABLE_STRUCTURED_OUTPUT_TRANSPORT,
    ENABLE_REGISTRY_BOTS,
    ENABLE_SWAGGER,
    PARROT_PBAC_POLICY_DIR,
    REDIS_URL,
    default_dsn,
)

# Credentials handler
from ..handlers.credentials import setup_credentials_routes

# Agent Studio — /api/v1/astudio/* route registration (FEAT-467)
from ..handlers.studio import setup_studio_routes
from ..handlers.scope import has_installed_resolver, resolve_request_tenant
from parrot.auth.session_identity import resolve_user_id

# CommCenter bulk notification sender (FEAT-417) — method-based handler,
# mirrors ScrapingInfoHandler's instantiate-then-.setup(app) convention.
from ..handlers.comm_center import CommCenterHandler

# MCP helper handler (discovery, activation, management)
from ..handlers.mcp_helper import setup_mcp_helper_routes

# FEAT-477: agent-as-MCP-server mount (Module 2, TASK-2602)
from ..mcp.agent_mount import AgentMCPMount
from ..mcp.config import AgentMCPMountConfig, MCPServerConfig
from ..mcp.principal_guard import AuditSink, PBACResolver

# Thales research flow handler (FEAT-425): POST + polling + artifact listing
from ..handlers.thales import setup_thales_routes

# Embedded Admin UI (FEAT-468): serves the compiled Svelte 5 SPA when present
from ..server.ui import setup_admin_ui
from ..server.ui.serving import setup_agenttalk_sdk, setup_auth_sdk

# FEAT-146: Web HITL response endpoint + bootstrap
from ..handlers.web_hitl import HITLResponseHandler, setup_web_hitl

# Telegram integration
# Integrations (Telegram, MS Teams) — imported lazily inside on_startup
# because IntegrationBotManager pulls aiogram (~1.5s); we only need it
# when the app starts serving traffic.
if TYPE_CHECKING:
    from parrot.integrations import IntegrationBotManager

    from ..handlers.studio.storage.models import StudioAgentKey
    from .studio_runtime import StudioAgentRuntime


class AgentNotFoundError(ParrotError):
    """Raised by :meth:`BotManager.reload_agent` for an unknown agent name.

    Neither ``self.registry`` nor ``self._bots`` know this name — callers
    (e.g. the Studio reload endpoint, FEAT-467 TASK-2512) map this to
    HTTP 404.
    """


class AgentReloadError(ParrotError):
    """Raised by :meth:`BotManager.reload_agent` when a rebuild fails.

    Raised for a corrupt YAML definition, a module re-import error, an
    invalid database-origin bot config, or an agent whose registration has
    no reloadable origin. The previous registration and instance are left
    untouched — callers (e.g. FEAT-467 TASK-2512) map this to HTTP 422.
    """


class ReloadResult(BaseModel):
    """Outcome of :meth:`BotManager.reload_agent`.

    Attributes:
        name: The reloaded agent's registered name.
        reloaded: Always ``True`` on return — ``reload_agent`` raises
            (:class:`AgentNotFoundError` / :class:`AgentReloadError`)
            rather than returning a falsy result on failure.
        previous_instance_closed: ``True`` when the previous instance's
            ``cleanup()``/``close()`` was found and invoked successfully.
        warnings: Non-fatal issues encountered during the reload (e.g. the
            previous instance's close raised).
    """

    name: str
    reloaded: bool
    previous_instance_closed: bool
    warnings: List[str] = Field(default_factory=list)


_REGISTRY_ONLY_APP_KEY = "_bot_manager_registry_only"


@dataclass(frozen=True)
class _DurableMemory:
    """Collaborators every managed bot receives once turn persistence is running (FEAT-886)."""

    chat_storage: ChatStorage
    handle: TurnPersistence
    hydration_source: Optional[ChatStorageHydrationSource]
    sequence_allocator: Any


_STUDIO_PREFIXES = ("studio:", "studio-agent:")
_cleanup_logger = logging.getLogger("Parrot.Manager")


async def cleanup_bot_instance(bot: "AbstractBot", *, label: str) -> bool:
    """Run ``bot.cleanup()`` with ``BOT_CLEANUP_TIMEOUT`` and exception isolation. Never raises.

    Shared by :meth:`BotManager._safe_cleanup` (name-guarded) and the Studio runtime (identity-guarded).

    Returns:
        ``True`` when the cleanup completed, ``False`` on timeout or exception.
    """
    try:
        await asyncio.wait_for(bot.cleanup(), timeout=BOT_CLEANUP_TIMEOUT)
    except asyncio.TimeoutError:
        _cleanup_logger.warning("BotManager: cleanup of bot '%s' timed out after %ds", label, BOT_CLEANUP_TIMEOUT)
        return False
    except Exception:  # noqa: BLE001 — teardown must not raise
        _cleanup_logger.exception("BotManager: cleanup of bot '%s' raised an unexpected exception", label)
        return False
    return True


class ScopedBotBuildError(Exception):
    """A scoped instance could not be built for a rebuildable agent."""


class _ScopedUnbuildable(Exception):
    """Internal sentinel: the agent has no scoped construction path; waiters fall back to the shared bot."""


class _ScopedBuildCancelled(Exception):
    """Internal sentinel: the building request was cancelled; waiters retry the build instead of failing."""


class BotManager:
    """BotManager.

    Manage Bots/Agents and interact with them through via aiohttp App.
    Deploy and manage chatbots and agents using a RESTful API.

    """

    app: web.Application = None

    def __init__(
        self,
        enable_database_bots: bool = ENABLE_DATABASE_BOTS,
        enable_crews: bool = ENABLE_CREWS,
        enable_registry_bots: bool = ENABLE_REGISTRY_BOTS,
        enable_experts: bool = True,
        enable_swagger_api: bool = ENABLE_SWAGGER,
        crew_storage_backend: Optional[str] = None,
        crew_migration: Optional[bool] = None,
    ) -> None:
        """Initialize BotManager.

        Args:
            enable_database_bots: When True, load bots from the database via
                ``_load_database_bots()``. Defaults to ``ENABLE_DATABASE_BOTS``
                (False unless overridden in config/env).
            enable_crews: When True, initialize ``CrewRedis`` and call
                ``load_crews()`` during startup. Defaults to ``ENABLE_CREWS``.
            enable_registry_bots: When True, run the full ``AgentRegistry``
                pipeline (load_modules, discover_config_agents,
                load_agent_definitions, instantiate_startup_agents). Defaults
                to ``ENABLE_REGISTRY_BOTS`` (True).
            enable_experts: When True, load domain experts during registry
                discovery. Defaults to ``True``.
            enable_swagger_api: When True, register the OpenAPI/Swagger routes
                via ``setup_swagger()``. Defaults to ``ENABLE_SWAGGER``.
            crew_storage_backend: Optional crew definition backend override.
            crew_migration: Optional crew definition migration override.
        """
        self.app = None
        self._bots: Dict[str, AbstractBot] = {}
        self._durable_bots = weakref.WeakSet()
        self._botdef: Dict[str, Type] = {}  # Store class definitions for each bot
        self._bot_expiration: Dict[str, float] = {}  # Track expiration timestamps for temporary bots
        self._cleanup_task: Optional[asyncio.Task] = None  # Background cleanup task
        self._cleaned_up: set[str] = set()  # Idempotency guard for _safe_cleanup
        # FEAT-969: per-(tenant, agent, user, session) AgentTalk instances; never stored in _bots / _cleaned_up.
        self._scoped = self._new_scoped_cache()
        self._scoped_unbuildable_warned: set[str] = set()
        self._repl_registry: Any = None
        self._repl_tasks: set[asyncio.Task] = set()
        # Studio runtime (FEAT-621): installed by ``install_studio_runtime`` when the storage backend is ``database``.
        # Its instances live in its own cache, never in ``_bots``/``_botdef``.
        self.studio: "StudioAgentRuntime | None" = None
        self.logger = logging.getLogger(name="Parrot.Manager")
        self.registry: AgentRegistry = agent_registry
        self._crews: Dict[str, Tuple[AgentCrew, CrewDefinition]] = {}
        # Store flags as instance attributes
        self.enable_database_bots: bool = enable_database_bots
        self.enable_crews: bool = enable_crews
        self.enable_registry_bots: bool = enable_registry_bots
        self.enable_experts: bool = enable_experts
        self.enable_swagger_api: bool = enable_swagger_api
        # Initialize crew persistence only when the feature is enabled.
        self.crew_redis = CrewRedis() if self.enable_crews else None
        configured_backend = crew_storage_backend if crew_storage_backend is not None else CREW_DEFINITION_STORAGE
        self.crew_storage_backend = configured_backend.lower()
        self.crew_migration = CREW_DEFINITION_MIGRATION if crew_migration is None else crew_migration
        self.crew_storage: Optional[CrewDefinitionStorage] = None
        if self.enable_crews:
            postgres = None
            if self.crew_storage_backend == "postgres":
                postgres = CrewPostgres()
            elif self.crew_storage_backend != "redis":
                self.logger.warning(
                    "Unknown crew definition storage backend %r; using Redis for backward compatibility",
                    configured_backend,
                )
                self.crew_storage_backend = "redis"
            self.crew_storage = CrewDefinitionStorage(
                self.crew_redis,
                postgres,
                migration=self.crew_migration,
            )
        # Integration manager
        self._integration_manager: Optional["IntegrationBotManager"] = None
        # Shared Redis client published at app['redis'] during setup(). True
        # when BotManager created it (and must close it during on_cleanup);
        # False when another component had already set app['redis'] and
        # BotManager is merely consuming it.
        self._redis_owned: bool = False

    @staticmethod
    def _normalize_tenant(tenant: Optional[str]) -> str:
        return tenant or "global"

    def _get_crew_key(self, tenant: str, name: str) -> str:
        return f"{tenant}:{name}"

    def _split_crew_key(self, key: str) -> Tuple[str, str]:
        """
        Split a crew cache key into (tenant, name).

        Legacy or malformed keys may not contain a tenant prefix
        separated by ":", in which case we assume the global tenant
        and treat the whole key as the name.
        """
        if ":" not in key:
            # Handle legacy or malformed keys gracefully instead of raising ValueError
            self.logger.warning(
                "Malformed or legacy crew key without tenant prefix: %r. " "Assuming global tenant.",
                key,
            )
            return self._normalize_tenant(None), key

        tenant, name = key.split(":", 1)
        # Normalize empty or falsy tenant values to the default
        tenant = tenant or self._normalize_tenant(None)
        return tenant, name

    def get_bot_class(self, bot_name: str) -> Optional[Type]:
        """
        Get bot class by name, searching in:
        1. parrot.bots (core bots)
        2. parrot.agents (plugin agents)

        Args:
            bot_name: Name of the bot/agent class

        Returns:
            Bot class if found, None otherwise
        """
        if not bot_name:
            self.logger.warning("Empty bot_name provided to get_bot_class, defaulting to 'BasicAgent'")
            bot_name = "BasicAgent"

        # First, try to import from core bots
        with contextlib.suppress(ImportError, AttributeError):
            module = import_module("parrot.bots")
            if hasattr(module, bot_name):
                return getattr(module, bot_name)

        # Second, try to import from plugin agents
        with contextlib.suppress(ImportError, AttributeError):
            agent_module_name = f"parrot.agents.{bot_name.lower()}"
            module = import_module(agent_module_name)
            if hasattr(module, bot_name):
                return getattr(module, bot_name)

        # Third, try direct import from parrot.agents package
        # (in case the agent is defined in plugins/agents/__init__.py)
        with contextlib.suppress(ImportError, AttributeError):
            module = import_module("parrot.agents")
            if hasattr(module, bot_name):
                return getattr(module, bot_name)

        self.logger.warning(f"Warning: Bot class '{bot_name}' not found in parrot.bots or parrot.agents")
        return None

    def _resolve_database_bot_class(self, bot_model: Any) -> Type[AbstractBot]:
        """Resolve a DB bot class, falling back to the DB model default."""
        bot_name = getattr(bot_model, "name", "<unnamed>")
        bot_class_name = getattr(bot_model, "bot_class", None)

        if not isinstance(bot_class_name, str) or not bot_class_name.strip():
            self.logger.warning(
                "Database bot %r has empty bot_class; using default %s.",
                bot_name,
                BasicBot.__name__,
            )
            return BasicBot

        bot_class_name = bot_class_name.strip()
        bot_class = self.get_bot_class(bot_class_name)
        if bot_class is None or not callable(bot_class):
            self.logger.error(
                "Database bot %r configured bot_class %r could not be resolved; " "using default %s.",
                bot_name,
                bot_class_name,
                BasicBot.__name__,
            )
            return BasicBot

        return bot_class

    def _normalize_database_bot_permissions(self, bot_model: Any) -> dict:
        """Return DB bot permissions in the canonical policy wrapper shape."""
        bot_name = getattr(bot_model, "name", "<unnamed>")
        permissions = getattr(bot_model, "permissions", None)

        if permissions is None:
            return {}
        if not isinstance(permissions, dict):
            self.logger.warning(
                "Bot %r has non-dict 'permissions' JSON (%s); ignoring it.",
                bot_name,
                type(permissions).__name__,
            )
            return {}
        if permissions and "permissions" not in permissions:
            self.logger.warning(
                "Bot %r has legacy 'permissions' JSON without canonical " "'permissions' key; ignoring keys %r.",
                bot_name,
                list(permissions.keys()),
            )
            return {}
        return permissions

    def get_or_create_bot(self, bot_name: str, **kwargs):
        """
        Get existing bot or create new one from class name.

        Args:
            bot_name: Name of the bot/agent class
            **kwargs: Arguments to pass to bot constructor

        Returns:
            Bot instance
        """
        # Check if already instantiated
        if bot_name in self._bots:
            return self._bots[bot_name]

        # Get the class and instantiate
        bot_class = self.get_bot_class(bot_name)
        if bot_class is None:
            raise ValueError(f"Bot class '{bot_name}' not found")

        return self.create_bot(class_name=bot_class, name=bot_name, **kwargs)

    def _log_final_state(self) -> None:
        """Log the final state of bot loading."""
        registry_info = self.registry.get_registration_info()
        self.logger.notice("=== Bot Loading Complete ===")
        self.logger.notice("Registered agents: %s", registry_info["total_registered"])
        # self.logger.info("Startup agents: %s", startup_info['total_startup_agents'])
        self.logger.notice("Active bots: %s", len(self._bots))

    async def _process_startup_results(self, startup_results: Dict[str, Any]) -> None:
        """Process startup instantiation results."""
        for agent_name, result in startup_results.items():
            self.logger.debug("Agent startup result: %s -> %s", agent_name, result)
            if result["status"] == "success":
                if instance := result.get("instance"):
                    self._bots[agent_name] = instance
                    self._attach_durable_memory(instance)
                    self.logger.info(f"Added startup agent to active bots: {agent_name}")
            else:
                self.logger.error(f"Startup agent {agent_name} failed: {result['error']}")

    async def load_bots(self, app: web.Application) -> None:
        """Load and register all bots using the registry and optional database.

        Args:
            app: The aiohttp Application instance passed during startup.
        """
        self.logger.info("Starting bot loading with global registry")

        if self.enable_registry_bots:
            # Step 0: Wire app reference into registry for PBAC policy registration
            # Must be called BEFORE load_modules() so that decorator-registered
            # agents can register policies during import.
            self.registry.setup(app)

            # Step 1: Import modules to trigger decorator registration
            await self.registry.load_modules()

            # Step 2: Register config-based agents
            config_count = self.registry.discover_config_agents()
            self.logger.info(f"Registered {config_count} agents from config")

            # Step 2b: Load YAML agent definitions from agents/agents/
            definitions_dir = self.registry.agents_dir / "agents"
            if definitions_dir.is_dir():
                def_count = self.registry.load_agent_definitions(definitions_dir)
                self.logger.info(f"Loaded {def_count} agents from YAML definitions")

            # Step 2c: domain experts (FEAT-778) — fail-open
            from parrot.experts.bootstrap import load_experts  # noqa: PLC0415

            await load_experts(self.registry, enabled=self.enable_experts)

            # Step 3: Instantiate startup agents
            startup_results = await self.registry.instantiate_startup_agents(app)
            await self._process_startup_results(startup_results)
        else:
            self.logger.info("AgentRegistry loading skipped (enable_registry_bots=False)")

        # Step 4: Load database bots
        if self.enable_database_bots:
            from parrot.migrations.startup import warn_pending_migrations

            await warn_pending_migrations(default_dsn, logger=self.logger)
            await self._load_database_bots(app)
        else:
            self.logger.debug("Database bot loading skipped (enable_database_bots=False)")

        # Step 5: Report final state
        self._log_final_state()

    async def _build_database_bot(self, bot_model: Any, app: web.Application) -> AbstractBot:
        """Construct, configure, and finalize a single database-origin bot.

        Extracted from ``_load_database_bots`` (FEAT-467 TASK-2510) so the
        startup loader and :meth:`reload_agent` share one construction
        path — a DB-origin agent rebuild is guaranteed byte-for-byte
        identical to how the agent was first loaded at startup. Does NOT
        call :meth:`add_bot` — the caller decides when (or if) to install
        the returned instance into ``self._bots``.

        Args:
            bot_model: A loaded ``BotModel`` row (``navigator.ai_bots``).
            app: The aiohttp Application — used for ``configure(app)`` and
                for reranker/parent-searcher construction.

        Returns:
            A fully constructed, configured ``AbstractBot`` instance.

        Raises:
            ConfigError: Invalid ``reranker_config`` / ``parent_searcher_config``.
            ValidationError: Bot constructor validation failure.
            ValueError: Malformed ``permissions`` JSON (see
                :meth:`AgentRegistry.register_db_bot_policies`).
            Exception: Any other construction/configure failure.
        """
        # Use the factory function from models.py or create bot directly
        class_name = self._resolve_database_bot_class(bot_model)
        bot_permissions = self._normalize_database_bot_permissions(bot_model)

        # FEAT-133 Step 1: Build reranker BEFORE bot construction.
        # Reranker has no dependency on the store — can be resolved now.
        try:
            reranker = create_reranker(
                bot_model.reranker_config,
                bot_llm_client=None,  # patched post-construction if type=llm
            )
        except ConfigError as exc:
            self.logger.error(
                "Bot '%s': invalid reranker_config: %s",
                bot_model.name,
                exc,
            )
            raise

        # Prompt preset: optional, declared in ai_bots.prompt_config.
        # Mutations (remove/add/customize) are applied post-init,
        # before configure(), to mirror the YAML registry flow.
        prompt_config_dict = bot_model.prompt_config or {}
        has_prompt_mutations = any(prompt_config_dict.get(key) for key in ("remove", "add", "customize"))
        prompt_preset_name = prompt_config_dict.get("preset") or ("default" if has_prompt_mutations else None)

        # FEAT-593: DB agents get their tools (+ toolkit specs, agent-level MCP) through the
        # same normalization boundary as YAML agents. The dead kwarg it replaces was never
        # consumed by AbstractBot.
        from ..tools.spec import normalize_tooling  # pylint: disable=import-outside-toplevel

        tooling = normalize_tooling(
            bot_model.tools,
            mcp_servers=getattr(bot_model, "mcp_servers", None) or [],
            toolkit_config=getattr(bot_model, "toolkit_config", None) or {},
        )

        bot_instance = class_name(
            chatbot_id=bot_model.chatbot_id,
            name=bot_model.name,
            description=bot_model.description,
            prompt_preset=prompt_preset_name,
            # LLM configuration: ``model_config`` (JSONB) is the
            # canonical source for model/temperature/max_tokens/
            # top_k/top_p. AbstractBot resolves them from there.
            use_llm=bot_model.llm,
            model_config=bot_model.model_config,
            allow_custom_llm=getattr(bot_model, "allow_custom_llm", False) is True,
            # Bot personality
            role=bot_model.role,
            goal=bot_model.goal,
            backstory=bot_model.backstory,
            rationale=bot_model.rationale,
            capabilities=bot_model.capabilities,
            # Prompt configuration
            system_prompt=bot_model.system_prompt_template,
            human_prompt=bot_model.human_prompt_template,
            pre_instructions=bot_model.pre_instructions,
            # Vector store configuration — embedding model is
            # carried inside ``vector_store_config['embedding_model']``.
            use_vectorstore=bot_model.use_vector,
            vector_store_config=bot_model.vector_store_config,
            context_search_limit=bot_model.context_search_limit,
            context_score_threshold=bot_model.context_score_threshold,
            # Tool and agent configuration
            tools_enabled=bot_model.tools_enabled,
            auto_tool_detection=bot_model.auto_tool_detection,
            tool_threshold=bot_model.tool_threshold,
            tools=tooling.tools + tooling.toolkits,
            agent_mcp_servers=tooling.mcp_servers,
            operation_mode=bot_model.operation_mode,
            # Memory configuration
            memory_type=bot_model.memory_type,
            memory_config=bot_model.memory_config,
            max_context_turns=bot_model.max_context_turns,
            use_conversation_history=bot_model.use_conversation_history,
            # Follow-up suggestion chips (FEAT-752)
            enable_suggestions=getattr(bot_model, "enable_suggestions", False),
            suggest_followups=getattr(bot_model, "suggest_followups", False),
            suggestion_timeout_s=getattr(bot_model, "suggestion_timeout_s", 4.0),
            max_suggestions=getattr(bot_model, "max_suggestions", 6),
            suggestion_model=getattr(bot_model, "suggestion_model", None),
            # Security and permissions
            permissions=bot_permissions,
            # Metadata
            language=bot_model.language,
            disclaimer=bot_model.disclaimer,
            # FEAT-133: reranker + expand_to_parent injected at construction.
            # parent_searcher injected AFTER configure() (needs bot.store).
            reranker=reranker,
            expand_to_parent=bool(bot_model.parent_searcher_config.get("expand_to_parent", False)),
        )
        # Set the model ID reference
        bot_instance.model_id = bot_model.chatbot_id

        # Apply prompt-layer mutations BEFORE configure() so
        # newly-added layers also resolve their CONFIGURE-phase
        # variables in the same pass.
        self._apply_prompt_config(bot_instance, prompt_config_dict)

        await bot_instance.configure(app)

        # FEAT-133 Step 2: Patch LLM reranker client now that
        # bot.llm_client is available (option a from spec §3 Module 5).
        from ..rerankers.llm import LLMReranker  # noqa: PLC0415

        if isinstance(reranker, LLMReranker) and reranker.client is None:
            reranker.client = getattr(bot_instance, "llm_client", None)

        # FEAT-133 Step 3: Build parent_searcher AFTER configure()
        # because InTableParentSearcher requires bot.store.
        try:
            parent_searcher = create_parent_searcher(
                bot_model.parent_searcher_config,
                store=bot_instance.store,
            )
        except ConfigError as exc:
            self.logger.error(
                "Bot '%s': invalid parent_searcher_config: %s",
                bot_model.name,
                exc,
            )
            raise

        if parent_searcher is not None:
            bot_instance.parent_searcher = parent_searcher

        # FEAT-133: Operational visibility log.
        self.logger.info(
            "Bot '%s': reranker=%s, parent_searcher=%s",
            bot_model.name,
            type(reranker).__name__ if reranker else None,
            type(parent_searcher).__name__ if parent_searcher else None,
        )

        # FEAT-153: Register DB-declared permissions into the evaluator
        # BEFORE the bot is added so a concurrent get_bot cannot resolve
        # the bot before its policies are loaded. Raises ValueError on
        # malformed permissions JSON — propagated to the caller, which
        # decides whether to skip (startup loader) or surface as a
        # reload error (reload_agent).
        n_policies = self.registry.register_db_bot_policies(
            bot_model.name,
            bot_permissions,
        )
        if n_policies:
            self.logger.info(
                "Bot %r: registered %d DB-declared policy rule(s).",
                bot_model.name,
                n_policies,
            )

        return bot_instance

    async def _load_database_bots(self, app: web.Application) -> None:
        """Load bots from database."""
        try:
            # Local import (not the module-level BotModel) so tests can
            # patch `sys.modules['parrot.handlers.models']` at call time —
            # preserved from the pre-TASK-2510 implementation.
            from ..handlers.models import BotModel  # pylint: disable=import-outside-toplevel # noqa

            db = app["database"]
            async with await db.acquire() as conn:
                BotModel.Meta.connection = conn
                try:
                    all_bots = await BotModel.filter(enabled=True)
                except Exception as e:
                    self.logger.error(f"Failed to load bots from DB: {e}")
                    return

            for bot_model in all_bots:
                self.logger.notice(f"Loading bot '{bot_model.name}' (mode: {bot_model.operation_mode})...")
                if bot_model.name in self._bots:
                    self.logger.debug(f"Bot {bot_model.name} already active, skipping")
                    continue
                try:
                    bot_instance = await self._build_database_bot(bot_model, app)
                    self.add_bot(bot_instance)
                    self._database_origin.add(bot_instance.name)
                    self.logger.info(
                        f"Successfully loaded bot '{bot_model.name}' "
                        f"with {len(bot_model.tools) if bot_model.tools else 0} tools"
                    )
                except ConfigError:
                    # ConfigError already logged above — re-raise so the bot is
                    # NOT silently registered without its configured features.
                    raise
                except ValidationError as e:
                    self.logger.error(f"Invalid configuration for bot '{bot_model.name}': {e}")
                except ValueError as exc:
                    self.logger.warning(
                        "Bot %r has malformed 'permissions' JSON: %s. " "Skipping this bot.",
                        bot_model.name,
                        exc,
                    )
                    continue  # skip — do NOT add to self._bots
                except Exception as e:
                    self.logger.error(
                        "Failed to load database bot %s: %s",
                        bot_model.name,
                        e,
                        exc_info=True,
                    )
            self.logger.info(f":: Bots loaded successfully. Total active bots: {len(self._bots)}")
        except Exception as e:
            self.logger.error(f"Database bot loading failed: {str(e)}")

    @staticmethod
    def _apply_prompt_config(bot: AbstractBot, prompt_config: dict) -> None:
        """Apply remove/add/customize mutations to ``bot._prompt_builder``.

        The builder itself is constructed by ``AbstractBot.__init__`` from the
        ``prompt_preset`` kwarg, so this helper only handles the post-init
        mutations. Mirrors the YAML path in
        ``parrot.registry.BotRegistry._apply_prompt_config`` for the
        DB-loaded-bots flow.

        Args:
            bot: The bot instance whose ``_prompt_builder`` is mutated in place.
            prompt_config: Dict with keys ``remove``, ``add``, ``customize``
                (``preset`` is consumed at construction time, not here).

        No-op if ``prompt_config`` is empty or the bot has no
        ``_prompt_builder``.
        """
        if not prompt_config:
            return
        builder = getattr(bot, "_prompt_builder", None)
        # FEAT-999: userdata is independent of layer mutations — normalize it
        # even when there are no remove/add/customize entries.
        if "userdata" in prompt_config:
            bot.userdata_config = UserdataConfig.coerce(prompt_config["userdata"])
        has_prompt_mutations = any(prompt_config.get(key) for key in ("remove", "add", "customize"))
        if builder is None and has_prompt_mutations:
            from ..bots.prompts.presets import get_preset

            builder = get_preset(prompt_config.get("preset") or "default")
            bot._prompt_builder = builder
        if builder is None:
            return

        from ..bots.prompts.layers import PromptLayer, LayerPriority, RenderPhase
        from ..bots.prompts.domain_layers import get_domain_layer

        for layer_name in prompt_config.get("remove", []):
            builder.remove(layer_name)

        for item in prompt_config.get("add", []):
            if isinstance(item, str):
                builder.add(get_domain_layer(item))
            elif isinstance(item, dict):
                phase_str = item.get("phase", "configure")
                phase = RenderPhase.CONFIGURE if phase_str == "configure" else RenderPhase.REQUEST
                builder.add(
                    PromptLayer(
                        name=item["name"],
                        priority=item.get("priority", LayerPriority.CUSTOM),
                        phase=phase,
                        template=item.get("template", ""),
                    )
                )

        for layer_name, overrides in prompt_config.get("customize", {}).items():
            existing = builder.get(layer_name)
            if existing is None:
                continue
            builder.replace(
                layer_name,
                PromptLayer(
                    name=existing.name,
                    priority=existing.priority,
                    phase=existing.phase,
                    template=overrides.get("template", existing.template),
                    condition=existing.condition,
                    required_vars=existing.required_vars,
                ),
            )

    def create_bot(self, class_name: Any = None, name: str = None, **kwargs) -> AbstractBot:
        """Create a Bot and add it to the manager."""
        if class_name is None:
            class_name = Chatbot
        chatbot = class_name(**kwargs)
        chatbot.name = name
        return chatbot

    def add_bot(self, bot: AbstractBot) -> None:
        """Add a Bot to the manager.

        Raises:
            ValueError: ``bot`` is a Studio instance (``_studio_key``); those live in ``StudioRuntimeCache`` only.
        """
        if getattr(bot, "_studio_key", None) is not None:
            raise ValueError("Studio agents live in StudioRuntimeCache, never in BotManager._bots")
        self._bots[bot.name] = bot
        # Store the class definition for future instance creation
        self._botdef[bot.name] = bot.__class__
        self._attach_durable_memory(bot)

    async def get_bot(
        self, name: str, new: bool = False, session_id: str = "", request: Optional[web.Request] = None, **kwargs
    ) -> AbstractBot:
        """Get a Bot by name.

        Args:
            name: Name of the bot to get.
            new: If True, create a new instance instead of returning existing one.
            session_id: Session identifier for creating unique temporary instances.
            request: Optional aiohttp request.  When provided, the caller's subject
                is checked against any PBAC policies registered for this bot via
                FEAT-153 ``enforce_agent_access``.  ``None`` means programmatic
                invocation — no PBAC check is performed (HTTP-scoped enforcement).
            **kwargs: Additional arguments to pass to bot constructor when new=True.

        Returns:
            Bot instance (existing or newly created).

        Raises:
            AgentAccessDenied: When ``request`` is provided and the caller's
                subject does not match the bot's PBAC policies.
        """
        # Studio ids (qualified keys, session ids, tooling refs) never resolve here: before _bots/_botdef/registry.
        if isinstance(name, str) and name.startswith(_STUDIO_PREFIXES):
            return None
        return await self._get_bot_legacy(name, new, session_id, request, **kwargs)

    async def _get_bot_legacy(
        self, name: str, new: bool, session_id: str, request: Optional[web.Request], **kwargs
    ) -> Optional[AbstractBot]:
        """The pre-FEAT-621 ``get_bot`` body (registry/``_bots`` lookup) plus the Studio GLOBAL tail fallback."""
        # Handle new instance creation
        if new:
            # FEAT-153: Enforce PBAC on the base name BEFORE constructing the new
            # instance.  Checking after construction causes a resource leak: the bot
            # ends up registered in self._bots for up to 1 hour even though the
            # caller was denied access.  AgentAccessDenied propagates to the caller.
            await enforce_agent_access(self.registry.evaluator, name, request)

            # Get the class definition for this bot
            cls = self._botdef.get(name, BasicAgent)

            # Create unique name to avoid duplicates
            new_name = f"{name}_{session_id}" if session_id else f"{name}_{int(time.time())}"

            # Prepare configuration to inherit from base bot
            base_bot = self._bots.get(name)
            bot_kwargs = kwargs.copy()

            if base_bot:
                # 1. Inherit LLM Configuration if not explicitly provided
                if "use_llm" not in bot_kwargs and hasattr(base_bot, "_llm_raw"):
                    bot_kwargs["use_llm"] = base_bot._llm_raw

                if "model" not in bot_kwargs and hasattr(base_bot, "_llm_model"):
                    bot_kwargs["model"] = base_bot._llm_model

                # 2. Clone Tools
                if "tools" not in bot_kwargs and hasattr(base_bot, "tool_manager"):
                    try:
                        # Deep copy tools to ensure isolation
                        base_tools = base_bot.tool_manager.get_all_tools()
                        new_tools = []
                        for tool in base_tools:
                            try:
                                # Attempt deep copy
                                new_tool = copy.deepcopy(tool)
                                new_tools.append(new_tool)
                            except Exception as e:
                                self.logger.warning(f"Failed to copy tool {tool.name}, sharing instance. Error: {e}")
                                # Fallback to shared instance
                                new_tools.append(tool)
                        bot_kwargs["tools"] = new_tools
                    except Exception as e:
                        self.logger.error("Error cloning tools from %s: %s", name, e)

                # 3. Clone Vector Store Configuration
                if "vector_store_config" not in bot_kwargs and hasattr(base_bot, "_vector_store"):
                    try:
                        if base_bot._vector_store:
                            bot_kwargs["vector_store_config"] = copy.deepcopy(base_bot._vector_store)
                    except Exception as e:
                        self.logger.warning("Failed to copy vector store config: %s", e)
                        bot_kwargs["vector_store_config"] = base_bot._vector_store

                if "use_vectorstore" not in bot_kwargs and hasattr(base_bot, "_use_vector"):
                    bot_kwargs["use_vectorstore"] = getattr(base_bot, "_use_vector", False)

            # Create new instance with merged configuration
            bot = cls(name=new_name, **bot_kwargs)

            # Configure the bot
            await bot.configure(self.app)

            # Add to bots dictionary
            self._bots[new_name] = bot
            self._attach_durable_memory(bot)

            # Set expiration time (1 hour from now)
            self._bot_expiration[new_name] = time.time() + 3600

            self.logger.info(f"Created new temporary bot instance '{new_name}' from '{name}' " f"(expires in 1 hour)")

            return bot

        # Existing behavior for getting/creating bots
        if name not in self._bots:
            self.logger.warning(f"Bot '{name}' not in _bots. Available: {list(self._bots.keys())}")
        if name in self._bots:
            _bot = self._bots[name]
            if not getattr(_bot, "is_configured", False):
                self.logger.warning("Bot '%s' found in _bots and is not configured.", name)
                await _bot.configure(self.app)
            # FEAT-153: Enforce PBAC before returning. AgentAccessDenied propagates.
            await enforce_agent_access(self.registry.evaluator, name, request)
            return self._bots[name]
        if self.registry.has(name):
            bot_instance = None
            try:
                # Get instance (returns singleton if at_startup=True)
                bot_instance = await self.registry.get_instance(name)
                if bot_instance:
                    # Only configure if NOT already configured
                    if not getattr(bot_instance, "is_configured", False):
                        self.logger.info("Configuring bot %s on demand.", name)
                        await bot_instance.configure(self.app)
                    self.add_bot(bot_instance)
            except Exception as e:
                self.logger.error(f"Failed to get bot instance from registry: {e}")
            if bot_instance:
                # FEAT-153: Enforce PBAC OUTSIDE the try/except above so that
                # AgentAccessDenied is NOT swallowed as "Failed to get bot instance".
                await enforce_agent_access(self.registry.evaluator, name, request)
                return bot_instance
        return await self._studio_global_fallback(name, request)

    async def _studio_global_fallback(self, name: str, request: Optional[web.Request]) -> Optional[AbstractBot]:
        """The only additive ``get_bot`` fallback (Q9): a GLOBAL (tenant NULL) Studio agent by bare name.

        Only when the Studio runtime is installed (``database`` backend) and the app has no scope resolver
        (a plain host); tenant rows are never reachable by name. The instance stays in the Studio cache.
        """
        if self.studio is None or has_installed_resolver(self.app):
            return None
        from ..handlers.studio.storage.models import StudioAgentKey

        await enforce_agent_access(self.registry.evaluator, name, request)  # BEFORE any build (FEAT-153 order)
        try:
            return await self.studio.get(StudioAgentKey(None, name))
        except Exception as exc:  # noqa: BLE001 — a refused/failed Studio build is "not served" on the legacy path
            self.logger.warning("Studio fallback for '%s' failed: %r", name, exc)
            return None

    async def get_studio_bot(
        self, key: "StudioAgentKey", *, new: bool = False, session_id: str = "", request: Optional[web.Request] = None
    ) -> Optional[AbstractBot]:
        """A Studio agent by qualified key, from the Studio runtime cache (never ``_bots``).

        PBAC on ``key.qualified`` runs FIRST in both forms (before any build, the FEAT-153 ordering): ``new=False`` →
        the revalidated base instance; ``new=True`` (test chat) → the session instance for ``session_id``.

        Raises:
            StudioStorageUnavailable: the Studio runtime is not installed (backend is not ``database``).
            ValueError: ``new=True`` without a ``session_id``.
        """
        if self.studio is None:
            from ..handlers.studio.storage.models import StudioStorageUnavailable

            raise StudioStorageUnavailable("studio runtime is not installed")
        if new and not session_id:
            raise ValueError("get_studio_bot(new=True) requires a session_id")
        await enforce_agent_access(self.registry.evaluator, key.qualified, request)  # BEFORE any build
        if new:
            return await self.studio.get_session(key, session_id)
        return await self.studio.get(key)

    def remove_bot(self, name: str) -> None:
        """Remove a Bot by name."""
        del self._bots[name]
        self._database_origin.discard(name)
        # Clean up expiration tracking if it exists (but keep class definition)
        self._bot_expiration.pop(name, None)

    # ------------------------------------------------------------------
    # Hot reload (FEAT-467 TASK-2510)
    # ------------------------------------------------------------------

    async def reload_agent(self, name: str) -> ReloadResult:
        """Hot-swap a registered agent with a freshly rebuilt instance.

        Rebuilds ``name`` from its origin — a YAML/definition file, a
        decorator/module (``.py``) agent, or a database-origin bot —
        WITHOUT touching any live state. Only after the rebuild succeeds
        does this method evict the cached instance and swap the
        registration, so a failed reload always leaves the previous agent
        registered and serving (spec §7 "Reload failure must not
        unregister").

        In-flight requests against the OLD instance are unaffected — they
        keep running against the object reference they already hold. NEW
        calls to :meth:`get_bot` resolve the swapped-in instance
        immediately. Working memory / conversation state is NOT migrated
        between the old and new instance (spec §7 "Reload memory
        contract") — this is a deliberate limitation, not a bug.

        Args:
            name: Registered agent name — known to either ``self.registry``
                (YAML/decorator-origin) or ``self._bots`` (DB-origin).

        Returns:
            A :class:`ReloadResult` describing the outcome.

        Raises:
            AgentNotFoundError: ``name`` is not a known agent.
            AgentReloadError: The rebuild failed — corrupt YAML, import
                error, invalid DB config, or an agent whose registration
                has no reloadable origin. The previous registration and
                instance are left untouched.
        """
        warnings: List[str] = []
        metadata = self.registry.get_metadata(name)

        if metadata is not None:
            new_instance = await self._rebuild_registry_agent(name, metadata)
        elif name in self._bots:
            new_instance = await self._rebuild_database_agent(name)
        else:
            raise AgentNotFoundError(f"Agent '{name}' is not registered.")

        # --- Rebuild succeeded: only now do we touch live state ---
        old_instance = self._bots.pop(name, None)
        self._bots[name] = new_instance
        self._attach_durable_memory(new_instance)
        self._botdef[name] = type(new_instance)
        await self._cleanup_scoped_entries(self._scoped.retire_agent(name))
        registry = getattr(self, "_repl_registry", None)
        if registry is not None:
            try:
                await registry.retire(name)
            except Exception:  # noqa: BLE001 - a registry failure leaves the rebuilt agent on turn scope
                self.logger.warning("BotManager: failed to retire REPL generation for '%s'", name, exc_info=True)
            await self._register_repl_agent(new_instance)

        closed = False
        if old_instance is not None:
            closed = await self._safe_cleanup(name, old_instance)
            if not closed:
                warnings.append(
                    f"Previous instance of '{name}' did not close cleanly "
                    "(timed out or raised) — see logs for details."
                )

        self.logger.info(
            "Reloaded agent '%s' (previous_instance_closed=%s, warnings=%d)",
            name,
            closed,
            len(warnings),
        )
        return ReloadResult(
            name=name,
            reloaded=True,
            previous_instance_closed=closed,
            warnings=warnings,
        )

    async def _rebuild_registry_agent(self, name: str, metadata: Any) -> AbstractBot:
        """Rebuild a registry-origin (YAML or module/decorator) agent.

        Re-reads the on-disk source of truth and swaps the registry entry
        BEFORE instantiating, so :meth:`AgentRegistry.get_instance` builds
        the new instance from the freshly (re-)registered
        :class:`~parrot.registry.registry.BotMetadata`. Detects rebuild
        failure by comparing object identity of ``get_metadata(name)``
        before/after the re-scan: on any parse/import error, ``registry``
        internals log-and-skip that file WITHOUT touching
        ``_registered_agents[name]``, so identity is unchanged and this
        method raises :class:`AgentReloadError` without ever calling
        :meth:`AgentRegistry.register` — the previous registration is
        never disturbed.

        Args:
            name: Registered agent name.
            metadata: The agent's current ``BotMetadata`` (already
                resolved by the caller via ``registry.get_metadata``).

        Returns:
            The rebuilt, configured ``AbstractBot`` instance.

        Raises:
            AgentReloadError: Rebuild failed for any reason.
        """
        file_path = Path(metadata.file_path) if metadata.file_path else None
        suffix = file_path.suffix.lower() if file_path else ""

        if suffix in (".yaml", ".yml"):
            before = metadata
            try:
                # Per-file (adversarial-review fix): reloading via the
                # directory scanner re-registered fresh BotMetadata for
                # EVERY sibling YAML in the category, not just this agent.
                self.registry.load_agent_definition_file(file_path)
            except Exception as exc:
                raise AgentReloadError(f"Failed to reload YAML definition for agent '{name}': {exc}") from exc
            after = self.registry.get_metadata(name)
            if after is None or after is before:
                raise AgentReloadError(
                    f"Failed to reload agent '{name}': the YAML definition at "
                    f"{file_path} is invalid, or no longer defines '{name}'."
                )
        elif suffix == ".py":
            before = metadata
            try:
                self.registry._import_module_from_path(
                    file_path,
                    base_dir=self.registry.agents_dir,
                )
            except Exception as exc:
                raise AgentReloadError(
                    f"Failed to re-import module agent '{name}' from " f"{file_path}: {exc}"
                ) from exc
            after = self.registry.get_metadata(name)
            if after is None or after is before:
                raise AgentReloadError(
                    f"Re-importing {file_path} did not re-register agent "
                    f"'{name}' — its decorator likely does not pass "
                    "replace=True, so it cannot be hot-reloaded."
                )
        else:
            # Programmatically-registered agent (plain register()/
            # register_instance() call, no on-disk definition) — there is
            # nothing to re-read from, so reload cannot rebuild it safely.
            raise AgentReloadError(
                f"Agent '{name}' has no reloadable origin "
                f"(file_path={file_path!r}); only YAML-definition and "
                "module (.py) agents can be hot-reloaded."
            )

        try:
            new_instance = await self.registry.get_instance(name)
        except Exception as exc:
            raise AgentReloadError(f"Rebuilt definition for agent '{name}' failed to " f"instantiate: {exc}") from exc
        if new_instance is None:
            raise AgentReloadError(f"Rebuilt agent '{name}' produced no instance.")
        if not getattr(new_instance, "is_configured", False):
            await new_instance.configure(self.app)
        return new_instance

    async def _rebuild_database_agent(self, name: str) -> AbstractBot:
        """Rebuild a database-origin bot from a freshly-read ``BotModel`` row.

        Reuses :meth:`_build_database_bot` — the exact construction path
        the startup loader (``_load_database_bots``) uses — so a DB-origin
        reload is byte-for-byte identical to the agent's first load.

        Args:
            name: Registered agent name (present in ``self._bots`` but not
                in ``self.registry``).

        Returns:
            The rebuilt, configured ``AbstractBot`` instance.

        Raises:
            AgentReloadError: No database is wired on this manager, the
                agent no longer exists in the database, or the rebuild
                failed (invalid config, malformed permissions, etc.).
        """
        if self.app is None or "database" not in self.app:
            raise AgentReloadError(
                f"Cannot reload database-origin agent '{name}': no database "
                "connection is available on this BotManager."
            )

        db = self.app["database"]
        # ``BotModel.Meta.connection`` is class-level state: serialize the set-and-read so concurrent
        # per-request scoped builds cannot read through each other's connection.
        async with self._bot_model_lock:
            async with await db.acquire() as conn:
                BotModel.Meta.connection = conn
                try:
                    bot_model = await BotModel.get(name=name)
                except NoDataFound as exc:
                    raise AgentNotFoundError(f"Agent '{name}' is not registered.") from exc

        try:
            return await self._build_database_bot(bot_model, self.app)
        except AgentReloadError:
            raise
        except Exception as exc:
            raise AgentReloadError(f"Failed to rebuild database agent '{name}': {exc}") from exc

    # ------------------------------------------------------------------
    # User-defined bots (per-user, session-cached)
    # ------------------------------------------------------------------

    USER_BOTS_SESSION_KEY = "_user_bots"

    async def _fetch_user_bot_model(
        self,
        user_id: int,
        chatbot_id: str,
    ) -> Optional[UserBotModel]:
        """Load a single ``UserBotModel`` row scoped to ``(user_id, chatbot_id)``."""
        db = self.app["database"]
        async with await db.acquire() as conn:
            UserBotModel.Meta.connection = conn
            try:
                return await UserBotModel.get(user_id=user_id, chatbot_id=chatbot_id)
            except NoDataFound:
                return None

    async def _build_user_bot_instance(
        self,
        bot_model: UserBotModel,
    ) -> AbstractBot:
        """Instantiate and ``configure()`` a bot from a ``UserBotModel`` row."""
        kwargs = bot_model.to_bot_kwargs()
        # User bots always use BasicBot — they don't carry a bot_class column.
        bot = BasicBot(**kwargs)
        bot.model_id = bot_model.chatbot_id
        # Apply prompt-layer mutations declared in prompt_config (mirrors system bots).
        prompt_config_dict = bot_model.prompt_config or {}
        with contextlib.suppress(Exception):
            self._apply_prompt_config(bot, prompt_config_dict)
        await bot.configure(self.app)
        self._attach_durable_memory(bot)
        return bot

    @staticmethod
    def _new_scoped_cache() -> ScopedBotCache:
        return ScopedBotCache(idle_ttl=AGENT_TALK_SCOPED_IDLE_TTL, max_per_user=AGENT_TALK_SCOPED_MAX_PER_USER)

    @property
    def _scoped(self) -> ScopedBotCache:
        """Scoped-instance cache (FEAT-969); created on first use for managers built without ``__init__``."""
        cache = self.__dict__.get("_scoped_cache")
        if cache is None:
            cache = self.__dict__["_scoped_cache"] = self._new_scoped_cache()
        return cache

    @_scoped.setter
    def _scoped(self, cache: ScopedBotCache) -> None:
        self.__dict__["_scoped_cache"] = cache

    @property
    def _bot_model_lock(self) -> asyncio.Lock:
        """Serializes the class-level ``BotModel.Meta.connection`` assignment (created lazily)."""
        lock = self.__dict__.get("_bot_model_lock_obj")
        if lock is None:
            lock = self.__dict__["_bot_model_lock_obj"] = asyncio.Lock()
        return lock

    @property
    def _database_origin(self) -> set[str]:
        """Names of agents loaded from the database (they alone can be rebuilt from a ``BotModel`` row)."""
        return self.__dict__.setdefault("_database_origin_names", set())

    def _scoped_buildable(self, base: AbstractBot) -> bool:
        """Whether ``base`` has a scoped construction path; decided BEFORE any cache reservation."""
        if type(base).clone_for_user is not AbstractBot.clone_for_user:
            return True
        meta = self.registry.get_metadata(base.name)
        if meta is not None:
            return meta.kind == AgentKind.LOCAL
        return base.name in self._database_origin

    async def _cleanup_scoped_entries(self, entries: list[ScopedBotEntry]) -> None:
        """Clean every entry of a batch the cache already detached, even if the caller is cancelled.

        The cache marks entries cleaned before this runs, so a cancellation partway through would lose the
        rest; the shielded task finishes the whole batch.
        """
        if not entries:
            return
        batch = asyncio.ensure_future(
            asyncio.gather(*(cleanup_bot_instance(e.bot, label=f"{e.scope.agent}[scoped]") for e in entries))
        )
        await asyncio.shield(batch)

    def _apply_dataplane_guard(self, bot: AbstractBot) -> None:
        """Give ``bot`` the app-level FEAT-598 data-plane guard; a bot's own guard is never overwritten."""
        guard = self.app.get("dataplane_guard") if self.app is not None else None
        if guard is not None and getattr(bot, "_dataplane_guard", None) is None:
            bot._dataplane_guard = guard  # noqa: SLF001

    async def lease_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> ScopedBotEntry | None:
        """Lease the scoped instance of ``base`` for ``(tenant, base.name, user_id, session_id)`` (FEAT-969).

        Returns the cached entry with one more lease, building it on first use (single-flight per scope:
        concurrent first requests await one build). The caller MUST call :meth:`release_scoped_bot` in a
        ``finally``. Returns ``None`` — meaning "use the shared ``base``" — when scoping is disabled by
        setting or by the agent class (``scoped_instances = False``), when ``user_context.user_id`` is empty
        (anonymous) or when the agent has no scoped construction path.

        Raises:
            ScopedBotLimitError: the user is at the per-user cap and every instance is in use (HTTP 429).
            ScopedBotBuildError: the build of a rebuildable agent failed (HTTP 503); never falls back to ``base``.
        """
        if not AGENT_TALK_SCOPED_AGENTS or not getattr(base, "scoped_instances", True) or not user_context.user_id:
            return None
        scope = BotScope(base.name, user_context.tenant, user_context.user_id, user_context.session_id)
        entry = self._scoped.lease(scope)
        if entry is not None:
            return entry
        pending = self._scoped.pending(scope)
        if pending is not None:
            try:
                await asyncio.shield(pending)
            except _ScopedUnbuildable:
                return None
            except _ScopedBuildCancelled:
                return await self.lease_scoped_bot(base, user_context)  # the builder was cancelled: build anew
            # The installer holds a lease for itself; this waiter needs its own (or retries if reclaimed).
            return self._scoped.lease(scope) or await self.lease_scoped_bot(base, user_context)
        if not self._scoped_buildable(base):
            # Decided before ``reserve``: a shared-path agent must never hit the cap nor evict an unrelated instance.
            self._warn_unbuildable(base)
            return None
        _, evicted = self._scoped.reserve(scope)  # may raise ScopedBotLimitError -> propagates (429)
        try:
            await self._cleanup_scoped_entries(evicted)
            bot = await self._build_scoped_bot(base, user_context)
        except BaseException as exc:
            cancelled = isinstance(exc, asyncio.CancelledError)
            self._scoped.fail(scope, _ScopedBuildCancelled() if cancelled else exc)
            raise
        if bot is None:
            self._scoped.fail(scope, _ScopedUnbuildable())
            return None
        return self._scoped.install(scope, bot)

    async def release_scoped_bot(self, entry: ScopedBotEntry) -> None:
        """Release one lease; clean the instance when it was retired and this was its last lease. Never raises."""
        try:
            if self._scoped.release(entry):
                # Shielded: the cache already marked the entry cleaned, so a cancelled caller (CancelledError is
                # not an ``Exception``) must not abandon the cleanup.
                await asyncio.shield(cleanup_bot_instance(entry.bot, label=f"{entry.scope.agent}[scoped]"))
        except Exception:  # noqa: BLE001 — release must never raise into a finally block
            self.logger.exception("BotManager: releasing scoped instance of '%s' failed", entry.scope.agent)

    async def _build_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot | None:
        """Build and prepare one scoped instance of ``base`` for ``user_context``.

        Construction (first match, see :meth:`_construct_scoped_bot`): a ``clone_for_user`` override, then a
        fresh registry instance, then the database row. The new instance is configured, tagged with the
        tenant, wired to durable memory and given ``post_login``. It is never stored in ``_bots``.

        Returns:
            The prepared instance, or ``None`` when ``base`` has no scoped construction path.

        Raises:
            ScopedBotBuildError: construction or preparation failed (a half-built instance is cleaned).
        """
        bot = await self._construct_scoped_bot(base, user_context)
        if bot is None:
            return None
        try:
            if bot.name != base.name:
                raise ScopedBotBuildError(f"scoped instance of '{base.name}' is named '{bot.name}'")
            # Always against the app: a ``fresh`` registry build of an ``at_startup=False`` agent was already
            # configured WITHOUT one; ``configure(app)`` is a no-op for the same app and a genuine
            # reconfiguration for no-app -> app (it binds the server param source).
            borrow = getattr(bot, "borrow_catalog_snapshots", None)
            if callable(borrow):
                borrow(base)
            await bot.configure(self.app)
            self._apply_dataplane_guard(bot)
            if user_context.tenant is not None:
                bot._tenant_id = user_context.tenant  # noqa: SLF001 - read via getattr by tenant-aware mixins
            self._attach_durable_memory(bot)
            try:
                await bot.post_login(user_context)
            except NotImplementedError:
                pass
        except ScopedBotBuildError:
            await cleanup_bot_instance(bot, label=f"{base.name}[scoped]")
            raise
        except Exception as exc:
            await cleanup_bot_instance(bot, label=f"{base.name}[scoped]")
            raise ScopedBotBuildError(f"scoped build of '{base.name}' failed") from exc
        except BaseException:  # cancellation: do not leak the half-built instance
            await asyncio.shield(cleanup_bot_instance(bot, label=f"{base.name}[scoped]"))
            raise
        return bot

    async def _construct_scoped_bot(self, base: AbstractBot, user_context: UserContext) -> AbstractBot | None:
        """First-match construction: clone_for_user override -> registry fresh -> database row -> None."""
        try:
            if type(base).clone_for_user is not AbstractBot.clone_for_user:
                return await base.clone_for_user(user_context)
            meta = self.registry.get_metadata(base.name)
            if meta is not None and meta.kind == AgentKind.LOCAL:
                return await meta.get_instance(fresh=True)
            if meta is None and base.name in self._database_origin:
                return await self._rebuild_database_agent(base.name)
        except Exception as exc:
            raise ScopedBotBuildError(f"scoped construction of '{base.name}' failed") from exc
        self._warn_unbuildable(base)
        return None

    def _warn_unbuildable(self, base: AbstractBot) -> None:
        """Log once per agent that it is served through the shared instance."""
        if base.name not in self._scoped_unbuildable_warned:
            self._scoped_unbuildable_warned.add(base.name)
            self.logger.warning(
                "BotManager: agent '%s' has no scoped construction path; serving the shared instance", base.name
            )

    async def get_user_bot(
        self,
        request: web.Request,
        chatbot_id: Any,
    ) -> Optional[AbstractBot]:
        """Resolve a user-defined bot via session cache → DB load → instantiate.

        Order of resolution:
          1. Look in ``request.session[USER_BOTS_SESSION_KEY][chatbot_id]``.
          2. On miss, query ``navigator.users_bots`` constrained by
             ``(user_id, chatbot_id)`` from the authenticated session.
          3. Build the bot instance, cache it on the session, return it.

        Returns ``None`` when the user is not authenticated or no row matches.
        """
        try:
            from navigator_session import get_session  # noqa: PLC0415
        except ImportError:
            return None

        try:
            session = request.session or await get_session(request)
        except AttributeError:
            session = await get_session(request)
        if session is None:
            return None
        user_id = session.get("user_id")
        if not user_id:
            return None

        cache = session.setdefault(self.USER_BOTS_SESSION_KEY, {})
        cid = str(chatbot_id)
        cached = cache.get(cid)
        if cached is not None:
            self._attach_durable_memory(cached)  # a bot cached before the bus started
            return cached

        bot_model = await self._fetch_user_bot_model(user_id, cid)
        if bot_model is None:
            return None
        try:
            bot = await self._build_user_bot_instance(bot_model)
        except Exception as exc:  # noqa: BLE001
            self.logger.error(
                "Failed to build user bot %s for user %s: %s",
                cid,
                user_id,
                exc,
                exc_info=True,
            )
            return None
        cache[cid] = bot
        return bot

    @classmethod
    def invalidate_user_bot(cls, session: Any, chatbot_id: Any) -> None:
        """Drop a user-bot from the session cache (used after PATCH/DELETE)."""
        if session is None:
            return
        cache = session.get(cls.USER_BOTS_SESSION_KEY)
        if not cache:
            return
        cache.pop(str(chatbot_id), None)

    def get_bots(self) -> Dict[str, AbstractBot]:
        """Get all Bots declared on Manager."""
        return self._bots

    async def create_agent(self, class_name: Any = None, name: str = None, **kwargs) -> AbstractBot:
        if class_name is None:
            class_name = BasicAgent
        return class_name(name=name, **kwargs)

    def add_agent(self, agent: AbstractBot) -> None:
        """Add a Agent to the manager."""
        self._bots[str(agent.chatbot_id)] = agent
        self._attach_durable_memory(agent)
        self._schedule_repl_call("register", agent)

    def remove_agent(self, agent: AbstractBot) -> None:
        """Remove a Bot by name."""
        del self._bots[str(agent.chatbot_id)]
        self._schedule_repl_call("retire", agent)

    def _schedule_repl_call(self, operation: str, agent: AbstractBot) -> None:
        """Schedule and track synchronous-manager REPL lifecycle work."""
        registry = getattr(self, "_repl_registry", None)
        if registry is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self.logger.warning(
                "BotManager: cannot %s REPL agent '%s' without a running event loop",
                operation,
                getattr(agent, "name", "<unknown>"),
            )
            return

        async def run() -> None:
            try:
                if operation == "register":
                    await self._register_repl_agent(agent)
                else:
                    await registry.retire(agent.name)
            except Exception:  # noqa: BLE001 - the agent remains available on turn scope
                self.logger.warning(
                    "BotManager: REPL %s failed for agent '%s'",
                    operation,
                    getattr(agent, "name", "<unknown>"),
                    exc_info=True,
                )

        task = loop.create_task(run())
        tasks = getattr(self, "_repl_tasks", None)
        if tasks is None:
            tasks = self._repl_tasks = set()
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def _register_repl_agent(self, agent: AbstractBot) -> None:
        """Register one compatible stable PandasAgent, leaving all refusals on turn scope."""
        registry = getattr(self, "_repl_registry", None)
        if registry is None:
            return
        from ..bots.data import PandasAgent  # noqa: PLC0415 - importing the data-agent stack is intentionally lazy

        if not isinstance(agent, PandasAgent) or getattr(agent, "_repl_pool_scope", None) != "agent":
            return
        tool = agent._get_python_pandas_tool()
        try:
            await registry.register(agent.name, agent._repl_worker_config, getattr(tool, "_worker_repl_kwargs", None))
        except (RuntimeError, ValueError):
            self.logger.warning(
                "BotManager: REPL registry refused agent '%s'; using turn-scoped workers",
                agent.name,
                exc_info=True,
            )

    async def _register_repl_agents(self) -> None:
        """Register every compatible stable agent currently owned by this manager."""
        await asyncio.gather(*(self._register_repl_agent(agent) for agent in self._bots.values()))

    # ------------------------------------------------------------------
    # Ephemeral user-bot lifecycle (FEAT-149)
    # ------------------------------------------------------------------

    @property
    def _ephemeral_registry(self):
        """Lazy-initialised EphemeralRegistry singleton on this manager instance."""
        try:
            return self.__ephemeral_registry  # type: ignore[attr-defined]
        except AttributeError:
            from ..manager.ephemeral import EphemeralRegistry  # noqa: PLC0415

            self.__ephemeral_registry = EphemeralRegistry()
            return self.__ephemeral_registry

    async def create_ephemeral_user_bot(
        self,
        user_id: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
        uploaded_paths: Optional[List[dict]] = None,
        *,
        owner_id: Optional[str] = None,
        owner_kind: str = "user",
        ttl_seconds: int = 86400,
    ):
        """Create an ephemeral (in-memory-only) user bot and schedule warm-up.

        No row is written to ``navigator.users_bots``. The bot lives only in
        ``self._bots`` until it is either promoted (``promote_user_bot``) or
        discarded (``discard_ephemeral_user_bot`` / TTL expiry).

        Accepts typed ownership: pass either the legacy ``user_id: int`` (for
        human-owned bots, backward compat) or ``owner_id: str`` +
        ``owner_kind`` (for agent-owned sub-bots — FEAT-208).

        Args:
            user_id: Owning human user ID (legacy path; HTTP handler uses this).
            config: Dict matching the UserBotModel field names (plain values;
                ``mcp_config_plain`` / ``tools_config_plain`` are the raw lists).
            uploaded_paths: List of document dicts from ``_ingest_uploads``
                (``[{name, path, url, size, ...}]``).
            owner_id: Canonical owner string ID (new path — FEAT-208). Use for
                agent-owned sub-bots (e.g. ``"agent:parent-123"``).
            owner_kind: ``"user"`` (default) or ``"agent"``.  Ignored when
                ``user_id`` is provided (normalised automatically).
            ttl_seconds: Seconds until this ephemeral bot expires.  Defaults to
                86400 (24 h).

        Returns:
            EphemeralAgentStatus with ``phase="creating"`` and the new
            ``chatbot_id``.

        Raises:
            ValueError: On invalid config, missing owner, or instantiation failure.
        """
        import uuid as _uuid  # noqa: PLC0415
        from datetime import datetime, timedelta  # noqa: PLC0415
        from ..manager.ephemeral import EphemeralAgentStatus, _warm_up  # noqa: PLC0415

        # --- Normalize ownership -------------------------------------------------
        # Legacy path: user_id provided → convert to owner_id/owner_kind.
        if owner_id is None and user_id is not None:
            owner_id = str(user_id)
            owner_kind = "user"
        elif owner_id is None:
            raise ValueError("create_ephemeral_user_bot: either 'user_id' or 'owner_id' is required.")

        config = config or {}
        uploaded_paths = uploaded_paths or []

        # For UserBotModel (requires user_id: int for field validation):
        # Use int(owner_id) for user-owned bots; use 0 as a placeholder for
        # agent-owned ephemeral bots (never written to DB).
        if owner_kind == "user":
            try:
                model_user_id = int(owner_id)
            except (ValueError, TypeError):
                model_user_id = 0
        else:
            model_user_id = 0  # placeholder; agent-owned bots are never persisted

        # Build UserBotModel in memory — no DB write.
        chatbot_id = _uuid.uuid4()
        try:
            plain = {
                k: v
                for k, v in config.items()
                if k not in ("mcp_config", "tools_config", "mcp_config_plain", "tools_config_plain")
            }
            model = UserBotModel(
                chatbot_id=chatbot_id,
                user_id=model_user_id,
                documents=list(uploaded_paths),
                **plain,
            )
            mcp_cfg = config.get("mcp_config_plain") or config.get("mcp_config")
            tools_cfg = config.get("tools_config_plain") or config.get("tools_config")
            if mcp_cfg is not None:
                model.set_mcp_config(mcp_cfg)
            if tools_cfg is not None:
                model.set_tools_config(tools_cfg)
        except Exception as exc:  # noqa: BLE001
            self.logger.error(
                "create_ephemeral_user_bot: failed to build UserBotModel " "for owner %s: %s",
                owner_id,
                exc,
                exc_info=True,
            )
            raise ValueError(f"Invalid ephemeral bot configuration: {exc}") from exc

        # Instantiate bot (without configure — warm-up handles that).
        try:
            kwargs = model.to_bot_kwargs()
            bot = BasicBot(**kwargs)
            bot.model_id = model.chatbot_id
            prompt_config_dict = model.prompt_config or {}
            with contextlib.suppress(Exception):
                self._apply_prompt_config(bot, prompt_config_dict)
        except Exception as exc:  # noqa: BLE001
            self.logger.error(
                "create_ephemeral_user_bot: failed to instantiate bot for " "owner %s: %s",
                owner_id,
                exc,
                exc_info=True,
            )
            raise ValueError(f"Could not instantiate ephemeral bot: {exc}") from exc

        # Register in BotManager._bots (keyed by chatbot_id string).
        self.add_agent(bot)

        # Create EphemeralAgentStatus with rag_mode derived from vector_config.
        # FIX-13: replace deprecated datetime.utcnow()
        from datetime import timezone as _tz  # noqa: PLC0415

        now = datetime.now(_tz.utc).replace(tzinfo=None)
        rag_mode = None
        vector_config = config.get("vector_config") or {}
        if isinstance(vector_config, dict):
            rag_mode = vector_config.get("rag_mode")

        status = EphemeralAgentStatus(
            chatbot_id=str(chatbot_id),
            owner_id=owner_id,
            owner_kind=owner_kind,
            phase="creating",
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
            rag_mode=rag_mode,
        )
        await self._ephemeral_registry.register(status)  # FIX-1: async register

        # Fire-and-forget warm-up (completes async in background).
        if self.app is not None:
            # FIX-12: pass remove_bot_callback so _warm_up can clean up on failure
            asyncio.create_task(
                _warm_up(
                    bot,
                    status,
                    self.app,
                    remove_bot_callback=lambda cid: self._bots.pop(cid, None),
                )
            )
        else:
            # No app context yet (test / standalone scenario) — mark ready immediately.
            status.phase = "ready"

        self.logger.info(
            "create_ephemeral_user_bot: created ephemeral bot %s for owner %s (kind=%s)",
            chatbot_id,
            owner_id,
            owner_kind,
        )
        return status

    async def save_user_bot(
        self,
        model: "UserBotModel",
    ) -> "UserBotModel":
        """INSERT a ``UserBotModel`` row into ``navigator.users_bots``.

        This is the user-bot analogue of :meth:`save_agent`, which writes
        ``navigator.ai_bots`` via ``BotModel``.  Do NOT use ``save_agent``
        for user bots — the tables are different.

        Used by :meth:`promote_user_bot` and reusable for any flow that needs
        to persist a ``UserBotModel`` from within BotManager.

        Args:
            model: A fully-populated ``UserBotModel`` instance (encrypted blobs
                already set via ``set_mcp_config`` / ``set_tools_config``).

        Returns:
            The same ``model`` after it has been persisted to DB.

        Raises:
            RuntimeError: If ``self.app`` is not set (no DB available).
        """
        if self.app is None:
            raise RuntimeError("save_user_bot: BotManager has no app context (DB unavailable).")
        db = self.app["database"]
        async with await db.acquire() as conn:
            UserBotModel.Meta.connection = conn
            await model.insert()
        self.logger.info(
            "save_user_bot: inserted UserBotModel chatbot_id=%s for user %s",
            model.chatbot_id,
            model.user_id,
        )
        return model

    async def promote_user_bot(
        self,
        chatbot_id: str,
        user_id: int,
    ) -> "UserBotModel":
        """Promote an ephemeral bot to a persisted ``navigator.users_bots`` row.

        Verifies the bot is in ``phase="ready"``, writes the DB row via
        :meth:`save_user_bot`, removes the ephemeral registry entry, and
        optionally dumps the FAISS index to S3 if ``rag_mode == "vector"``.

        Args:
            chatbot_id: Canonical UUID string of the bot to promote.
            user_id: Owning user ID (ownership check).

        Returns:
            The persisted ``UserBotModel``.

        Raises:
            ValueError: If the bot is not found, not owned by ``user_id``,
                already promoted, or not in ``phase="ready"``.
        """
        import uuid as _uuid  # noqa: PLC0415

        status = self._ephemeral_registry.get(chatbot_id, user_id)
        if status is None:
            raise ValueError(
                f"promote_user_bot: no ephemeral bot {chatbot_id!r} for user {user_id} "
                "(already promoted or never created)."
            )
        if status.phase != "ready":
            raise ValueError(
                f"promote_user_bot: bot {chatbot_id!r} is in phase={status.phase!r}, "
                "must be 'ready' to promote (409)."
            )

        # Fetch the in-memory bot instance.
        bot = self._bots.get(chatbot_id)
        if bot is None:
            raise ValueError(f"promote_user_bot: bot {chatbot_id!r} not found in active bots.")

        # Build the UserBotModel from the bot's state for DB persistence.
        # FIX-10: dynamically derive the field set from UserBotModel.model_fields
        # rather than maintaining a hardcoded list.
        try:
            _model_fields = set(UserBotModel.model_fields.keys()) - {
                "chatbot_id",
                "user_id",
                "created_at",
                "updated_at",
                "mcp_config",
                "tools_config",  # handled separately below
            }
            field_values = {}
            for field_name in _model_fields:
                val = getattr(bot, field_name, None)
                if val is not None:
                    field_values[field_name] = val
            model = UserBotModel(
                chatbot_id=_uuid.UUID(chatbot_id),
                user_id=user_id,
                **field_values,
            )
            # Preserve encrypted blobs from the bot instance.
            if getattr(bot, "mcp_config", None) is not None:
                model.mcp_config = bot.mcp_config  # already encrypted
            if getattr(bot, "tools_config", None) is not None:
                model.tools_config = bot.tools_config  # already encrypted

            # If vector mode: dump FAISS to S3 and store path.
            faiss_store = getattr(bot, "_ephemeral_faiss_store", None)
            if faiss_store is not None and status.rag_mode == "vector":
                try:
                    from ...tools.filemanager import FileManagerToolkit  # noqa: PLC0415
                    import os as _os  # noqa: PLC0415

                    bucket = _os.environ.get("S3_BUCKET") or _os.environ.get("AWS_S3_BUCKET")
                    if bucket:
                        fm = FileManagerToolkit(manager_type="s3", bucket=bucket)
                    else:
                        fm = FileManagerToolkit(manager_type="fs")
                    s3_path = await faiss_store.dump_to_s3(chatbot_id, fm)
                    vc = dict(model.vector_config or {})
                    vc["faiss_persist_path"] = s3_path
                    model.vector_config = vc
                except Exception as exc:  # noqa: BLE001
                    self.logger.warning(
                        "promote_user_bot: FAISS dump failed for %s: %s",
                        chatbot_id,
                        exc,
                    )
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"promote_user_bot: failed to build UserBotModel for {chatbot_id!r}: {exc}") from exc

        # Persist to DB via save_user_bot.
        await self.save_user_bot(model)

        # Remove from ephemeral registry (bot remains accessible in _bots via normal path).
        await self._ephemeral_registry.remove(chatbot_id)  # FIX-1: async remove

        self.logger.info(
            "promote_user_bot: promoted ephemeral bot %s for user %s",
            chatbot_id,
            user_id,
        )
        return model

    def get_ephemeral_status(
        self,
        chatbot_id: str,
        user_id: Optional[int] = None,
        *,
        owner_id: Optional[str] = None,
    ):
        """Return the ``EphemeralAgentStatus`` for *chatbot_id* owned by the given owner.

        Accepts either the legacy ``user_id: int`` (backward compat) or the new
        ``owner_id: str`` keyword argument (FEAT-208 agent-owner path).

        Args:
            chatbot_id: Canonical UUID string.
            user_id: Owning human user ID (legacy positional path).
            owner_id: Canonical owner string ID (new keyword path).

        Returns:
            The ``EphemeralAgentStatus`` or ``None`` if not found / wrong owner.

        Raises:
            ValueError: If neither ``user_id`` nor ``owner_id`` is provided.
        """
        if owner_id is None and user_id is not None:
            owner_id = str(user_id)
        elif owner_id is None:
            raise ValueError("get_ephemeral_status: either 'user_id' or 'owner_id' is required.")
        return self._ephemeral_registry.get(chatbot_id, owner_id=owner_id)

    async def discard_ephemeral_user_bot(
        self,
        chatbot_id: str,
        user_id: Optional[int] = None,
        *,
        owner_id: Optional[str] = None,
    ) -> bool:
        """Remove an ephemeral bot from memory and clean up its resources.

        Accepts either the legacy ``user_id: int`` (backward compat) or the new
        ``owner_id: str`` keyword argument (FEAT-208 agent-owner path).

        Args:
            chatbot_id: Canonical UUID string.
            user_id: Owning human user ID (legacy positional path; ownership check).
            owner_id: Canonical owner string ID (new keyword path; ownership check).

        Returns:
            ``True`` if the bot was found and removed, ``False`` otherwise.

        Raises:
            ValueError: If neither ``user_id`` nor ``owner_id`` is provided.
        """
        if owner_id is None and user_id is not None:
            owner_id = str(user_id)
        elif owner_id is None:
            raise ValueError("discard_ephemeral_user_bot: either 'user_id' or 'owner_id' is required.")
        status = self._ephemeral_registry.get(chatbot_id, owner_id=owner_id)
        if status is None:
            return False
        await self._ephemeral_registry.remove(chatbot_id)  # FIX-1: async remove
        self._bots.pop(chatbot_id, None)
        self.logger.info(
            "discard_ephemeral_user_bot: discarded %s for owner %s",
            chatbot_id,
            owner_id,
        )
        return True

    async def save_agent(self, name: str, **kwargs) -> None:
        """Save a Agent to the DB."""
        self.logger.info("Saving Agent %s into DB ...", name)
        db = self.app["database"]
        async with await db.acquire() as conn:
            BotModel.Meta.connection = conn
            try:
                try:
                    bot = await BotModel.get(name=name)
                except NoDataFound:
                    bot = None
                if bot:
                    self.logger.info("Bot %s already exists.", name)
                    for key, val in kwargs.items():
                        bot.set(key, val)
                    await bot.update()
                    self.logger.info("Bot %s updated.", name)
                else:
                    self.logger.info("Bot %s not found. Creating new one.", name)
                    # Create a new Bot
                    new_bot = BotModel(name=name, **kwargs)
                    await new_bot.insert()
                self.logger.info("Bot %s saved into DB.", name)
                return True
            except Exception as e:
                self.logger.error(f"Failed to Create new Bot {name} from DB: {e}")
                return None

    def get_app(self) -> web.Application:
        """Get the app."""
        if self.app is None:
            raise RuntimeError("App is not set.")
        return self.app

    def _register_shared_redis(self) -> None:
        """Publish a shared ``app['redis']`` client, idempotently.

        Called from :meth:`setup`. If ``app['redis']`` is already populated
        (tests, custom bootstraps, explicit user wiring), keep it untouched
        and mark BotManager as not owning it. Otherwise, build a lazy
        ``redis.asyncio`` client from :data:`parrot.conf.REDIS_URL` and
        register an ``on_cleanup`` hook that closes it on shutdown.

        ``redis.asyncio.from_url`` does not open a connection until the
        first command is issued, so the call is safe in a synchronous
        setup path.
        """
        existing = self.app.get("redis")
        if existing is not None:
            self._redis_owned = False
            self.logger.info("BotManager: app['redis'] already set by another " "component — reusing it (owned=False).")
            return

        import redis.asyncio as aioredis

        self.app["redis"] = aioredis.from_url(
            REDIS_URL,
            decode_responses=True,
        )
        self._redis_owned = True
        self.app.on_cleanup.append(self._cleanup_shared_redis)
        self.logger.info(
            "BotManager: registered shared Redis client at " "app['redis'] (owned=True, url=%s).",
            REDIS_URL,
        )

    async def _a2ui_deeplink_invoker(self, *, agent_name: str, query: str, session_id: str, user_id: str):
        """``ResumeInvoker`` for the A2UI deep-link web route (FEAT-469 TASK-2574).

        Resolves the agent via ``get_bot`` and injects the structured
        ``a2ui_action`` turn through the same ``bot.ask()`` path AgentTalk's
        POST flow uses.
        """
        agent = await self.get_bot(agent_name)
        reply = await agent.ask(question=query, session_id=session_id, user_id=user_id)
        to_text = getattr(reply, "to_text", None)
        if to_text is None:
            return reply
        return to_text() if callable(to_text) else to_text

    async def _a2ui_deeplink_runtime_factory(self, agent_id: str, user_id: str):
        """``RuntimeFactory`` for the A2UI deep-link web route (FEAT-469 TASK-2574).

        Builds a fresh ``A2UIRuntime`` bound to ``(agent_id, user_id)`` so a
        deep-link resume persists surface state exactly like the HTTP/A2A
        transports (TASK-2570's adapters bind ``user_id`` at construction
        time; a shared/cached runtime would leak state across users).
        """
        from parrot.outputs.a2ui.runtime.adapters import (
            ConversationMemorySurfaceStore,
            ToolManagerExecutor,
        )
        from parrot.outputs.a2ui.runtime.dispatch import A2UIRuntime

        agent = await self.get_bot(agent_id)
        store = ConversationMemorySurfaceStore(agent.conversation_memory, user_id=user_id)
        executor = ToolManagerExecutor(agent.tool_manager)
        return A2UIRuntime(executor=executor, surfaces=store, pending=store)

    def _register_a2ui_deeplink_routes(self) -> None:
        """Mount the A2UI deep-link web resume route (FEAT-469 TASK-2574).

        Guards against a missing Redis client (spec §7: a deployment without
        Redis must not crash on startup — deep links simply degrade, the
        resume link itself is minted lazily elsewhere and never used).
        ``setup_deeplink_routes`` itself guards against double registration.
        """
        redis = self.app.get("redis")
        if redis is None:
            self.logger.warning(
                "A2UI deep-link web resume route not mounted: no Redis client " "available at app['redis']."
            )
            return

        from parrot.handlers.deeplink import setup_deeplink_routes
        from parrot.outputs.a2ui.deeplink import DeepLinkService

        service = DeepLinkService(redis)
        setup_deeplink_routes(
            self.app,
            service,
            self._a2ui_deeplink_invoker,
            runtime_factory=self._a2ui_deeplink_runtime_factory,
        )

    async def invalidate_repl_session(self, *, tenant: str, principal: str, login: str) -> None:
        """Invalidate a trusted session on logout, expiry or revocation. Never accept raw client identity."""
        registry = getattr(self, "_repl_registry", None)
        if registry is None:
            return
        await registry.invalidate(tenant, principal, login)

    async def _repl_session_end(
        self, request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
    ) -> web.StreamResponse:
        """Capture trusted identity before logout and await invalidation on success. Preserve auth errors."""
        route = request.match_info.route
        registry = getattr(self, "_repl_registry", None)
        if registry is not None and isinstance(request, web.Request):
            # Ordered before the view authenticates: a logout from here on refuses this request a shared worker.
            request["repl_ticket"] = registry.ticket()
        if getattr(route, "name", None) != "api_logout":
            return await handler(request)

        session = getattr(request, "session", None)
        if session is None:
            from navigator_session import get_session  # noqa: PLC0415 - use the host's installed session storage

            try:
                session = await get_session(request)
            except RuntimeError as exc:
                self.logger.debug("BotManager: unable to capture logout session identity: %s", exc)
        try:
            tenant = await resolve_request_tenant(request.app, request)
        except web.HTTPException as exc:
            # A tenant denial must never stop the user from logging out.
            self.logger.warning("BotManager: no tenant for the logout session (%s); idle TTL applies", exc.status)
            tenant = None
        principal = resolve_user_id(request, session)
        login = getattr(session, "session_id", None)

        response = await handler(request)
        if 200 <= response.status < 300 and tenant and principal and login:
            try:
                await self.invalidate_repl_session(tenant=str(tenant), principal=str(principal), login=str(login))
            except Exception:  # noqa: BLE001 - the logout already succeeded; its response stands
                self.logger.error("BotManager: REPL session invalidation failed at logout", exc_info=True)
        return response

    async def _cleanup_all_bots(self, app: web.Application) -> None:
        """aiohttp on_cleanup callback: clean every registered bot concurrently.

        Iterates ``self._bots`` and awaits each bot's ``cleanup()`` via
        :meth:`_safe_cleanup`, which enforces :data:`~parrot.conf.BOT_CLEANUP_TIMEOUT`
        and isolates failures so one misbehaving bot cannot block the rest.
        Logs a summary line at INFO level when done.
        """
        scoped = self._scoped.all_entries()
        await self._cleanup_scoped_entries(scoped)
        registry = getattr(self, "_repl_registry", None)
        if registry is not None:
            tasks = tuple(getattr(self, "_repl_tasks", ()))
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            try:
                await registry.shutdown()
            except Exception:  # noqa: BLE001 - bot cleanup must continue after registry teardown failure
                self.logger.warning("BotManager: REPL registry shutdown failed", exc_info=True)
        if not self._bots:
            self.logger.debug("BotManager: no bots to clean up")
            return

        self.logger.info(
            "BotManager: cleaning up %d bot(s) (timeout=%ds)",
            len(self._bots),
            BOT_CLEANUP_TIMEOUT,
        )
        results = await asyncio.gather(
            *(self._safe_cleanup(name, bot) for name, bot in self._bots.items()),
            return_exceptions=False,
        )
        failed = sum(1 for ok in results if not ok)
        ok_count = len(results) - failed
        self.logger.info(
            "BotManager: bot cleanup complete — %d ok, %d failed",
            ok_count,
            failed,
        )

    async def _safe_cleanup(self, name: str, bot: AbstractBot) -> bool:
        """Run ``bot.cleanup()`` with timeout and exception isolation.

        Returns ``True`` on success, ``False`` on timeout or exception.
        Never raises — the gather in :meth:`_cleanup_all_bots` must always
        complete.  Maintains an idempotency guard (``self._cleaned_up``) so
        bots used as async context managers are not cleaned up twice.

        Args:
            name: The bot's registered name (key in ``self._bots``).
            bot: The bot instance whose ``cleanup()`` will be awaited.

        Returns:
            ``True`` if cleanup completed successfully, ``False`` otherwise.
        """
        if name in self._cleaned_up:
            self.logger.debug("BotManager: bot '%s' already cleaned up", name)
            return True
        if not await cleanup_bot_instance(bot, label=name):
            return False
        self._cleaned_up.add(name)
        return True

    async def _close_catalog_stores(self, app: web.Application) -> None:
        """aiohttp on_cleanup callback: close the shared catalog stores' pools.

        A failure is logged, never raised, so the remaining cleanup hooks run.
        """
        from parrot.datacatalog.pg import close_shared_catalog_stores

        try:
            await close_shared_catalog_stores()
        except Exception as exc:  # noqa: BLE001 - cleanup must not fail the app shutdown
            self.logger.warning("BotManager: shared catalog store cleanup failed: %s", type(exc).__name__)

    async def _cleanup_shared_redis(self, app: web.Application) -> None:
        """aiohttp cleanup hook: close the shared Redis when we own it."""
        if not self._redis_owned:
            return
        client = app.pop("redis", None)
        if client is None:
            return
        close = getattr(client, "aclose", None) or client.close
        result = close()
        if hasattr(result, "__await__"):
            await result

    def _register_voice_routes(self, router) -> bool:
        """Register the AgentVoiceTalk voice route under the optional guard.

        Imports the voice handler defensively: ``AgentVoiceTalk`` reaches the
        ``ai-parrot-integrations[voice]`` stack via lazy imports, so the import
        here usually succeeds even without the extra. The ``ImportError`` guard
        is defence-in-depth — a broken/absent voice stack logs a warning and
        skips the route instead of crashing server boot.

        Args:
            router: The aiohttp ``UrlDispatcher`` to register the route on.

        Returns:
            ``True`` if the voice route was registered, ``False`` if it was
            skipped because the voice stack could not be imported.
        """
        try:
            from ..handlers.agent_voice import AgentVoiceTalk
        except ImportError as exc:
            self.logger.warning(
                "Voice endpoints disabled (%s); install "
                "'ai-parrot-integrations[voice]' to enable "
                "POST /api/v1/agents/voice/{agent_id}.",
                exc,
            )
            return False
        router.add_view(
            "/api/v1/agents/voice/{agent_id}",
            AgentVoiceTalk,
        )
        return True

    def _register_transcribe_route(self, router) -> bool:
        """Register the transcribe-only STT endpoint (FEAT-249 Mode B — TASK-1608).

        Mounts ``AgentTranscribeOnly`` at
        ``POST /api/v1/agents/transcribe/{agent_id}`` under the same
        lazy-import guard as ``_register_voice_routes``.  When the voice extra is
        absent, a warning is logged and the route is skipped — server boot is
        unaffected.

        Args:
            router: The aiohttp ``UrlDispatcher`` to register the route on.

        Returns:
            ``True`` if the route was registered, ``False`` if skipped.
        """
        try:
            from ..handlers.agent_voice import AgentTranscribeOnly
        except ImportError as exc:
            self.logger.warning(
                "Transcribe endpoint disabled (%s); install "
                "'ai-parrot-integrations[voice]' to enable "
                "POST /api/v1/agents/transcribe/{agent_id}.",
                exc,
            )
            return False
        router.add_view(
            "/api/v1/agents/transcribe/{agent_id}",
            AgentTranscribeOnly,
        )
        self.logger.info("Transcribe-only route registered at /api/v1/agents/transcribe/{agent_id} (Mode B).")
        return True

    def _register_voice_chat_routes(self, app: web.Application) -> bool:
        """Register the Gemini Live + LITE avatar WebSocket route (FEAT-245 Mode D).

        Mounts ``VoiceChatHandler`` at ``/ws/voice`` under a lazy-import guard so
        a server without ``ai-parrot-integrations[voice]`` or Gemini credentials
        still boots — the route is simply skipped with a warning.

        Args:
            app: The aiohttp Application.

        Returns:
            ``True`` if the route was registered, ``False`` otherwise.
        """
        try:
            from parrot.voice.handler import VoiceChatHandler
        except ImportError as exc:
            self.logger.warning(
                "VoiceChatHandler (/ws/voice) disabled (%s); install "
                "'ai-parrot-integrations[voice]' to enable Mode D (Gemini Live).",
                exc,
            )
            return False

        broadcast_service, nova_bot_factory = self._build_broadcast_service(app)
        # require_auth: the route is reached without the global auth middleware
        # (browsers cannot set Authorization on a WebSocket handshake, so hosts
        # exclude /ws/voice from it), so the handler is the only gate. Without
        # it an anonymous client could open Gemini Live sessions on the
        # server's credentials and act as any user via the legacy ?user_id=.
        handler = VoiceChatHandler(
            require_auth=True,
            broadcast_service=broadcast_service,
            nova_bot_factory=nova_bot_factory,
        )
        handler.setup_routes(app, include_health=False, include_static=False)
        self.logger.info("VoiceChatHandler registered at /ws/voice (Mode D).")
        if broadcast_service is not None:
            self._register_voice_broadcast_routes(app, broadcast_service)
        return True

    def _register_speech_routes(self, router, app: web.Application) -> bool:
        """Mount the FEAT-941 narration and transcription routes.

        ``POST /api/v1/agents/speak/{agent_id}`` (``AgentSpeak``), ``GET /ws/transcribe/{agent_id}``
        (``TranscribeWSHandler``) and ``GET /ws/speak/{agent_id}`` (``SpeakWSHandler``), under the same lazy-import
        guard as ``_register_transcribe_route``. Hosts must exclude ``/ws/transcribe/*`` and ``/ws/speak/*`` from the
        auth middleware (the sockets authenticate themselves).

        Args:
            router: The aiohttp ``UrlDispatcher`` for the HTTP view.
            app: The aiohttp Application (WebSocket routes and the cleanup hook).

        Returns:
            ``True`` if the routes were registered, ``False`` if skipped.
        """
        try:
            from ..handlers.agent_speak import AgentSpeak
            from ..handlers.speak_ws import SpeakWSHandler
            from ..handlers.transcribe_ws import TranscribeWSHandler
        except ImportError as exc:
            self.logger.warning(
                "Speech routes disabled (%s); install 'ai-parrot-integrations[voice]' to enable "
                "/api/v1/agents/speak/{agent_id}, /ws/transcribe/{agent_id} and /ws/speak/{agent_id}.",
                exc,
            )
            return False
        router.add_view("/api/v1/agents/speak/{agent_id}", AgentSpeak)
        app.router.add_get("/ws/transcribe/{agent_id}", TranscribeWSHandler().handle)
        app.router.add_get("/ws/speak/{agent_id}", SpeakWSHandler().handle)
        try:
            from parrot.voice.tts.synthesizer import close_shared_synthesizers
        except ImportError as exc:
            # The handlers import the voice stack lazily, so a missing distribution first shows here. A missing
            # provider extra is only detected when a request needs it.
            self.logger.warning(
                "Voice stack unavailable (%s); speech routes will answer 'unavailable' until "
                "'ai-parrot-integrations[voice]' is installed.",
                exc,
            )
        else:

            async def _close_speech_synthesizers(_app: web.Application) -> None:
                await close_shared_synthesizers()

            app.on_cleanup.append(_close_speech_synthesizers)
        self.logger.info("Speech routes registered: /api/v1/agents/speak, /ws/transcribe, /ws/speak (FEAT-941).")
        return True

    def _build_broadcast_service(self, app: web.Application):
        """Build the FEAT-537 broadcast service, or ``(None, None)``.

        Guarded exactly like every other optional integration: a server without
        ``PARROT_BROADCAST_REDIS_URL``, without the LiveKit/Redis extras, or
        without LiveKit credentials still boots — broadcast mode is simply not
        offered.  Returning ``None`` also leaves ``/ws/voice`` byte-identical to
        its pre-FEAT-537 behaviour.

        Args:
            app: The aiohttp Application (used for startup/cleanup hooks).

        Returns:
            ``(service, nova_bot_factory)``, or ``(None, None)`` when disabled.
        """
        redis_url = os.environ.get("PARROT_BROADCAST_REDIS_URL")
        if not redis_url:
            self.logger.info(
                "Voice broadcast (FEAT-537) disabled: set "
                "PARROT_BROADCAST_REDIS_URL to enable moderated multi-browser "
                "broadcasts."
            )
            return None, None

        try:
            from parrot.bots.voice import create_voice_bot
            from parrot.integrations.liveavatar.broadcast.redis_registry import (
                RedisBroadcastRegistry,
            )
            from parrot.integrations.liveavatar.broadcast.service import (
                BroadcastService,
            )
            from parrot.integrations.liveavatar.broadcast.worker_transport import (
                WorkerAddressRegistry,
            )
            from parrot.integrations.liveavatar.room_manager import LiveKitRoomManager
            from parrot.models.voice import VoiceConfig, VoiceProvider
        except ImportError as exc:
            self.logger.warning(
                "Voice broadcast (FEAT-537) disabled (%s); install " "'ai-parrot-integrations[broadcast]'.",
                exc,
            )
            return None, None

        try:
            room_manager = LiveKitRoomManager()
        except KeyError as exc:
            self.logger.warning(
                "Voice broadcast (FEAT-537) disabled: missing LiveKit env var %s.",
                exc,
            )
            return None, None

        def _nova_bot_factory():
            """Build the single Nova VoiceBot one broadcast uses.

            A broadcast fixes the provider for its lifetime (spec §2), so this
            is deliberately separate from the handler's general bot factory,
            which the UI may rebind when a user switches provider.
            """
            return create_voice_bot(
                name="BroadcastAgent",
                voice_config=VoiceConfig(
                    provider=VoiceProvider.NOVA,
                    model="nova-2-sonic",
                    voice_name="matthew",
                ),
            )

        registry = RedisBroadcastRegistry.from_url(redis_url)
        worker_registry = WorkerAddressRegistry(getattr(registry, "_redis", None))
        service = BroadcastService(
            registry,
            room_manager,
            nova_bot_factory=_nova_bot_factory,
            worker_registry=worker_registry,
        )

        async def _start_reconciler(_app: web.Application) -> None:
            service.start_reconciler()

        async def _close_service(_app: web.Application) -> None:
            await service.aclose()
            await registry.aclose()

        app.on_startup.append(_start_reconciler)
        app.on_cleanup.append(_close_service)
        self._register_worker_relay(app, service, worker_registry)
        app["voice_broadcast_service"] = service
        self.logger.info("Voice broadcast (FEAT-537) enabled on worker %s.", service.worker_id)
        return service, _nova_bot_factory

    def _register_worker_relay(self, app: web.Application, service, worker_registry) -> bool:
        """Serve this worker's cross-worker speaker relay on an internal port.

        Without this, a speaker admitted on a worker that does not own the
        producer cannot be heard at all: ``attach_speaker_input`` resolves the
        owner's address, finds nothing registered, and fails closed with
        ``owner_lost``. The relay module exists precisely for that hop.

        The relay is **not** mounted on the public application — it accepts
        audio that the agent is about to speak to the whole audience, so it
        gets its own listener on an operator-chosen internal interface. It is
        therefore opt-in: set ``PARROT_BROADCAST_WORKER_URL`` to the address
        peers should dial (``ws://`` or ``wss://``), optionally
        ``PARROT_BROADCAST_WORKER_BIND`` as ``host:port`` when the bind
        address differs from the advertised one, and
        ``PARROT_BROADCAST_WORKER_TOKEN`` to the shared service token.

        Single-worker deployments need none of this: the speaker and the
        producer are the same process and the local path is used.

        Args:
            app: The public aiohttp Application (used only for lifecycle hooks).
            service: The built ``BroadcastService``.
            worker_registry: Registry this worker advertises itself in.

        Returns:
            ``True`` when the relay will be started.
        """
        from parrot.integrations.liveavatar.broadcast.worker_transport import (
            WorkerAddressRegistry,
            WorkerRelayServer,
            resolve_worker_token,
        )

        advertised = os.environ.get("PARROT_BROADCAST_WORKER_URL")
        if not advertised:
            self.logger.info(
                "Voice broadcast cross-worker relay disabled: set "
                "PARROT_BROADCAST_WORKER_URL to enable multi-worker "
                "deployments (single-worker setups do not need it)."
            )
            return False
        if not resolve_worker_token(None):
            self.logger.warning(
                "Voice broadcast cross-worker relay disabled: "
                "PARROT_BROADCAST_WORKER_URL is set but "
                "PARROT_BROADCAST_WORKER_TOKEN is not. Refusing to serve an "
                "unauthenticated relay."
            )
            return False

        try:
            url = WorkerAddressRegistry.validate_url(advertised)
        except Exception as exc:  # noqa: BLE001 — bad config, not a crash
            self.logger.warning("Voice broadcast relay disabled: %s", exc)
            return False

        host, port = self._relay_bind_target(url)
        state: dict = {}

        async def _start_relay(_app: web.Application) -> None:
            relay_app = web.Application()
            WorkerRelayServer(service).setup_routes(relay_app)
            runner = web.AppRunner(relay_app)
            await runner.setup()
            site = web.TCPSite(runner, host, port)
            await site.start()
            state["runner"] = runner
            await worker_registry.register(service.worker_id, url)
            state["task"] = asyncio.create_task(_refresh())
            self.logger.info(
                "Voice broadcast worker relay listening on %s:%s, advertised as %s",
                host,
                port,
                url,
            )

        async def _refresh() -> None:
            """Keep the registration alive; it is deliberately TTL'd."""
            while True:
                await asyncio.sleep(10)
                try:
                    await worker_registry.register(service.worker_id, url)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 — a refresh loop must not die
                    self.logger.warning("Voice broadcast relay re-registration failed", exc_info=True)

        async def _stop_relay(_app: web.Application) -> None:
            task = state.pop("task", None)
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            with contextlib.suppress(Exception):
                await worker_registry.unregister(service.worker_id)
            runner = state.pop("runner", None)
            if runner is not None:
                await runner.cleanup()

        app.on_startup.append(_start_relay)
        app.on_cleanup.append(_stop_relay)
        return True

    @staticmethod
    def _relay_bind_target(url: str) -> tuple:
        """Resolve the ``(host, port)`` the relay listener binds to.

        Defaults to the advertised URL's own host and port, which is right
        when the worker is reachable at the address it advertises. Deployments
        behind a proxy or on a different interface override it with
        ``PARROT_BROADCAST_WORKER_BIND``.

        Args:
            url: The validated advertised URL.

        Returns:
            ``(host, port)``.
        """
        from urllib.parse import urlparse

        override = os.environ.get("PARROT_BROADCAST_WORKER_BIND")
        if override:
            host, _, raw_port = override.rpartition(":")
            return (host or "0.0.0.0", int(raw_port))
        parsed = urlparse(url)
        default_port = 443 if parsed.scheme == "wss" else 80
        return (parsed.hostname or "0.0.0.0", parsed.port or default_port)

    def _register_voice_broadcast_routes(self, app: web.Application, service) -> bool:
        """Mount the broadcast HTTP API under the optional-integration guard.

        Args:
            app: The aiohttp Application.
            service: The built ``BroadcastService``.

        Returns:
            ``True`` if the routes were registered.
        """
        try:
            from parrot.handlers.voice_broadcast import (
                register_voice_broadcast_routes,
            )
        except ImportError as exc:
            self.logger.warning("Voice broadcast HTTP routes disabled (%s).", exc)
            return False
        register_voice_broadcast_routes(app, service)
        self.logger.info(
            "Voice broadcast routes registered at " "/api/v1/agents/{agent_id}/voice-broadcasts (FEAT-537)."
        )
        return True

    def _register_avatar_routes(self, router) -> bool:
        """Register the avatar session start/stop routes (FEAT-242 Phase A).

        Delegates to ``parrot.handlers.avatar.register_avatar_routes`` which
        guards on the optional ``ai-parrot-integrations[liveavatar]`` extra and
        serves the routes through the authenticated ``AvatarSessionView``.  Also
        registers a shutdown hook to tear down any lingering avatar sessions.

        Args:
            router: The aiohttp ``UrlDispatcher`` to register routes on.

        Returns:
            ``True`` if the avatar routes were registered, ``False`` otherwise.
        """
        try:
            from ..handlers.avatar import (
                close_all_avatar_sessions,
                register_avatar_routes,
            )
        except ImportError as exc:
            self.logger.warning(
                "Avatar endpoints disabled (%s); install "
                "'ai-parrot-integrations[liveavatar]' to enable "
                "POST /api/v1/agents/avatar/{agent_id}/start.",
                exc,
            )
            return False
        registered = register_avatar_routes(router)
        if registered and self.app is not None:
            self.app.on_cleanup.append(close_all_avatar_sessions)
            # Shared avatar voice provider (chat→avatar "mouth"). Cheap to
            # construct — the heavy Supertonic ONNX load is deferred to the
            # first avatar turn. Stored on the app so AgentTalk can synthesize
            # the streamed reply into PCM for the active avatar session.
            try:
                import os as _os  # noqa: PLC0415

                from parrot.integrations.liveavatar import AvatarVoiceProvider

                self.app["avatar_voice_provider"] = AvatarVoiceProvider(
                    voice=_os.environ.get("LIVEAVATAR_VOICE") or None,
                    language=_os.environ.get("LIVEAVATAR_LANGUAGE") or None,
                )
                self.logger.info("Avatar voice provider registered (Supertonic loads lazily).")
            except ImportError as exc:  # voice-supertonic extra missing
                self.logger.warning(
                    "Avatar voice provider unavailable (%s); the avatar will "
                    "appear but stay silent. Install "
                    "'ai-parrot-integrations[liveavatar,voice-supertonic]'.",
                    exc,
                )
        return registered

    def _register_fullmode_avatar_routes(self, router) -> bool:
        """Register the FULL mode avatar REST endpoints (FEAT-248).

        Delegates to ``parrot.handlers.avatar_fullmode.register_fullmode_routes``
        which guards on the optional ``ai-parrot-integrations[liveavatar]`` extra
        and registers start/stop/list/transcript routes.  Also registers a shutdown
        hook to tear down any lingering FULL mode sessions.

        Args:
            router: The aiohttp ``UrlDispatcher`` to register routes on.

        Returns:
            ``True`` if the FULL mode routes were registered, ``False`` otherwise.
        """
        try:
            from ..handlers.avatar_fullmode import (
                close_all_fullmode_sessions,
                register_fullmode_routes,
            )
        except ImportError as exc:
            self.logger.warning(
                "FULL mode avatar endpoints disabled (%s); install "
                "'ai-parrot-integrations[liveavatar]' to enable "
                "POST /api/v1/avatar/fullmode/{agent_id}/start.",
                exc,
            )
            return False
        registered = register_fullmode_routes(router)
        if registered and self.app is not None:
            self.app.on_cleanup.append(close_all_fullmode_sessions)
        return registered

    def _register_openai_compat_routes(self, router) -> bool:
        """Register OpenAI-compatible endpoints (FEAT-247).

        Delegates to ``parrot.handlers.openai_compat.register_openai_compat_routes``,
        which exposes ``/v1/chat/completions/{session_id}`` and ``/v1/models``
        so LiveAvatar FULL Mode can call ai-parrot directly as its Custom LLM.
        Guarded by the same defensive ``ImportError`` pattern used by the other
        optional route groups so a missing/broken import degrades gracefully
        instead of crashing boot.

        Args:
            router: The aiohttp ``UrlDispatcher`` to register routes on.

        Returns:
            ``True`` if the OpenAI-compat routes were registered, ``False``
            otherwise.
        """
        try:
            from ..handlers.openai_compat import register_openai_compat_routes
        except ImportError as exc:
            self.logger.warning(
                "OpenAI-compat endpoints disabled (%s).",
                exc,
            )
            return False
        return register_openai_compat_routes(router)

    def _setup_structured_output_transport(self) -> None:
        """Wire the Redis structured-output transport subscriber when enabled (FEAT-249).

        Opt-in via ``ENABLE_STRUCTURED_OUTPUT_TRANSPORT``. The subscriber's own
        ``on_startup`` defers reading ``app['user_socket_manager']``, so registering
        it here (before that key is populated) is safe.
        """
        if not ENABLE_STRUCTURED_OUTPUT_TRANSPORT:
            return
        from ..handlers.liveavatar_output import (
            configure_liveavatar_output_subscriber,
        )

        configure_liveavatar_output_subscriber(self.app)

    def setup(
        self,
        app: web.Application,
        *,
        agent_mount_config: Optional[AgentMCPMountConfig] = None,
        agent_mount_auth_template: Optional[MCPServerConfig] = None,
        agent_mount_pbac_resolver: Optional[PBACResolver] = None,
        agent_mount_audit_sink: Optional[AuditSink] = None,
        studio_routes: bool = True,
    ) -> web.Application:
        """Register BotManager routes on `app`.

        Args:
            app: The aiohttp application to configure.
            studio_routes: When ``False`` the default ``/api/v1/astudio``
                mount is skipped (a host mounts Studio itself, e.g. under a
                tenant prefix, via ``setup_studio_routes``).
            agent_mount_config: Optional FEAT-477 agent-as-MCP-server mount
                configuration. When provided, one MCP endpoint per listed
                agent (plus the optional aggregate) is registered alongside
                the tool-level `ParrotMCPServer`, if any (G11 — the
                tool-level server's behavior is unchanged either way).
                Defaults to `None` (no agent mount — today's behavior).
            agent_mount_auth_template: Optional `MCPServerConfig` whose
                auth fields (`auth_method`, `oauth2_*`, `api_key_store`)
                are copied onto every per-agent server this mount builds.
                Without one, every agent-mount request gets
                `AuthMethod.NONE` and is rejected by principal resolution
                (fail-closed — never open — but also never functional).
                Only read when `agent_mount_config` is also given.
            agent_mount_pbac_resolver: Optional `(pctx, resource,
                required_permissions) -> bool` PBAC resolver (the
                `PBACPermissionResolver.can_execute` shape) enforcing
                `tools/list`/`tools/call` on the agent mount. `None`
                (default) denies every call — deny-by-default, not a
                silent no-op. Only read when `agent_mount_config` is also
                given.
            agent_mount_audit_sink: Optional callback invoked with every
                agent-mount `tools/call` decision and principal-resolution
                failure. `None` (default) only logs. Only read when
                `agent_mount_config` is also given.

        Returns:
            The configured `app`.
        """
        self.app = None
        if app:
            self.app = app if isinstance(app, web.Application) else app.get_app()
        self._bind_repl_registry(self.app)
        # register signals for startup and shutdown
        self.app.on_startup.append(self.on_startup)
        self.app.on_shutdown.append(self.on_shutdown)
        # Register per-bot cleanup BEFORE shared-Redis cleanup so bots can
        # still use app['redis'] inside their own cleanup() coroutines.
        self.app.on_cleanup.append(self._cleanup_all_bots)
        # Close shared catalog-store pools AFTER the bots' own cleanup.
        self.app.on_cleanup.append(self._close_catalog_stores)
        # Studio runtime (FEAT-621): hooks added once per app; a no-op at startup unless the backend is ``database``.
        from .studio_runtime import add_studio_runtime_hooks

        add_studio_runtime_hooks(self.app)
        # Publish a shared Redis client so every ai-parrot component that
        # expects ``app['redis']`` (navigator-auth refresh-token rotation,
        # FEAT-108 VaultTokenSync, Jira OAuth state, etc.) finds one. If a
        # prior component already set the key, respect it.
        self._register_shared_redis()
        # FEAT-878: validate user-store switches (fail closed) + Redis diagnostics/cleanup hooks.
        from parrot.userstore.checks import install_user_store_hooks

        install_user_store_hooks(self.app)
        # Add Manager to main Application:
        self.app["bot_manager"] = self
        # Register OAuth2 providers after startup (FEAT-144)
        # Uses a deferred callback so app["jira_oauth_manager"] is available.
        # Descriptor managers must be wired before aiohttp freezes the router
        # and startup signal; their setup adds both routes and lifecycle hooks.
        # FEAT-777 M1: shared connection-event publisher + per-principal Redis push sink (SSE).
        self._setup_connection_push(self.app)
        # FEAT-777 M2: Slack account-link issuer + request-independent connection authorizer.
        self._setup_channel_links(self.app)
        self._register_descriptor_oauth2_providers(self.app)
        self._register_o365_oauth2_provider(self.app)
        self._register_jira_oauth2_provider(self.app)
        self.schedule_oauth2_startup(self.app)
        # FEAT-598 (TASK-3805): default data-plane guard wiring, in two phases.
        # 1. Build PBAC + the guard NOW, while the app is still mutable:
        #    PDP.setup(app) appends a middleware, on_startup/on_shutdown
        #    signals and /api/v1/abac/* routes, all of which are frozen by the
        #    time on_startup callbacks run ("Cannot modify frozen list").
        setup_dataplane_guard(self.app, policy_dir=PARROT_PBAC_POLICY_DIR)
        # 2. Inject it into bots in a deferred callback, after self.on_startup
        #    (registered above) has completed load_bots(app) — on_startup
        #    callbacks run in append order, so the managed-bot collection is
        #    populated by the time this callback walks it.
        self.app.on_startup.append(self._setup_dataplane_guard)
        ## Configure Routes
        router = self.app.router
        # Chat Information Router
        router.add_view("/api/v1/chats", ChatHandler)
        router.add_view("/api/v1/chat/{chatbot_name}", ChatHandler)
        router.add_view("/api/v1/chat/{chatbot_name}/{method_name}", ChatHandler)
        # Talk with agents:
        router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)
        router.add_view("/api/v1/agents/chat/{agent_id}/{method_name}", AgentTalk)
        # FEAT-1082: agent-scoped QuerySource catalog associations (PATCH).
        router.add_view("/api/v1/agents/{agent_id}/data-catalog/query-slugs", AgentCatalogHandler)
        # A2UI Agent Functions runtime (FEAT-469 TASK-2573, spec §3 Module 6, G6) —
        # a DEDICATED endpoint for renderer->agent envelopes, deliberately NOT
        # routed through the AgentTalk POST above (spec §8). The literal
        # "/capabilities" and "/surfaces/{surface_id}" sub-routes are
        # registered first so aiohttp resolves them before matching either as
        # part of the bare "{agent_id}/a2ui" pattern, mirroring the
        # knowledge-router precedent below.
        router.add_view("/api/v1/agents/{agent_id}/a2ui/capabilities", A2UIHandler)
        # FEAT-492 (TASK-2703): mirror of the ui_surfaces REST lane's
        # negotiated GET — same SurfaceNegotiationService, no duplicated
        # negotiation logic.
        router.add_view("/api/v1/agents/{agent_id}/a2ui/surfaces/{surface_id}", A2UIHandler)
        router.add_view("/api/v1/agents/{agent_id}/a2ui", A2UIHandler)
        # A2UI deep-link web resume route (FEAT-469 TASK-2574, spec §3 Module 7) —
        # still unmounted before this task; guards internally on Redis
        # availability and on double registration.
        self._register_a2ui_deeplink_routes()
        # FEAT-492: persistent ui_surfaces plane (bookmarkable A2UI surfaces,
        # spec §3 Module 4) — one UISurfacesHandler dispatching on match_info/
        # path suffix (InfographicTalk/RecipeHandler idiom), five URL shapes.
        router.add_view("/api/v1/ui/surfaces", UISurfacesHandler)
        router.add_view("/api/v1/ui/surfaces/{surface_id}", UISurfacesHandler)
        router.add_view("/api/v1/ui/surfaces/{surface_id}/refresh", UISurfacesHandler)
        router.add_view("/api/v1/ui/surfaces/{surface_id}/sources/{key}/data", UISurfacesHandler)
        router.add_view("/api/v1/ui/surfaces/{surface_id}/share", UISurfacesHandler)
        router.add_view("/api/v1/ui/surfaces/{surface_id}/share/{token}", UISurfacesHandler)
        # FEAT-756: metric definition registry REST lane — /schema before /{metric_id}.
        router.add_view("/api/v1/metrics", MetricDefinitionsHandler)
        router.add_view("/api/v1/metrics/schema", MetricDefinitionsHandler)
        router.add_view("/api/v1/metrics/{metric_id}", MetricDefinitionsHandler)
        # FEAT-988: data catalog administration and refresh routes — /refresh before /{entry_id}.
        router.add_view("/api/v1/datacatalog", DataCatalogHandler)
        router.add_view("/api/v1/datacatalog/{entry_id}/refresh", DataCatalogHandler)
        router.add_view("/api/v1/datacatalog/{entry_id}", DataCatalogHandler)
        self.app.on_startup.append(register_catalog_clearance)
        # Agent knowledge index (PageIndex / GraphIndex) management.
        # Literal action sub-route ({action}: search|ask) MUST be registered
        # before the bare {agent_id} route so aiohttp resolves /search and /ask
        # before matching them as agent IDs.
        router.add_view("/api/v1/agents/knowledge/{agent_id}/{action}", AgentKnowledgeHandler)
        router.add_view("/api/v1/agents/knowledge/{agent_id}", AgentKnowledgeHandler)
        # FEAT-146: HITL response endpoint (agent-driven human-in-the-loop)
        router.add_view("/api/v1/agents/hitl/respond", HITLResponseHandler)

        # FEAT-146: Bootstrap web HITL stack (idempotent).
        # Deferred to on_startup so that app['user_socket_manager'] is
        # guaranteed to be populated before setup_web_hitl runs.
        async def _hitl_deferred_startup(app: web.Application) -> None:
            await setup_web_hitl(app)

        self.app.on_startup.append(_hitl_deferred_startup)
        # FEAT-249: Redis structured-output transport subscriber (opt-in).
        self._setup_structured_output_transport()
        # OAuth2 Integrations routes (FEAT-144)
        router.add_view(
            "/api/v1/agents/integrations/{agent_id}",
            IntegrationsHandler,
        )
        router.add_view(
            "/api/v1/agents/integrations/{agent_id}/{provider}/connect",
            IntegrationsHandler,
        )
        router.add_view(
            "/api/v1/agents/integrations/{agent_id}/{provider}",
            IntegrationsHandler,
        )
        # Principal-level OAuth connection routes (FEAT-773).
        router.add_view("/api/v1/connections", ConnectionsHandler)
        # FEAT-777 M1: register before /{provider} so "events" is not captured as a provider id.
        router.add_view("/api/v1/connections/events", ConnectionEventsHandler)
        router.add_view("/api/v1/connections/me", ConnectionsHandler)
        router.add_view("/api/v1/connections/{provider}", ConnectionsHandler)
        router.add_view("/api/v1/connections/{provider}/start", ConnectionsHandler)
        router.add_view("/api/v1/connections/{provider}/token", ConnectionsHandler)
        router.add_view("/api/v1/connections/{provider}/complete", ConnectionsHandler)
        router.add_view("/api/v1/connections/{provider}/device/start", ConnectionsHandler)
        router.add_view("/api/v1/connections/{provider}/device/poll", ConnectionsHandler)
        # FEAT-777 M2: Slack account-link preview + explicit confirm (session principal only).
        router.add_view("/api/v1/channel-links/{nonce}", ChannelLinksHandler)
        router.add_view("/api/v1/channel-links/{nonce}/confirm", ChannelLinksHandler)
        # User-defined bots: PUT/PATCH/GET/DELETE
        router.add_view("/api/v1/user_agents", UserAgentHandler)
        router.add_view("/api/v1/user_agents/{chatbot_id}", UserAgentHandler)
        # FEAT-149: Ephemeral user agents (POST/GET status/PUT promote/DELETE)
        # The status sub-route MUST be registered before the bare {chatbot_id}
        # route so aiohttp resolves /…/{id}/status correctly.
        router.add_view(
            "/api/v1/agents/user",
            EphemeralUserAgentHandler,
        )
        router.add_view(
            "/api/v1/agents/user/{chatbot_id}/status",
            EphemeralUserAgentHandler,
        )
        router.add_view(
            "/api/v1/agents/user/{chatbot_id}",
            EphemeralUserAgentHandler,
        )
        # FEAT-149: Tool catalog — read-only TOOL_REGISTRY surface
        router.add_view(
            "/api/v1/tools/catalog",
            ToolCatalogHandler,
        )
        # Prompt fine-tuning console (in-memory system-prompt editing).
        # Literal action sub-routes MUST precede the bare {agent_name} route so
        # aiohttp resolves /suggest, /test and /save before the catch-all.
        router.add_view(
            "/api/v1/agents/prompt/{agent_name}/suggest",
            PromptTunerHandler,
        )
        router.add_view(
            "/api/v1/agents/prompt/{agent_name}/test",
            PromptTunerHandler,
        )
        router.add_view(
            "/api/v1/agents/prompt/{agent_name}/save",
            PromptTunerHandler,
        )
        router.add_view(
            "/api/v1/agents/prompt/{agent_name}",
            PromptTunerHandler,
        )
        # Data Analyst creation route:
        router.add_view("/api/v1/agents/analyst", DataAnalystHandler)
        # AgentFactory: meta-agent that drafts and registers new agents
        # from a natural-language description (RAG / tool-agent / clone).
        router.add_view("/api/v1/agents/factory", AgentFactoryHandler)
        # InfographicTalk routes (FEAT-095) — literal resource routes MUST
        # come before the {agent_id} catch-all so aiohttp resolves
        # /templates and /themes before matching them as agent IDs.
        router.add_view(
            "/api/v1/agents/infographic/{resource:templates}",
            InfographicTalk,
        )
        router.add_view(
            "/api/v1/agents/infographic/{resource:templates}/{template_name}",
            InfographicTalk,
        )
        router.add_view(
            "/api/v1/agents/infographic/{resource:themes}",
            InfographicTalk,
        )
        router.add_view(
            "/api/v1/agents/infographic/{resource:themes}/{theme_name}",
            InfographicTalk,
        )
        # Deterministic render route (FEAT-327) — bot-less, LLM-free. The
        # literal `render` resource MUST be registered before the {agent_id}
        # catch-all below, same reasoning as templates/themes above.
        router.add_view(
            "/api/v1/agents/infographic/{resource:render}",
            InfographicTalk,
        )
        # Async render job polling (FEAT-327, Module 4) — grouped with the
        # render route above; also before {agent_id}.
        router.add_view(
            "/api/v1/agents/infographic/{resource:render}/jobs/{job_id}",
            InfographicTalk,
        )
        router.add_view(
            "/api/v1/agents/infographic/{agent_id}",
            InfographicTalk,
        )
        # AgentVoiceTalk route (FEAT-231) — voice I/O adapter around the text
        # path. Registered under the optional-integration guard: the handler
        # reaches the voice stack (ai-parrot-integrations[voice]) via lazy
        # imports, so a missing stack must degrade gracefully, never crash boot.
        self._register_voice_routes(router)
        # Mode B: transcribe-only STT endpoint (FEAT-249 TASK-1608). Allows the
        # FULL-mode frontend to obtain a transcript from ai-parrot's internal STT
        # without invoking the agent. Registered under the same optional guard.
        self._register_transcribe_route(router)
        # Mode D: Gemini Live + LITE avatar WebSocket (FEAT-245/FEAT-249). Mounted
        # under the optional-integration guard; missing [voice] logs a warning.
        self._register_voice_chat_routes(self.app)
        # FEAT-941: text-to-speech narration (HTTP + WS) and WS transcription. Same optional guard;
        # a missing [voice] extra logs a warning and skips the routes.
        self._register_speech_routes(router, self.app)
        # Avatar session routes (FEAT-242 Phase A) — start/stop the LiveAvatar
        # session. Registered under the optional-integration guard like voice:
        # a missing ai-parrot-integrations[liveavatar] extra logs a warning and
        # skips the routes instead of crashing boot.
        self._register_avatar_routes(router)
        # FULL mode avatar routes (FEAT-248) — LiveAvatar-managed STT/TTS/lip-sync.
        # Registered under the same optional-integration guard; a missing stack
        # logs a warning instead of crashing boot.
        self._register_fullmode_avatar_routes(router)
        # OpenAI-compat routes (FEAT-247) — lets LiveAvatar FULL Mode call
        # ai-parrot directly as its Custom LLM. Registered right after the
        # FULL mode routes since it depends on FULLMODE_SESSIONS_KEY.
        self._register_openai_compat_routes(router)
        # Dataset Manager for agents:
        router.add_view("/api/v1/agents/datasets/{agent_id}", DatasetManagerHandler)
        router.add_view("/api/v1/agents/datasets/{agent_id}/{dataset_id}", DatasetManagerHandler)
        if importlib.util.find_spec("parrot.semantic") is not None:
            from ..handlers.semantic import SemanticLayerHandler

            router.add_view("/api/v1/agents/semantic/{agent_id}", SemanticLayerHandler)
            router.add_view("/api/v1/agents/semantic/{agent_id}/{tail:.*}", SemanticLayerHandler)
        # Infographic Recipes (FEAT-324): CRUD + on-demand replay. Unlike
        # DatasetManagerHandler, the recipe store/runner have no per-request
        # cloning path — configure them via
        # ``parrot.handlers.infographic_recipes.register_recipe_routes(app,
        # recipe_store=..., dataset_manager=...)`` at startup; until then the
        # handler returns a clear 500 ("recipe_store is not configured").
        router.add_view("/api/v1/infographic_recipes", RecipeHandler)
        router.add_view("/api/v1/infographic_recipes/{name}", RecipeHandler)
        router.add_view("/api/v1/infographic_recipes/{name}/run", RecipeHandler)
        # Database Agent metadata:
        router.add_view("/api/v1/agents/database/roles", DatabaseRolesHandler)
        router.add_view("/api/v1/agents/database/formats", DatabaseFormatsHandler)
        router.add_view("/api/v1/agents/database/intents", DatabaseIntentsHandler)
        router.add_view("/api/v1/agents/database/drivers", DatabaseDriversHandler)
        router.add_view("/api/v1/agents/database/schemas", DatabaseSchemasHandler)
        router.add_view("/api/v1/agents/database/schemas/{name}", DatabaseSchemasHandler)
        # Utility endpoints
        # Print-to-PDF (FEAT-097)
        router.add_view("/api/v1/utilities/print2pdf", PrintPDFHandler)
        # ChatBot Manager
        ChatbotHandler.configure(self.app, "/api/v1/bots")
        # Tools List (FEAT-475): library-owned so a wheel install of
        # ai-parrot-server also exposes /api/v1/agent_tools; idempotent
        # against a host app (e.g. repo-root app.py) that still registers
        # it directly.
        if "tools_list" not in self.app.router.named_resources():
            self.app.router.add_view("/api/v1/agent_tools", ToolList, name="tools_list")
        # Bot Handler
        router.add_view("/api/v1/chatbots", BotHandler)
        router.add_view("/api/v1/chatbots/{name}", BotHandler)
        # Streaming Handler:
        st = StreamHandler()
        st.configure_routes(self.app)
        # FEAT-244: publish the StreamHandler so the LiveAvatar output subscriber
        # can use it as a fan-out sink for structured-output delivery.
        # Must be set HERE (before on_startup hooks run) so the subscriber's
        # _start hook finds it when it reads app['stream_handler'].
        self.app["stream_handler"] = st
        # Crew Configuration
        if ENABLE_CREWS:
            router.add_view("/api/v1/crew/tools", CrewToolCatalogHandler)
            # Must register BEFORE CrewHandler.configure — its '{id:.*}'
            # catch-all route would otherwise shadow this path.
            router.add_view("/api/v1/crew/special_nodes", CrewSpecialNodeCatalogHandler)
            # Execution-history API (list/detail/replay/schedule/delete).
            # Must register BEFORE CrewHandler.configure — its '{id:.*}'
            # catch-all would otherwise shadow '/api/v1/crew/executions' and
            # resolve 'executions' as a crew id.
            CrewExecutionHistoryHandler.configure(self.app, "/api/v1/crew/executions")
            CrewHandler.configure(self.app, "/api/v1/crew")
            CrewExecutionHandler.configure(self.app, "/api/v1/crews")
        # AgentsFlow state checkpointing ops surface (FEAT-399): list/history/
        # resume/delete over the CheckpointStore contract.
        FlowCheckpointHandler.configure(self.app, "/api/v1/flows/checkpoints")
        # Graceful-shutdown hook: suspend + dump every active checkpointed
        # flow (checkpoint=True) within FLOW_CHECKPOINT_SHUTDOWN_DEADLINE.
        # AgentsFlow.run_flow() registers/unregisters itself with this
        # shared service automatically — nothing else to wire per-flow
        # (code review finding, FEAT-399: this was previously only shown
        # in the example, never actually called by the server).
        get_recovery_service().attach_to_app(self.app)
        # Agent Config CRUD
        router.add_view("/api/v1/agents/config", BotConfigHandler)
        router.add_view("/api/v1/agents/config/{agent_name}", BotConfigHandler)
        # Agent Testing (session-based)
        router.add_view("/api/v1/agents/test/{agent_name}", BotConfigTestHandler)
        # Chat Interaction Persistence
        router.add_view("/api/v1/chat/interactions", ChatInteractionHandler)
        router.add_view("/api/v1/chat/interactions/{session_id}", ChatInteractionHandler)
        # Dashboard Persistence
        if ENABLE_DASHBOARDS:
            router.add_view("/api/v1/dashboards", DashboardHandler)
            router.add_view("/api/v1/dashboards/{dashboard_id}", DashboardHandler)
            router.add_view("/api/v1/dashboards/{dashboard_id}/tabs", DashboardTabHandler)
            router.add_view("/api/v1/dashboards/{dashboard_id}/tabs/{tab_id}", DashboardTabHandler)
        # User credential management routes
        setup_credentials_routes(self.app)
        # Agent Studio — /api/v1/astudio/* management API (FEAT-467)
        if studio_routes:
            setup_studio_routes(self.app)
        # MCP helper routes (discovery, activation, management)
        setup_mcp_helper_routes(self.app)
        # Thales research flow routes (FEAT-425): POST + polling + artifacts
        setup_thales_routes(self.app)
        # Embedded web UI (FEAT-468): mounts the compiled SPA (end-user pages at
        # /, /login, /agents; administration under /admin) when present,
        # gracefully absent otherwise (install-from-git without Node build).
        setup_auth_sdk(self.app)
        setup_admin_ui(self.app)
        setup_agenttalk_sdk(self.app)
        # CommCenter bulk notification sender routes (FEAT-417)
        CommCenterHandler().setup(self.app)
        if self.enable_swagger_api:
            self.logger.info("Setting up OpenAPI documentation...")
            setup_swagger(self.app)
            self.logger.info("""
✅ OpenAPI Documentation configured successfully!

Available documentation UIs:
- Swagger UI:  http://localhost:5000/api/docs
- ReDoc:       http://localhost:5000/api/docs/redoc
- RapiDoc:     http://localhost:5000/api/docs/rapidoc
- OpenAPI Spec: http://localhost:5000/api/docs/swagger.json
            """)
        self._wire_agent_mount(
            agent_mount_config,
            auth_template=agent_mount_auth_template,
            pbac_resolver=agent_mount_pbac_resolver,
            audit_sink=agent_mount_audit_sink,
        )
        return self.app

    def _bind_repl_registry(self, app: web.Application) -> None:
        """Publish one app-loop registry and install its logout middleware before app freeze."""
        from parrot.tools.repl_worker.registry import ReplPoolRegistry  # noqa: PLC0415 - worker stack stays lazy

        self._repl_registry = ReplPoolRegistry()
        app["repl_pool_registry"] = self._repl_registry

        @web.middleware
        async def repl_session_end(
            request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
        ) -> web.StreamResponse:
            return await self._repl_session_end(request, handler)

        app.middlewares.append(repl_session_end)

        report_headers = build_report_csp_headers()

        async def sandbox_report_html(request: web.Request, response: web.StreamResponse) -> None:
            path = posixpath.normpath("/" + request.path.lstrip("/"))
            if not path.startswith("/static/reports/"):
                return
            # A 304 carries no content type, so the file name is checked too.
            content_types = {response.content_type, mimetypes.guess_type(path)[0]}
            # HTML, SVG and XML documents can all run script on the serving origin.
            if not any(
                kind in {"text/html", "text/xml", "application/xml"} or (kind or "").endswith("+xml")
                for kind in content_types
            ):
                return
            for name, value in report_headers.items():
                if name == "Content-Security-Policy":
                    # A separate header: an existing policy stays enforced.
                    response.headers.add(name, value)
                else:
                    response.headers[name] = value

        app.on_response_prepare.append(sandbox_report_html)

    def _wire_agent_mount(
        self,
        agent_mount_config: Optional[AgentMCPMountConfig],
        *,
        auth_template: Optional[MCPServerConfig] = None,
        pbac_resolver: Optional[PBACResolver] = None,
        audit_sink: Optional[AuditSink] = None,
    ) -> None:
        """Build and mount the FEAT-477 agent-as-MCP-server surface, if configured.

        Opt-in — only wired when `agent_mount_config` is given, so today's
        behavior is unchanged by default (G11). Split out from `setup()`
        so the wiring itself (which params reach `AgentMCPMount`) is
        independently testable without exercising `setup()`'s much larger,
        unrelated route-registration body.

        Args:
            agent_mount_config: The `AgentMCPMountConfig`, or `None` to
                skip agent-mount wiring entirely.
            auth_template: See `setup()`.
            pbac_resolver: See `setup()`.
            audit_sink: See `setup()`.
        """
        if agent_mount_config is None:
            return
        AgentMCPMount(
            self,
            agent_mount_config,
            pbac_resolver=pbac_resolver,
            audit_sink=audit_sink,
            auth_template=auth_template,
        ).setup(self.app)

    async def _cleanup_expired_bots(self) -> None:
        """Background task to cleanup expired temporary bot instances.

        Runs every 5 minutes to check for and remove bot instances that have
        exceeded their expiration time (typically 1 hour after creation).
        """
        while True:
            try:
                await asyncio.sleep(300)  # Check every 5 minutes
                current_time = time.time()

                # Find all expired bots
                expired = [name for name, expiry in self._bot_expiration.items() if current_time > expiry]

                # Remove expired bots
                for name in expired:
                    try:
                        self.logger.info("Removing expired bot instance: %s", name)
                        self.remove_bot(name)
                        del self._bot_expiration[name]
                    except Exception as e:
                        self.logger.error(f"Error removing expired bot '{name}': {e}")
                        # Remove from expiration tracking even if removal failed
                        self._bot_expiration.pop(name, None)

                if expired:
                    self.logger.info(
                        f"Cleaned up {len(expired)} expired bot instance(s). "
                        f"Active bots: {len(self._bots)}, "
                        f"Tracked expirations: {len(self._bot_expiration)}"
                    )

                await self._cleanup_scoped_entries(self._scoped.reclaimable())

                # Sweep expired ephemeral bots (FEAT-149).
                # FIX-8: removed outer bare except — the lazy _ephemeral_registry
                # property never raises, so it is safe to call unconditionally.
                # FIX-1: await the async remove()
                expired_ephemerals = self._ephemeral_registry.get_expired()
                for cid in expired_ephemerals:
                    try:
                        await self._ephemeral_registry.remove(cid)
                        self._bots.pop(cid, None)
                        self.logger.info("Swept expired ephemeral bot: %s", cid)
                    except Exception as sweep_exc:  # noqa: BLE001
                        self.logger.error(
                            "Error sweeping ephemeral bot %s: %s",
                            cid,
                            sweep_exc,
                        )

            except asyncio.CancelledError:
                self.logger.info("Cleanup task cancelled")
                raise
            except Exception as e:
                self.logger.error(f"Error in cleanup task: {e}", exc_info=True)
                # Continue running even if there's an error

    def _setup_connection_push(self, app: web.Application) -> None:
        """Attach the shared connection publisher to the Redis-backed SSE sink."""
        if app.get("connection_push") is not None:
            return

        try:
            from parrot.auth.oauth2.events import (
                ChannelNotifierRegistry,
                ConnectionEventPublisher,
                setup_connection_fanout,
            )
            from parrot.observability.fanout import get_event_fanout_bus
            from parrot.security.audit_ledger import AuditLedger
            from parrot.services.connection_push import RedisConnectionPush

            publisher = app.get("connection_event_publisher")
            if publisher is None:
                audit_ledger = app.get("connection_audit_ledger")
                if audit_ledger is None:
                    audit_ledger = AuditLedger()
                    app["connection_audit_ledger"] = audit_ledger
                publisher = ConnectionEventPublisher(
                    notifiers=ChannelNotifierRegistry(),
                    audit_ledger=audit_ledger,
                )
                try:
                    bus = get_event_fanout_bus()
                    if bus is not None:
                        setup_connection_fanout(bus, publisher)
                except Exception:  # noqa: BLE001 - observability fan-out is additive
                    self.logger.warning("Connection event fan-out bus not attached", exc_info=True)
                app["connection_event_publisher"] = publisher

            push = RedisConnectionPush(REDIS_URL)
            publisher.add_sink(push)
            app["connection_push"] = push

            async def _start_push(_app: web.Application) -> None:
                await push.start()

            async def _close_push(_app: web.Application) -> None:
                await push.close()

            app.on_startup.append(_start_push)
            app.on_cleanup.append(_close_push)
        except Exception:  # noqa: BLE001 - SSE is additive; never block server setup
            self.logger.exception("Connection event push not configured; /api/v1/connections/events will return 503")

    def _setup_channel_links(self, app: web.Application) -> None:
        """Wire the channel-link issuer and request-independent connection authorizer."""
        from parrot.conf import CHANNEL_LINK_TTL_SECONDS, CONNECTIONS_LINK_BASE_URL

        if app.get("channel_link_issuer") is None:
            if CONNECTIONS_LINK_BASE_URL:
                from parrot.auth.channel_link import ChannelLinkIssuer

                app["channel_link_issuer"] = ChannelLinkIssuer(
                    app["redis"], base_url=CONNECTIONS_LINK_BASE_URL, ttl_seconds=CHANNEL_LINK_TTL_SECONDS
                )
            else:
                self.logger.warning("CONNECTIONS_LINK_BASE_URL is not set — Slack account linking is disabled (D5)")
        if app.get("connection_authorizer") is None:
            try:
                from parrot.services.connection_authorization import NavigatorConnectionAuthorizer

                app["connection_authorizer"] = NavigatorConnectionAuthorizer(app)
            except Exception:  # noqa: BLE001 - Slack operations fail closed without the adapter
                self.logger.exception("Connection authorizer not configured; Slack operations will fail closed")

    def _register_descriptor_oauth2_providers(self, app: web.Application, *, credential_store: Any = None) -> None:
        """Register configured descriptor providers while the app is mutable.

        Args:
            app: The aiohttp application.
            credential_store: An Identity Vault store the caller already built.
                When omitted, one is constructed here — the ``setup()`` call
                site has none to share.
        """
        from parrot.conf import OAUTH2_PROVIDERS_FILE

        if not OAUTH2_PROVIDERS_FILE or app.get("_descriptor_oauth2_providers_registered"):
            return

        try:
            from parrot.auth.oauth2.descriptor import load_provider_descriptors, register_descriptor_providers
            from parrot.services.identity_credential_sink import IdentityVaultCredentialStore

            descriptors = load_provider_descriptors(OAUTH2_PROVIDERS_FILE)
            authdb = app.get("authdb")
            if credential_store is None:
                credential_store = IdentityVaultCredentialStore(authdb) if authdb is not None else None
            providers = register_descriptor_providers(
                descriptors,
                app=app,
                credential_store=credential_store,
                event_publisher=app.get("connection_event_publisher"),
            )
            app["_descriptor_oauth2_providers_registered"] = True
            self.logger.info("Registered %d descriptor OAuth2 providers", len(providers))
        except Exception:  # noqa: BLE001
            self.logger.exception("Failed to register descriptor OAuth2 providers")

    def _register_jira_oauth2_provider(self, app: web.Application) -> None:
        """Wire the shared Jira manager and provider while the app is mutable.

        Mirrors :meth:`_register_o365_oauth2_provider`.  Without this, a plain
        web deployment never gets a ``JiraOAuthManager``: only the Slack/MS
        Teams path (per-bot ``{BOTNAME}_JIRA_*`` keys) builds one, so
        :meth:`_register_oauth2_providers` finds ``app['jira_oauth_manager']``
        unset and the Connections panel lists no Jira provider.

        No-op when ``JIRA_CLIENT_ID`` is unset or the provider was already
        registered.  Never raises: a misconfigured Jira must not block startup.

        Args:
            app: The aiohttp application, still mutable at ``setup()`` time.
        """
        from parrot.conf import JIRA_CLIENT_ID, JIRA_CLIENT_SECRET, JIRA_REDIRECT_URI

        if not JIRA_CLIENT_ID or app.get("_jira_oauth2_provider_registered"):
            return

        try:
            from parrot.auth.jira_oauth import JiraOAuthManager
            from parrot.auth.oauth2.jira_provider import JiraOAuth2Provider
            from parrot.auth.oauth2.registry import register_oauth2_provider
            from parrot.services.identity_credential_sink import IdentityVaultCredentialStore

            # Inspect BOTH keys before constructing: JiraOAuthManager.setup()
            # sets each of them and raises RuntimeError when either already
            # holds a different instance.
            manager = app.get("jira_oauth_manager") or app.get("oauth2_manager_jira")
            if manager is None:
                authdb = app.get("authdb")
                manager = JiraOAuthManager(
                    JIRA_CLIENT_ID,
                    JIRA_CLIENT_SECRET,
                    JIRA_REDIRECT_URI,
                    app=app,
                    credential_store=IdentityVaultCredentialStore(authdb) if authdb is not None else None,
                    event_publisher=app.get("connection_event_publisher"),
                )
                manager.setup()

            register_oauth2_provider(JiraOAuth2Provider(manager=manager))
            app["_jira_oauth2_provider_registered"] = True
            self.logger.info("Registered JiraOAuth2Provider with the global OAuth2ProviderRegistry")
        except Exception:  # noqa: BLE001
            self.logger.exception("Failed to register the Jira OAuth2 provider")

    def _register_o365_oauth2_provider(self, app: web.Application) -> None:
        """Wire the shared O365 manager and provider while the app is mutable."""
        from parrot.conf import O365_CLIENT_ID, O365_CLIENT_SECRET, O365_REDIRECT_URI, O365_TENANT_ID

        if not O365_CLIENT_ID or app.get("_o365_oauth2_provider_registered"):
            return

        try:
            from parrot.auth.o365_oauth import O365OAuthManager
            from parrot.auth.oauth2.o365_provider import O365OAuth2Provider
            from parrot.auth.oauth2.registry import register_oauth2_provider
            from parrot.services.identity_credential_sink import IdentityVaultCredentialStore

            manager = app.get(f"oauth2_manager_{O365OAuthManager.provider_id}")
            if manager is None:
                authdb = app.get("authdb")
                manager = O365OAuthManager(
                    O365_CLIENT_ID,
                    O365_CLIENT_SECRET,
                    O365_REDIRECT_URI,
                    tenant_id=O365_TENANT_ID or "common",
                    app=app,
                    credential_store=IdentityVaultCredentialStore(authdb) if authdb is not None else None,
                    event_publisher=app.get("connection_event_publisher"),
                )
                manager.setup()

            register_oauth2_provider(O365OAuth2Provider(manager=manager))
            app["_o365_oauth2_provider_registered"] = True
            self.logger.info("Registered O365OAuth2Provider with the global OAuth2ProviderRegistry")
        except Exception:  # noqa: BLE001
            self.logger.exception("Failed to register the O365 OAuth2 provider")

    def schedule_oauth2_startup(self, app: web.Application) -> None:
        """Schedule OAuth2 binding after the startup hooks registered so far.

        Hosts that configure navigator-auth after BotManager should call this
        again after AuthHandler.setup(), while the startup signal is mutable.
        """
        callback = self._register_oauth2_providers
        if callback in app.on_startup:
            app.on_startup.remove(callback)
        app.on_startup.append(callback)

    async def _register_oauth2_providers(self, app: web.Application) -> None:
        """Register OAuth2 providers with the global registry (FEAT-144).

        Called as an ``on_startup`` callback so that ``app["jira_oauth_manager"]``
        is guaranteed to be available before registration.
        """
        try:
            from parrot.auth.oauth2.jira_provider import JiraOAuth2Provider
            from parrot.auth.oauth2.registry import register_oauth2_provider

            jira_manager = app.get("jira_oauth_manager")
            if jira_manager is not None:
                register_oauth2_provider(JiraOAuth2Provider(manager=jira_manager))
                self.logger.info("Registered JiraOAuth2Provider with the global OAuth2ProviderRegistry")
            else:
                self.logger.warning(
                    "app['jira_oauth_manager'] is not set — "
                    "JiraOAuth2Provider not registered.  "
                    "Ensure JiraOAuthManager.setup(app) is called before startup."
                )

            o365_manager = app.get("oauth2_manager_o365")
            connection_event_publisher = app.get("connection_event_publisher")
            if (
                o365_manager is not None
                and getattr(o365_manager, "_events", None) is None
                and connection_event_publisher is not None
            ):
                o365_manager._events = connection_event_publisher

            identity_store = None
            authdb = app.get("authdb")
            if authdb is not None:
                from parrot.auth.principal import set_principal_resolver
                from parrot.services.identity_principal import IdentityPrincipalResolver

                from parrot.services.identity_credential_sink import IdentityVaultCredentialStore

                set_principal_resolver(IdentityPrincipalResolver(authdb))

                identity_store = IdentityVaultCredentialStore(authdb)
                seen: set = set()
                candidates = [app.get("jira_oauth_manager")]
                candidates.extend(
                    value
                    for key, value in list(app.items())
                    if isinstance(key, str) and key.startswith("oauth2_manager_")
                )
                for candidate in candidates:
                    if candidate is None or id(candidate) in seen:
                        continue
                    seen.add(id(candidate))
                    bind = getattr(candidate, "bind_credential_store", None)
                    if bind is not None:
                        bind(identity_store)
            else:
                self.logger.info(
                    "app['authdb'] unavailable — Identity Vault not bound; "
                    "OAuth2 managers keep their default credential store"
                )

            self._register_descriptor_oauth2_providers(app, credential_store=identity_store)
        except Exception:  # noqa: BLE001
            self.logger.exception(
                "Failed to register OAuth2 providers — integrations endpoints " "will return empty provider lists."
            )

    async def _setup_dataplane_guard(self, app: web.Application) -> None:
        """Inject the default FEAT-598 data-plane guard into managed bots.

        Called as an ``on_startup`` callback (same deferred pattern as
        :meth:`_register_oauth2_providers`), registered AFTER
        :meth:`on_startup` (which runs ``load_bots``), so ``self._bots`` is
        already populated when this callback walks it.

        The guard itself is built eagerly in :meth:`setup` via
        :func:`parrot.auth.pbac.setup_dataplane_guard` — it cannot be built
        here because ``PDP.setup(app)`` mutates middlewares, signals and the
        router, all frozen once startup callbacks run. This callback only
        reads ``app["dataplane_guard"]``. When PBAC could not initialize
        (navigator-auth missing or no policy directory), the key is absent
        and no bot is touched — linked A2UI surfaces keep answering 403
        (fail-closed) until an operator configures PBAC.

        Every managed bot that does not already carry its own
        ``_dataplane_guard`` receives the app-level guard; a bot's own
        pre-set guard is never overwritten.
        """
        guard = app.get("dataplane_guard")
        if guard is None:
            return
        for bot in self._bots.values():
            self._apply_dataplane_guard(bot)

    def setup_registry_only(
        self,
        app: web.Application,
        *,
        import_modules: bool = False,
        load_definitions: bool = False,
        turn_persistence: bool = False,
    ) -> None:
        """Mount the agent registry without ``setup()`` (no routes, no startup agents).

        Idempotent per app. Appends exactly one ``on_startup``, one
        ``on_shutdown`` and one ``on_cleanup`` hook; non-Studio bots only.
        Also installs the Studio runtime hooks once (``add_studio_runtime_hooks``).

        Args:
            app: The aiohttp application.
            import_modules: Import ``AGENTS_DIR`` modules at startup.
            load_definitions: Load YAML agent definitions at startup.
            turn_persistence: Also initialize ChatStorage and the turn bus at startup (FEAT-886).

        Raises:
            RuntimeError: When a scope resolver is installed on ``app`` and
                either opt-in flag is True (tenant hosts never import
                host-wide content).
        """
        if (import_modules or load_definitions) and has_installed_resolver(app):
            raise RuntimeError("setup_registry_only: import_modules/load_definitions are refused in a tenant host")
        if app.get(_REGISTRY_ONLY_APP_KEY):
            self.logger.info("setup_registry_only: already installed on this app")
            return
        app[_REGISTRY_ONLY_APP_KEY] = {
            "import_modules": import_modules,
            "load_definitions": load_definitions,
            "turn_persistence": turn_persistence,
        }
        self.app = app
        self._bind_repl_registry(app)
        app["bot_manager"] = self
        app.on_startup.append(self._registry_only_startup)
        app.on_shutdown.append(self._registry_only_shutdown)
        app.on_cleanup.append(self._cleanup_all_bots)
        from .studio_runtime import add_studio_runtime_hooks

        add_studio_runtime_hooks(app)
        from parrot.userstore.checks import install_user_store_hooks

        install_user_store_hooks(app)

    _durable_memory: Optional[_DurableMemory] = None
    #: Live bots wired to the turn bus (weak: an evicted per-user / temporary bot is collectable).
    _durable_bots: "weakref.WeakSet[AbstractBot]"
    _registry_only_chat_storage: Optional[ChatStorage] = None

    def _build_durable_memory(self, chat_storage: ChatStorage, handle: TurnPersistence) -> _DurableMemory:
        """Build the shared hydration source and sequence allocator from the running ChatStorage."""
        cold = chat_storage.cold_backend
        hot_client = chat_storage.hot_redis_client
        return _DurableMemory(
            chat_storage=chat_storage,
            handle=handle,
            hydration_source=ChatStorageHydrationSource(cold) if cold is not None else None,
            sequence_allocator=(
                RedisSequenceAllocator(hot_client) if hot_client is not None else LocalSequenceAllocator()
            ),
        )

    async def _start_turn_persistence(
        self, app: web.Application, chat_storage: ChatStorage, *, required: bool = False
    ) -> None:
        """Start the turn bus; unconfigured logs WARNING (ERROR when required), other failures log ERROR (Q16).

        Args:
            required: Whether the host explicitly opted in to turn persistence.
        """
        try:
            handle = await setup_turn_persistence(chat_storage)
        except TurnPersistenceNotConfigured as exc:
            if required:
                self.logger.error(
                    "Turn persistence not started, agents run without ChatStorage: %s", exc, exc_info=True
                )
            else:
                self.logger.warning("Turn persistence disabled, agents run without ChatStorage: %s", exc)
            return
        except Exception as exc:  # noqa: BLE001 - startup must never be blocked by the audit bus
            self.logger.error("Turn persistence not started, agents run without ChatStorage: %s", exc, exc_info=True)
            return
        app["turn_persistence"] = handle
        self._durable_memory = self._build_durable_memory(chat_storage, handle)
        # ONE working-memory cleaner for the whole manager; it resolves the bots by agent name at call time
        chat_storage.register_memory_cleaner(self._clean_working_memory)
        chat_storage.register_turn_memory_cleaner(self._clean_working_memory_turn)
        for bot in list(self._bots.values()):  # bots loaded before the bus existed
            self._attach_durable_memory(bot)
        self.logger.info("Turn persistence started")

    async def _stop_turn_persistence(self, app: web.Application) -> None:
        """Detach and stop the turn bus BEFORE ChatStorage closes (preserves the outbox)."""
        handle = app.pop("turn_persistence", None)
        self._durable_memory = None
        if handle is None:
            return
        try:
            await shutdown_turn_persistence(handle)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Turn persistence shutdown failed: %s", exc)

    def _attach_durable_memory(self, bot: "AbstractBot") -> None:
        """Set ``turn_publisher`` / ``hydration_source`` / ``sequence_allocator`` on ``bot`` (FEAT-886 M17).

        No-op when turn persistence is not running. A collaborator the bot already carries is kept.
        Registers one working-memory cleaner per bot with ChatStorage.
        """
        durable = self._durable_memory
        if durable is None or getattr(bot, "_durable_memory_attached", False):
            return
        if bot.turn_publisher is None:
            bot.turn_publisher = durable.handle.publisher
        if bot.hydration_source is None:
            bot.hydration_source = durable.hydration_source
        if bot.sequence_allocator is None:
            bot.sequence_allocator = durable.sequence_allocator
        self._durable_bots.add(bot)
        bot._durable_memory_attached = True  # noqa: SLF001 - idempotency marker

    def _bots_named(self, agent_id: str) -> List["AbstractBot"]:
        """Live durable bots named ``agent_id`` that own a conversation memory (resolved at call time)."""
        return [
            bot
            for bot in list(self._durable_bots)
            if getattr(bot, "conversation_memory", None) is not None and getattr(bot, "name", None) == agent_id
        ]

    async def _clean_each_bot(
        self, agent_id: str, what: str, clean: Callable[["AbstractBot"], Awaitable[None]]
    ) -> None:
        """Run ``clean`` on every matching bot; one failing bot never stops the rest.

        Raises:
            RuntimeError: at the END, aggregating every failure, so ChatStorage's cleanup retry still happens.
        """
        errors: List[BaseException] = []
        for bot in self._bots_named(agent_id):
            try:
                await clean(bot)
            except Exception as exc:  # noqa: BLE001 - isolate the bot, keep cleaning the others
                self.logger.error("working-memory cleanup (%s) failed for a bot named %s: %s", what, agent_id, exc)
                errors.append(exc)
        if errors:
            raise RuntimeError(
                f"working-memory cleanup ({what}) failed for {len(errors)} bot(s) named {agent_id}: "
                + "; ".join(type(e).__name__ for e in errors)
            ) from errors[0]

    async def _clean_working_memory(self, user_id: str, agent_id: str, session_id: str) -> None:
        """The single ``ChatStorage`` memory cleaner: clear the history of every live bot named ``agent_id``.

        Resolves the bots at call time (shared bots, cached per-user bots, temporary bots) through a weak set,
        so an evicted bot is neither kept alive nor awaited. Each bot is isolated (see ``_clean_each_bot``).
        """

        async def clean(bot: "AbstractBot") -> None:
            await bot.conversation_memory.delete_history(user_id, session_id, chatbot_id=bot.memory_key_id)

        await self._clean_each_bot(agent_id, f"session {session_id}", clean)

    async def _clean_working_memory_turn(self, user_id: str, agent_id: str, session_id: str, turn_id: str) -> None:
        """Drop ONE deleted turn from the working memory of every live bot named ``agent_id``.

        Without this a bot keeps feeding the deleted turn to the LLM until the history's TTL
        (``_load_or_hydrate_history`` returns an existing history untouched). Each bot is isolated.
        The removal is the memory's own atomic ``remove_turn`` (compare-and-swap on Redis), so a turn the bot
        appends concurrently is never overwritten.
        """

        async def clean(bot: "AbstractBot") -> None:
            await bot.conversation_memory.remove_turn(user_id, session_id, turn_id, chatbot_id=bot.memory_key_id)

        await self._clean_each_bot(agent_id, f"turn {turn_id}", clean)

    async def _start_registry_only_persistence(self, app: web.Application) -> None:
        """Registry-only hosts have no on_startup: create + initialize ChatStorage, then start the bus."""
        chat_storage = ChatStorage()
        try:
            await chat_storage.initialize()
        except Exception as exc:  # noqa: BLE001
            self.logger.error("ChatStorage initialization failed, turn persistence disabled: %s", exc)
            return
        app["chat_storage"] = chat_storage
        self._registry_only_chat_storage = chat_storage
        await self._start_turn_persistence(app, chat_storage, required=True)

    async def _registry_only_startup(self, app: web.Application) -> None:
        """registry.setup(app) (+ opt-in imports), then start the legacy expiry loop."""
        opts = app[_REGISTRY_ONLY_APP_KEY]
        if (opts["import_modules"] or opts["load_definitions"]) and has_installed_resolver(app):
            raise RuntimeError("setup_registry_only: import_modules/load_definitions are refused in a tenant host")
        if self.enable_registry_bots:
            self.registry.setup(app)
            if opts["import_modules"]:
                await self.registry.load_modules()
            if opts["load_definitions"]:
                definitions_dir = self.registry.agents_dir / "agents"
                if definitions_dir.is_dir():
                    self.registry.load_agent_definitions(definitions_dir)
        await self._register_repl_agents()
        self._cleanup_task = asyncio.create_task(self._cleanup_expired_bots())
        if opts.get("turn_persistence"):
            await self._start_registry_only_persistence(app)

    async def _registry_only_shutdown(self, app: web.Application) -> None:
        """Cancel the legacy expiry loop (mirrors ``on_shutdown``)."""
        await self._stop_turn_persistence(app)
        owned_storage, self._registry_only_chat_storage = self._registry_only_chat_storage, None
        if owned_storage is not None:
            await owned_storage.close()
        task = self._cleanup_task
        self._cleanup_task = None
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            self.logger.info("Stopped background cleanup task")

    async def on_startup(self, app: web.Application) -> None:
        """On startup."""
        # Initialize the ArtifactStore (FEAT-103) BEFORE loading bots.
        # at_startup agents configure() during load_bots and may register
        # toolkits (e.g. InfographicToolkit) that require app['artifact_store'];
        # request-time handlers (agent, infographic, artifacts) read it too.
        try:
            backend = await build_conversation_backend()
            await backend.initialize()
            overflow = build_overflow_store()
            app["artifact_store"] = ArtifactStore(
                dynamodb=backend,
                s3_overflow=overflow,
            )
            self.logger.info("ArtifactStore initialized and published to app['artifact_store']")
        except Exception as exc:
            self.logger.warning("ArtifactStore initialization failed: %s", exc)
        # Bootstrap the web HITL stack BEFORE loading bots so the process-wide
        # HumanInteractionManager exists when at_startup agents run configure()
        # (e.g. ExpenseApprovalAgent wires its escalation policy there). This
        # call is idempotent: the deferred _hitl_deferred_startup on_startup
        # hook still runs later to attach the "web" channel once
        # app['user_socket_manager'] is populated.
        try:
            await setup_web_hitl(app)
        except Exception as exc:
            self.logger.warning("Early setup_web_hitl failed: %s", exc)
        # configure all pre-configured chatbots:
        await self.load_bots(app)
        await self._register_repl_agents()
        # Initialize BotConfigStorage and attach to app
        if self.enable_registry_bots:
            app["bot_config_storage"] = BotConfigStorage()
        # Initialize the configured store before loading crews from it.
        if self.enable_crews:
            if self.crew_storage is not None:
                report = await self.crew_storage.initialize()
                if report is not None:
                    self._log_crew_migration_report(report)
            await self.load_crews()
        # Start background cleanup task for expired bots
        self._cleanup_task = asyncio.create_task(self._cleanup_expired_bots())
        self.logger.info("Started background cleanup task for temporary bot instances")
        # Initialize ChatStorage (Redis + DocumentDB)
        chat_storage = ChatStorage()
        try:
            await chat_storage.initialize()
            self.logger.info("ChatStorage initialized (Redis + DocumentDB)")
            await self._start_turn_persistence(app, chat_storage)
        except Exception as exc:
            self.logger.warning("ChatStorage initialization failed: %s", exc)
        # Initialize Dashboard indexes
        if ENABLE_DASHBOARDS:
            await _ensure_dashboard_indexes(app)
        app["chat_storage"] = chat_storage
        # Start Integration bots (deferred aiogram import — see top of file).
        # ai-parrot-integrations is an optional satellite distribution: a
        # server install may omit it (or a per-channel SDK may be missing).
        # Treat integrations as optional and degrade gracefully instead of
        # failing startup — on_shutdown already guards on the None manager.
        try:
            from parrot.integrations import IntegrationBotManager
        except ImportError as exc:
            self.logger.warning(
                "Integration bots disabled: %s " "(install 'ai-parrot-integrations[all]' to enable them).",
                exc,
            )
            self._integration_manager = None
        else:
            self._integration_manager = IntegrationBotManager(self)
            await self._integration_manager.startup()

    async def on_shutdown(self, app: web.Application) -> None:
        """On shutdown."""
        # Cancel background cleanup task
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
            self.logger.info("Stopped background cleanup task")
        # Stop Integration bots
        if self._integration_manager:
            await self._integration_manager.shutdown()
        await self._stop_turn_persistence(app)
        # Close ChatStorage
        chat_storage = app.get("chat_storage")
        if chat_storage:
            await chat_storage.close()
            self.logger.info("ChatStorage closed")
        # Close ArtifactStore backend
        artifact_store = app.get("artifact_store")
        if artifact_store is not None:
            backend = getattr(artifact_store, "_db", None)
            if backend is not None and hasattr(backend, "close"):
                try:
                    await backend.close()
                    self.logger.info("ArtifactStore backend closed")
                except Exception as exc:
                    self.logger.warning("ArtifactStore backend close failed: %s", exc)

    async def add_crew(self, name: str, crew: AgentCrew, crew_def: CrewDefinition) -> None:
        """
        Register a crew in the manager and persist to Redis.

        Args:
            name: Unique name for the crew
            crew: AgentCrew instance
            crew_def: Crew definition containing metadata

        Raises:
            ValueError: If crew with same name already exists
        """
        tenant = self._normalize_tenant(crew_def.tenant)
        crew_key = self._get_crew_key(tenant, name)
        if crew_key in self._crews:
            raise ValueError(f"Crew '{name}' already exists")

        # Preserve Redis mode's historic best-effort cache-first behavior.
        if self.crew_redis is None:
            self._crews[crew_key] = (crew, crew_def)
            self.logger.debug(
                "Crew persistence disabled (ENABLE_CREWS is False); " "crew '%s' registered in memory only",
                name,
            )
            return

        if self.crew_storage is not None and self.crew_storage_backend == "postgres":
            # A create must never replace a live same-name crew another worker already persisted.
            await self.crew_storage.create_crew(crew_def)
            self._crews[crew_key] = (crew, crew_def)
            self.logger.info("Registered crew '%s' after PostgreSQL persistence", name)
            return

        self._crews[crew_key] = (crew, crew_def)

        try:
            await self.crew_redis.save_crew(crew_def)
            self.logger.info(
                f"Registered crew '{name}' with {len(crew.agents)} agents "
                f"in {crew_def.execution_mode.value} mode and saved to Redis"
            )
        except Exception as e:
            self.logger.error("Failed to save crew '%s' to Redis: %s", name, e)
            # Don't fail the operation if Redis fails, crew is still in memory
            self.logger.info(f"Crew '{name}' registered in memory only (Redis persistence failed)")

    async def get_crew(
        self, identifier: str, as_new: bool = False, tenant: Optional[str] = None
    ) -> Optional[Tuple[AgentCrew, CrewDefinition]]:
        """
        Get a crew by name or ID. Loads from Redis if not in memory.

        Args:
            identifier: Crew name or crew_id
            as_new: If True, creates a new instance (default False)
            tenant: Tenant identifier

        Returns:
            Tuple of (AgentCrew, CrewDefinition) if found, None otherwise
        """
        crew_def = None
        cached_crew = None
        tenant = self._normalize_tenant(tenant)
        crew_key = self._get_crew_key(tenant, identifier)

        # 1. Resolve Crew Definition from Memory
        if crew_key in self._crews:
            cached_crew, crew_def = self._crews[crew_key]
        else:
            # Check by crew_id in memory
            for _, (c, cd) in self._crews.items():
                if cd.crew_id == identifier and cd.tenant == tenant:
                    cached_crew, crew_def = c, cd
                    break

        # 2. If valid definition found in memory
        if crew_def:
            if as_new:
                # Create fresh instance from definition
                try:
                    new_crew = await self._create_crew_from_definition(crew_def)
                    return (new_crew, crew_def)
                except Exception as e:
                    self.logger.error(f"Failed to create new crew instance: {e}")
                    return (None, None)
            else:
                return (cached_crew, crew_def)

        # 3. If not in memory, try Redis (when persistence is enabled)
        if self.crew_redis is None:
            return (None, None)

        try:
            storage = self.crew_storage or self.crew_redis
            # Try to load by name first
            crew_def = await storage.load_crew(identifier, tenant)
            # If not found by name, try by ID
            if not crew_def:
                crew_def = await storage.load_crew_by_id(identifier, tenant)

            if crew_def:
                # We found it in Redis!
                # We need to instantiate it to cache it (so we have definition for next time)
                base_crew = await self._create_crew_from_definition(crew_def)

                # Update Cache
                cache_key = self._get_crew_key(crew_def.tenant, crew_def.name)
                self._crews[cache_key] = (base_crew, crew_def)

                self.logger.info(f"Loaded crew '{crew_def.name}' from Redis " f"(ID: {crew_def.crew_id})")

                if as_new:
                    return (await self._create_crew_from_definition(crew_def), crew_def)
                else:
                    return (base_crew, crew_def)

        except (CrewStorageUnavailable, CrewStorageConflict):
            raise
        except Exception as e:
            self.logger.error(f"Error loading crew '{identifier}' from Redis: {e}")
            return (None, None)

        return (None, None)

    def list_crews(self, tenant: Optional[str] = None) -> Dict[str, Tuple[AgentCrew, CrewDefinition]]:
        """
        List all registered crews.

        Returns:
            Dictionary mapping crew names to (AgentCrew, CrewDefinition) tuples
        """
        if tenant is None:
            return self._crews.copy()
        tenant = self._normalize_tenant(tenant)
        return {
            crew_def.name: (crew, crew_def) for _, (crew, crew_def) in self._crews.items() if crew_def.tenant == tenant
        }

    async def remove_crew(self, identifier: str, tenant: Optional[str] = None) -> bool:
        """
        Remove a crew from the manager and Redis.

        Args:
            identifier: Crew name or crew_id
            tenant: Tenant identifier

        Returns:
            True if removed, False if not found
        """
        crew_name = None
        crew_def = None
        tenant = self._normalize_tenant(tenant)

        if self.crew_storage is not None and self.crew_storage_backend == "postgres":
            resolution = await self.crew_storage.resolve_for_delete(identifier, tenant)
            if resolution.state == "absent":
                return False
            if resolution.state == "deleted":
                if resolution.definition is not None:
                    self._crews.pop(self._get_crew_key(tenant, resolution.definition.name), None)
                return True

            resolved = resolution.definition
            if resolved is None:
                # A malformed authoritative row keeps its identity; tombstone it without a decodable document.
                if resolution.name is None or resolution.crew_id is None:
                    raise CrewStorageUnavailable("Crew deletion resolution had no definition")
                cached = self._crews.get(self._get_crew_key(tenant, resolution.name))
                if cached is not None and cached[1].crew_id != resolution.crew_id:
                    raise CrewStorageConflict("Crew definition delete conflicts with the current identity")
                await self.crew_storage.tombstone_resolution(resolution)
                self._crews.pop(self._get_crew_key(tenant, resolution.name), None)
                self.logger.info("Removed malformed crew '%s' after PostgreSQL tombstone persistence", resolution.name)
                return True
            cached = self._crews.get(self._get_crew_key(tenant, resolved.name))
            if cached is not None and cached[1].crew_id != resolved.crew_id:
                raise CrewStorageConflict("Crew definition delete conflicts with the current identity")
            await self.crew_storage.delete_crew(resolved)
            self._crews.pop(self._get_crew_key(tenant, resolved.name), None)
            self.logger.info("Removed crew '%s' after PostgreSQL tombstone persistence", resolved.name)
            return True

        # Try by name first
        crew_key = self._get_crew_key(tenant, identifier)
        if crew_key in self._crews:
            crew_name = identifier
            _, crew_def = self._crews[crew_key]
            del self._crews[crew_key]
        else:
            # Try by crew_id
            for key, (_, def_) in list(self._crews.items()):
                if def_.crew_id == identifier and def_.tenant == tenant:
                    crew_name = def_.name
                    crew_def = def_
                    del self._crews[key]
                    break

        if crew_name and crew_def:
            # Remove from Redis (when persistence is enabled)
            if self.crew_redis is None:
                self.logger.debug(
                    "Crew persistence disabled; crew '%s' removed from memory only",
                    crew_name,
                )
                return True
            try:
                await self.crew_redis.delete_crew(crew_def.name, crew_def.tenant)
                self.logger.info(f"Removed crew '{crew_name}' (ID: {crew_def.crew_id}) " f"from memory and Redis")
            except Exception as e:
                self.logger.error(f"Failed to delete crew '{crew_name}' from Redis: {e}")
                self.logger.info(f"Crew '{crew_name}' removed from memory only")
            return True

        return False

    def _log_crew_migration_report(self, report: Any) -> None:
        """Log the outcome of the startup crew-definition migration.

        Args:
            report: ``CrewMigrationReport`` returned by ``CrewDefinitionStorage.initialize``.
        """
        if report.skipped_reason:
            self.logger.warning("Crew definition migration skipped: %s", report.skipped_reason)
        self.logger.info(
            "Crew definition migration: %d migrated, %d already present, %d deleted sources, "
            "%d conflicts, %d failed, %d Redis cleanups failed%s",
            len(report.migrated),
            len(report.already_present),
            len(report.deleted_sources),
            len(report.conflicts),
            len(report.failed),
            len(report.redis_cleanup_failed),
            " (dry run)" if report.dry_run else "",
        )
        for key in report.conflicts:
            self.logger.warning("Crew definition migration conflict retained in Redis for reconciliation: %s", key)
        for key, reason in report.failed.items():
            self.logger.warning("Crew definition migration kept source %s: %s", key, reason)
        for key in report.redis_cleanup_failed:
            self.logger.warning("Crew definition migration could not remove verified Redis source: %s", key)

    async def persist_crew_update(self, identifier: str, crew: AgentCrew, crew_def: CrewDefinition) -> None:
        """Persist a same-name update once before replacing its cache entry.

        Args:
            identifier: Existing crew name or identifier.
            crew: Rebuilt crew instance for the updated definition.
            crew_def: Requested updated definition.

        Raises:
            CrewStorageConflict: If the requested update renames or conflicts.
            CrewStorageUnavailable: If the configured store cannot persist it.
        """
        if self.crew_storage is None:
            raise CrewStorageUnavailable("Crew persistence is disabled")

        tenant = self._normalize_tenant(crew_def.tenant)
        existing = await self.crew_storage.load_crew(identifier, tenant)
        if existing is None:
            existing = await self.crew_storage.load_crew_by_id(identifier, tenant)
        if existing is None:
            raise CrewStorageConflict("Crew definition update conflicts with an absent crew")
        if crew_def.name != existing.name:
            raise CrewStorageConflict("Crew definition updates cannot rename a crew")

        persisted_def = crew_def.model_copy(
            update={
                "crew_id": existing.crew_id,
                "tenant": existing.tenant,
                "created_at": existing.created_at,
            }
        )
        await self.crew_storage.save_crew(persisted_def)
        self._crews[self._get_crew_key(existing.tenant, existing.name)] = (crew, persisted_def)

    def update_crew(self, identifier: str, crew: AgentCrew, crew_def: CrewDefinition) -> bool:
        """
        Update an existing crew.

        Args:
            identifier: Crew name or crew_id
            crew: Updated AgentCrew instance
            crew_def: Updated crew definition

        Returns:
            True if updated, False if not found
        """
        crew_key = self._get_crew_key(crew_def.tenant, identifier)
        if crew_key in self._crews:
            self._crews[crew_key] = (crew, crew_def)
            self.logger.info("Updated crew '%s'", identifier)
            return True

        for key, (_, def_) in self._crews.items():
            if def_.crew_id == identifier and def_.tenant == crew_def.tenant:
                self._crews[key] = (crew, crew_def)
                self.logger.info("Updated crew '%s'", def_.name)
                return True

        return False

    async def load_crews(self) -> None:
        """
        Load all crews from Redis on startup.

        This method is called during application startup to restore
        all previously saved crews from Redis into memory.
        """
        if self.crew_redis is None:
            self.logger.debug("Crew persistence disabled (ENABLE_CREWS is False); " "skipping crew loading from Redis")
            return
        try:
            storage = self.crew_storage or self.crew_redis
            if not await storage.ping():
                self.logger.warning("Crew definition storage connection failed, skipping crew loading")
                return

            crew_defs = await storage.get_all_crews()

            if not crew_defs:
                self.logger.info("No crews found in Redis")
                return

            self.logger.info("Loading %s crews from Redis...", len(crew_defs))

            loaded_count = 0
            for crew_def in crew_defs:
                try:
                    # Reconstruct the crew from definition
                    crew = await self._create_crew_from_definition(crew_def)

                    # Add to memory (without saving back to Redis)
                    crew_key = self._get_crew_key(crew_def.tenant, crew_def.name)
                    self._crews[crew_key] = (crew, crew_def)

                    loaded_count += 1
                    self.logger.info(
                        f"Loaded crew '{crew_def.name}' with {len(crew_def.agents)} agents "
                        f"in {crew_def.execution_mode.value} mode"
                    )
                except Exception as e:
                    self.logger.error(f"Failed to load crew '{crew_def.name}': {e}", exc_info=True)

            self.logger.info(f":: Crews loaded successfully. Total active crews: {loaded_count}")
        except Exception as e:
            self.logger.error(f"Failed to load crews from Redis: {e}", exc_info=True)

    async def sync_crews(self) -> None:
        """
        Synchronize in-memory crews with Redis.

        This handles:
        1. Loading new crews added by other workers
        2. Removing crews deleted by other workers
        """
        if self.crew_redis is None:
            # Redis-backed persistence disabled; nothing to sync (in-memory only)
            return
        try:
            storage = self.crew_storage or self.crew_redis
            remote_entries = await storage.list_all_crews()
            remote_names = {self._get_crew_key(entry["tenant"], entry["name"]) for entry in remote_entries}
            local_names = set(self._crews.keys())

            # Identify additions and removals
            added = remote_names - local_names
            removed = local_names - remote_names

            if not added and not removed:
                return

            self.logger.debug(f"Syncing crews: {len(added)} to add, {len(removed)} to remove")

            # Handle additions
            for key in added:
                try:
                    tenant, name = self._split_crew_key(key)
                    crew_def = await storage.load_crew(name, tenant)
                    if crew_def:
                        crew = await self._create_crew_from_definition(crew_def)
                        self._crews[key] = (crew, crew_def)
                        self.logger.info("Synced new crew '%s' from Redis", name)
                except Exception as e:
                    # Provide more specific diagnostics, especially for malformed keys.
                    if isinstance(e, ValueError):
                        self.logger.error(f"Failed to sync crew: invalid key format {key!r}: {e}")
                    else:
                        self.logger.error(
                            f"Failed to sync crew for key {key!r}: {e}",
                            exc_info=True,
                        )

            # Handle removals
            for key in removed:
                self._crews.pop(key, None)
                self.logger.info("Synced removal of crew '%s'", key)

        except Exception as e:
            self.logger.error("Error syncing crews: %s", e, exc_info=True)

    async def _create_crew_from_definition(self, crew_def: CrewDefinition) -> AgentCrew:
        """Create an AgentCrew from a CrewDefinition.

        Delegates to ``AgentCrew.from_definition()``, passing
        ``self.get_bot_class`` as ``class_resolver``. Shared tool
        resolution is not available in this context (no tool registry on
        BotManager); ``from_definition`` handles the ``tool_resolver=None``
        default by skipping shared tool resolution. Google agents without
        their own credential receive ``CREW_AI_KEY`` when it is configured
        (FEAT-575).

        Args:
            crew_def: Crew definition.

        Returns:
            AgentCrew instance.
        """
        return AgentCrew.from_definition(
            crew_def,
            class_resolver=self.get_bot_class,
            google_api_key=get_crew_google_api_key(),
        )

    def get_crew_stats(self) -> Dict[str, Any]:
        """
        Get statistics about registered crews.

        Returns:
            Dictionary with crew statistics
        """
        stats = {
            "total_crews": len(self._crews),
            "crews_by_mode": {"sequential": 0, "parallel": 0, "flow": 0},
            "total_agents": 0,
            "crews": [],
        }

        for _name, (crew, crew_def) in self._crews.items():
            mode = crew_def.execution_mode.value
            stats["crews_by_mode"][mode] = stats["crews_by_mode"].get(mode, 0) + 1
            stats["total_agents"] += len(crew.agents)

            stats["crews"].append(
                {
                    "name": crew_def.name,
                    "tenant": crew_def.tenant,
                    "crew_id": crew_def.crew_id,
                    "mode": mode,
                    "agent_count": len(crew.agents),
                }
            )

        return stats
