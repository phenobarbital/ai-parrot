"""
ToolInterface - Interface for tool management functionality.

This interface provides methods for initializing, managing, and using tools
in bot implementations.
"""

import asyncio
import inspect
from pathlib import Path
from typing import List, Union, Dict, Any, Callable

from pydantic import TypeAdapter, ValidationError

from parrot.datacatalog.catalog import DataCatalog
from parrot.mcp import MCPServerConfig
from parrot.tools.dataset_manager.agent_file import (
    AgentDatasetsFileError,
    load_agent_datasets_file,
    merge_agent_datasets,
)
from parrot.tools.dataset_manager.config import DatasourceSpec, SemanticRequirement
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.tools.manager import get_toolkit_owner
from parrot.tools.resolver import get_toolkit_resolver
from parrot.tools.server_params import constructor_server_params
from parrot.tools.spec import AgentMCPServerSpec, ToolkitSpec, hydrate_mcp, hydrate_params, tooling_revision
from parrot.tools.tooling_policy import TenantToolingPolicy, TenantToolingRefused, ToolingSubject, ToolParamRefused

from ..tools import AbstractTool
from ..tools.manager import ToolDefinition
from ..clients.base import AbstractClient
from ..clients.factory import SUPPORTED_CLIENTS


_DATASETS_FILE_FAILURE = "dataset_manager:datasets.yaml"
_DATASET_FILE_REGISTRATION_ERROR = "datasets.yaml configuration could not be applied"
_DATASET_FILE_INCOMPATIBLE_ERROR = "file configuration is incompatible with the inline definition"
_DATASET_SCALAR_PARAMS = ("df_prefix", "generate_guide", "include_summary_stats", "auto_detect_types", "usage_rules")


class _AgentDatasetsFileRejected(ValueError):
    """Signal that staged file settings cannot be applied without changing live ownership."""


