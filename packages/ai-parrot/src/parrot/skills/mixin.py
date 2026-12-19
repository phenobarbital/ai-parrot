"""
SkillRegistryMixin for AbstractBot integration.

Provides automatic skill management integration:
- Skill tools exposed to agent
- Context injection of relevant skills
- Auto-extraction of skills from conversations
- File-based skill registry with eager loading
- Skill trigger middleware for /trigger patterns
- Directory-based skill discovery (FEAT-188)
- Static <available_skills> prompt layer injection (FEAT-188)
- On-demand SkillFileToolkit registration (FEAT-188)
"""

from __future__ import annotations
import inspect
import logging
from contextvars import Token
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, TYPE_CHECKING, Union
from parrot.utils.tenancy import select_request_tenant

from .models import Skill, SkillCategory, SkillDefinition, SkillLoadReject, SkillLoadReport, SkillTriggerConflict
from .parsers import resolve_skill_max_tokens
from .resolver import SkillTurn, SkillTurnResolver
from .routing import SkillRouter, SkillRoutingIndex
from .store import SkillRegistry, create_skill_registry
from .tenancy import (
    SkillView,
    TenantTreeReport,
    bind_skill_tenant,
    current_active_skill,
    current_skill_tenant,
    discover_tenant_dirs,
    reset_skill_tenant,
    set_active_skill,
    tenant_skills_dir,
    validate_tenant_id,
)
from .tools import create_skill_tools

if TYPE_CHECKING:
    from parrot.utils.helpers import RequestContext
    from .file_registry import SkillFileRegistry

GLOBAL_SKILLS_LAYER = "available_skills"
"""Prompt layer name of the ``<available_skills>`` block (global view / non-tenant mode)."""
TENANT_SKILLS_LAYER_PREFIX = "available_skills:"
"""Prompt layer name prefix of the per-tenant ``<available_skills>`` blocks (FEAT-707)."""

_MISSING = object()
"""Private sentinel distinguishing "no _embedding_model attribute" from "attribute is None"."""


