"""
ToolInterface - Interface for tool management functionality.

This interface provides methods for initializing, managing, and using tools
in bot implementations.
"""

import inspect
from typing import List, Union, Dict, Any, Callable

from parrot.mcp import MCPServerConfig
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.tools.resolver import get_toolkit_resolver
from parrot.tools.server_params import constructor_server_params
from parrot.tools.spec import AgentMCPServerSpec, ToolkitSpec, hydrate_mcp, hydrate_params, tooling_revision
from parrot.tools.tooling_policy import TenantToolingPolicy, TenantToolingRefused, ToolingSubject, ToolParamRefused

from ..tools import AbstractTool
from ..tools.manager import ToolDefinition
from ..clients.base import AbstractClient
from ..clients.factory import SUPPORTED_CLIENTS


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
        """Hydrate and register pending toolkit / MCP specs once (FEAT-593). Never raises."""
        policy, subject = self._resolve_tooling_binding(tooling_policy, tooling_subject)
        owner = tooling_owner if tooling_owner is not None else getattr(self, "_tooling_owner", None)
        toolkits: list[ToolkitSpec] = list(getattr(self, "_pending_toolkit_specs", None) or [])
        mcp_specs: list[AgentMCPServerSpec] = list(getattr(self, "_pending_mcp_specs", None) or [])
        self._tooling_revision = tooling_revision(toolkits, mcp_specs)
        if getattr(self, "_tooling_applied", False):
            return []
        self._tooling_applied = True

        registered: list[str] = []
        for spec in toolkits:
            try:
                registered.extend(await self._register_toolkit_spec(spec, policy, subject, owner))
            except ToolParamRefused as exc:  # the host hook refused the params: the toolkit is NOT built (fail closed)
                self._record_tooling_failure(
                    spec.slug, f"params refused by the host hook: {', '.join(exc.params) or '-'}"
                )
                self.logger.error(
                    "Toolkit spec '%s' refused by the host param hook (params: %s); the toolkit is not registered",
                    exc.item or spec.slug,
                    ", ".join(exc.params) or "-",
                )
            except TenantToolingRefused as exc:
                self._record_tooling_failure(spec.slug, f"refused by tenant policy: {exc.reason}")
                self.logger.error("Tooling spec '%s' refused by tenant policy: %s", exc.item, exc.reason)
            except Exception as exc:  # noqa: BLE001 — a bad spec must never fail the agent boot
                self._record_tooling_failure(spec.slug, f"{type(exc).__name__}: {exc}")
                self.logger.error("Toolkit spec '%s' could not be applied and is NOT registered: %s", spec.slug, exc)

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
        existing = getattr(self, "_dataset_manager", None)
        if isinstance(existing, DatasetManager):
            dataset_manager = existing
        else:
            filtered = self._filter_ctor_params(spec.slug, DatasetManager.__init__, params)
            dataset_manager = self.tool_manager.build_toolkit(DatasetManager, spec.slug, filtered)
            tools = self.tool_manager.register_toolkit(dataset_manager)
            self._capture_knowledge_toolkit(dataset_manager)
            self._dataset_manager = dataset_manager
            registered.extend(tool.name for tool in tools)
        if has_contexts:
            dataset_manager.contexts = dict(contexts)  # FEAT-949: activated per user session, not replayed here
        await dataset_manager.replay_datasources(datasources)
        return registered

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