class ToolInterface:
    """
    Interface for tool management in bot implementations.

    This interface provides methods for:
    - Initializing and registering tools
    - Syncing tools with LLM clients
    - Determining when to use tools
    - Validating tools
    - Configuring LLM clients
    """

    def _initialize_tools(self, tools: List[Union[str, AbstractTool, ToolDefinition]]) -> None:
        """Initialize tools in the ToolManager.

        Supports multiple tool types:
        - String: Can be a toolkit name (e.g., "jira") or individual tool name
        - AbstractToolkit class or instance: Registers all tools from the toolkit
        - AbstractTool or ToolDefinition: Registers the tool directly
        """
        from ..tools.toolkit import AbstractToolkit  # pylint: disable=import-outside-toplevel
        from ..tools.registry import ToolkitRegistry  # pylint: disable=import-outside-toplevel

        for tool in tools:
            try:
                if isinstance(tool, ToolkitSpec):
                    # FEAT-593: configured toolkits need async secret hydration → applied in configure()
                    if getattr(self, "_pending_toolkit_specs", None) is None:
                        self._pending_toolkit_specs = []
                    self._pending_toolkit_specs.append(tool)
                    continue

                if isinstance(tool, str):
                    # First check if it's a toolkit name in the registry
                    if ToolkitRegistry.get(tool.lower()) is not None:
                        self.tool_manager.register_toolkit(tool)
                        self.logger.info(f"Registered toolkit: {tool}")
                        continue

                    # Then try individual tool loading
                    if self.tool_manager.load_tool(tool):
                        self.logger.info(f"Successfully loaded tool: {tool}")
                        continue

                    self._record_tooling_failure(tool, "unknown tool or toolkit")
                    self.logger.warning(f"Unknown tool or toolkit: {tool}")

                elif isinstance(tool, type) and issubclass(tool, AbstractToolkit):
                    # It's a toolkit class, register it. Instantiate first so we
                    # can capture knowledge-index toolkits for the REST surface.
                    instance = self.tool_manager.build_toolkit(tool, self.tool_manager._slug_of_class(tool), {})
                    self.tool_manager.register_toolkit(instance)
                    self._capture_knowledge_toolkit(instance)
                    self.logger.info(f"Registered toolkit class: {tool.__name__}")

                elif isinstance(tool, AbstractToolkit):
                    # It's a toolkit instance
                    self.tool_manager.register_toolkit(tool)
                    self._capture_knowledge_toolkit(tool)
                    self.logger.info(f"Registered toolkit instance: {tool.__class__.__name__}")

                elif isinstance(tool, (AbstractTool, ToolDefinition)):
                    # Handle tool objects directly
                    self.tool_manager.register_tool(tool)

                elif callable(tool) and getattr(tool, "_is_tool", False):
                    # Handle @tool decorated functions
                    metadata = getattr(tool, "_tool_metadata", None)
                    if metadata:
                        tool_def = ToolDefinition(
                            name=metadata["name"],
                            description=metadata["description"],
                            input_schema=metadata["schema"],
                            function=metadata["function"],
                            routing_meta=dict(metadata.get("routing_meta") or {}),
                            required_permissions=set(metadata.get("required_permissions") or ()),
                        )
                        self.tool_manager.register_tool(tool_def)
                        self.logger.info(f"Registered @tool function: {metadata['name']}")
                    else:
                        self.logger.warning(f"@tool decorated function missing metadata: {tool}")

                else:
                    self.logger.warning(f"Unknown tool type: {type(tool)}")

            except Exception as e:
                self._record_tooling_failure(str(getattr(tool, "__name__", tool)), f"{type(e).__name__}: {e}")
                self.logger.error(f"Error initializing tool {tool}: {e}")

    # Knowledge-index capability surface (PageIndex / GraphIndex) ----------
    @property
    def pageindex_toolkit(self) -> Any:
        """The bot's ``PageIndexToolkit`` instance, or ``None``.

        Populated by :meth:`_initialize_tools` when a PageIndex toolkit is
        wired into the bot. Used by the REST knowledge handler to manage the
        agent's PageIndex documents.
        """
        return getattr(self, "_pageindex_toolkit", None)

    @property
    def graphindex_toolkit(self) -> Any:
        """The bot's ``GraphIndexToolkit`` instance, or ``None``."""
        return getattr(self, "_graphindex_toolkit", None)

    @property
    def graphindex_builder(self) -> Any:
        """Optional ``GraphIndexBuilder`` enabling document ingestion."""
        return getattr(self, "_graphindex_builder", None)

    @property
    def has_pageindex_tools(self) -> bool:
        """Whether this bot has PageIndex tools incorporated.

        ``True`` when a ``PageIndexToolkit`` instance was captured during tool
        wiring, or when any registered tool is namespaced under the
        ``pageindex`` prefix.
        """
        if getattr(self, "_pageindex_toolkit", None) is not None:
            return True
        return any(name.startswith("pageindex") for name in self.tool_manager.list_tools())

    @property
    def has_graphindex_tools(self) -> bool:
        """Whether this bot has GraphIndex tools incorporated."""
        if getattr(self, "_graphindex_toolkit", None) is not None:
            return True
        return any(name.startswith(("graphindex", "graph_")) for name in self.tool_manager.list_tools())

    @property
    def llmwiki_toolkit(self) -> Any:
        """The bot's ``LLMWikiToolkit`` instance, or ``None``.

        Populated by :meth:`_initialize_tools` when an LLMWikiToolkit is
        wired into the bot.  Provides access to the full wiki lifecycle API
        (ingest, query, lint, bookkeeping) from REST handlers and other code.
        """
        return getattr(self, "_llmwiki_toolkit", None)

    @property
    def has_llmwiki_tools(self) -> bool:
        """Whether this bot has LLM Wiki tools incorporated.

        ``True`` when an ``LLMWikiToolkit`` instance was captured during tool
        wiring, or when any registered tool is namespaced under the
        ``wiki_`` prefix.
        """
        if getattr(self, "_llmwiki_toolkit", None) is not None:
            return True
        return any(name.startswith("wiki_") for name in self.tool_manager.list_tools())

    @property
    def has_knowledge_index(self) -> bool:
        """Whether the bot exposes any knowledge index (Page or Graph)."""
        return self.has_pageindex_tools or self.has_graphindex_tools

    @staticmethod
    def _resolve_spec_class(slug: str) -> type | None:
        """Resolve a toolkit slug through the shared ToolkitResolver (FEAT-622 M2)."""
        return get_toolkit_resolver().resolve(slug)

    def bind_tooling_policy(
        self, policy: "TenantToolingPolicy | None", subject: "ToolingSubject", *, owner: str | None = None
    ) -> None:
        """Bind the build-time tenant tooling policy for the next ``configure()`` (FEAT-622, RC-9).

        Raises:
            RuntimeError: tooling was already applied; a late binding would police nothing.
        """
        if getattr(self, "_tooling_applied", False):
            raise RuntimeError("bind_tooling_policy() called after tooling specs were applied")
        self._tooling_policy = policy
        self._tooling_subject = subject
        self._tooling_owner = owner

    def _resolve_tooling_binding(
        self,
        tooling_policy: "TenantToolingPolicy | None",
        tooling_subject: "ToolingSubject | None",
    ) -> "tuple[TenantToolingPolicy | None, ToolingSubject | None]":
        """Explicit kwargs win over the bound values; a tenant subject without policy gets ``deny_all()``."""
        policy = tooling_policy if tooling_policy is not None else getattr(self, "_tooling_policy", None)
        subject = tooling_subject if tooling_subject is not None else getattr(self, "_tooling_subject", None)
        if subject is None:
            return None, None
        if subject.tenant is None and (policy is None or not policy.apply_to_global):
            return None, subject
        if policy is None and subject.tenant is not None:
            policy = TenantToolingPolicy.deny_all()
        return policy, subject

    async def apply_tooling_specs(
        self,
        *,
        tooling_policy: "TenantToolingPolicy | None" = None,
        tooling_subject: "ToolingSubject | None" = None,
        tooling_owner: str | None = None,
    ) -> list[str]:
        """Hydrate and register pending toolkit / MCP specs once (FEAT-593). Never raises.

        The first caller installs the initialization task before yielding. Concurrent
        callers shield and join that task, so cancelling a waiter never cancels or
        restarts discovery and registration. Calls made after settlement are no-ops.
        """
        task = getattr(self, "_tooling_initialization_task", None)
        if task is not None:
            if task.done():
                return []
            return await asyncio.shield(task)

        policy, subject = self._resolve_tooling_binding(tooling_policy, tooling_subject)
        owner = tooling_owner if tooling_owner is not None else getattr(self, "_tooling_owner", None)
        self._tooling_applied = True
        task = asyncio.create_task(self._apply_tooling_specs_once(policy, subject, owner))
        self._tooling_initialization_task = task
        return await asyncio.shield(task)

    async def _apply_tooling_specs_once(
        self,
        policy: "TenantToolingPolicy | None",
        subject: "ToolingSubject | None",
        owner: str | None,
    ) -> list[str]:
        """Own file discovery, revision calculation and registration for one build."""
        await self._merge_agent_datasets_file()
        toolkits: list[ToolkitSpec] = list(getattr(self, "_pending_toolkit_specs", None) or [])
        mcp_specs: list[AgentMCPServerSpec] = list(getattr(self, "_pending_mcp_specs", None) or [])
        self._tooling_revision = tooling_revision(toolkits, mcp_specs)

        registered: list[str] = []
        for spec in toolkits:
            file_state = getattr(self, "_agent_datasets_file_state", None)
            is_file_spec = file_state is not None and file_state["effective_spec"] is spec
            try:
                registered.extend(await self._register_toolkit_spec(spec, policy, subject, owner))
                if is_file_spec:
                    self._agent_datasets_contributed = True
            except ToolParamRefused as exc:  # the host hook refused the params: the toolkit is NOT built (fail closed)
                if is_file_spec:
                    registered.extend(await self._reject_file_and_apply_inline(file_state, policy, subject, owner))
                else:
                    self._record_tooling_failure(
                        spec.slug, f"params refused by the host hook: {', '.join(exc.params) or '-'}"
                    )
                    self.logger.error(
                        "Toolkit spec '%s' refused by the host param hook (params: %s); the toolkit is not registered",
                        exc.item or spec.slug,
                        ", ".join(exc.params) or "-",
                    )
            except TenantToolingRefused as exc:
                if is_file_spec:
                    registered.extend(await self._reject_file_and_apply_inline(file_state, policy, subject, owner))
                else:
                    self._record_tooling_failure(spec.slug, f"refused by tenant policy: {exc.reason}")
                    self.logger.error("Tooling spec '%s' refused by tenant policy: %s", exc.item, exc.reason)
            except Exception as exc:  # noqa: BLE001 — a bad spec must never fail the agent boot
                if is_file_spec:
                    registered.extend(await self._reject_file_and_apply_inline(file_state, policy, subject, owner))
                else:
                    self._record_tooling_failure(spec.slug, f"{type(exc).__name__}: {exc}")
                    self.logger.error(
                        "Toolkit spec '%s' could not be applied and is NOT registered: %s", spec.slug, exc
                    )

        for mspec in mcp_specs:
            try:
                registered.extend(await self._register_mcp_spec(mspec, policy, subject, owner))
            except TenantToolingRefused as exc:
                self.logger.error("Tooling spec '%s' refused by tenant policy: %s", exc.item, exc.reason)
            except Exception as exc:  # noqa: BLE001 — a bad spec must never fail the agent boot
                self.logger.warning("MCP server spec '%s' skipped: %s", mspec.name, type(exc).__name__)

        if registered and hasattr(self, "enable_tools"):
            self.enable_tools = True
        return registered

    async def _reject_file_and_apply_inline(
        self,
        file_state: dict[str, Any],
        policy: "TenantToolingPolicy | None",
        subject: "ToolingSubject | None",
        owner: str | None,
    ) -> list[str]:
        """Reject staged file state safely, then preserve the original inline path."""
        self._record_agent_datasets_failure(_DATASET_FILE_REGISTRATION_ERROR)
        self.logger.error("datasets.yaml configuration could not be applied (%s)", "registration refused")
        self._agent_datasets_contributed = False
        original_toolkits = file_state["original_toolkits"]
        mcp_specs = list(getattr(self, "_pending_mcp_specs", None) or [])
        self._tooling_revision = tooling_revision(original_toolkits, mcp_specs)
        original_spec = file_state["original_spec"]
        if original_spec is None:
            return []
        try:
            return await self._register_toolkit_spec(original_spec, policy, subject, owner)
        except ToolParamRefused as exc:
            self._record_tooling_failure(
                original_spec.slug, f"params refused by the host hook: {', '.join(exc.params) or '-'}"
            )
        except TenantToolingRefused as exc:
            self._record_tooling_failure(original_spec.slug, f"refused by tenant policy: {exc.reason}")
        except Exception as exc:  # noqa: BLE001 - inline fallback retains the established failure contract
            self._record_tooling_failure(original_spec.slug, f"{type(exc).__name__}: {exc}")
        return []

    def _record_agent_datasets_failure(self, error: str) -> None:
        """Record at most one sanitized file rejection for this build."""
        if any(failure.get("slug") == _DATASETS_FILE_FAILURE for failure in self.tooling_failures):
            return
        self._record_tooling_failure(_DATASETS_FILE_FAILURE, error)

    def _live_dataset_manager(self) -> DatasetManager | None:
        """Return the unique live manager from the bot reference and published tools."""
        owners: dict[int, DatasetManager] = {}
        direct = getattr(self, "_dataset_manager", None)
        if isinstance(direct, DatasetManager):
            owners[id(direct)] = direct
        for tool in self.tool_manager.get_tools():
            owner = get_toolkit_owner(tool)
            if isinstance(owner, DatasetManager):
                owners[id(owner)] = owner
        if len(owners) > 1:
            raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)
        return next(iter(owners.values()), None)

    async def _merge_agent_datasets_file(self) -> None:
        """Stage a validated file merge before publishing or mutating live state.

        Discovery runs off the event loop. Compatibility with current owners and
        live dataset/context precedence is resolved here, while hydrated settings,
        host-hook output, catalog rules and admin-tool state are rechecked during
        registration before the reused manager is changed.
        """
        configured_dir = getattr(self, "_agent_datasets_dir", None)
        assets_dir = configured_dir if configured_dir is not None else getattr(self, "assets_dir", None)
        if assets_dir is None:
            return
        try:
            file_config = await asyncio.to_thread(load_agent_datasets_file, Path(assets_dir))
            if file_config is None:
                return
            live_manager = self._live_dataset_manager()
        except AgentDatasetsFileError as exc:
            self._record_agent_datasets_failure(str(exc))
            self.logger.warning("datasets.yaml rejected: %s", str(exc))
            return
        except _AgentDatasetsFileRejected:
            self._record_agent_datasets_failure(_DATASET_FILE_INCOMPATIBLE_ERROR)
            self.logger.warning("datasets.yaml rejected: incompatible active dataset managers")
            return

        original_toolkits: list[ToolkitSpec] = list(getattr(self, "_pending_toolkit_specs", None) or [])
        dataset_indexes = [
            index for index, spec in enumerate(original_toolkits) if spec.slug.lower() == "dataset_manager"
        ]
        original_spec = original_toolkits[dataset_indexes[0]] if dataset_indexes else None
        inline_params = dict(original_spec.params) if original_spec is not None else {}
        inline_names = {
            item.get("name")
            for item in inline_params.get("datasources", [])
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        }
        live_names = set(getattr(live_manager, "_datasets", {})) if live_manager is not None else set()
        live_contexts = dict(getattr(live_manager, "contexts", {})) if live_manager is not None else {}
        file_dump = file_config.model_dump(exclude_unset=True, mode="python")
        file_sources = [source for source in file_config.datasources if source.name not in live_names]
        file_contexts = {
            name: sources
            for name, sources in file_config.contexts.items()
            if name not in live_contexts and name not in (inline_params.get("contexts") or {})
        }
        staged_config = file_config.model_copy(update={"datasources": file_sources, "contexts": file_contexts})
        effective_spec, shadowed = merge_agent_datasets(original_spec, staged_config)
        contributed_source_names = {source.name for source in file_sources if source.name not in inline_names}
        scalar_keys = {key for key in _DATASET_SCALAR_PARAMS if key in file_dump and key not in inline_params}
        catalog_contributed = "data_catalog" in file_dump and "data_catalog" not in inline_params
        catalog_effective = catalog_contributed and (
            file_dump.get("data_catalog") is not None
            or (live_manager is not None and live_manager.data_catalog is not None)
        )
        has_contribution = bool(contributed_source_names or file_contexts or scalar_keys or catalog_effective)
        for name in sorted(set(shadowed)):
            self.logger.info("datasets.yaml datasource %r is shadowed", self._safe_datasource_identifier(name))
        live_shadowed = sorted(source.name for source in file_config.datasources if source.name in live_names)
        for name in live_shadowed:
            self.logger.info("datasets.yaml datasource %r is shadowed", self._safe_datasource_identifier(name))
        if not has_contribution:
            return
        if effective_spec is original_spec:
            self._record_agent_datasets_failure(_DATASET_FILE_INCOMPATIBLE_ERROR)
            self.logger.warning("datasets.yaml rejected: incompatible merged configuration")
            return

        effective_toolkits = list(original_toolkits)
        if dataset_indexes:
            effective_toolkits[dataset_indexes[0]] = effective_spec
        else:
            effective_toolkits.append(effective_spec)
        self._pending_toolkit_specs = effective_toolkits
        self._agent_datasets_file_state = {
            "effective_spec": effective_spec,
            "original_spec": original_spec,
            "original_toolkits": original_toolkits,
            "live_manager": live_manager,
            "scalar_keys": scalar_keys,
            "catalog_contributed": catalog_contributed,
            "inline_contexts": dict(inline_params.get("contexts") or {}),
            "file_contexts": file_contexts,
        }

    @property
    def tooling_failures(self) -> list[dict[str, str]]:
        """``[{"slug", "error"}]`` of the toolkit/tool specs the last build could not apply (never silently skipped)."""
        return list(getattr(self, "_tooling_failures", None) or [])

    def _record_tooling_failure(self, slug: str, error: str) -> None:
        if getattr(self, "_tooling_failures", None) is None:
            self._tooling_failures = []
        self._tooling_failures.append({"slug": slug, "error": error})

    def _strip_server_params(self, cls: type, slug: str, params: dict[str, Any]) -> dict[str, Any]:
        """Drop every stored key the class declares server-managed (stripped on load, with a warning)."""
        declared = getattr(cls, "server_managed_params", None) or {}
        stripped = sorted(set(params) & set(declared))
        if stripped:
            self.logger.warning("Toolkit spec '%s': stripped server-managed params: %s", slug, stripped)
        return {name: value for name, value in params.items() if name not in declared}

    def _fill_server_params(self, cls: type) -> dict[str, Any]:
        """Constructor params the server fills at build: ``source="app"`` from ``self.app`` (``"server"``: bespoke)."""
        declared = getattr(cls, "server_managed_params", None) or {}
        app = getattr(self, "app", None)
        filled: dict[str, Any] = {}
        for name in constructor_server_params(cls):
            param = declared[name]
            if param.source == "app" and app is not None and app.get(param.key) is not None:
                filled[name] = app[param.key]
        return filled

    def _filter_ctor_params(self, slug: str, init: Any, params: dict[str, Any]) -> dict[str, Any]:
        """Keep only constructor parameters ``init`` accepts, warning about the dropped ones."""
        signature = inspect.signature(init).parameters
        accepted = {
            name
            for name, parameter in signature.items()
            if name != "self" and parameter.kind is not inspect.Parameter.VAR_KEYWORD
        }
        dropped = sorted(set(params) - accepted)
        if dropped:
            self.logger.warning("Toolkit spec '%s': dropped unknown constructor params: %s", slug, dropped)
        return {name: value for name, value in params.items() if name in accepted}

    async def _register_toolkit_spec(
        self,
        spec: ToolkitSpec,
        policy: "TenantToolingPolicy | None",
        subject: "ToolingSubject | None",
        owner: str | None,
    ) -> list[str]:
        """Policy pre-check (before any vault read), hydrate, construct and register one toolkit spec."""
        if policy is not None:
            policy.precheck_toolkit(spec, subject=subject, owner=owner)
        cls = self._resolve_spec_class(spec.slug)
        if cls is None:
            self._record_tooling_failure(spec.slug, "unknown slug")
            self.logger.warning("Toolkit spec '%s': unknown slug, skipped", spec.slug)
            return []
        params = self._strip_server_params(cls, spec.slug, await hydrate_params(spec))
        if spec.slug.lower() == "dataset_manager":
            return await self._register_dataset_manager(spec, params)
        filtered = self._filter_ctor_params(spec.slug, cls.__init__, params)
        # PA-9: the host parameter hook (a no-op without one) sees the final params, a refusal fails this spec closed
        instance = self.tool_manager.build_toolkit(cls, spec.slug, {**filtered, **self._fill_server_params(cls)})
        if isinstance(instance, AbstractTool):  # a standalone tool is registered as a tool, not as a toolkit
            self.tool_manager.register_tool(instance)
            return [instance.name]
        tools = self.tool_manager.register_toolkit(instance)
        self._capture_knowledge_toolkit(instance)
        return [tool.name for tool in tools]

    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:
        """Build (or reuse) the bot's DatasetManager, replay datasources and attach contexts."""
        registered: list[str] = []
        datasources = params.pop("datasources", [])
        has_contexts = "contexts" in params
        contexts = params.pop("contexts", None) or {}
        file_state = getattr(self, "_agent_datasets_file_state", None)
        is_file_spec = file_state is not None and file_state["effective_spec"] is spec
        existing = file_state["live_manager"] if is_file_spec else getattr(self, "_dataset_manager", None)
        reused = isinstance(existing, DatasetManager)
        # FEAT-1049: partition semantic requirements from physical descriptors before any
        # manager state changes. The physical adapter cannot validate a semantic alias, so
        # the full projected list (file merge already applied) is validated once here —
        # duplicate aliases and incompatible contexts never reach replay or the manager.
        try:
            semantic_requests, physical_datasources = self._partition_semantic_datasources(datasources)
        except ValueError as exc:
            self._record_tooling_failure(spec.slug, str(exc))
            return registered
        if semantic_requests and has_contexts:
            self._record_tooling_failure(
                spec.slug, "invalid_semantic_requirement: contexts cannot be combined with semantic datasources"
            )
            return registered
        if reused:
            dataset_manager = existing
            if is_file_spec:
                final_params, final_contexts, final_catalog = self._validate_reused_dataset_manager(
                    spec, dataset_manager, params, contexts if has_contexts else None, file_state
                )
                for key in file_state["scalar_keys"]:
                    setattr(dataset_manager, "_usage_rules" if key == "usage_rules" else key, final_params[key])
                if has_contexts:
                    dataset_manager.contexts = final_contexts
                if file_state["catalog_contributed"]:
                    dataset_manager.data_catalog = final_catalog
                self._dataset_manager = dataset_manager
        else:
            constructor_params = {**params, **({"contexts": contexts} if has_contexts else {})}
            filtered = self._filter_ctor_params(spec.slug, DatasetManager.__init__, constructor_params)
            dataset_manager = self.tool_manager.build_toolkit(DatasetManager, spec.slug, filtered)
            tools = self.tool_manager.register_toolkit(dataset_manager)
            self._capture_knowledge_toolkit(dataset_manager)
            self._dataset_manager = dataset_manager
            registered.extend(tool.name for tool in tools)
        if has_contexts and (not is_file_spec or not reused):
            dataset_manager.contexts = dict(contexts)  # FEAT-949: activated per user session, not replayed here
        if semantic_requests:
            # Requirements transfer through manager-owned state on both construction and
            # reuse. Aliases are reserved even without a catalog, so no later registration
            # can take them; activation needs one, and binding happens per caller on the
            # private session manager. No data is fetched at setup.
            physical_names = {name for _identifier, name in self._requested_datasources(physical_datasources) if name}
            try:
                dataset_manager._reserve_semantic_datasets(
                    [requirement for _location, requirement in semantic_requests], configured_names=physical_names
                )
            except ValueError as exc:
                self._record_tooling_failure(spec.slug, str(exc))
            if dataset_manager.data_catalog is None:
                for location, _requirement in semantic_requests:
                    self._record_tooling_failure(
                        f"dataset_manager:{location}", "invalid_semantic_requirement: missing effective data catalog"
                    )
        replayed = await dataset_manager.replay_datasources(physical_datasources)
        replayed_names = set(replayed)
        for identifier, name in self._requested_datasources(physical_datasources):
            if name not in replayed_names:
                self._record_tooling_failure(f"dataset_manager:{identifier}", "datasource not registered")
        return registered

    @staticmethod
    def _partition_semantic_datasources(
        datasources: list[Any],
    ) -> tuple[list[tuple[str, SemanticRequirement]], list[Any]]:
        """Split validated semantic requirements from ordinary physical descriptors.

        Only a ``SemanticRequirement`` model or a dict with ``kind == "semantic"`` is a
        requirement; everything else keeps the established physical replay path. The
        partition is order-independent: file and inline inputs are validated together
        before any of them reaches the physical adapter.

        Args:
            datasources: Merged file/inline datasource descriptors.

        Returns:
            ``(semantic, physical)`` where ``semantic`` holds ``(safe location,
            requirement)`` pairs and ``physical`` holds the remaining descriptors.
        """
        semantic: list[tuple[str, SemanticRequirement]] = []
        physical: list[Any] = []
        adapter = TypeAdapter(SemanticRequirement)
        for index, raw in enumerate(datasources):
            is_requirement = isinstance(raw, SemanticRequirement)
            if not is_requirement and (not isinstance(raw, dict) or raw.get("kind") != "semantic"):
                physical.append(raw)
                continue
            location = f"datasources.{index}"
            try:
                requirement = raw if is_requirement else adapter.validate_python(raw)
            except ValidationError:
                # Only the index is exposed; never raw values or hidden names.
                raise ValueError(f"invalid_semantic_requirement: {location}") from None
            semantic.append((location, requirement))
        seen: dict[str, str] = {}
        for location, requirement in semantic:
            first = seen.setdefault(requirement.name, location)
            if first != location:
                raise ValueError(f"invalid_semantic_requirement: {location} duplicates a semantic alias")
        return semantic, physical

    def _validate_reused_dataset_manager(
        self,
        spec: ToolkitSpec,
        dataset_manager: DatasetManager,
        params: dict[str, Any],
        contexts: dict[str, Any] | None,
        file_state: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], DataCatalog | None]:
        """Validate effective file settings before changing a reused manager."""
        constructor_params = {**params, **({"contexts": contexts} if contexts is not None else {})}
        filtered = self._filter_ctor_params(spec.slug, DatasetManager.__init__, constructor_params)
        final_params, excluded = self.tool_manager.hooked_toolkit_params(spec.slug, filtered)
        current_excluded = set(getattr(dataset_manager, "exclude_tools", ()) or ())
        if set(excluded) - current_excluded:
            raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)

        for key in _DATASET_SCALAR_PARAMS:
            if key not in final_params or key in file_state["scalar_keys"]:
                continue
            attribute = "_usage_rules" if key == "usage_rules" else key
            if final_params[key] != filtered.get(key) and getattr(dataset_manager, attribute) != final_params[key]:
                raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)
        if (
            "expose_admin_tools" in final_params
            and final_params["expose_admin_tools"] != filtered.get("expose_admin_tools")
            and dataset_manager.expose_admin_tools != final_params["expose_admin_tools"]
        ):
            raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)
        if final_params.get("contexts") != filtered.get("contexts"):
            raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)

        inline_contexts = file_state["inline_contexts"]
        file_contexts = file_state["file_contexts"]
        final_contexts = {**file_contexts, **dict(dataset_manager.contexts), **inline_contexts}
        installed_catalog = dataset_manager.data_catalog
        requested_catalog = final_params.get("data_catalog")
        if file_state["catalog_contributed"]:
            if installed_catalog is not None:
                raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)
            final_catalog = DataCatalog.from_config(requested_catalog)
        else:
            if requested_catalog != filtered.get("data_catalog"):
                raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)
            final_catalog = installed_catalog
        effective_admin = final_params.get("expose_admin_tools", dataset_manager.expose_admin_tools)
        if final_catalog is not None and (final_contexts or effective_admin):
            raise _AgentDatasetsFileRejected(_DATASET_FILE_INCOMPATIBLE_ERROR)
        return final_params, final_contexts, final_catalog

    @staticmethod
    def _safe_datasource_identifier(name: str) -> str:
        """Escape a validated datasource identifier as single-line text."""
        return name.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")

    @classmethod
    def _requested_datasources(cls, datasources: list[Any]) -> list[tuple[str, str | None]]:
        """Return safe failure identifiers and validated names for replay comparison.

        Semantic requirements are partitioned before physical replay, so they never
        appear here; any that slip through are skipped rather than reported as a
        spurious physical replay failure.
        """
        adapter = TypeAdapter(DatasourceSpec)
        requested: list[tuple[str, str | None]] = []
        for index, raw in enumerate(datasources):
            if isinstance(raw, SemanticRequirement) or (isinstance(raw, dict) and raw.get("kind") == "semantic"):
                continue
            try:
                descriptor = adapter.validate_python(raw)
            except ValidationError:
                requested.append((f"datasources.{index}", None))
                continue
            name = cls._safe_datasource_identifier(descriptor.name)
            requested.append((name, descriptor.name))
        return requested

    async def _register_mcp_spec(
        self,
        mspec: AgentMCPServerSpec,
        policy: "TenantToolingPolicy | None",
        subject: "ToolingSubject | None",
        owner: str | None,
    ) -> list[str]:
        """Pre-check, hydrate, re-check the final kwargs, connect one MCP server spec."""
        if policy is not None:
            policy.precheck_mcp(mspec, subject=subject, owner=owner)
        kwargs = await hydrate_mcp(mspec)
        if policy is not None:
            kwargs = policy.resolve_mcp(kwargs, subject=subject)
        config = MCPServerConfig(**kwargs)
        if hasattr(self, "add_mcp_server"):
            return list(await self.add_mcp_server(config))
        return []

    def _capture_knowledge_toolkit(self, toolkit: Any) -> None:
        """Capture PageIndex / GraphIndex / LLMWiki toolkit instances on the bot.

        The ``ToolManager`` only retains a toolkit's *tools*, not the toolkit
        itself. The REST knowledge handler needs the live toolkit to manage an
        agent's documents (import / search / delete), so we stash the instance
        and let ``has_pageindex_tools`` / ``has_graphindex_tools`` /
        ``has_llmwiki_tools`` report it.

        Detection is by class name to avoid importing ``parrot_tools`` /
        ``parrot.knowledge`` here (prevents a circular import and keeps the
        satellite packages optional).
        """
        cls_name = type(toolkit).__name__
        if cls_name == "PageIndexToolkit" and getattr(self, "_pageindex_toolkit", None) is None:
            self._pageindex_toolkit = toolkit
        elif cls_name == "GraphIndexToolkit" and getattr(self, "_graphindex_toolkit", None) is None:
            self._graphindex_toolkit = toolkit
        elif cls_name == "LLMWikiToolkit" and getattr(self, "_llmwiki_toolkit", None) is None:
            self._llmwiki_toolkit = toolkit

    def tool_clients(self) -> List[AbstractClient]:
        """Return the LLM clients that run this bot's tools.

        :meth:`sync_tools` points each of them at the bot's ``tool_manager``. A request that binds its own
        manager context-locally (``local_attributes``) binds every one of them, so none keeps serving the
        shared tool set inside that request. Mixins that add clients extend this list.

        Returns:
            The bot's main client, or an empty list before one is configured.
        """
        llm = getattr(self, "_llm", None)
        return [llm] if llm is not None else []

    def sync_tools(self, llm: AbstractClient = None) -> None:
        """Assign Bot's ToolManager as a reference to the LLM clients' ToolManager.

        Instead of copying tools via sync(), we share the same ToolManager instance
        so that changes to tools are immediately reflected in both places.
        This allows users to swap the tool_manager at runtime for session-specific toolsets.

        Args:
            llm: The one client to point at the bot's ToolManager; by default every client of
                :meth:`tool_clients`.
        """
        for client in [llm] if llm else self.tool_clients():
            try:
                # Assign by reference instead of syncing
                client.tool_manager = self.tool_manager
                client.enable_tools = True
            except Exception as e:
                self.logger.error(f"Error assigning tool_manager to LLM: {e}")

    def _use_tools(
        self,
        question: str,
    ) -> bool:
        """Determine if tools should be enabled for this conversation."""
        if not self.enable_tools:
            return False

        # Check if tools are enabled and available via LLM client
        if not self.enable_tools or not self.has_tools():
            return False

        # For agentic mode, always use tools if available
        if self.operation_mode == "agentic":
            return True

        # For conversational mode, never use tools
        if self.operation_mode == "conversational":
            return False

        # For adaptive mode, use heuristics
        if self.operation_mode == "adaptive":
            if self.has_tools():
                return True
            # Simple heuristics based on question content
            conversational_indicators = [
                "how are you",
                "what's up",
                "thanks",
                "thank you",
                "hello",
                "hi",
                "hey",
                "bye",
                "goodbye",
                "good morning",
                "good evening",
                "good night",
            ]
            question_lower = question.lower()
            return not any(keyword in question_lower for keyword in conversational_indicators)

        return False

    def get_tools_summary(self) -> Dict[str, Any]:
        """Get a comprehensive summary of available tools and configuration."""
        tool_details = {}
        for tool_name in self.get_available_tools():
            tool = self.get_tool(tool_name)
            if tool:
                tool_details[tool_name] = {
                    "description": getattr(tool, "description", "No description"),
                    "category": getattr(tool, "category", "general"),
                    "type": type(tool).__name__,
                }

        return {
            "tools_enabled": self.enable_tools,
            "operation_mode": self.operation_mode,
            "tools_count": self.get_tools_count(),
            "available_tools": self.get_available_tools(),
            "tool_details": tool_details,
            "categories": self.list_tool_categories(),
            "has_tools": self.has_tools(),
            "is_agent_mode": self.is_agent_mode(),
            "is_conversational_mode": self.is_conversational_mode(),
            "effective_mode": self.get_operation_mode(),
            "tool_threshold": self.tool_threshold,
            "has_pageindex_tools": self.has_pageindex_tools,
            "has_graphindex_tools": self.has_graphindex_tools,
        }

    def validate_tools(self) -> Dict[str, Any]:
        """Validate all registered tools."""
        validation_results = {
            "valid_tools": [],
            "invalid_tools": [],
            "total_count": self.get_tools_count(),
            "validation_errors": [],
        }

        for tool_name in self.get_available_tools():
            try:
                tool = self.get_tool(tool_name)
                if tool and hasattr(tool, "validate"):
                    if tool.validate():
                        validation_results["valid_tools"].append(tool_name)
                    else:
                        validation_results["invalid_tools"].append(tool_name)
                else:
                    # Assume valid if no validation method
                    validation_results["valid_tools"].append(tool_name)
            except Exception as e:
                validation_results["invalid_tools"].append(tool_name)
                validation_results["validation_errors"].append(f"{tool_name}: {str(e)}")

        return validation_results

    def register_tool(
        self,
        tool: Union[ToolDefinition, AbstractTool] = None,
        name: str = None,
        description: str = None,
        input_schema: Dict[str, Any] = None,
        function: Callable = None,
    ) -> None:
        """Register a tool in the shared ToolManager.

        Since Bot and LLM share the same ToolManager reference (assigned during configure),
        we only need to register once. The tool will be immediately available to both.
        """
        self.tool_manager.register_tool(
            tool=tool, name=name, description=description, input_schema=input_schema, function=function
        )

    def configure_llm(self, llm: Union[str, Callable] = None, **kwargs) -> AbstractClient:
        """
        Configuration of LLM at runtime (during conversation/ask methods)
        """
        config = self._resolve_llm_config(llm, **kwargs)
        llm = self._create_llm_client(config)
        try:
            if self.tool_manager and hasattr(llm, "tool_manager"):
                self.sync_tools(llm)
        except Exception as e:
            self.logger.error(f"Error registering tools: {e}")
        return llm

    def llm_chain(self, llm: str = "vertexai", model: str = None, **kwargs) -> AbstractClient:
        """llm_chain.

        Args:
            llm (str): The language model to use.

        Returns:
            AbstractClient: The language model to use.

        """
        try:
            if cls := SUPPORTED_CLIENTS.get(llm.lower(), None):
                # FEAT-523 (TASK-2852): a provider registered via a real
                # `parrot.clients` entry point is stored as `ep.load`
                # itself — a zero-arg callable, not the class directly.
                # Resolve it the same way LLMFactory.create() does.
                if callable(cls) and not isinstance(cls, type):
                    cls = cls()
                return cls(model=model, **kwargs)
            raise ValueError(f"Unsupported LLM: {llm}")
        except Exception:
            raise