class SkillRegistryMixin:
    """Mixin to add skill registry capabilities to AbstractBot.

    Features:

    - Auto-configure skill registry
    - Expose skill tools to agent
    - Inject relevant skills into context
    - Auto-extract skills from conversations
    - File-based skill registry with eager loading
    - Skill trigger middleware for /trigger patterns
    - Directory discovery via :class:`~parrot.skills.loader.SkillsDirectoryLoader`
      when :attr:`skill_paths` is non-empty (FEAT-188).
    - Static ``<available_skills>`` XML layer injected into system prompt via
      :func:`~parrot.skills.prompt.render_skills_prompt_layer` when
      :attr:`inject_skills_into_prompt` is ``True`` (FEAT-188).
    - :class:`~parrot.skills.tools.SkillFileToolkit` registration exposing
      ``list_skill_commands`` / ``load_skill`` / ``read_skill_asset`` /
      ``save_learned_skill`` for skill discovery, on-demand body and asset
      retrieval (FEAT-188).

    Usage::

        class MyAgent(SkillRegistryMixin, AbstractBot):
            enable_skill_registry = True
            skill_paths = [Path(".agent/skills/")]
            inject_skills_into_prompt = True
    """

    # Configuration — existing
    enable_skill_registry: bool = True
    skill_registry_expose_tools: bool = True
    skill_max_tokens: Optional[int] = None
    skill_trigger_cacheable: bool = False
    skill_registry_inject_context: bool = False
    skill_routing_threshold: float = 0.44
    skill_embedding_model: Optional[Any] = None
    share_embedding_model: bool = True
    """Share compatible encoder weights across live agents through the
    process-wide embedding registry (FEAT-1035).  Default ``True``; set to
    ``False`` to give every store its own privately loaded encoder.  An
    explicitly injected ``skill_embedding_model`` object always stays
    caller-owned and never enters the shared cache."""
    skill_registry_auto_extract: bool = False  # Expensive, opt-in
    skill_registry_max_context_skills: int = 3
    skill_registry_max_context_tokens: int = 1500

    # Configuration — FEAT-188 directory discovery
    skill_paths: List[Path] = []
    """Filesystem paths to scan for skills at configure() time.
    Default is empty (opt-in). Recommended: ``[Path(".agent/skills/")]``."""

    inject_skills_into_prompt: bool = True
    """Inject an ``<available_skills>`` XML layer into the system prompt when
    ``skill_paths`` is non-empty and skills are discovered. Default ``True``."""

    skill_prompt_max_entries: Optional[int] = None
    """Truncation limit for the ``<available_skills>`` layer. ``None`` means
    include all discovered skills. Default ``None``."""

    # Runtime
    _skill_registry: Optional[SkillRegistry] = None
    _skill_file_registry: Optional["SkillFileRegistry"] = None

    @property
    def _active_skill(self) -> Optional[SkillDefinition]:
        """The ``/trigger``-activated skill for the current request (request-local, FEAT-707 S5)."""
        return current_active_skill()

    @_active_skill.setter
    def _active_skill(self, skill: Optional[SkillDefinition]) -> None:
        set_active_skill(skill)

    tenant_based: bool = False
    """Opt-in per-tenant skill trees under ``AGENTS_DIR/{agent_id}/tenants/{tenant}/skills/`` (FEAT-707)."""
    tenant_id: Optional[str] = None
    """Instance-level default tenant (lowest precedence). Class attribute or ``tenant_id=`` kwarg."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        tenant_based = kwargs.pop("tenant_based", None)
        tenant_id = kwargs.pop("tenant_id", None)
        skill_max_tokens = kwargs.pop("skill_max_tokens", None)
        super().__init__(*args, **kwargs)
        if skill_max_tokens is not None:
            self.skill_max_tokens = skill_max_tokens
        if tenant_based is not None:
            self.tenant_based = bool(tenant_based)
        default_tenant = tenant_id if tenant_id is not None else type(self).tenant_id
        if default_tenant is not None:
            self._tenant_id = validate_tenant_id(default_tenant)
        self._tenant_registries: Dict[str, "SkillFileRegistry"] = {}
        self._tenant_store_registries: Dict[str, SkillRegistry] = {}
        self._tenant_views: Dict[str, SkillView] = {}
        self._global_view: Optional[SkillView] = None
        self._known_tenants: set[str] = set()
        self._warned_tenants: set[str] = set()
        self._warned_flags: set[str] = set()

    def _skill_logger(self) -> logging.Logger:
        return getattr(self, "logger", None) or logging.getLogger(__name__)

    def _effective_skill_max_tokens(self) -> int:
        """Resolve the agent override and deployment default."""
        return resolve_skill_max_tokens(self.skill_max_tokens)

    def _resolve_tenant(self, explicit: Optional[str] = None, ctx: Optional["RequestContext"] = None) -> Optional[str]:
        """Resolve the skill tenant: explicit, ctx.kwargs["tenant"], bound ContextVar, instance default.

        Raises:
            ValueError: the first non-empty candidate is not a valid tenant id.
        """
        chosen = select_request_tenant(
            explicit,
            ctx,
            getattr(self, "_tenant_id", None) or type(self).tenant_id,
        )
        if not self.tenant_based:
            if chosen and "ignored" not in self.__dict__.get("_warned_flags", set()):
                self.__dict__.setdefault("_warned_flags", set()).add("ignored")
                self._skill_logger().debug("tenant_based=False: ignoring skill tenant %r", chosen)
            return None
        if chosen is None:
            return None
        return validate_tenant_id(chosen)

    def known_tenants(self) -> frozenset[str]:
        """Tenants with a loaded skill tree."""
        return frozenset(self.__dict__.get("_known_tenants", ()))

    def current_skill_view(self, tenant: Optional[str] = None) -> Optional[SkillView]:
        """View for ``tenant`` (resolved when ``None``); global view for unresolved/unknown tenants."""
        global_view = self.__dict__.get("_global_view")
        resolved = self._resolve_tenant(tenant)
        logger = self._skill_logger()
        if resolved is None:
            logger.debug("No skill tenant resolved; using global skill view")
            return global_view
        view = self.__dict__.get("_tenant_views", {}).get(resolved)
        if view is not None:
            return view
        warned = self.__dict__.setdefault("_warned_tenants", set())
        if resolved not in warned:
            warned.add(resolved)
            logger.warning("Unknown skill tenant %r; falling back to global skills", resolved)
        return global_view

    def skill_load_report(self, tenant: Optional[str] = None) -> SkillLoadReport:
        """Return loaded skills and all rejects relevant to the selected view."""
        view = self.current_skill_view(tenant)
        loaded = [skill.name for skill in view.list_skills()] if view is not None else []
        rejected: List[SkillLoadReject] = []
        conflicts: List[SkillTriggerConflict] = []
        global_registry = self.__dict__.get("_skill_file_registry")
        if global_registry is not None:
            rejected.extend(global_registry.rejects)
            conflicts.extend(global_registry.trigger_conflicts)

        resolved = self._resolve_tenant(tenant)
        tenant_registry = self.__dict__.get("_tenant_registries", {}).get(resolved)
        if tenant_registry is not None:
            rejected.extend(tenant_registry.rejects)
            conflicts.extend(tenant_registry.trigger_conflicts)

        return SkillLoadReport(
            max_tokens=self._effective_skill_max_tokens(),
            loaded=loaded,
            rejected=list(rejected),
            trigger_conflicts=list(conflicts),
        )

    async def _rebuild_skill_routing_indexes(self) -> None:
        """Rebuild indexes from effective views, disabling routing on a failure."""
        # The old indexes stay live until the new ones are swapped in, so turns
        # running during a rebuild keep routing.
        self.__dict__.pop("_skill_turn_resolver", None)
        if not self.skill_registry_inject_context:
            self.__dict__["_skill_routing_indexes"] = {}
            return

        registry = self.__dict__.get("_skill_registry")
        global_view = self.__dict__.get("_global_view")
        if registry is None or global_view is None:
            self.__dict__["_skill_routing_indexes"] = {}
            return

        if getattr(registry, "_embedding_model", _MISSING) is None:
            # A real SkillRegistry always has the attribute; a test double
            # without it keeps routing (its embed_text is self-contained).
            self.__dict__["_skill_routing_indexes"] = {}
            warned = self.__dict__.setdefault("_warned_flags", set())
            if "skill_routing_unavailable" not in warned:
                warned.add("skill_routing_unavailable")
                self._skill_logger().warning("Skill routing disabled: no embedding model configured")
            self.__dict__.pop("_skill_turn_resolver", None)
            return

        try:
            indexes: Dict[Optional[str], SkillRoutingIndex] = {}
            for tenant, view in [(None, global_view), *self.__dict__.get("_tenant_views", {}).items()]:
                index = SkillRoutingIndex(registry.embed_text)
                await index.rebuild(view.list_skills())
                indexes[tenant] = index
        except Exception as exc:  # noqa: BLE001 - routing is explicitly fail-open
            self.__dict__["_skill_routing_indexes"] = {}
            warned = self.__dict__.setdefault("_warned_flags", set())
            if "skill_routing_unavailable" not in warned:
                warned.add("skill_routing_unavailable")
                self._skill_logger().warning("Skill routing disabled: %s", exc)
        else:
            self.__dict__["_skill_routing_indexes"] = indexes
        finally:
            # Also on cancellation: a resolver cached mid-rebuild must not survive.
            self.__dict__.pop("_skill_turn_resolver", None)

    def _current_routing_index(self) -> Optional[SkillRoutingIndex]:
        """Index of the current tenant; unknown tenants use the global one, as the view does."""
        indexes = self.__dict__.get("_skill_routing_indexes", {})
        index = indexes.get(self._resolve_tenant())
        # An empty index is falsy (``__len__``), so test for None explicitly.
        return indexes.get(None) if index is None else index

    async def _resolve_skill_turn(self, question: str) -> SkillTurn:
        """Resolve triggers and, when enabled, routing for one request."""
        resolver = self.__dict__.get("_skill_turn_resolver")
        if resolver is None:
            router = None
            registry = self.__dict__.get("_skill_registry")
            indexes = self.__dict__.get("_skill_routing_indexes", {})
            if (
                self.skill_registry_inject_context
                and registry is not None
                and callable(getattr(registry, "embed_text", None))
                and indexes
            ):
                router = SkillRouter(
                    embed=registry.embed_text,
                    index_provider=self._current_routing_index,
                    registry_provider=self._routing_store_registries,
                    max_skills=self.skill_registry_max_context_skills,
                    max_tokens=self.skill_registry_max_context_tokens,
                    threshold=self.skill_routing_threshold,
                    logger=self._skill_logger(),
                )
            resolver = SkillTurnResolver(
                view_provider=self.current_skill_view,
                router=router,
                logger=self._skill_logger(),
            )
            self.__dict__["_skill_turn_resolver"] = resolver
        return await resolver.resolve(question)

    def _layer_tenant(self) -> Optional[str]:
        """Current tenant for the tenant prompt-layer conditions.

        Same fallback as :meth:`current_skill_view`: the tenant bound for this
        ask()/ask_stream() call, else the instance default ``tenant_id`` — so a
        prompt built outside ask() (e.g. a direct ``create_system_prompt()``)
        shows the same skills the view resolves. Never raises: both sources
        were validated when they were set.
        """
        if not self.tenant_based:
            return None
        bound = current_skill_tenant()
        return bound if bound is not None else getattr(self, "_tenant_id", None)

    def _enter_skill_tenant(self, tenant: Optional[str], ctx: Optional["RequestContext"]) -> Optional[Token]:
        """Bind the resolved tenant for one ask()/ask_stream() call (called by BaseBot, TASK-4496)."""
        if not self.tenant_based:
            return None
        return bind_skill_tenant(self._resolve_tenant(tenant, ctx))

    def _exit_skill_tenant(self, token: Optional[Token]) -> None:
        """Undo :meth:`_enter_skill_tenant`."""
        if token is not None:
            reset_skill_tenant(token)

    async def _load_tenant_skill_trees(self, agent_root: Path) -> Dict[str, TenantTreeReport]:
        """Discover and load every ``tenants/<t>/skills`` tree into a registry + view; one INFO per tenant."""
        from .file_registry import SkillFileRegistry

        logger = self._skill_logger()
        self._tenant_registries.clear()
        self._tenant_views.clear()
        self._known_tenants.clear()
        reports: Dict[str, TenantTreeReport] = {}
        if self._skill_file_registry is None:
            return reports
        for tenant, skills_dir in discover_tenant_dirs(agent_root, logger).items():
            if (skills_dir / "learned").exists():
                logger.warning(
                    "Tenant %s has a learned/ directory (%s); it is ignored, learned skills are global",
                    tenant,
                    skills_dir / "learned",
                )
            reg = SkillFileRegistry(
                skills_dir=skills_dir,
                learned_dir=skills_dir / ".learned-disabled",
                max_tokens=self._effective_skill_max_tokens(),
            )
            await reg.load()
            view = SkillView(self._skill_file_registry, reg, tenant=tenant, logger=logger)
            self._tenant_registries[tenant] = reg
            self._tenant_views[tenant] = view
            self._known_tenants.add(tenant)
            report = view.report
            if report is not None:
                reports[tenant] = report
                logger.info(
                    "tenant=%s skills=%d shadowing=%s dropped=%s",
                    tenant,
                    report.loaded,
                    list(report.shadowing),
                    list(report.dropped),
                )
        return reports

    async def reload_tenant_skills(self, tenant: Optional[str] = None) -> Dict[str, TenantTreeReport]:
        """Rescan one (``tenant``) or all tenant trees and rebuild their views; then ``_after_tenant_reload``."""
        from .file_registry import SkillFileRegistry
        from .tenancy import tenant_skills_dir

        agent_root = self._resolve_agent_root()
        if self._skill_file_registry is None or agent_root is None:
            return {}
        logger = self._skill_logger()
        if tenant is None:
            reports = await self._load_tenant_skill_trees(agent_root)
        else:
            validate_tenant_id(tenant)
            reports = {}
            skills_dir = tenant_skills_dir(agent_root, tenant)
            if skills_dir.is_dir():
                reg = SkillFileRegistry(
                    skills_dir=skills_dir,
                    learned_dir=skills_dir / ".learned-disabled",
                    max_tokens=self._effective_skill_max_tokens(),
                )
                await reg.load()
                view = SkillView(self._skill_file_registry, reg, tenant=tenant, logger=logger)
                self._tenant_registries[tenant] = reg
                self._tenant_views[tenant] = view
                self._known_tenants.add(tenant)
                self._warned_tenants.discard(tenant)
                if view.report is not None:
                    reports[tenant] = view.report
            else:
                self._tenant_registries.pop(tenant, None)
                self._tenant_views.pop(tenant, None)
                self._known_tenants.discard(tenant)
        await self._after_tenant_reload(reports)
        return reports

    async def _after_tenant_reload(self, reports: Dict[str, TenantTreeReport]) -> None:
        """Refresh the skill views and the ``<available_skills>`` layers after a tenant (re)load.

        Layers of tenants that disappeared are removed by :meth:`_install_skill_prompt_layers`.
        """
        self._recompose_skill_views()
        self._install_skill_prompt_layers()
        if self.tenant_based:
            for tenant in set(self._tenant_store_registries) - self._known_tenants:
                registry = self._tenant_store_registries.pop(tenant)
                await registry.cleanup()
            await self._configure_tenant_store_registries()
        await self._rebuild_skill_routing_indexes()

    def _resolve_agents_dir(self) -> Optional[Path]:
        """Resolve the base AGENTS_DIR for skill persistence.

        Priority:
        1. Explicit ``self._agents_dir`` attribute (if set by the bot).
        2. ``self.agents_dir`` property (from ``AbstractBot``).
        3. ``parrot.conf.AGENTS_DIR`` as framework-wide default, matching the
           convention used for ``kb/``, ``prompts/``, ``queries/``, and
           ``documents/`` under ``AGENTS_DIR/{agent_id}/``.

        Returns:
            Resolved ``Path`` or ``None`` if neither is available.
        """
        agents_dir = getattr(self, "_agents_dir", None)
        if agents_dir is not None:
            return Path(agents_dir)
        bot_agents_dir = getattr(self, "agents_dir", None)
        if bot_agents_dir is not None:
            return Path(bot_agents_dir)
        try:
            from parrot.conf import AGENTS_DIR
        except ImportError:
            return None
        if AGENTS_DIR is None:
            return None
        return Path(AGENTS_DIR)

    def _skill_agent_id(self) -> str:
        """The host's validated asset id; without one, non-blank agent_id, else name, else "default".

        Raises:
            ValueError: The identifier is unsafe to join onto ``agents_dir``.
        """
        resolve = getattr(self, "_resolve_assets_agent_id", None)
        if callable(resolve):
            return resolve()

        from ..bots.abstract import _validate_safe_agent_id  # noqa: PLC0415

        for value in (getattr(self, "agent_id", None), getattr(self, "name", None)):
            if isinstance(value, str) and value.strip():
                return _validate_safe_agent_id(value)
        return "default"

    def _legacy_skill_root(self) -> Optional[Path]:
        """The legacy root, resolved once per instance so every namespace and path agrees until cleanup."""
        if "_skill_legacy_root_cache" not in self.__dict__:
            if self._resolve_agents_dir() is None:
                return None
            self.__dict__["_skill_legacy_root_cache"] = self._find_legacy_skill_root()
        return self.__dict__["_skill_legacy_root_cache"]

    def _find_legacy_skill_root(self) -> Optional[Path]:
        """agents_dir / name while only the legacy name-based skill tree exists (one deprecation WARNING); else None."""
        agents_dir = self._resolve_agents_dir()
        if agents_dir is None:
            return None

        name = getattr(self, "name", None)
        if not isinstance(name, str) or not name.strip():
            return None

        from ..bots.abstract import _validate_safe_agent_id  # noqa: PLC0415

        try:
            _validate_safe_agent_id(name)
        except ValueError:
            return None

        # Condition 1: name is different from _skill_agent_id()
        if name == self._skill_agent_id():
            return None

        # Condition 2: no explicit _assets_dir or _skills_dir override
        if getattr(self, "_assets_dir", None) is not None or getattr(self, "_skills_dir", None) is not None:
            return None

        # Compute id-based root WITHOUT creating it
        id_root = agents_dir / self._skill_agent_id()
        legacy_root = agents_dir / name

        # Condition 3: id-based root has neither a skills/ nor tenants/ directory
        id_skills = id_root / "skills"
        id_tenants = id_root / "tenants"
        id_has_content = False
        if id_skills.exists():
            # Check if skills/ has at least one entry other than an empty learned/
            entries = list(id_skills.iterdir())
            non_learned = [e for e in entries if e.name != "learned" or not e.is_dir() or any(e.iterdir())]
            if non_learned:
                id_has_content = True
        if id_tenants.exists() and any(id_tenants.iterdir()):
            id_has_content = True

        if id_has_content:
            return None

        # Condition 4: legacy root has a skills/ or tenants/ directory
        legacy_skills = legacy_root / "skills"
        legacy_tenants = legacy_root / "tenants"
        legacy_has_content = (legacy_skills.exists() and any(legacy_skills.iterdir())) or (
            legacy_tenants.exists() and any(legacy_tenants.iterdir())
        )

        if not legacy_has_content:
            return None

        # Log one deprecation WARNING per instance
        warned = self.__dict__.setdefault("_warned_flags", set())
        if "skill_legacy_root" not in warned:
            warned.add("skill_legacy_root")
            self._skill_logger().warning(
                "loading skills from the legacy name-based directory %s; move them to %s",
                legacy_root,
                id_root,
            )

        return legacy_root

    def _skill_identity(self) -> str:
        """name while the legacy root is in use, else _skill_agent_id(); the key of namespaces and owner ids."""
        return str(self.name) if self._legacy_skill_root() is not None else self._skill_agent_id()

    def _resolve_agent_root(self) -> Optional[Path]:
        """Resolve the per-agent root: the legacy name tree when in use, else assets_dir, else agents_dir / agent id."""
        agents_dir = self._resolve_agents_dir()
        if agents_dir is None:
            return None
        legacy = self._legacy_skill_root()
        if legacy is not None:
            return legacy
        assets = getattr(self, "assets_dir", None)
        if assets is not None:
            return Path(assets)
        return agents_dir / self._skill_agent_id()

    def _resolve_skills_dir(self) -> Optional[Path]:
        """Resolve the agent's ``skills/`` directory, reusing ``AbstractBot.skills_dir`` when available."""
        explicit = getattr(self, "_skills_dir", None)
        if explicit is not None:
            return Path(explicit)
        if self._resolve_agents_dir() is None:
            return None
        legacy = self._legacy_skill_root()
        if legacy is not None:
            return legacy / "skills"
        bot_skills_dir = getattr(self, "skills_dir", None)
        if bot_skills_dir is not None:
            return Path(bot_skills_dir)
        agent_root = self._resolve_agent_root()
        return agent_root / "skills" if agent_root is not None else None

    @staticmethod
    def _unique_skill_paths(
        skill_paths: Iterable[Union[str, Path]],
        already_loaded: Iterable[Path],
        logger: logging.Logger,
    ) -> List[Path]:
        """Drop ``skill_paths`` entries that would load a directory a second time.

        An entry is skipped when it resolves to a directory the file registry
        has already loaded (``AGENTS_DIR/{agent_id}/skills`` and its
        ``learned/`` subdirectory) or to an earlier entry. Loading the same
        directory twice makes :class:`~parrot.skills.file_registry.SkillFileRegistry`
        reject every skill in it as a duplicate name.

        Args:
            skill_paths: The bot's declared ``skill_paths``.
            already_loaded: Directories the registry has already loaded.
            logger: Logger for the skipped entries.

        Returns:
            The remaining entries, in their declared order.
        """
        seen = {Path(p).expanduser().resolve() for p in already_loaded}
        unique: List[Path] = []
        for entry in skill_paths:
            path = Path(entry)
            key = path.expanduser().resolve()
            if key in seen:
                logger.debug("skill_paths entry %s is already loaded; skipping it", path)
                continue
            seen.add(key)
            unique.append(path)
        return unique

    async def _configure_skill_registry(self) -> None:
        """Configure one independent store per agent and share compatible encoders."""
        if not self.enable_skill_registry:
            return

        if self._skill_registry is not None:
            return

        # Validate the sharing flag before creating the parent store so the
        # store makes a single acquisition decision (FEAT-1035).
        share_embedding_model = self.share_embedding_model
        if not isinstance(share_embedding_model, bool):
            raise ValueError(f"share_embedding_model must be a bool, got {share_embedding_model!r}")

        agent_id = self._skill_identity()
        org_id = getattr(self, "org_id", "default")
        namespace = f"{org_id}/{agent_id}"

        # Determine persistence path
        persistence_path = self._resolve_skills_dir()

        # Handle string skill_embedding_model as a trusted model name
        model_setting = self.skill_embedding_model
        registry_kwargs: Dict[str, Any] = {}
        injected = model_setting
        if isinstance(model_setting, str):
            if not model_setting.strip():
                raise ValueError("skill_embedding_model must be a non-empty model name or an embedding object")
            registry_kwargs["embedding_model"] = model_setting
            injected = None

        self._skill_registry = create_skill_registry(
            namespace=namespace,
            persistence_path=persistence_path,
            extraction_llm=getattr(self, "_llm", None),
            **registry_kwargs,
        )

        try:
            await self._skill_registry.configure(
                embedding_model=injected,
                share_embedding_model=share_embedding_model,
            )

            # Add tools
            if self.skill_registry_expose_tools:
                await self._add_skill_tools()

            # Configure file-based skill registry
            await self._configure_skill_file_registry()

            if self.tenant_based:
                await self._configure_tenant_store_registries()
        except BaseException:
            # Unwind every store initialized so far (children first, then the
            # parent) without masking the original failure or cancellation.
            await self._cleanup_skill_registry()
            raise

        if hasattr(self, "logger"):
            self.logger.info("SkillRegistry configured: %s", namespace)

    async def _configure_tenant_store_registries(self) -> None:
        """Borrow the global encoder for each independent tenant store."""
        if self._skill_registry is None:
            return

        agent_root = self._resolve_agent_root()
        if agent_root is None:
            return

        agent_id = self._skill_identity()
        org_id = getattr(self, "org_id", "default")
        embedding_model = getattr(self._skill_registry, "_embedding_model", None)

        for tenant in sorted(self._known_tenants):
            if tenant in self._tenant_store_registries:
                continue
            registry = create_skill_registry(
                namespace=f"{org_id}/{agent_id}/{tenant}",
                persistence_path=tenant_skills_dir(agent_root, tenant),
                extraction_llm=getattr(self, "_llm", None),
            )
            # Borrow the parent's lease solely to pin the shared encoder
            # during tenant inference; the child never acquires an extra
            # owner and never releases the parent's lease (FEAT-1035).
            registry.borrow_encoder_from(self._skill_registry)
            try:
                await registry.configure(embedding_model=embedding_model)
            except BaseException:
                # Unwind the failed child before propagating so a partial
                # setup never leaks a store or a borrowed pin.
                try:
                    await registry.cleanup()
                except Exception:
                    self._skill_logger().warning(
                        "Failed to clean up tenant store %r after setup failure",
                        tenant,
                        exc_info=True,
                    )
                raise
            self._tenant_store_registries[tenant] = registry

    def _current_store_registry(self, tenant: Optional[str] = None) -> Optional[SkillRegistry]:
        """Return the resolved tenant store when known, otherwise the global store."""
        if not self.tenant_based:
            return self._skill_registry
        resolved = self._resolve_tenant(tenant)
        return self.__dict__.get("_tenant_store_registries", {}).get(resolved, self._skill_registry)

    def _routing_store_registries(self) -> List[SkillRegistry]:
        """[global] or [global, tenant store] for the resolved tenant; [] without a store."""
        global_registry = self.__dict__.get("_skill_registry")
        if global_registry is None:
            return []
        registries: List[SkillRegistry] = [global_registry]
        if self.tenant_based:
            tenant_registry = self.__dict__.get("_tenant_store_registries", {}).get(self._resolve_tenant())
            if tenant_registry is not None and tenant_registry is not global_registry:
                registries.append(tenant_registry)
        return registries

    async def _configure_skill_file_registry(self) -> None:
        """Configure file-based skill registry and trigger middleware.

        Resolves ``AGENTS_DIR/{agent_id}/skills/`` and loads skills in both
        single-file (``{name}.md``) and composite (``{name}/SKILL.md``) layouts.
        Registers SkillTriggerMiddleware in the bot's prompt pipeline.

        When ``agents_dir`` is None the original agents-dir loading block is
        skipped but the FEAT-188 extensions (directory discovery, prompt layer
        injection, SkillFileToolkit registration) still run whenever
        ``skill_paths`` is non-empty.
        """
        from .file_registry import SkillFileRegistry
        from .middleware import create_skill_trigger_middleware

        if self._skill_file_registry is not None:
            return

        skills_dir = self._resolve_skills_dir()
        agent_root = self._resolve_agent_root()
        logger = getattr(self, "logger", logging.getLogger(__name__))

        # --- Original block: only runs when skills_dir is resolved ---
        if skills_dir is not None:
            learned_dir = skills_dir / "learned"

            # Create directories if they don't exist
            skills_dir.mkdir(parents=True, exist_ok=True)
            learned_dir.mkdir(parents=True, exist_ok=True)

            self._skill_file_registry = SkillFileRegistry(
                skills_dir=skills_dir,
                learned_dir=learned_dir,
                max_tokens=self._effective_skill_max_tokens(),
            )
            await self._skill_file_registry.load()

            # Register trigger middleware in prompt pipeline.
            # FEAT-396 (TASK-2028): no wiring change needed here either —
            # like bots/search.py's competitor pipeline, whatever middleware
            # this appends to an existing `self._prompt_pipeline` keeps
            # applying through the unified INPUT `GuardrailPipeline` via the
            # always-registered `LegacyPipelineGuardrail` (see
            # `AbstractBot.__init__`), which resolves `self._prompt_pipeline`
            # dynamically rather than snapshotting it at construction time.
            prompt_pipeline = getattr(self, "_prompt_pipeline", None)
            if prompt_pipeline is not None:
                mw = create_skill_trigger_middleware(
                    registry=self._skill_file_registry,
                    bot=self,
                    **({"view_provider": self.current_skill_view} if self.tenant_based else {}),
                )
                prompt_pipeline.add(mw)

            n_skills = len(self._skill_file_registry.list_skills())
            logger.info(
                "SkillFileRegistry loaded: %d skills from %s",
                n_skills,
                skills_dir,
            )
            self._global_view = SkillView(self._skill_file_registry, logger=logger)
            if self.tenant_based and agent_root is not None:
                await self._load_tenant_skill_trees(agent_root)

        # --- FEAT-188 extensions: run regardless of agents_dir ---
        registry = self._skill_file_registry
        skill_paths = self._unique_skill_paths(
            getattr(self, "skill_paths", []),
            already_loaded=[registry.skills_dir, registry.learned_dir] if registry is not None else [],
            logger=logger,
        )
        if skill_paths:
            # Ensure a registry exists even when agents_dir is absent
            if self._skill_file_registry is None:
                import tempfile

                _tmp = Path(tempfile.mkdtemp(prefix="parrot_skills_"))
                self._skill_file_registry = SkillFileRegistry(
                    skills_dir=_tmp,
                    learned_dir=_tmp / "learned",
                    max_tokens=self._effective_skill_max_tokens(),
                )
                await self._skill_file_registry.load()

            from .loader import SkillsDirectoryLoader

            loader = SkillsDirectoryLoader(
                paths=skill_paths,
                logger=logger,
                max_tokens=self._effective_skill_max_tokens(),
            )
            loaded = await loader.load_into(self._skill_file_registry)
            logger.info(
                "SkillsDirectoryLoader: loaded %d skills from %s",
                loaded,
                [str(p) for p in skill_paths],
            )

        if self._skill_file_registry is not None:
            # Rebuild so skill_paths skills are included in every view.
            self._global_view = SkillView(self._skill_file_registry, logger=logger)
            # __dict__.get: a host that skips the mixin __init__ (skill_paths-only bots, test doubles)
            # has no tenant state yet — same guard as current_skill_view() and the prompt-layer walk.
            for tenant_view in self.__dict__.get("_tenant_views", {}).values():
                tenant_view.compose()
            if self.tenant_based and agent_root is None:
                logger.warning("tenant_based=True but no agents_dir resolved; using global skills only")

        # --- FEAT-188 / FEAT-707: Prompt layer injection ---
        self._install_skill_prompt_layers()

        # --- FEAT-188: file-based skill tools registration ---
        # Register the SkillFileToolkit (list_skill_commands / load_skill /
        # read_skill_asset / save_learned_skill) whenever a file registry
        # exists — whether populated via the agents_dir convention, explicit
        # skill_paths, or still empty. An empty registry must still expose the
        # tools: save_learned_skill can hot-add skills mid-session and
        # list_skill_commands reads the live registry, so gating on a
        # non-empty registry at configure() time would hide them forever.
        if self._skill_file_registry is not None:
            from .tools import SkillFileToolkit

            toolkit = SkillFileToolkit(
                file_registry=self._skill_file_registry,
                learned_dir=self._skill_file_registry.learned_dir,
                on_saved=self._after_learned_skill_added,
                **({"view_provider": self.current_skill_view} if self.tenant_based else {}),
            )
            skill_tools = toolkit.get_tools()
            tool_manager = getattr(self, "tool_manager", None)
            if tool_manager and hasattr(tool_manager, "register_tool"):
                for tool in skill_tools:
                    result = tool_manager.register_tool(tool)
                    if inspect.isawaitable(result):
                        await result
            elif hasattr(self, "_tools"):
                if isinstance(self._tools, list):
                    self._tools.extend(skill_tools)
                else:
                    self._tools = list(self._tools) + skill_tools
            logger.debug("SkillFileToolkit registered (%d tools)", len(skill_tools))

        await self._rebuild_skill_routing_indexes()

    def _install_skill_prompt_layers(self) -> None:
        """Install (replace-by-name) the ``<available_skills>`` layers for the global and tenant views.

        With ``tenant_based=False`` this installs exactly the single FEAT-188 layer
        (``render_skills_prompt_layer(registry, max_skills=...)``) when skills exist.

        With ``tenant_based=True`` it installs the global layer (rendered only while no
        known tenant is bound) and one layer per tenant view (rendered only while that
        tenant is bound), all REQUEST-phase and cacheable. Views with no skills get no
        layer, and layers of tenants that are no longer known are removed.
        """
        from .prompt import global_layer_condition, render_skills_prompt_layer, tenant_layer_condition
        from parrot.bots.prompts import RenderPhase

        prompt_builder = getattr(self, "_prompt_builder", None)
        if prompt_builder is None or self._skill_file_registry is None:
            return
        if not getattr(self, "inject_skills_into_prompt", True):
            return
        max_entries = getattr(self, "skill_prompt_max_entries", None)
        logger = self._skill_logger()

        if not self.tenant_based:
            if self._skill_file_registry.list_skills():
                prompt_builder.add(render_skills_prompt_layer(self._skill_file_registry, max_skills=max_entries))
                logger.debug(
                    "Skills prompt layer injected (%d entries)",
                    len(self._skill_file_registry.list_skills()),
                )
            return

        # Live set: the conditions must observe later tenant (re)loads, so never copy it.
        known_tenants = self.__dict__.setdefault("_known_tenants", set())
        global_view = self.__dict__.get("_global_view")
        desired: Dict[str, Any] = {}
        if global_view is not None and global_view.list_skills():
            desired[GLOBAL_SKILLS_LAYER] = render_skills_prompt_layer(
                global_view,
                max_skills=max_entries,
                phase=RenderPhase.REQUEST,
                condition=global_layer_condition(known_tenants, self._layer_tenant),
                cacheable=True,
            )
        for tenant, view in self.__dict__.get("_tenant_views", {}).items():
            if not view.list_skills():
                continue
            name = f"{TENANT_SKILLS_LAYER_PREFIX}{tenant}"
            desired[name] = render_skills_prompt_layer(
                view,
                max_skills=max_entries,
                name=name,
                phase=RenderPhase.REQUEST,
                condition=tenant_layer_condition(tenant, self._layer_tenant),
                cacheable=True,
            )

        # Drop previously installed skill layers that are no longer desired.
        for name in list(prompt_builder.layer_names):
            if name == GLOBAL_SKILLS_LAYER or name.startswith(TENANT_SKILLS_LAYER_PREFIX):
                if name not in desired:
                    prompt_builder.remove(name)
        for layer in desired.values():
            prompt_builder.add(layer)

    def _recompose_skill_views(self) -> None:
        """Recompute the global and every tenant view after a global registry change (learned skills)."""
        global_view = self.__dict__.get("_global_view")
        if global_view is not None:
            global_view.compose()
        for view in self.__dict__.get("_tenant_views", {}).values():
            view.compose()

    async def save_learned_skill(
        self,
        name: str,
        content: str,
        description: str,
        triggers: List[str],
        category: str = "general",
    ) -> Optional[SkillDefinition]:
        """Save a learned skill as a .md file and hot-add to the registry.

        Writes a markdown file with YAML frontmatter to the learned skills
        directory and makes it immediately available in the current session.

        Args:
            name: Skill name (used as filename).
            description: Short description of the skill.
            content: Skill instruction body (markdown).
            triggers: Trigger commands, e.g. ['/resumen'].
            category: Skill category.

        Returns:
            The created SkillDefinition, or None if the save failed.
        """
        if not self._skill_file_registry:
            return None

        from .parsers import parse_skill_file

        logger = getattr(self, "logger", logging.getLogger(__name__))

        # Check name collision
        for existing in self._skill_file_registry.list_skills():
            if existing.name == name:
                logger.error("Skill name '%s' already exists — cannot save", name)
                return None

        # Resolve learned directory
        learned_dir = self._skill_file_registry.learned_dir
        learned_dir.mkdir(parents=True, exist_ok=True)

        # Sanitize filename
        safe_name = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in name)
        file_path = learned_dir / f"{safe_name}.md"

        # Build YAML frontmatter
        triggers_yaml = "\n".join(f"  - {t}" for t in triggers)
        md_content = f"""---
name: {name}
description: {description}
triggers:
{triggers_yaml}
source: learned
category: {category}
---

{content}
"""
        # Write file
        file_path.write_text(md_content)

        # Validate via parser
        try:
            skill = parse_skill_file(file_path, max_tokens=self._effective_skill_max_tokens())
        except Exception as exc:
            reject = self._skill_file_registry.reject_file(file_path, name, exc)
            logger.warning("Skill rejected: %s: %s (%s)", reject.name, reject.reason, reject.detail)
            file_path.unlink(missing_ok=True)
            return None

        # Hot-add to registry
        self._skill_file_registry.add(skill)
        await self._after_learned_skill_added()
        logger.info("Learned skill '%s' saved and hot-added", name)
        return skill

    async def _after_learned_skill_added(self) -> None:
        """Refresh views, prompt layers and routing indexes after a hot-added skill."""
        self._recompose_skill_views()
        self._install_skill_prompt_layers()
        await self._rebuild_skill_routing_indexes()

    async def _add_skill_tools(self) -> None:
        """Add skill tools to agent.

        ``ToolManager.register_tool`` is synchronous in the current
        framework, so we call it directly. For forward compatibility with a
        hypothetical async variant we ``await`` the result only when it is
        awaitable.
        """
        if not self._skill_registry:
            return

        agent_id = self._skill_identity()
        tools = create_skill_tools(
            registry=self._skill_registry,
            agent_id=agent_id,
            include_write_tools=True,
            **({"registry_provider": self._current_store_registry} if self.tenant_based else {}),
        )

        tool_manager = getattr(self, "tool_manager", None)
        if tool_manager and hasattr(tool_manager, "register_tool"):
            for tool in tools:
                result = tool_manager.register_tool(tool)
                if inspect.isawaitable(result):
                    await result
        elif hasattr(self, "_tools"):
            self._tools = getattr(self, "_tools", []) + tools

    async def get_skill_context(
        self,
        query: str,
        max_skills: Optional[int] = None,
        max_tokens: Optional[int] = None,
        tenant: Optional[str] = None,
    ) -> str:
        """
        Get relevant skills for context injection.

        Returns formatted Markdown for system prompt.
        """
        if not self._skill_registry or not self.skill_registry_inject_context:
            return ""

        registry = self._current_store_registry(tenant)
        if registry is None:
            return ""
        context = await registry.get_relevant_skills(
            query=query,
            max_skills=max_skills or self.skill_registry_max_context_skills,
            max_tokens=max_tokens or self.skill_registry_max_context_tokens,
        )
        if registry is not self._skill_registry and not context.strip():
            return await self._skill_registry.get_relevant_skills(
                query=query,
                max_skills=max_skills or self.skill_registry_max_context_skills,
                max_tokens=max_tokens or self.skill_registry_max_context_tokens,
            )
        return context

    async def document_skill(
        self,
        name: str,
        content: str,
        description: str = "",
        category: str = "general",
        tags: Optional[List[str]] = None,
        triggers: Optional[List[str]] = None,
        tenant: Optional[str] = None,
    ) -> Optional[Skill]:
        """
        Programmatically document a skill.

        Returns created Skill or None.
        """
        if not self._skill_registry:
            return None

        agent_id = self._skill_identity()
        registry = self._current_store_registry(tenant)
        if registry is None:
            return None
        skill, _ = await registry.upload_skill(
            name=name,
            content=content,
            agent_id=agent_id,
            description=description,
            category=category,
            tags=tags or [],
            triggers=triggers or [],
        )
        return skill

    async def extract_skills_from_conversation(
        self,
        conversation: str,
        context: Optional[str] = None,
    ) -> Optional[Skill]:
        """
        Use LLM to extract skills from conversation.

        Should be called selectively (expensive).
        """
        if not self._skill_registry or not self.skill_registry_auto_extract:
            return None

        agent_id = self._skill_identity()
        result = await self._skill_registry.extract_skill_from_conversation(
            conversation=conversation,
            agent_id=agent_id,
            context=context,
        )

        return result[0] if result else None

    async def search_skills(
        self,
        query: str,
        category: Optional[str] = None,
        max_results: int = 5,
        tenant: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Search for relevant skills."""
        if not self._skill_registry:
            return []

        cat = SkillCategory(category) if category else None
        global_results = await self._skill_registry.search_skills(
            query=query,
            category=cat,
            max_results=max_results,
        )

        registry = self._current_store_registry(tenant)
        if registry is self._skill_registry:
            results = [(result, self._skill_registry.namespace) for result in global_results]
        else:
            tenant_results = await registry.search_skills(
                query=query,
                category=cat,
                max_results=max_results,
            )
            by_name = {
                result.skill.metadata.name: (result, self._skill_registry.namespace) for result in global_results
            }
            by_name.update({result.skill.metadata.name: (result, registry.namespace) for result in tenant_results})
            results = sorted(by_name.values(), key=lambda item: item[0].relevance_score, reverse=True)[:max_results]

        return [
            {
                "skill_id": r.skill.skill_id,
                "name": r.skill.metadata.name,
                "description": r.skill.metadata.description,
                "content": r.content,
                "relevance": r.relevance_score,
                "namespace": namespace,
            }
            for r, namespace in results
        ]

    async def _cleanup_skill_registry(self) -> None:
        """Attempt all child cleanups, then release the owner and preserve errors.

        Every tenant store is attempted even when one save fails; the parent
        owner is released last, in a ``finally`` path, so a failing child can
        never leak the shared-encoder lease.  The first failure is
        re-raised after everything drained and a second cleanup is a no-op.
        """
        self.__dict__.pop("_skill_legacy_root_cache", None)
        children = list(self._tenant_store_registries.values())
        self._tenant_store_registries.clear()
        first_error: Optional[BaseException] = None
        for registry in children:
            try:
                await registry.cleanup()
            except BaseException as exc:
                if first_error is None:
                    first_error = exc
                self._skill_logger().warning(
                    "Tenant skill store cleanup failed: %s",
                    exc,
                    exc_info=True,
                )
        parent, self._skill_registry = self._skill_registry, None
        if parent is not None:
            try:
                await parent.cleanup()
            except BaseException as exc:
                if first_error is None:
                    first_error = exc
                self._skill_logger().warning(
                    "Skill registry cleanup failed: %s",
                    exc,
                    exc_info=True,
                )
        if first_error is not None:
            raise first_error


class SkillRegistryHooks:
    """Hook functions for skill registry integration."""

    @staticmethod
    async def pre_ask_hook(agent: SkillRegistryMixin, query: str, **kwargs) -> Dict[str, Any]:
        """Get relevant skills before ask()."""
        context = await agent.get_skill_context(query)
        return {"skill_context": context}

    @staticmethod
    async def post_ask_hook(agent: SkillRegistryMixin, query: str, response: Any, **kwargs) -> None:
        """Optionally extract skills after ask()."""
        if not agent.skill_registry_auto_extract:
            return

        conversation = f"User: {query}\nAssistant: {response}"
        await agent.extract_skills_from_conversation(conversation)
