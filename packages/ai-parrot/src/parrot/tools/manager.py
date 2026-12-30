from __future__ import annotations
from typing import Dict, List, Any, Mapping, Optional, Set, Union, Callable, TYPE_CHECKING
from collections.abc import Awaitable, Generator
import asyncio
from contextlib import AbstractContextManager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
import logging
import time
from enum import Enum
import aiohttp
import pandas as pd
from .ambient_context import AMBIENT_PERMISSION_CONTEXT, ambient_permission_context
from .abstract import (
    AbstractTool,
    ToolExecutionRoute,
    ToolOutputGuards,
    ToolResult,
    _run_tool_output_guardrails,
    tool_execution_route_scope,
    tool_output_guards_scope,
)
from .compression import CompressionStage, CompressorRegistry
from .compression import (
    codecs as _compression_codecs,  # noqa: F401
)  # noqa: F401 - import side effect: registers built-in codecs before CompressorRegistry.load()
from .compression.budget import BudgetRouter
from .compression.tee import CompressionTee
from .mcp_mixin import MCPToolManagerMixin
from ..a2a.models import RegisteredAgent, AgentCard
from ..auth.credentials import CredentialRequired
from ..auth.exceptions import AuthorizationRequired
from ..auth.pending import record_auth_requirement
from ..auth.retry_safety import current_turn_tracker
from ..core.exceptions import BudgetError
from ..memory.agent_memory.attribution import capture_tool_attempt
from .sources import record_tool_sources

if TYPE_CHECKING:
    from ..auth.permission import PermissionContext
    from ..auth.resolver import AbstractPermissionResolver
    from ..auth.grants import GrantGuard
    from ..auth.confirmation import ConfirmationGuard
    from .toolkit import AbstractToolkit


@dataclass(slots=True)
class ToolDefinition:
    """Data structure for tool definition."""

    """Defines a tool with its name, description, input schema, and function."""
    name: str
    description: str
    input_schema: Dict[str, Any]
    function: Callable
    routing_meta: Dict[str, Any] = field(default_factory=dict)
    required_permissions: Set[str] = field(default_factory=set)


class ToolNameCollisionError(ValueError):
    """Raised when two toolkits try to register the same tool name.

    Only raised for tools originating from toolkits that opted into
    namespacing via ``AbstractToolkit.tool_prefix``. Legacy (unprefixed)
    tools fall back to the previous warn-and-skip behaviour to avoid
    breaking untouched toolkits during the migration.
    """


@dataclass(slots=True)
class _TurnOutcome:
    """Share a refusal across nested dispatch scopes and child tasks of one turn."""

    denied: bool = False


@dataclass(slots=True)
class _DispatchBinding:
    """Mandatory identity and check of one protected turn (FEAT-1089).

    A task started inside the turn keeps a copy of the ContextVar, so leaving the
    turn flips ``active`` on the shared object: that task is then denied instead of
    running unprotected.
    """

    context: "PermissionContext"
    check: Callable[[str], Awaitable[None]]
    active: bool = True
    outcome: _TurnOutcome = field(default_factory=_TurnOutcome)

    async def authorize(self, tool_name: str, permission_context: Optional["PermissionContext"]) -> "PermissionContext":
        """Run the mandatory check and return the identity the dispatch must use.

        Args:
            tool_name: Effective name of the tool about to be dispatched.
            permission_context: Context the caller asked to run as, if any.

        Returns:
            The bound context, which replaces the caller's one.

        Raises:
            PermissionError: The turn already ended, or the caller's context names
                another user or tenant.
            Exception: Whatever ``check`` raises to deny the call.
        """
        if not self.active:
            self.outcome.denied = True
            raise PermissionError("Protected turn has ended; tool dispatch denied")
        if permission_context is not None and (
            permission_context.user_id != self.context.user_id or permission_context.tenant_id != self.context.tenant_id
        ):
            self.outcome.denied = True
            raise PermissionError("Permission context does not match the protected turn identity")
        try:
            await self.check(tool_name)
        except Exception:
            # Providers may consume the refusal and still return a partial or final answer.
            self.outcome.denied = True
            raise
        if not self.active:
            self.outcome.denied = True
            raise PermissionError("Protected turn has ended; tool dispatch denied")
        return self.context


_protected_dispatch: ContextVar[Optional[_DispatchBinding]] = ContextVar("parrot_protected_dispatch", default=None)


def protected_turn_denied() -> bool:
    """Return whether a tool was refused in this protected turn, including in a child task."""
    binding = _protected_dispatch.get()
    return binding is not None and binding.outcome.denied


@contextmanager
def _bound_dispatch(binding: _DispatchBinding) -> Generator[None, None, None]:
    """Bind ``binding`` for this task, then invalidate it and restore the previous one."""
    parent = _protected_dispatch.get()
    if (
        parent is not None
        and parent.active
        and (parent.context.user_id, parent.context.tenant_id) == (binding.context.user_id, binding.context.tenant_id)
    ):
        binding.outcome = parent.outcome
    token = _protected_dispatch.set(binding)
    try:
        yield
    finally:
        binding.active = False
        _protected_dispatch.reset(token)


def protected_dispatch(
    context: "PermissionContext", check: Callable[[str], Awaitable[None]]
) -> AbstractContextManager[None]:
    """Make a mandatory check apply to every ``ToolManager.execute_tool`` of this turn.

    Inside the block, each dispatch of any manager in this task (and in tasks it
    starts) runs as ``context`` and awaits ``check`` before its first effect. The
    previous binding is restored on exit, including on errors and cancellation.

    Args:
        context: Server-resolved identity of the turn.
        check: Receives the effective tool name and raises to deny the call.

    Returns:
        A synchronous context manager scoping the protection.
    """
    return _bound_dispatch(_DispatchBinding(context, check))


def get_toolkit_owner(tool: Any) -> Optional["AbstractToolkit"]:
    """Return the toolkit that owns ``tool``, or ``None``.

    A toolkit is reachable two ways: it is registered directly (``tool`` IS
    an ``AbstractToolkit``), or one of its methods is registered as a
    ``ToolkitTool`` whose ``bound_method.__self__`` is the owner. Anything
    else (plain ``AbstractTool``, ``ToolDefinition``, ``None``) has no owner.

    Args:
        tool: Any object a ``ToolManager`` iterable may yield.

    Returns:
        The owning ``AbstractToolkit`` instance, or ``None``.
    """
    from .toolkit import AbstractToolkit as _AbstractToolkit

    if isinstance(tool, _AbstractToolkit):
        return tool
    owner = getattr(getattr(tool, "bound_method", None), "__self__", None)
    return owner if isinstance(owner, _AbstractToolkit) else None


class ToolFormat(Enum):
    """Enum for different tool format requirements by LLM providers."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    GROQ = "groq"
    VERTEX = "vertex"
    GENERIC = "generic"
    BEDROCK = "bedrock"


class ToolSchemaAdapter:
    """
    Adapter class to convert tool schemas between different LLM provider formats.
    """

    @staticmethod
    def clean_schema_for_provider(schema: Dict[str, Any], provider: ToolFormat) -> Dict[str, Any]:
        """
        Clean and adapt tool schema for specific LLM provider requirements.

        Args:
            schema: Original tool schema
            provider: Target LLM provider format

        Returns:
            Cleaned schema compatible with the provider
        """
        cleaned_schema = schema.copy()

        # Remove internal metadata
        cleaned_schema.pop("_tool_instance", None)

        if provider in [ToolFormat.GOOGLE, ToolFormat.VERTEX]:
            # Google/Vertex AI specific cleaning
            return ToolSchemaAdapter._clean_for_google(cleaned_schema)
        elif provider == ToolFormat.GROQ:
            # Groq specific cleaning
            return ToolSchemaAdapter._clean_for_groq(cleaned_schema)
        elif provider in [ToolFormat.OPENAI, ToolFormat.ANTHROPIC]:
            # OpenAI/Anthropic specific cleaning
            return ToolSchemaAdapter._clean_for_openai(cleaned_schema)
        elif provider == ToolFormat.BEDROCK:
            # AWS Bedrock Converse API specific cleaning
            return ToolSchemaAdapter._clean_for_bedrock(cleaned_schema)
        else:
            # Generic cleaning
            return ToolSchemaAdapter._clean_generic(cleaned_schema)

    @staticmethod
    def _clean_for_google(schema: Dict[str, Any]) -> Dict[str, Any]:
        """Clean schema for Google/Vertex AI compatibility."""
        cleaned = schema.copy()

        # Remove additionalProperties recursively
        def remove_additional_properties(obj):
            if isinstance(obj, dict):
                # Remove additionalProperties
                obj.pop("additionalProperties", None)
                # Remove other unsupported properties
                obj.pop("title", None)  # Google doesn't use title in parameters

                # Recursively clean nested objects
                for _, value in obj.items():
                    remove_additional_properties(value)
            elif isinstance(obj, list):
                for item in obj:
                    remove_additional_properties(item)

        if "parameters" in cleaned:
            remove_additional_properties(cleaned["parameters"])

        return cleaned

    @staticmethod
    def _clean_for_groq(schema: Dict[str, Any]) -> Dict[str, Any]:
        """Clean schema for Groq compatibility."""
        cleaned = schema.copy()

        def remove_unsupported_constraints(obj):
            if isinstance(obj, dict):
                # Remove validation constraints that Groq doesn't support
                unsupported = [
                    "minimum",
                    "maximum",
                    "exclusiveMinimum",
                    "exclusiveMaximum",
                    "minLength",
                    "maxLength",
                    "pattern",
                    "format",
                    "minItems",
                    "maxItems",
                    "uniqueItems",
                    "minProperties",
                    "maxProperties",
                ]

                for constraint in unsupported:
                    obj.pop(constraint, None)

                # Set additionalProperties to false for objects
                if obj.get("type") == "object":
                    obj["additionalProperties"] = False

                # Recursively clean nested objects
                for _key, value in obj.items():
                    remove_unsupported_constraints(value)
            elif isinstance(obj, list):
                for item in obj:
                    remove_unsupported_constraints(item)

        if "parameters" in cleaned:
            remove_unsupported_constraints(cleaned["parameters"])

        return cleaned

    @staticmethod
    def _clean_for_openai(schema: Dict[str, Any]) -> Dict[str, Any]:
        """Clean schema for OpenAI/Anthropic compatibility."""
        cleaned = schema.copy()

        def ensure_openai_object(obj):
            if isinstance(obj, dict):
                if obj.get("type") == "object":
                    props = obj.get("properties", {}) or {}

                    # Ensure additionalProperties is set
                    if "additionalProperties" not in obj:
                        obj["additionalProperties"] = False

                    # 🔑 Ensure 'required' exists and includes ALL properties
                    prop_keys = list(props.keys())
                    if "required" not in obj:
                        obj["required"] = prop_keys
                    else:
                        required = obj.get("required") or []
                        missing = [k for k in prop_keys if k not in required]
                        obj["required"] = required + missing

                # Recurse into nested dicts/lists
                for _, value in obj.items():
                    ensure_openai_object(value)

            elif isinstance(obj, list):
                for item in obj:
                    ensure_openai_object(item)

        if "parameters" in cleaned:
            ensure_openai_object(cleaned["parameters"])

        return cleaned

    @staticmethod
    def _clean_generic(schema: Dict[str, Any]) -> Dict[str, Any]:
        """Generic schema cleaning."""
        cleaned = schema.copy()

        # Remove internal metadata and ensure basic structure
        cleaned.pop("_tool_instance", None)

        # Ensure required fields exist
        if "parameters" not in cleaned:
            cleaned["parameters"] = {"type": "object", "properties": {}, "required": []}

        return cleaned

    @staticmethod
    def _clean_for_bedrock(schema: Dict[str, Any]) -> Dict[str, Any]:
        """Adapt tool schema to the AWS Bedrock Converse API envelope.

        Bedrock Converse expects tools wrapped as:
        ``{"toolSpec": {"name", "description", "inputSchema": {"json": {...}}}}``
        while ai-parrot tools produce the generic
        ``{"name", "description", "parameters": {...}}`` shape.
        """
        cleaned = schema.copy()
        cleaned.pop("_tool_instance", None)
        parameters = cleaned.pop("parameters", cleaned.pop("input_schema", {}))
        return {
            "toolSpec": {
                "name": cleaned["name"],
                "description": cleaned.get("description", ""),
                "inputSchema": {"json": parameters},
            }
        }


#: Tool names that are internal machinery, never surfaced by relevance
#: search (`rank_tools`/`search_tools`): `search_tools` itself, and
#: FEAT-525's `read_omitted_content` recovery tool. Both are registered
#: like any other tool (`register_tool(function=...)`) and remain fully
#: callable and present in `get_tool_schemas()`/`list_tools()` — only the
#: search ranking hides them.
_INTERNAL_TOOL_NAMES: frozenset[str] = frozenset({"search_tools", "read_omitted_content"})


class _Observation:
    """Per-dispatch marker: did a tool body actually run? (FEAT-538)

    Deliberately a local object passed down a single call, never manager
    state. Two concurrent dispatches on one manager — or on a clone that
    shares tool instances — must not be able to see each other's
    observation, and instance state would let exactly that happen.
    """

    __slots__ = ("executed",)

    def __init__(self) -> None:
        """Start with no body having run."""
        self.executed = False


class ToolManager(MCPToolManagerMixin):
    """
    Unified tool manager for handling tools across AbstractBot and AbstractClient.

    Capabilities:
    - Local tool registration and execution
    - MCP server management (via MCPToolManagerMixin)
    - Tool schema generation for LLM providers
    """

    def __init__(
        self,
        logger: Optional[logging.Logger] = None,
        debug: bool = False,
        include_search_tool: bool = False,
        resolver: Optional["AbstractPermissionResolver"] = None,
        execution_policy: Optional[Any] = None,
    ):
        """
        Initialize tool manager.

        Args:
            logger: Logger instance
            debug: Enable debug logging
            include_search_tool: Whether to include the 'search_tools' meta-tool.
                Set to False for agents that rely on RAG context rather than
                dynamic tool discovery. Default is True.
            resolver: Optional permission resolver for Layer 2 enforcement.
                If None, no permission enforcement is applied (backward compatible).
            execution_policy: Optional
                :class:`~parrot.tools.executors.ExecutionPolicy` (or a dict
                coercible to one) that routes matching tools/toolkits to
                remote executors at registration time. Tools constructed
                with an explicit ``executor=`` are never overridden.
        """
        self._shared: Dict[str, Any] = {"dataframes": {}}  # name -> (df, meta)
        #: Optional FEAT-538 invocation observer. ``None`` (the default)
        #: means dispatch behaves exactly as it did before task memory
        #: existed — the observer is opt-in and adds no cost when absent.
        #: Per-manager, so `clone()` starts unobserved and cannot inherit
        #: another manager's turn capture even though it shares tools.
        self._invocation_observer: Optional[Any] = None
        self._registered_agents: Dict[str, RegisteredAgent] = {}
        self._result_hooks: List[Callable[[str, Any, Dict[str, Any]], None]] = []
        self._registration_hooks: List[Callable[[Any], None]] = []
        self.logger = logger or logging.getLogger(self.__class__.__name__)
        self._debug: bool = debug
        self._tools: Dict[str, Union[ToolDefinition, AbstractTool]] = {}
        self._categories: Dict[str, List[str]] = {}
        # policy (tweak as required)
        self.auto_share_dataframes: bool = True
        self.auto_push_to_pandas: bool = True
        # Secret/PII redaction is opt-in per agent: the owning agent sets this
        # flag and execute_tool() stamps it onto tools before dispatch.
        self.enable_redaction: bool = False
        # FEAT-396 (TASK-2029, corrected post-review): the owning bot's
        # TOOL_OUTPUT `GuardrailPipeline` (`AbstractBot._guardrail_pipelines
        # [GuardrailStage.TOOL_OUTPUT]`), stamped here right after
        # `AbstractBot.__init__` builds it, then copied onto each tool the
        # same way `enable_redaction` is (tools have no bot back-reference
        # by design). ``None`` when this manager isn't owned by a
        # guardrails-aware bot (e.g. constructed standalone in tests) — the
        # FEAT-252 hook falls back to the pre-FEAT-396 default-policy
        # scrubber singleton in that case.
        self._tool_output_pipeline: Optional[Any] = None
        # FEAT-406 (TASK-2111): the owning bot's TOOL_CALL `GuardrailPipeline`
        # (`AbstractBot._guardrail_pipelines[GuardrailStage.TOOL_CALL]`),
        # stamped here right after `AbstractBot.__init__` builds it — mirrors
        # `_tool_output_pipeline` above. Runs BEFORE GrantGuard/ConfirmationGuard
        # in `execute_tool()` (a policy-doomed call should never interrupt a
        # human for confirmation or consume a grant). ``None`` when this
        # manager isn't owned by a guardrails-aware bot — that path is
        # unchanged (no TOOL_CALL evaluation).
        self._tool_call_pipeline: Optional[Any] = None
        self.pandas_tool_name: str = "python_pandas"
        self._wired_toolkits: set = set()  # Track auto-wired toolkit instances

        # FEAT-380: tool-result compression pipeline. Loaded once per
        # manager, at construction — a malformed TOML manifest or an
        # unknown codec name must fail loudly here, never silently at the
        # first tool call. `clone()` shares the registry by reference but
        # gives each session its own router (fresh circuit-breaker state).
        # `_compression_tee` starts unbound (no WorkingMemoryToolkit yet —
        # tools/toolkits are typically registered AFTER the manager); it is
        # (re)bound lazily in `execute_tool()` via `_bind_compression_tee()`
        # since a WorkingMemoryToolkit may be registered at any point after
        # construction.
        self._compression_registry: CompressorRegistry = CompressorRegistry.load()
        self._compression_router: BudgetRouter = BudgetRouter()
        self._compression_tee: CompressionTee = CompressionTee()
        self._compression_stage: CompressionStage = CompressionStage(
            registry=self._compression_registry,
            router=self._compression_router,
            tee=self._compression_tee,
        )

        # Permission resolver for Layer 2 enforcement (optional)
        self._resolver: Optional["AbstractPermissionResolver"] = resolver

        # FEAT-264: credential broker (optional).  When set, credentialed tools
        # are gated per-user at invocation time via AbstractTool.execute().
        self._broker: Optional[Any] = None

        # Grant guard for bounded approval windows (optional — FEAT-211)
        self._grant_guard: Optional["GrantGuard"] = None

        # Confirmation guard for per-call HITL review (optional — FEAT-235)
        self._confirmation_guard: Optional["ConfirmationGuard"] = None
        # PA-9: host toolkit-parameter hook bound to this manager, see parrot.tools.host_hooks
        self._toolkit_param_binding: Optional[tuple[Callable[..., Any], Any]] = None
        # Mapping (the aiohttp app) the server-managed ``source="app"`` constructor params are filled from.
        self._server_param_source: Optional[Any] = None

        # Execution policy: declarative tool → remote-executor routing.
        self._execution_policy = None
        # FEAT-933: only the manager that set the policy closes its executors (a clone shares it by reference)
        self._owns_execution_policy = False
        if execution_policy is not None:
            self.set_execution_policy(execution_policy)

        # Initialize MCP capabilities (from Mixin)
        self._init_mcp()

        # Self-register the search tool (can be disabled)
        if include_search_tool:
            self.register_tool(
                name="search_tools",
                description="Search for available tools by name or description. Use this to find tools that can help with your task.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The search query to match against tool names and descriptions",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Maximum number of results to return",
                            "default": 15,
                        },
                    },
                    "required": ["query"],
                },
                function=self.search_tools,
            )

    # ── Permission Resolver Methods ────────────────────────────────────────────

    @property
    def resolver(self) -> Optional["AbstractPermissionResolver"]:
        """Get the current permission resolver.

        Returns:
            The resolver instance, or None if no enforcement is configured.
        """
        return self._resolver

    def set_resolver(self, resolver: "AbstractPermissionResolver") -> None:
        """Set or swap the permission resolver at runtime.

        This allows changing the resolver after initialization, useful for:
        - Upgrading permissions after authentication
        - Switching resolvers for different contexts
        - Testing with different permission configurations

        Args:
            resolver: The new permission resolver to use.
        """
        self._resolver = resolver
        self.logger.debug("Permission resolver set: %s", resolver.__class__.__name__)

    # ── Execution Policy Methods ───────────────────────────────────────────────

    @property
    def execution_policy(self):
        """Return the active ExecutionPolicy, or None."""
        return self._execution_policy

    def set_execution_policy(self, policy: Any) -> None:
        """Set the execution policy; this manager owns it from now on.

        Every dispatch of a tool this policy matches resolves its route from it
        (:meth:`_execution_route_for`, FEAT-933). Already-registered tools get
        the registration-time fallback route that direct ``tool.execute()``
        calls, and dispatches through managers without a matching rule, use
        (:meth:`_apply_execution_policy`). :meth:`close_executors`
        closes the policy's executors only on the manager that set it.

        Args:
            policy: An :class:`~parrot.tools.executors.ExecutionPolicy`
                instance or a dict coercible to one (e.g.
                ``{"rules": {"python_repl": "docker"}}``).
        """
        from .executors.policy import ExecutionPolicy

        if isinstance(policy, dict):
            policy = ExecutionPolicy.model_validate(policy)
        if not isinstance(policy, ExecutionPolicy):
            raise TypeError(f"execution_policy must be an ExecutionPolicy or dict, " f"got {type(policy).__name__}")
        self._execution_policy = policy
        self._owns_execution_policy = True
        for tool in self._tools.values():
            self._apply_execution_policy(tool)
        self.logger.debug("Execution policy set with %d rule(s)", len(policy.rules))

    def _apply_execution_policy(self, tool: Any) -> None:
        """Store the policy's fallback route on *tool*, if a rule matches.

        The route (``ExecutionPolicy.apply_to_tool``) is used by a direct
        ``tool.execute()`` outside any ``ToolManager`` dispatch and by a dispatch
        through a manager whose policy has no rule for the tool; a manager whose
        policy matches resolves its own route per call
        (:meth:`_execution_route_for`, FEAT-933). Only :class:`AbstractTool`
        instances participate — plain
        ``ToolDefinition`` functions have no remote-execution seam.
        Failures are logged, never raised: a broken rule must not stop
        tool registration.
        """
        if self._execution_policy is None or not isinstance(tool, AbstractTool):
            return
        try:
            self._execution_policy.apply_to_tool(tool)
        except Exception as e:  # noqa: BLE001
            self.logger.error(
                "Error applying execution policy to tool %r: %s",
                getattr(tool, "name", tool),
                e,
            )

    def _resolve_execution_tool(
        self, tool_name: str, request_tools: Optional[Mapping[str, Any]] = None
    ) -> Optional[Any]:
        """Return the request-local tool first, then the persistent tool.

        Never mutates ``self._tools``. An empty or ``None`` overlay falls
        through to the persistent registry. Raises ``ValueError`` for an
        overlay key that is not its tool's name; :meth:`_execute_tool_impl`
        returns that as an error ``ToolResult``.
        """
        if request_tools:
            overlay = self._validate_request_tools(request_tools)
            tool = overlay.get(tool_name)
            if tool is not None:
                self._prepare_request_tool(tool)
                return tool
        return self._tools.get(tool_name)

    @staticmethod
    def _validate_request_tools(request_tools: Mapping[str, Any]) -> Dict[str, Any]:
        """Copy an overlay after validating each key matches its tool name."""
        for key, tool in request_tools.items():
            if getattr(tool, "name", None) != key:
                raise ValueError(f"request_tools key {key!r} does not match tool name {getattr(tool, 'name', None)!r}")
        return dict(request_tools)

    def _prepare_request_tool(self, tool: Any) -> None:
        """Apply registration-time policy to a request-only tool without registering it.

        ``enable_redaction`` and ``_tool_output_pipeline`` are not stamped here, nor anywhere at dispatch: for every
        ``AbstractTool`` it dispatches, request-only or persistent, :meth:`_execute_tool_impl` binds this manager's
        guards to that one call (:meth:`_output_guards_for`, FEAT-932).
        """
        if isinstance(tool, ToolDefinition):
            self._warn_if_inert_grant(tool)
        self._apply_execution_policy(tool)

    def _execution_route_for(self, tool: Any) -> Optional[ToolExecutionRoute]:
        """This manager's execution route for one dispatch of *tool* (FEAT-933).

        Resolved per call. When this manager's policy has a rule for *tool*, that
        rule decides where this call runs (``None`` — in-process — for a
        tenant-bound tool), whatever another manager's policy chose. Otherwise
        the call is fail-safe: it keeps the route registration gave the tool
        (``tool._policy_route``), so a manager without a policy or without a
        matching rule — a session manager built from a PATCH tool configuration,
        say — never moves a sandboxed tool in-process.

        Args:
            tool: The tool about to be dispatched.

        Returns:
            The route, or ``None`` (in-process). ``None`` for a non-``AbstractTool``
            and for a tool with a constructor ``executor=`` (``AbstractTool`` uses
            that one itself). A rule that raises is logged, never raised, and the
            registration fallback is used, as for a rule that failed at
            registration.
        """
        if not isinstance(tool, AbstractTool) or tool.executor is not None:
            return None
        policy = self._execution_policy
        if policy is not None:
            try:
                if policy.match(tool) is not None:
                    return policy.route_for(tool)
            except Exception as e:  # noqa: BLE001
                self.logger.error(
                    "Error resolving execution policy for tool %r: %s",
                    getattr(tool, "name", tool),
                    e,
                )
        return tool._policy_route

    async def close_executors(self) -> None:
        """Close every executor the execution policy instantiated.

        Called from the owning bot's shutdown path. Idempotent. A no-op on a
        :meth:`clone`: the policy is shared by reference and only the manager
        that set it (:meth:`set_execution_policy`) closes its executors (FEAT-933).
        """
        if self._execution_policy is not None and self._owns_execution_policy:
            await self._execution_policy.close()

    # ── Credential Broker Methods (FEAT-264) ─────────────────────────────────────

    @property
    def broker(self) -> Optional[Any]:
        """Return the credential broker, or None if none is configured."""
        return self._broker

    def set_broker(self, broker: Any) -> None:
        """Set the credential broker that gates credentialed tool calls.

        Args:
            broker: A :class:`~parrot.auth.broker.CredentialBroker` instance.
        """
        self._broker = broker
        self.logger.debug("Credential broker set: %s", broker.__class__.__name__)

    # ── Grant Guard Methods (FEAT-211) ─────────────────────────────────────────

    def set_grant_guard(self, guard: "GrantGuard") -> None:
        """Set the grant guard for tool-level bounded approval windows.

        When set, tools with ``routing_meta["requires_grant"] = True`` will
        require an active grant or HITL approval before execution. Tools
        without this flag are unaffected.

        This is an **additive** change: without a guard configured,
        ``execute_tool`` behaves identically to its current behaviour.

        Args:
            guard: The GrantGuard instance to use for authorization decisions.
        """
        self._grant_guard = guard
        self.logger.debug("Grant guard set: %s", guard.__class__.__name__)

    @property
    def grant_guard(self) -> Optional[GrantGuard]:
        """Return the current grant guard, or None if not configured.

        Returns:
            The GrantGuard instance, or None if no guard is configured.
        """
        return self._grant_guard

    # ── Confirmation Guard Methods (FEAT-235) ──────────────────────────────────

    def set_confirmation_guard(self, guard: "ConfirmationGuard") -> None:
        """Set the confirmation guard for per-call HITL tool-call review.

        When set, tools with ``routing_meta["requires_confirmation"] = True``
        will require human confirmation (approve / cancel / edit) before
        execution.  Tools without this flag are unaffected.

        The confirm check runs **after** the grant check (order: grant → confirm).
        This is purely additive: without a guard configured, ``execute_tool``
        behaves identically to today.

        Args:
            guard: The ConfirmationGuard instance to use for confirmation decisions.
        """
        self._confirmation_guard = guard
        self.logger.debug("Confirmation guard set: %s", guard.__class__.__name__)

    @property
    def confirmation_guard(self) -> Optional["ConfirmationGuard"]:
        """Return the current confirmation guard, or None if not configured.

        Returns:
            The ConfirmationGuard instance, or None if no guard is configured.
        """
        return self._confirmation_guard

    # ── Host toolkit-parameter hook (PA-9) ─────────────────────────────────────

    def set_toolkit_param_hook(self, hook: Optional[Callable[..., Any]], subject: Any = None) -> None:
        """Bind (or clear, with ``None``) the host hook every toolkit this manager constructs goes through.

        ``subject`` is the :class:`~parrot.tools.tooling_policy.ToolingSubject` handed to the hook; see
        :mod:`parrot.tools.host_hooks` for the hook contract.
        """
        self._toolkit_param_binding = None if hook is None else (hook, subject)

    def hooked_toolkit_params(
        self, slug: str, params: Dict[str, Any], *, phase: Optional[str] = None
    ) -> tuple[Dict[str, Any], tuple[str, ...]]:
        """``(final constructor params, forced exclude_tools)`` of ``slug`` after the host hook.

        Without a bound hook the params come back unchanged. Raises ``ToolParamRefused`` (a ``TenantToolingRefused``)
        when the hook refuses; ``phase`` overrides the bound subject's phase (e.g. ``attach`` for a live assignment).
        """
        if self._toolkit_param_binding is None:
            return dict(params), ()
        from .host_hooks import run_toolkit_param_hook, split_exclude_tools

        slug = self._canonical_slug(slug)  # the hook is keyed by the canonical slug, never the caller's spelling
        hook, subject = self._toolkit_param_binding
        if phase is not None and subject is not None:
            subject = subject.model_copy(update={"phase": phase})
        return split_exclude_tools(run_toolkit_param_hook(hook, slug, params, subject))

    def set_server_param_source(self, source: Optional[Any]) -> None:
        """Bind the mapping (the aiohttp app) every tool/toolkit this manager constructs gets its server-managed
        ``source="app"`` constructor params from (e.g. ``artifact_store``), whichever path builds it."""
        self._server_param_source = source

    def server_filled_params(self, cls: type) -> Dict[str, Any]:
        """Constructor values the server owns for ``cls``: ``source="app"`` params found in the bound source."""
        source = self._server_param_source
        declared = getattr(cls, "server_managed_params", None) or {}
        if source is None or not declared:
            return {}
        from .server_params import constructor_server_params

        return {
            name: source[declared[name].key]
            for name in constructor_server_params(cls)
            if declared[name].source == "app" and source.get(declared[name].key) is not None
        }

    def build_toolkit(self, cls: type, slug: str, params: Dict[str, Any], *, phase: Optional[str] = None) -> Any:
        """Construct ``cls(**params)`` for a toolkit OR a standalone tool: server-managed params filled, then the
        host hook (forced values applied, ``exclude_tools`` set on the instance). Identical to ``cls(**params)``
        when neither a hook nor a server-param source is bound."""
        from .host_hooks import apply_exclude_tools

        params = {**params, **self.server_filled_params(cls)}
        final, exclude = self.hooked_toolkit_params(slug, params, phase=phase)
        instance = cls(**final)
        apply_exclude_tools(instance, exclude)
        return instance

    @staticmethod
    def _canonical_slug(name: str) -> str:
        """The canonical (lower-case registry) slug of ``name``: a case variant or class-name alias is resolved
        (``RSS_Feed_Reader`` / ``RSSFeedReader`` → ``rss_feed_reader``); an unknown name is lower-cased."""
        try:
            from .resolver import get_toolkit_resolver

            return get_toolkit_resolver().canonical_slug(name) or name.lower()
        except Exception:  # pylint: disable=broad-except
            return name.lower()

    def _slug_of_class(self, cls: type) -> str:
        """Best-effort registry slug of ``cls`` (class-name alias), else its lower-cased name."""
        try:
            from .resolver import get_toolkit_resolver

            return get_toolkit_resolver().canonical_slug(cls.__name__) or cls.__name__.lower()
        except Exception:  # pylint: disable=broad-except
            return cls.__name__.lower()

    # ── Tool Search ────────────────────────────────────────────────────────────

    @staticmethod
    def _tool_description(tool: Any) -> str:
        """Extract a tool's description, mirroring legacy search_tools() semantics.

        Args:
            tool: Registered tool instance (``ToolDefinition`` or
                ``AbstractTool``); a plain ``dict`` is handled defensively
                even though ``register_tool()`` always converts dicts into
                ``ToolDefinition`` before storage.

        Returns:
            The tool's description, or an empty string when unavailable.
        """
        if hasattr(tool, "description"):
            return tool.description or ""
        elif isinstance(tool, dict):
            return tool.get("description", "") or ""
        return ""

    @staticmethod
    def _lexical_relevance_score(query: str, name: str, description: str) -> float:
        """Score a tool's relevance to `query` via lexical (token) overlap.

        Deliberately dependency-free: no embeddings, so this stays usable at
        the core layer (spec §8 — embeddings would pull in
        ``ai-parrot-embeddings``, which package boundaries discourage).

        Args:
            query: Lowercased, stripped search/relevance query.
            name: Tool name (compared lowercased).
            description: Tool description (compared lowercased).

        Returns:
            A non-negative relevance score; 0.0 means no lexical overlap at
            all with either the name or the description. An empty/blank
            `query` scores every tool equally (a positive constant) rather
            than 0 — mirroring `search_tools()`'s legacy substring-match
            behaviour, where `"" in name.lower()` is always `True` and a
            blank query browses the full registry rather than matching
            nothing.
        """
        if not query:
            return 1.0

        name_l = name.lower()
        desc_l = description.lower()
        score = 0.0

        if query in name_l:
            score += 10.0
        if query in desc_l:
            score += 5.0

        for token in (t for t in query.split() if t):
            if token in name_l:
                score += 2.0
            if token in desc_l:
                score += 1.0

        return score

    def rank_tools(self, query: str, limit: int = 15) -> list[tuple[float, Any]]:
        """Rank registered tools by relevance to `query`, best first.

        Replaces the substring-match + alphabetical-sort behaviour that
        `search_tools()` implemented inline; `search_tools()` now formats
        this method's output as JSON for LLM consumption. Scoring is purely
        lexical (token overlap over tool name + description); ties are
        broken deterministically by name so results are stable across calls
        and safe to cache.

        Args:
            query: Relevance query (e.g. the turn's prompt).
            limit: Maximum number of ranked tools to return.

        Returns:
            List of `(score, tool)` tuples, best score first. `tool` is the
            raw registered object (`ToolDefinition` or `AbstractTool`);
            internal tools (`_INTERNAL_TOOL_NAMES` — `search_tools` and
            `read_omitted_content`) are always excluded.
        """
        query_norm = query.lower().strip()

        scored: list[tuple[float, str, Any]] = []
        for name, tool in self._tools.items():
            if name in _INTERNAL_TOOL_NAMES:
                continue

            description = self._tool_description(tool)
            score = self._lexical_relevance_score(query_norm, name, description)
            scored.append((score, name, tool))

        # Best score first; deterministic tie-break by name.
        scored.sort(key=lambda item: (-item[0], item[1]))

        return [(score, tool) for score, _name, tool in scored[:limit]]

    def search_tools(self, query: str, limit: int = 15) -> str:
        """
        Search for tools by name or description.

        Thin JSON-formatting wrapper over `rank_tools()` (FEAT-434): results
        are now relevance-ordered instead of alphabetically ordered — flagged
        in the changelog — but the return type, JSON shape, and no-match
        message are unchanged.

        Args:
            query: Search query
            limit: Max results

        Returns:
            JSON string list of matching tools with descriptions
        """
        query_norm = query.lower().strip()
        ranked = self.rank_tools(query_norm, limit)

        matches = [
            {
                "name": getattr(tool, "name", ""),
                "description": self._tool_description(tool),
            }
            for score, tool in ranked
            if score > 0
        ]

        if not matches:
            return f"No tools found matching '{query_norm}'. Try a different search term."

        import json

        return json.dumps(matches, indent=2)

    def default_tools(self, tools: list = None) -> List[AbstractTool]:
        if not tools:
            try:
                from parrot_tools.math import MathTool

                tools = [MathTool()]
            except ImportError:
                tools = []
        self.register_tools(tools)

    @property
    def tools(self) -> List[AbstractTool]:
        """Get list of registered tool instances."""
        return self._tools

    def sync(self, other_manager: "ToolManager") -> None:
        """
        Sync tools from another ToolManager instance.

        Args:
            other_manager: Another ToolManager instance to sync from
        """
        if not isinstance(other_manager, ToolManager):
            self.logger.error("Can only sync from another ToolManager instance")
            return

        for tool_name, tool in other_manager._tools.items():
            if tool_name not in self._tools:
                self._tools[tool_name] = tool
                self.logger.debug("Synchronized tool: %s", tool_name)
            else:
                self.logger.debug("Tool already exists, skipping: %s", tool_name)

    def add_registration_hook(self, hook: Callable[[Any], None]) -> None:
        """Bind existing and future tools; clones inherit the hook, not a catalog snapshot.

        Hooks must be idempotent and safe for shared tool instances. Repeated registration
        of the same callable applies it to existing tools without duplicating future calls.
        """
        if hook not in self._registration_hooks:
            self._registration_hooks.append(hook)
        for tool in self._tools.values():
            hook(tool)

    def _run_registration_hooks(self, tool: Any) -> None:
        """Apply the owning agent's bindings before publishing a tool registration."""
        for hook in self._registration_hooks:
            hook(tool)

    def add_tool(self, tool: Union[ToolDefinition, AbstractTool], name: Optional[str] = None) -> None:
        """
        Add a tool to the manager.

        Args:
            tool: Tool instance (AbstractTool or ToolDefinition)
            name: Optional custom name for the tool
        """
        tool_name = name or getattr(tool, "name", None) or tool.__class__.__name__
        if isinstance(tool, AbstractTool) or isinstance(tool, ToolDefinition):
            self._run_registration_hooks(tool)
            if isinstance(tool, AbstractTool):
                if self.enable_redaction:
                    tool.enable_redaction = True
                # FEAT-396: always stamp the pipeline reference (not gated
                # on enable_redaction) — a bot may register TOOL_OUTPUT
                # guardrails explicitly via `guardrails=[...]` without also
                # setting the legacy enable_redaction flag.
                tool._tool_output_pipeline = self._tool_output_pipeline
            elif isinstance(tool, ToolDefinition):
                self._warn_if_inert_grant(tool)
            self._tools[tool_name] = tool
            self._apply_execution_policy(tool)
            self.logger.debug("Registered tool: %s", tool_name)
        else:
            self.logger.error("Unsupported tool type: %s", type(tool))

    def register_tool(
        self,
        tool: Union[dict, ToolDefinition, AbstractTool] = None,
        name: str = None,
        description: str = None,
        input_schema: Dict[str, Any] = None,
        function: Callable = None,
    ) -> None:
        """
        Register a tool in the unified format.

        Args:
            tool: Tool instance (AbstractTool, ToolDefinition, or dict)
            name: Optional custom name for the tool
        """
        # If an AbstractToolkit is passed, delegate to register_toolkit
        from .toolkit import AbstractToolkit as _AbstractToolkit

        if isinstance(tool, _AbstractToolkit):
            self.register_toolkit(tool)
            return
        # Resolve tool_name early, including @tool()-decorated functions
        if isinstance(tool, (ToolDefinition, AbstractTool)):
            tool_name = tool.name
        elif callable(tool) and getattr(tool, "_is_tool", False) and hasattr(tool, "_tool_metadata"):
            tool_name = tool._tool_metadata.get("name") or name
        else:
            tool_name = name
        if tool_name in self._tools:
            # Collision handling is gated by the namespacing opt-in: when
            # the incoming tool originates from a toolkit that sets
            # ``tool_prefix`` (the new, namespaced path), a collision is a
            # hard error because the new mechanism guarantees unique names
            # per toolkit. For legacy tools (no ``tool_prefix``), we keep
            # the previous soft behaviour — log a warning and skip — to
            # avoid breaking untouched toolkits during the migration.
            from_prefixed_toolkit = bool(getattr(tool, "_from_prefixed_toolkit", False))
            if from_prefixed_toolkit:
                raise ToolNameCollisionError(
                    f"Tool name collision: '{tool_name}' is already "
                    "registered by another toolkit. Pick a different "
                    "`tool_prefix` or rename the method."
                )
            self.logger.warning(f"Tool '{tool_name}' is already registered.")
            return
        try:
            if isinstance(tool, (ToolDefinition, AbstractTool)):
                self._run_registration_hooks(tool)
                if isinstance(tool, AbstractTool):
                    if self.enable_redaction:
                        tool.enable_redaction = True
                    # FEAT-396: see add_tool() for why this isn't gated on
                    # enable_redaction.
                    tool._tool_output_pipeline = self._tool_output_pipeline
                elif isinstance(tool, ToolDefinition):
                    self._warn_if_inert_grant(tool)
                self._tools[tool_name] = tool
                # Auto-wire ToolManager for ToolkitTool instances
                self._auto_wire_toolkit(tool)
                self._apply_execution_policy(tool)
            elif callable(tool) and getattr(tool, "_is_tool", False) and hasattr(tool, "_tool_metadata"):
                # @tool()-decorated function — convert to ToolDefinition.
                # Use meta['function'] (the original async fn) so that
                # asyncio.iscoroutinefunction() returns True correctly.
                meta = tool._tool_metadata
                self._tools[tool_name] = ToolDefinition(
                    name=tool_name,
                    description=meta.get("description", ""),
                    input_schema=meta.get("schema", {}),
                    function=meta.get("function", tool),
                    routing_meta=dict(meta.get("routing_meta") or {}),
                    required_permissions=set(meta.get("required_permissions") or ()),
                )
                self._warn_if_inert_grant(self._tools[tool_name])
            elif isinstance(tool, dict):
                tool_name = tool.get("name")
                if tool_name in self._tools:
                    self.logger.warning("Tool %r is already registered.", tool_name)
                    return
                self._tools[tool_name] = ToolDefinition(
                    name=tool_name,
                    description=tool.get("description", ""),
                    input_schema=tool.get("parameters", {}),
                    function=tool.get("_tool_instance"),
                    routing_meta=dict(tool.get("routing_meta") or {}),
                    required_permissions=set(tool.get("required_permissions") or ()),
                )
                self._warn_if_inert_grant(self._tools[tool_name])
            elif name and description and input_schema and function:
                # Create a ToolDefinition from the provided parameters
                self._tools[tool_name] = ToolDefinition(
                    name=name, description=description, input_schema=input_schema, function=function
                )
            else:
                # TODO: if provided a function and a name, create the input_schema based on instrospection
                if not (name and description and input_schema and function):
                    self.logger.error(
                        "Tool %r must be a ToolDefinition, AbstractTool, or provide all parameters: "
                        "name, description, input_schema, function.",
                        tool_name,
                    )
                raise ValueError(
                    "Tool must be a ToolDefinition, AbstractTool, or provide all parameters: "
                    "name, description, input_schema, function."
                )
            self.logger.debug("Registered tool: %s", tool_name)
        except Exception as e:
            self.logger.error("Error registering tool: %s", e)

    def _log_enforcement(
        self,
        tool_name: str,
        tool_kind: str,
        layer: str,
        decision: str,
        permission_context: Optional["PermissionContext"],
        reason: Optional[str] = None,
    ) -> None:
        """Emit one uniform structured enforcement log record.

        Called from every allow/deny decision point on BOTH the
        ``ToolDefinition`` and ``AbstractTool`` execution paths of
        ``execute_tool()`` (FEAT-474 G6/AC-9), so operators get consistent,
        greppable enforcement telemetry regardless of tool kind. Fail-open
        skips (no guard/resolver configured) are never logged here — only
        actual decisions are.

        Args:
            tool_name: Name of the tool being executed.
            tool_kind: ``"tool_definition"`` or ``"abstract_tool"``.
            layer: Enforcement layer — ``"guardrail"``, ``"grant"``,
                ``"confirmation"``, or ``"resolver"``.
            decision: ``"allow"`` or ``"deny"``.
            permission_context: The caller's permission context, if any.
            reason: Optional human-readable reason for the decision.
        """
        user_id = getattr(permission_context, "user_id", None)
        self.logger.info(
            "Tool enforcement: tool=%s kind=%s layer=%s decision=%s user_id=%s reason=%s",
            tool_name,
            tool_kind,
            layer,
            decision,
            user_id,
            reason,
        )

    def _warn_if_inert_grant(self, tool: ToolDefinition) -> None:
        """Warn when a registered ``ToolDefinition`` declares a grant it cannot enforce.

        GrantGuard (FEAT-211) only runs on the ``AbstractTool`` branch of
        ``execute_tool()`` — a plain ``@tool`` function has no such
        enforcement path (spec Non-Goal, FEAT-474 G5). This is purely
        informational: it never blocks registration.

        Args:
            tool: The ``ToolDefinition`` being registered.
        """
        routing_meta = getattr(tool, "routing_meta", {}) or {}
        if routing_meta.get("requires_grant"):
            self.logger.warning(
                "Tool %s declares routing_meta['requires_grant'] but grant "
                "policies (FEAT-211) are not enforced on the ToolDefinition "
                "path — GrantGuard only runs for AbstractTool instances. "
                "Convert this tool to an AbstractTool if grant enforcement "
                "is required.",
                tool.name,
            )

    def _auto_wire_toolkit(self, tool: Union[AbstractTool, ToolDefinition]) -> None:
        """Auto-wire set_tool_manager on parent toolkit of ToolkitTool instances."""
        from .toolkit import ToolkitTool

        if not isinstance(tool, ToolkitTool):
            return
        bound = getattr(tool, "bound_method", None)
        if bound is None:
            return
        toolkit = getattr(bound, "__self__", None)
        if toolkit is None:
            return
        tk_id = id(toolkit)
        if tk_id in self._wired_toolkits:
            return
        if hasattr(toolkit, "set_tool_manager"):
            toolkit.set_tool_manager(self)
            self._wired_toolkits.add(tk_id)
            self.logger.debug("Auto-wired ToolManager for toolkit %s", toolkit.__class__.__name__)

    def register(
        self,
        tool: Union[dict, ToolDefinition, AbstractTool] = None,
        name: str = None,
        description: str = None,
        input_schema: Dict[str, Any] = None,
        function: Callable = None,
        capability_registry=None,
    ) -> None:
        """Alias for register_tool with optional CapabilityRegistry auto-registration.

        Args:
            tool: Tool to register (dict, ToolDefinition, or AbstractTool).
            name: Optional name override.
            description: Optional description override.
            input_schema: Optional input schema override.
            function: Optional callable override.
            capability_registry: Optional CapabilityRegistry. When provided,
                calls ``registry.register_from_tool(tool)`` after registration.
        """
        result = self.register_tool(tool, name, description, input_schema, function)
        if capability_registry is not None and tool is not None:
            try:
                capability_registry.register_from_tool(tool)
            except Exception:  # noqa: BLE001
                pass
        return result

    def register_tools(self, tools: List[Union[ToolDefinition, AbstractTool]]) -> None:
        """
        Register multiple tools from list or dictionary.

        Args:
            tools: List of tools or dictionary of tools
        """
        if not tools:
            return
        for tool in tools:
            if isinstance(tool, str):
                # If tool is a string, load it by name
                self.load_tool(tool)
            elif isinstance(tool, AbstractTool):
                # Register AbstractTool instance directly
                self.register_tool(tool)
            elif isinstance(tool, ToolDefinition):
                # Register ToolDefinition instance directly
                self.register_tool(tool, tool.name)
            elif isinstance(tool, dict):
                # Register dictionary as a tool
                self.register_tool(tool)
            elif callable(tool) and getattr(tool, "_is_tool", False):
                # @tool()-decorated function
                self.register_tool(tool)
            elif hasattr(tool, "name"):
                self.register_tool(tool, tool.name)
            else:
                self.logger.error(f"Unsupported tool type: {type(tool)}")

    def load_tool(self, tool_name: str, **kwargs) -> bool:
        """
        Load a tool by name.

        Resolution order:

        1. An already-registered tool with this name (no-op success).
        2. The discovered ``TOOL_REGISTRY`` (from ``ai-parrot-tools`` and
           ``plugins.tools``), matched case-insensitively against the
           canonical tool name. This covers every individual tool shipped by
           ``parrot_tools`` — e.g. ``ibisworld``, ``yfinance``,
           ``web_scraping_tool`` — which the legacy import path below cannot
           resolve.
        3. The legacy ``parrot.tools.<name>`` module import, kept for
           backward compatibility with historically-named tools.

        Args:
            tool_name: Name of the tool to load.
            **kwargs: Arguments forwarded to the tool/toolkit constructor.

        Returns:
            ``True`` if a tool (or toolkit) was registered, ``False`` otherwise.
        """
        if tool_name in self._tools:
            return True

        # Preferred path: resolve against the discovered TOOL_REGISTRY so that
        # individual parrot_tools tools are loadable by their canonical name.
        if self._load_tool_from_registry(tool_name, **kwargs):
            return True

        # Legacy fallback: parrot.tools.<name> (the meta-path finder redirects
        # this to parrot_tools.<name> when a matching submodule exists).
        tool_file = tool_name.lower().replace("tool", "")
        try:
            module = __import__(f"parrot.tools.{tool_file}", fromlist=[tool_name])
            cls = getattr(module, tool_name)
            instance = self.build_toolkit(cls, tool_name, kwargs)
            self.register_tool(instance)
            return True
        except (ImportError, AttributeError) as e:
            self.logger.error(f"Error loading tool {tool_name}: {e}")
            return False

    def _load_tool_from_registry(self, tool_name: str, **kwargs) -> bool:
        """Resolve ``tool_name`` against the discovered ``TOOL_REGISTRY``.

        Matches the name case-insensitively against the canonical registry
        keys. Registry entries may point at either an individual
        :class:`AbstractTool` or an :class:`AbstractToolkit`; toolkits are
        expanded through :meth:`register_toolkit`, tools are instantiated and
        registered directly.

        Args:
            tool_name: Candidate tool/toolkit name.
            **kwargs: Arguments forwarded to the constructor.

        Returns:
            ``True`` when a tool/toolkit was registered, ``False`` when the
            name is not present in the registry or resolution fails.
        """
        from .discovery import discover_from_registry, resolve_class
        from .toolkit import AbstractToolkit
        from .tooling_policy import ToolParamRefused

        registry = discover_from_registry()
        dotted_path = registry.get(tool_name)
        if dotted_path is None:
            lowered = {key.lower(): value for key, value in registry.items()}
            dotted_path = lowered.get(tool_name.lower())
        if dotted_path is None:
            return False

        try:
            cls = resolve_class(dotted_path)
        except (ImportError, AttributeError) as e:
            self.logger.error("Error resolving tool %r (%s): %s", tool_name, dotted_path, e)
            return False

        try:
            if isinstance(cls, type) and issubclass(cls, AbstractToolkit):
                self.register_toolkit(self.build_toolkit(cls, tool_name, kwargs))
            else:
                self.register_tool(self.build_toolkit(cls, tool_name, kwargs))
            return True
        except ToolParamRefused:
            raise  # a host refusal is not a "could not load" (the caller maps it to a 422 / failed build)
        except Exception as e:  # noqa: BLE001
            self.logger.error("Error instantiating tool %r (%s): %s", tool_name, dotted_path, e)
            return False

    def register_toolkit(self, toolkit: Union[str, "AbstractToolkit", type], **kwargs) -> List[AbstractTool]:
        """
        Register all tools from a toolkit.

        Re-registration is a no-op that keeps the FIRST registration: when a
        toolkit of the same exact class and the same ``tool_prefix`` is already
        registered, its registered tools are returned and nothing is mutated —
        a name or class is not even constructed. A name claimed by a DIFFERENT
        owner still raises ``ToolNameCollisionError``.

        This method supports multiple input types:
        - String: Looks up the toolkit by name in SUPPORTED_TOOLKITS registry
        - Class: Instantiates the toolkit class with provided kwargs
        - Instance: Uses the toolkit instance directly

        Args:
            toolkit: Toolkit name (str), toolkit class, or toolkit instance
            **kwargs: Arguments to pass to toolkit constructor if instantiating

        Returns:
            List of registered AbstractTool instances

        Raises:
            ValueError: If toolkit name is not found or invalid type provided

        Example:
            # Register by name
            tools = manager.register_toolkit("jira", server_url="https://...")

            # Register by class
            tools = manager.register_toolkit(JiraToolkit, server_url="https://...")

            # Register by instance
            toolkit = JiraToolkit(server_url="https://...")
            tools = manager.register_toolkit(toolkit)
        """
        from .toolkit import AbstractToolkit
        from .registry import ToolkitRegistry

        toolkit_instance = None
        toolkit_name = None

        if isinstance(toolkit, str):
            # Look up in SUPPORTED_TOOLKITS registry
            toolkit_name = toolkit
            toolkit_class = ToolkitRegistry.get(toolkit)
            if toolkit_class is None:
                available = ToolkitRegistry.list_toolkits()
                raise ValueError(f"Unknown toolkit: '{toolkit}'. " f"Available toolkits: {available}")
            existing = self._match_registered_toolkit(
                toolkit_class, kwargs.get("tool_prefix", getattr(toolkit_class, "tool_prefix", None))
            )
            if existing is not None:
                return self._keep_first(existing, candidate=None)
            try:
                toolkit_instance = self.build_toolkit(toolkit_class, toolkit, kwargs)
            except Exception as e:
                self.logger.error("Error instantiating toolkit %r: %s", toolkit, e)
                raise

        elif isinstance(toolkit, type) and issubclass(toolkit, AbstractToolkit):
            # It's a toolkit class, instantiate it
            toolkit_name = toolkit.__name__
            existing = self._match_registered_toolkit(
                toolkit, kwargs.get("tool_prefix", getattr(toolkit, "tool_prefix", None))
            )
            if existing is not None:
                return self._keep_first(existing, candidate=None)
            try:
                toolkit_instance = self.build_toolkit(toolkit, self._slug_of_class(toolkit), kwargs)
            except Exception as e:
                self.logger.error("Error instantiating toolkit class %r: %s", toolkit_name, e)
                raise

        elif isinstance(toolkit, AbstractToolkit):
            # Already an instance
            toolkit_instance = toolkit
            toolkit_name = toolkit.__class__.__name__
            existing = self._match_registered_toolkit(type(toolkit), toolkit.tool_prefix)
            if existing is not None:
                return self._keep_first(existing, candidate=toolkit)

        else:
            raise ValueError(
                f"Invalid toolkit type: {type(toolkit)}. "
                "Expected string, AbstractToolkit subclass, or AbstractToolkit instance."
            )

        # Get all tools from toolkit (use sync version to avoid async in sync context)
        tools = toolkit_instance.get_tools_sync()

        # Auto-wire ToolManager reference for toolkits that support sharing
        if hasattr(toolkit_instance, "set_tool_manager"):
            toolkit_instance.set_tool_manager(self)

        # Register each tool
        registered_tools = []
        for tool in tools:
            try:
                self.register_tool(tool)
                registered_tools.append(tool)
            except ToolNameCollisionError:
                # Hard failure from a namespaced toolkit — propagate so the
                # developer sees the collision immediately instead of it
                # being silently swallowed in the log.
                raise
            except Exception as e:
                self.logger.error(
                    "Error registering tool %r from toolkit %r: %s",
                    getattr(tool, "name", "unknown"),
                    toolkit_name,
                    e,
                )

        self.logger.info(
            "Registered toolkit %r with %d tools: %s",
            toolkit_name,
            len(registered_tools),
            [getattr(t, "name", "unknown") for t in registered_tools],
        )

        return registered_tools

    def get_tool_schemas(
        self,
        provider_format: ToolFormat = ToolFormat.GENERIC,
        request_tools: Optional[Mapping[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get tool schemas formatted for specific LLM provider.

        Args:
            provider_format: Target provider format
            request_tools: Optional request-local tools, listed alongside the
                registered ones and taking precedence by name. Never registered.

        Returns:
            List of tool schemas compatible with the provider
        """
        tools = self._tools
        if request_tools:
            tools = {**self._tools, **self._validate_request_tools(request_tools)}
        if not tools:
            return []

        client_tools = []

        for tool_name, tool in tools.items():
            try:
                # Get tool schema
                schema = self._extract_tool_schema(tool, tool_name)

                if schema:
                    # Add tool instance reference for execution
                    schema["_tool_instance"] = tool
                    # Clean schema for provider compatibility
                    cleaned_schema = ToolSchemaAdapter.clean_schema_for_provider(schema, provider_format)
                    # Re-add tool instance after cleaning
                    cleaned_schema["_tool_instance"] = tool
                    client_tools.append(cleaned_schema)

            except Exception as e:
                self.logger.error("Error preparing tool %s: %s", tool_name, e)

        return client_tools

    def _extract_tool_schema(self, tool: Any, tool_name: str) -> Optional[Dict[str, Any]]:
        """
        Extract schema from various tool formats.

        Args:
            tool: Tool instance
            tool_name: Tool name

        Returns:
            Tool schema dictionary or None
        """
        try:
            # AbstractTool with get_schema method
            if hasattr(tool, "get_schema"):
                return tool.get_schema()

            # ToolDefinition with input_schema
            elif hasattr(tool, "input_schema") and hasattr(tool, "description"):
                return {"name": tool_name, "description": tool.description, "parameters": tool.input_schema}

            # Dictionary format
            elif isinstance(tool, dict):
                if "name" in tool and "parameters" in tool:
                    return tool
                else:
                    # Try to construct from available fields
                    return {
                        "name": tool.get("name", tool_name),
                        "description": tool.get("description", f"Tool: {tool_name}"),
                        "parameters": tool.get("parameters", tool.get("input_schema", {})),
                    }

            # Legacy format with name, description, input_schema attributes
            elif hasattr(tool, "name") and hasattr(tool, "description"):
                schema = getattr(tool, "input_schema", {})
                return {"name": tool.name, "description": tool.description, "parameters": schema}

            else:
                self.logger.warning("Unknown tool format for: %s", tool_name)
                return None

        except Exception as e:
            self.logger.error(f"Error extracting schema for {tool_name}: {e}")
            return None

    def get_tool(self, tool_name: str) -> Optional[Any]:
        """
        Get tool instance by name.

        Args:
            tool_name: Name of the tool

        Returns:
            Tool instance or None
        """
        return self._tools.get(tool_name)

    def list_categories(self) -> List[str]:
        """List available tool categories."""
        return list(self._categories.keys())

    def get_tools_by_category(self, category: str) -> List[str]:
        """Get tools by category."""
        return self._categories.get(category, [])

    def list_tools(self) -> List[str]:
        """Get list of registered tool names."""
        return list(self._tools.keys())

    def get_tools(self) -> Dict[str, Any]:
        """Get all registered tools."""
        return self._tools.values()

    def get_all_tools(self) -> List[Union[ToolDefinition, AbstractTool]]:
        """Get all registered tool instances."""
        return list(self._tools.values())

    def all_tools(self) -> Generator[Any, Any, Any]:
        """
        Get all registered tools with their schemas as a generator.

        Returns:
            List of tool schemas
        """
        for tool in self._tools.values():
            yield tool

    def unregister_tool(self, tool_name: str) -> bool:
        """Unregister a tool by name."""
        if tool_name in self._tools:
            del self._tools[tool_name]
            return True
        return False

    def clear_tools(self) -> None:
        """Clear all registered tools."""
        self._tools.clear()
        self._categories.clear()
        self.logger.debug("Cleared all tools")

    def remove_tool(self, tool_name: str) -> None:
        """
        Remove a tool by name.

        Args:
            tool_name: Name of the tool to remove
        """
        if tool_name in self._tools:
            del self._tools[tool_name]
            self.logger.debug("Removed tool: %s", tool_name)
        else:
            self.logger.warning("Tool not found: %s", tool_name)

    def __repr__(self) -> str:
        """String representation of the ToolManager."""
        return f"ToolManager(tools={list(self._tools.keys())})"

    def __len__(self) -> int:
        """Get number of registered tools."""
        return len(self._tools)

    def build_tools_description(
        self,
        format_style: str = "compact",
        include_parameters: bool = True,
        include_examples: bool = False,
        max_tools: Optional[int] = None,
    ) -> str:
        """
        Build formatted tool descriptions for system prompts.

        Args:
            format_style: Style of formatting ("detailed", "compact", "list", "markdown")
            include_parameters: Whether to include parameter details
            include_examples: Whether to include usage examples
            max_tools: Maximum number of tools to include (None for all)

        Returns:
            Formatted string describing all available tools
        """
        if not self._tools:
            return "No tools available."

        # Get tools to describe (limit if specified)
        tools_to_describe = list(self._tools.items())
        if max_tools:
            tools_to_describe = tools_to_describe[:max_tools]

        if format_style == "detailed":
            return self._build_detailed_description(tools_to_describe, include_parameters, include_examples)
        elif format_style == "compact":
            return self._build_compact_description(tools_to_describe, include_parameters)
        elif format_style == "list":
            return self._build_list_description(tools_to_describe)
        elif format_style == "markdown":
            return self._build_markdown_description(tools_to_describe, include_parameters, include_examples)
        else:
            return self._build_detailed_description(tools_to_describe, include_parameters, include_examples)

    def _build_detailed_description(self, tools: List[tuple], include_parameters: bool, include_examples: bool) -> str:
        """Build detailed tool descriptions."""
        descriptions = ["=== AVAILABLE TOOLS ===\n"]

        for i, (tool_name, tool) in enumerate(tools, 1):
            try:
                schema = self._extract_tool_schema(tool, tool_name)
                if not schema:
                    continue

                # Tool header
                descriptions.append(f"{i}. {schema['name']}: {schema['description']}")

                # Parameters section
                if include_parameters and "parameters" in schema:
                    params = schema["parameters"].get("properties", {})
                    required = schema["parameters"].get("required", [])

                    if params:
                        descriptions.append("   Parameters:")
                        for param_name, param_info in params.items():
                            param_type = param_info.get("type", "unknown")
                            param_desc = param_info.get("description", "No description")
                            required_marker = " (required)" if param_name in required else " (optional)"
                            descriptions.append(f"     - {param_name} ({param_type}){required_marker}: {param_desc}")

                # Usage example
                if include_examples:
                    descriptions.append(
                        f"   Usage: Call {schema['name']} when you need to {schema['description'].lower()}"
                    )

                descriptions.append("")  # Empty line between tools

            except Exception as e:
                self.logger.error("Error building description for %s: %s", tool_name, e)
                descriptions.append(f"{i}. {tool_name}: Error getting tool information")
                descriptions.append("")

        descriptions.append("Use these tools when appropriate to answer the question effectively.")
        return "\n".join(descriptions)

    def _build_compact_description(self, tools: List[tuple], include_parameters: bool) -> str:
        """Build compact tool descriptions."""
        descriptions = ["Available tools: "]
        tool_summaries = []

        for tool_name, tool in tools:
            try:
                schema = self._extract_tool_schema(tool, tool_name)
                if not schema:
                    continue

                summary = f"{schema['name']}"

                if include_parameters and "parameters" in schema:
                    params = schema["parameters"].get("properties", {})
                    if params:
                        param_names = list(params.keys())[:3]  # First 3 params
                        param_str = ", ".join(param_names)
                        if len(params) > 3:
                            param_str += "..."
                        summary += f"({param_str})"

                summary += f" - {schema['description']}"
                tool_summaries.append(summary)

            except Exception as e:
                self.logger.error("Error building compact description for %s: %s", tool_name, e)
                tool_summaries.append(f"{tool_name} - Tool information unavailable")

        descriptions.extend(tool_summaries)
        return "; ".join(descriptions) + "."

    def _build_list_description(self, tools: List[tuple]) -> str:
        """Build simple list of tool names and descriptions."""
        descriptions = ["Available tools:\n"]

        for tool_name, tool in tools:
            try:
                schema = self._extract_tool_schema(tool, tool_name)
                if schema:
                    descriptions.append(f"• {schema['name']}: {schema['description']}")
                else:
                    descriptions.append(f"• {tool_name}: Description unavailable")
            except Exception as e:
                self.logger.error("Error building list description for %s: %s", tool_name, e)
                descriptions.append(f"• {tool_name}: Error getting information")

        return "\n".join(descriptions)

    def _build_markdown_description(self, tools: List[tuple], include_parameters: bool, include_examples: bool) -> str:
        """Build markdown-formatted tool descriptions."""
        descriptions = ["## Available Tools\n"]

        for tool_name, tool in tools:
            try:
                schema = self._extract_tool_schema(tool, tool_name)
                if not schema:
                    continue

                # Tool header
                descriptions.append(f"### {schema['name']}")
                descriptions.append(f"**Description:** {schema['description']}\n")

                # Parameters section
                if include_parameters and "parameters" in schema:
                    params = schema["parameters"].get("properties", {})
                    required = schema["parameters"].get("required", [])

                    if params:
                        descriptions.append("**Parameters:**")
                        for param_name, param_info in params.items():
                            param_type = param_info.get("type", "unknown")
                            param_desc = param_info.get("description", "No description")
                            required_marker = "**required**" if param_name in required else "*optional*"
                            descriptions.append(f"- `{param_name}` ({param_type}) - {required_marker}: {param_desc}")
                        descriptions.append("")

                # Usage example
                if include_examples:
                    descriptions.append(
                        f"**Usage:** Call `{schema['name']}` when you need to {schema['description'].lower()}\n"
                    )

            except Exception as e:
                self.logger.error("Error building markdown description for %s: %s", tool_name, e)
                descriptions.append(f"### {tool_name}\n**Error:** Could not retrieve tool information\n")

        return "\n".join(descriptions)

    def get_tools_summary(self) -> Dict[str, Any]:
        """
        Get a summary of all registered tools.

        Returns:
            Dictionary with tool count and basic information
        """
        if not self._tools:
            return {"count": 0, "tools": []}

        tools_info = []
        for tool_name, tool in self._tools.items():
            try:
                schema = self._extract_tool_schema(tool, tool_name)
                tool_info = {
                    "name": tool_name,
                    "description": schema.get("description", "No description") if schema else "Schema unavailable",
                    "parameters_count": len(schema.get("parameters", {}).get("properties", {})) if schema else 0,
                }
                tools_info.append(tool_info)
            except Exception as e:
                self.logger.error("Error getting summary for %s: %s", tool_name, e)
                tools_info.append(
                    {"name": tool_name, "description": "Error getting information", "parameters_count": 0}
                )

        return {"count": len(self._tools), "tools": tools_info}

    def set_invocation_observer(self, observer: Optional[Any]) -> None:
        """Install (or remove) the FEAT-538 invocation observer.

        Opt-in and per-manager. A :meth:`clone` deliberately does NOT
        inherit it: clones share tool *instances* but own their mutable
        state, and a shared observer would let one clone's turn capture
        collect another clone's calls.

        Args:
            observer: An observer exposing ``begin``/``finish``/
                ``cancelled``/``not_executed``, or ``None`` to detach.
        """
        self._invocation_observer = observer

    @property
    def invocation_observer(self) -> Optional[Any]:
        """The installed invocation observer, or ``None``."""
        return self._invocation_observer

    async def _confirm_call(
        self,
        tool: Any,
        tool_name: str,
        tool_kind: str,
        parameters: Dict[str, Any],
        permission_context: Any,
    ) -> tuple[Optional[ToolResult], Dict[str, Any], bool]:
        """Run the optional ConfirmationGuard (FEAT-235) for one ``AbstractTool`` dispatch.

        Honors the ``@tool(requires_confirmation=True)`` API (FEAT-474 G2). Purely additive: without a
        configured guard nothing changes and the call is not approved.

        Returns:
            ``(refusal, parameters, approved)`` — ``refusal`` is a ``ToolResult`` when the human declined
            (the dispatch must stop), ``parameters`` may have been edited by the human, and ``approved`` is
            True only when a guard decided ``confirmed`` (FEAT-622 M8: that binds the approval token).
        """
        if self._confirmation_guard is None:
            return None, parameters, False
        decision = await self._confirmation_guard.confirm(
            tool=tool, parameters=parameters, permission_context=permission_context
        )
        if not decision.allowed:
            self._log_enforcement(tool_name, tool_kind, "confirmation", "deny", permission_context, decision.reason)
            refusal = ToolResult(
                success=False,
                status=decision.status,  # "cancelled" | "timeout"
                error=f"Confirmation {decision.status}: {decision.reason}",
                result=None,
            )
            return refusal, parameters, False
        self._log_enforcement(tool_name, tool_kind, "confirmation", "allow", permission_context, decision.reason)
        if decision.parameters is not None:
            # Use the (possibly edited and re-validated) parameters
            parameters = decision.parameters
        return None, parameters, decision.status == "confirmed"

    def _output_guards_for(self, tool: AbstractTool) -> ToolOutputGuards:
        """The TOOL_OUTPUT guards THIS manager applies to ``tool``'s results (FEAT-932).

        Redaction is this manager's flag OR the tool's own (a tool that opted
        in itself, or was stamped at registration, is never scrubbed less
        than before). The pipeline is exactly this manager's —
        ``None`` falls back to the default ``SecretsGuardrail`` — which is
        what the former dispatch-time stamp wrote onto the instance.

        Args:
            tool: The tool being dispatched.

        Returns:
            The guards bound for this dispatch; nothing is written onto ``tool``.
        """
        return ToolOutputGuards(
            enable_redaction=bool(self.enable_redaction or tool.enable_redaction),
            pipeline=self._tool_output_pipeline,
        )

    @staticmethod
    async def _call_tool_execute(
        tool: Any,
        exec_kwargs: Dict[str, Any],
        parameters: Dict[str, Any],
        approved: bool,
        *,
        guards: Optional[ToolOutputGuards] = None,
        route: Optional[ToolExecutionRoute] = None,
    ) -> Any:
        """``tool.execute(**exec_kwargs)`` under this dispatch's guards and route.

        Runs under the approval token only when a guard confirmed the call,
        inside :func:`tool_output_guards_scope` when ``guards`` is given
        (FEAT-932), and always inside :func:`tool_execution_route_scope`
        (FEAT-933) — entered and exited in this task, around the awaited
        ``execute()``, so a concurrent dispatch of the same shared instance
        through another manager cannot change the guards or the route this
        call uses.

        Args:
            tool: The tool to execute.
            exec_kwargs: Keyword arguments for ``tool.execute()``.
            parameters: The (possibly confirmed and edited) tool parameters.
            approved: Whether a confirmation guard approved this call.
            guards: The dispatching manager's TOOL_OUTPUT guards, or ``None``.
            route: This dispatch's execution route for ``tool``
                (:meth:`_execution_route_for`); ``None`` runs it in-process
                (unless it has a constructor ``executor=``).

        Returns:
            Whatever ``tool.execute()`` returned.
        """
        with tool_execution_route_scope(tool, route):
            with tool_output_guards_scope(guards) if guards is not None else nullcontext():
                if not approved:
                    return await tool.execute(**exec_kwargs)
                from ..auth.confirmation import _approved_call  # pylint: disable=import-outside-toplevel

                with _approved_call(tool, parameters):
                    return await tool.execute(**exec_kwargs)

    def _record_tool_execution(self, *, elapsed_ms: float, failed: bool) -> None:
        """Record completed body timing only; never inspects parameters or results."""
        from ..observability.turn import current_turn_recorder  # pylint: disable=import-outside-toplevel

        recorder = current_turn_recorder()
        if recorder is None:
            return
        recorder.add("tool_calls", 1)
        recorder.add("tool_duration_ms", elapsed_ms)
        if failed:
            recorder.add("tool_failures", 1)

    async def _observed(
        self,
        observation: Optional["_Observation"],
        tool_name: str,
        call: Any,
        *,
        sync: bool = False,
        gated: bool = False,
    ) -> Any:
        """Run one execution attempt, observed when an observer is installed.

        This is the ONLY place a tool body is invoked, and it sits after
        every guard — which is exactly where FEAT-538 requires
        ``tool_started`` to be persisted: late enough that a doomed call
        never records a start, early enough that no external effect can
        happen without one.

        With no observer (the default) this is a plain call, so the
        disabled path keeps its original behaviour and cost.

        Args:
            observation: Per-dispatch box marking that a body ran, or
                ``None`` when unobserved.
            tool_name: The tool being dispatched.
            call: Zero-argument callable performing the attempt.
            sync: When ``True``, ``call`` returns a plain value rather
                than an awaitable — the legacy inline synchronous path,
                preserved exactly.
            gated: True when ``call`` runs AbstractTool.execute, which reports its own
                body/pre-body marks.

        Returns:
            Whatever the attempt returned.

        Raises:
            BaseException: Whatever the attempt raised, unchanged.
                ``CancelledError`` is recorded and re-raised, never
                swallowed.
        """
        from ..observability.turn import current_turn_recorder  # pylint: disable=import-outside-toplevel

        perf = current_turn_recorder()
        if perf is not None:
            perf.add("tool_dispatches", 1)
        tracker = current_turn_tracker()
        if tracker is not None:
            tracker.mark_dispatch()
            if not gated:
                tracker.mark_body_started()  # a plain function's call IS its body

        observer = self._invocation_observer
        observed = None
        if observer is not None and observation is not None:
            observed = await observer.begin(tool_name)
            observation.executed = True
        _body_started = time.perf_counter()
        try:
            result = call() if sync else await call()
        except asyncio.CancelledError:
            self._record_tool_execution(elapsed_ms=(time.perf_counter() - _body_started) * 1000, failed=True)
            if observed is not None:
                await observer.cancelled(observed)
            try:
                await capture_tool_attempt(tool_name, terminal="cancelled")
            except Exception as exc:  # noqa: BLE001 - memory capture cannot replace cancellation
                self.logger.warning("tool memory capture failed: %s", type(exc).__name__)
            raise
        except BaseException as exc:  # noqa: BLE001 — classified, then re-raised
            self._record_tool_execution(elapsed_ms=(time.perf_counter() - _body_started) * 1000, failed=True)
            if observed is not None:
                await observer.finish(observed, exception=exc)
            try:
                await capture_tool_attempt(tool_name, terminal="raised", exception=exc)
            except Exception as capture_exc:  # noqa: BLE001 - preserve the execution exception
                self.logger.warning("tool memory capture failed: %s", type(capture_exc).__name__)
            raise
        self._record_tool_execution(elapsed_ms=(time.perf_counter() - _body_started) * 1000, failed=False)
        if observed is not None:
            await observer.finish(observed, value=result)
        try:
            await capture_tool_attempt(tool_name, terminal="returned", returned=result)
        except Exception as exc:  # noqa: BLE001 - memory capture cannot replace the tool result
            self.logger.warning("tool memory capture failed: %s", type(exc).__name__)
        return result

    def _success_key(self, tool: AbstractTool, arguments: Mapping[str, Any], scope: Optional[str]) -> Optional[str]:
        """After permission checks, return an opaque key or ``None`` for any uncertain or unsafe read.

        The key binds the registered tool identity (class + name), the canonical raw call arguments and the
        authorization/dataset scope (FEAT-1036 spec §2). Arguments carrying private context keys (names
        starting with ``_``) or arguments that cannot be canonically serialized never produce a key.

        The key is built from the raw parameters, not the schema-validated input: an equivalent call spelled
        differently only misses the memo, it never gets a wrong hit (FEAT-1051 P6.5).
        """
        from ..clients.tool_loop_guard import canonical_call_signature  # lazy: avoids clients<->tools cycle

        if not scope or not getattr(tool, "read_only", False) or not getattr(tool, "deterministic", False):
            return None
        if not isinstance(arguments, Mapping):
            return None
        if any(isinstance(name, str) and name.startswith("_") for name in arguments):
            return None
        try:
            signature = canonical_call_signature(tool.name, arguments)
        except Exception:  # noqa: BLE001 - an unkeyable call simply bypasses reuse
            return None
        import hashlib  # stdlib, for the opaque key

        material = f"{type(tool).__qualname__}|{tool.name}|{scope}|{signature}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    async def execute_tool(
        self,
        tool_name: str,
        parameters: Dict[str, Any],
        permission_context: Optional["PermissionContext"] = None,
        *,
        return_tool_result: bool = False,
        request_tools: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        """Execute a registered tool function.

        Public entry point. Behaviour is defined by
        :meth:`_execute_tool_impl`; this wrapper only resolves the ambient
        context marker and adds the optional FEAT-538 observer, being a
        direct pass-through when none is installed. Inside
        :func:`protected_dispatch` the bound identity and check are enforced
        on the effective tool name before any effect.

        The split exists so that dispatches which never reach a tool body
        — an unknown tool, a guardrail or grant denial, an authorization
        requirement — can be classified as unsuccessful **dispatch**
        outcomes with ``executed=False``. They must never receive a
        fictitious ``tool_started``: recording a start for a call that did
        not run would claim an execution that never happened and corrupt
        the journal's attempt counts.

        Args:
            tool_name: Name of the tool to execute.
            parameters: Tool parameters/arguments.
            permission_context: Optional permission context (see
                :meth:`_execute_tool_impl`). Under
                :func:`protected_dispatch`, ``None`` does not drop the bound
                identity and another user or tenant is rejected.
            return_tool_result: Opt-in full-result mode (FEAT-536).
            request_tools: Optional request-local tools, which take
                precedence over persistent registrations without modifying
                the manager registry.

        Returns:
            Exactly what :meth:`_execute_tool_impl` returns.

        Raises:
            PermissionError: A protected turn rejected the identity or has
                already ended; the turn's check may raise its own exception.
        """
        if permission_context is AMBIENT_PERMISSION_CONTEXT:
            permission_context = ambient_permission_context()
        observer = self._invocation_observer
        # Per-dispatch, never instance state: two concurrent dispatches on
        # one manager (or on a clone sharing tool instances) must not see
        # each other's observation.
        observation = _Observation() if observer is not None else None
        try:
            result = await self._execute_tool_impl(
                tool_name,
                parameters,
                permission_context,
                return_tool_result=return_tool_result,
                observation=observation,
                request_tools=request_tools,
            )
        except asyncio.CancelledError:
            raise
        except BaseException as exc:  # noqa: BLE001 — classify, then re-raise
            if observer is not None and observation is not None and not observation.executed:
                await observer.not_executed(tool_name, exception=exc)
            raise
        if isinstance(result, ToolResult) and result.status == "forbidden":
            binding = _protected_dispatch.get()
            if binding is not None:
                binding.outcome.denied = True
        if observer is not None and observation is not None and not observation.executed:
            await observer.not_executed(tool_name, value=result)
        return result

    async def _execute_tool_impl(
        self,
        tool_name: str,
        parameters: Dict[str, Any],
        permission_context: Optional["PermissionContext"] = None,
        *,
        return_tool_result: bool = False,
        observation: Optional["_Observation"] = None,
        request_tools: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        """Execute a registered tool function.

        The unchanged body of :meth:`execute_tool`. It is split out so the
        observer (FEAT-538) can classify *early returns* — an unknown tool
        or a guard denial — without any ``return`` inside this method
        needing to know the observer exists. Guard ordering, compression,
        envelopes and every early return here are byte-for-byte as they
        were before the observer was introduced.

        Args:
            tool_name: Name of the tool to execute.
            parameters: Tool parameters/arguments.
            permission_context: Optional permission context for enforcement.
                If provided, the TOOL_CALL guardrail pipeline, the
                configured ``ConfirmationGuard``, and (when a resolver is
                also set) the Layer 2 permission check all run for BOTH
                ``ToolDefinition`` and ``AbstractTool`` tools (FEAT-474 —
                enforcement parity). If not provided, no new enforcement
                occurs beyond what was already unconditional (e.g. an
                unconditional guardrail pipeline).
            return_tool_result: Keyword-only, opt-in (FEAT-536 TASK-2937).
                When ``False`` (default), behavior is byte-for-byte
                unchanged: raw values/exceptions/early statuses, guard
                order, compression and hook behavior are all preserved
                exactly as before this option existed. When ``True``,
                returns the full ``ToolResult`` envelope instead of the
                reduced payload — ``voice_text``/``display_data`` survive
                uncompressed, non-success statuses (``error``,
                ``forbidden``, ``not_found``, ``cancelled``, ``timeout``,
                ``pending``, ``authorization_required``, ...) are returned
                rather than raised/reduced, and the returned envelope is a
                copy with a distinct ``metadata`` dict — the tool-owned
                instance/envelope is never mutated. Uses the exact same
                dispatch and enforcement path exactly once; never executes
                the tool twice or bypasses the manager.
            request_tools: Optional request-local tools that take precedence
                over persistent registrations without mutating ``self._tools``.
                A key that is not its tool's name returns an error
                ``ToolResult`` before any guard runs (both modes).

        Returns:
            Tool execution result — a raw value/exception by default, or
            a ``ToolResult`` when ``return_tool_result=True``.

        Raises:
            ValueError: If tool not found or execution fails (default
                mode only — ``return_tool_result=True`` returns non-success
                statuses instead of raising, except for resolver/pipeline/
                dispatch exceptions and ``CancelledError``, which always
                propagate).
        """
        try:
            resolved_tool = self._resolve_execution_tool(tool_name, request_tools)
        except ValueError as exc:
            # A malformed request_tools overlay is a tool error, enveloped like an unknown tool.
            return ToolResult(success=False, status="error", error=str(exc), result=None)
        if resolved_tool is None:
            return ToolResult(success=False, status="not_found", error=f"Tool '{tool_name}' not found", result=None)
        # FEAT-536 TASK-2938: only set once the AbstractTool full-result
        # branch below has actually acquired the tool instance's lock —
        # released in the `finally` at the bottom of this method, covering
        # every exit path (return or exception) while it is held.
        full_result_lock: Optional[asyncio.Lock] = None
        try:
            tool = resolved_tool
            tool_kind = "tool_definition" if isinstance(tool, ToolDefinition) else "abstract_tool"

            # FEAT-1089: a protected turn is checked before anything else can have an
            # effect (guardrails, grants, confirmation, the tool body).
            binding = _protected_dispatch.get()
            # The policy may name the tool or the registry alias used to call it: check both.
            checked_names = tuple(dict.fromkeys((getattr(tool, "name", tool_name), tool_name)))
            if binding is not None:
                for checked_name in checked_names:
                    permission_context = await binding.authorize(checked_name, permission_context)

            # === TOOL_CALL guardrail pipeline (FEAT-406) ===
            # Policy-based pre-execution denial (e.g. PBAC). Runs FIRST —
            # before GrantGuard/ConfirmationGuard/the manager-level resolver
            # check — so a policy-doomed call never interrupts a human for
            # confirmation or consumes a grant. Hoisted above the
            # ToolDefinition/AbstractTool branch split (FEAT-474 G1/AC-2) so
            # BOTH tool kinds are covered — GuardrailContext only carries
            # tool_name/arguments/permission_context, nothing
            # tool-instance-specific, so this block moves verbatim. Purely
            # additive: without a pipeline (or an empty one) the path below
            # is unchanged (regression-safe).
            if self._tool_call_pipeline is not None and self._tool_call_pipeline.has_guardrails:
                from ..bots.guardrails.base import GuardrailContext, GuardrailStage

                tool_call_ctx = GuardrailContext(
                    stage=GuardrailStage.TOOL_CALL,
                    agent_name=tool_name,
                    tool_name=tool_name,
                    extras={
                        "permission_context": permission_context,
                        "tool_name": tool_name,
                        "arguments": parameters,
                    },
                )
                tool_call_outcome = await self._tool_call_pipeline.run(f"tool_call:{tool_name}", tool_call_ctx)
                if tool_call_outcome.blocked:
                    # Prefer the blocking guardrail's human-readable report
                    # message (e.g. PBACToolCallGuardrail's operator-authored
                    # denial text) over the bare category-label `reason` —
                    # this is what the LLM sees and verbalizes to the user.
                    error_message = tool_call_outcome.reason or "Policy denied"
                    for report in tool_call_outcome.flag_reports.values():
                        if isinstance(report, dict) and report.get("message"):
                            error_message = report["message"]
                            break
                    self._log_enforcement(
                        tool_name,
                        tool_kind,
                        "guardrail",
                        "deny",
                        permission_context,
                        error_message,
                    )
                    return ToolResult(
                        success=False,
                        status="forbidden",
                        error=error_message,
                        result=None,
                    )
            # === End TOOL_CALL guardrail pipeline ===

            if isinstance(tool, ToolDefinition):
                # === Confirmation guard check (FEAT-235) ===
                # Honors the @tool(requires_confirmation=True) API (FEAT-474
                # G2) — previously silently inert because routing_meta was
                # dropped at registration (fixed by TASK-2579). Purely
                # additive: without a configured guard the path is unchanged.
                if self._confirmation_guard is not None:
                    confirm_decision = await self._confirmation_guard.confirm(
                        tool=tool,
                        parameters=parameters,
                        permission_context=permission_context,
                    )
                    if not confirm_decision.allowed:
                        if binding is not None:
                            binding.outcome.denied = True
                        self._log_enforcement(
                            tool_name,
                            tool_kind,
                            "confirmation",
                            "deny",
                            permission_context,
                            confirm_decision.reason,
                        )
                        return ToolResult(
                            success=False,
                            status=confirm_decision.status,  # "cancelled" | "timeout"
                            error=f"Confirmation {confirm_decision.status}: {confirm_decision.reason}",
                            result=None,
                        )
                    self._log_enforcement(
                        tool_name,
                        tool_kind,
                        "confirmation",
                        "allow",
                        permission_context,
                        confirm_decision.reason,
                    )
                    if confirm_decision.parameters is not None:
                        # Use the (possibly edited and re-validated) parameters
                        parameters = confirm_decision.parameters
                    # The human wait may outlast the grant: check again before the body runs.
                    if binding is not None:
                        for checked_name in checked_names:
                            await binding.authorize(checked_name, permission_context)
                # === End confirmation guard ===

                # === Manager-level Layer 2 resolver check (FEAT-474 G1/G3) ===
                # Plain @tool functions cannot receive the `_permission_context`/
                # `_resolver` kwargs the way AbstractTool.execute() does, so
                # the check runs here instead. Fail-open gate mirrors
                # abstract.py:875 byte-for-byte: no context OR no resolver ⇒
                # zero new behaviour (AC-4). Resolver exceptions propagate —
                # no silent fail-open (spec §7 gotcha).
                if permission_context is not None and self._resolver is not None:
                    required = getattr(tool, "required_permissions", set()) or set()
                    allowed = await self._resolver.can_execute(permission_context, tool.name, required)
                    if not allowed:
                        self._log_enforcement(
                            tool_name,
                            tool_kind,
                            "resolver",
                            "deny",
                            permission_context,
                            "permission denied",
                        )
                        return ToolResult(
                            success=False,
                            status="forbidden",
                            result=None,
                            error=f"Permission denied: '{tool.name}' requires {required}",
                            metadata={
                                "tool_name": tool.name,
                                "user_id": getattr(permission_context, "user_id", None),
                                "required_permissions": list(required),
                            },
                        )
                    self._log_enforcement(
                        tool_name,
                        tool_kind,
                        "resolver",
                        "allow",
                        permission_context,
                        None,
                    )
                # === End manager-level Layer 2 resolver check ===

                if return_tool_result:
                    # Opt-in mode (TASK-2937): normalize a raw return into
                    # ToolResult(status="success", result=value); preserve
                    # an already-returned ToolResult as-is. Do not
                    # interpret an arbitrary business dict as an envelope
                    # merely because it has similar keys — only an actual
                    # ToolResult instance is treated as one. Retain the
                    # existing plain-function processing behavior: no
                    # AbstractTool compression pipeline or result hooks
                    # are added to plain-function execution in either
                    # mode. Offload a synchronous function to a thread so
                    # it cannot block the event loop; default mode below
                    # remains unchanged (inline synchronous call).
                    if asyncio.iscoroutinefunction(tool.function):
                        full_result = await self._observed(observation, tool_name, lambda: tool.function(**parameters))
                    else:
                        full_result = await self._observed(
                            observation, tool_name, lambda: asyncio.to_thread(tool.function, **parameters)
                        )

                    self.logger.debug("Executed tool %r with parameters: %s", tool_name, parameters)
                    if isinstance(full_result, ToolResult):
                        # Code-review finding (FEAT-536 completion): a
                        # plain @tool-decorated function CAN return a
                        # ToolResult carrying voice_text/display_data
                        # directly (TASK-2939's own test fixtures do this)
                        # — this path previously returned it with ZERO
                        # TOOL_OUTPUT guardrail/redaction processing,
                        # unlike the AbstractTool branch below. A
                        # ToolDefinition has no per-tool guard state of
                        # its own, so use the MANAGER's own
                        # enable_redaction/_tool_output_pipeline — the
                        # same values register_tool()/add_tool() stamp
                        # onto every AbstractTool instance it owns.
                        if full_result.voice_text is not None or full_result.display_data is not None:
                            guard_meta: Dict[str, Any] = dict(full_result.metadata) if full_result.metadata else {}
                            guarded_voice, guarded_display = await self._apply_output_guards(
                                self.enable_redaction,
                                self._tool_output_pipeline,
                                tool_name,
                                full_result.voice_text,
                                full_result.display_data,
                                guard_meta,
                            )
                            return full_result.model_copy(
                                update={
                                    "voice_text": guarded_voice,
                                    "display_data": guarded_display,
                                    "metadata": guard_meta,
                                }
                            )
                        return full_result
                    return ToolResult(status="success", result=full_result)

                if asyncio.iscoroutinefunction(tool.function):
                    result = await self._observed(observation, tool_name, lambda: tool.function(**parameters))
                else:
                    result = await self._observed(
                        observation, tool_name, lambda: tool.function(**parameters), sync=True
                    )

                self.logger.debug("Executed tool %r with parameters: %s", tool_name, parameters)
                return result

            elif isinstance(tool, AbstractTool):
                if return_tool_result:
                    # FEAT-536 TASK-2938: serialize complete-result calls to
                    # THIS instance — through `tool.execute()` (which sets
                    # the shared `_current_pctx`) through result copying in
                    # `_finish_abstract_tool_full_result()` — because a
                    # `ToolManager.clone()` shares tool *instances* by
                    # reference across managers. Different tool instances
                    # never contend for each other's lock. Assign to the
                    # outer `full_result_lock` only AFTER a successful
                    # acquire, so a cancellation while waiting never
                    # attempts to release a lock this call never held.
                    _fr_lock = tool._get_full_result_lock()
                    await _fr_lock.acquire()
                    full_result_lock = _fr_lock
                # FEAT-932: this manager's redaction flag and TOOL_OUTPUT
                # pipeline travel with THIS call (`_call_tool_execute` binds
                # them around `tool.execute()`); nothing is stamped onto the
                # shared instance, so a concurrent dispatch through another
                # manager can neither replace nor inherit them.
                output_guards = self._output_guards_for(tool)
                # FEAT-933: likewise this dispatch's execution route — this manager's own when its policy matches,
                # else the tool's registration fallback — resolved per call and bound to this instance around
                # `tool.execute()`; `None` runs it in-process.
                execution_route = self._execution_route_for(tool)

                # === Grant guard check (FEAT-211) ===
                # If a GrantGuard is configured and the tool requires a grant,
                # authorize before dispatching to tool.execute().
                # This is purely additive: without a guard the path is unchanged.
                if self._grant_guard is not None:
                    decision = await self._grant_guard.authorize(
                        tool=tool,
                        parameters=parameters,
                        permission_context=permission_context,
                    )
                    if not decision.allowed:
                        self._log_enforcement(
                            tool_name,
                            tool_kind,
                            "grant",
                            "deny",
                            permission_context,
                            decision.reason,
                        )
                        return ToolResult(
                            success=False,
                            status="forbidden",
                            error=f"Grant denied: {decision.reason}",
                            result=None,
                        )
                # === End grant guard ===

                # === Confirmation guard check (FEAT-235) — see _confirm_call ===
                refusal, parameters, approved = await self._confirm_call(
                    tool, tool_name, tool_kind, parameters, permission_context
                )
                if refusal is not None:
                    if binding is not None:
                        binding.outcome.denied = True
                    return refusal
                # === End confirmation guard ===

                # A grant or confirmation wait may outlast the permission: check again before the body runs.
                if binding is not None and (self._grant_guard is not None or self._confirmation_guard is not None):
                    for checked_name in checked_names:
                        await binding.authorize(checked_name, permission_context)

                # FEAT-1036: authorized success reuse. The lookup runs only after the grant and
                # confirmation guards above, and only when the Layer 2 resolver and the TOOL_OUTPUT
                # guards are both absent — they run inside `_call_tool_execute`/`tool.execute`, so a
                # hit that skipped execution could skip them too (spec §2: when authorization and
                # output controls cannot both run on a hit, the memo is bypassed).
                from ..clients.tool_loop_guard import active_efficiency_guard  # lazy: avoids clients<->tools cycle

                _eff_guard = active_efficiency_guard()
                _memo_key: Optional[str] = None
                _memo_hit: Optional[ToolResult] = None
                # ToolOutputGuards is a NamedTuple (always truthy): the guards only count when
                # redaction is on or a pipeline with real guardrails is bound for this dispatch.
                _output_guards_active = bool(output_guards) and (
                    output_guards.enable_redaction
                    or (output_guards.pipeline is not None and getattr(output_guards.pipeline, "has_guardrails", False))
                )
                if _eff_guard is not None and self._resolver is None and not _output_guards_active:
                    try:
                        _evidence_scope = tool.evidence_scope()
                    except Exception:  # noqa: BLE001 - an untrusted scope disables reuse, never the call
                        _evidence_scope = None
                    if isinstance(_evidence_scope, str) and _evidence_scope:
                        _auth_scope = (
                            f"u={getattr(permission_context, 'user_id', None)}"
                            f"|t={getattr(permission_context, 'tenant_id', None)}"
                            f"|c={getattr(permission_context, 'channel', None)}"
                        )
                        _memo_key = self._success_key(tool, parameters, f"{_evidence_scope}|{_auth_scope}")
                        if _memo_key is not None:
                            _memo_hit = _eff_guard.memo_get(_memo_key)

                # Propagate permission context and resolver to tool.execute()
                # for Layer 2 enforcement
                exec_kwargs = dict(parameters)
                if permission_context is not None:
                    exec_kwargs["_permission_context"] = permission_context
                if self._resolver is not None:
                    exec_kwargs["_resolver"] = self._resolver
                # FEAT-264: propagate credential broker + identity context
                if self._broker is not None:
                    exec_kwargs["_broker"] = self._broker
                    # channel and user_id from permission_context if available
                    if permission_context is not None:
                        exec_kwargs.setdefault("_cred_channel", getattr(permission_context, "channel", "unknown"))
                        exec_kwargs.setdefault("_cred_user_id", getattr(permission_context, "user_id", None))

                if _memo_hit is not None:
                    # Reuse the stored copy instead of executing; every post-processing step below
                    # (full-result finish, forbidden/error handling, compression) still runs on it.
                    self.logger.debug("Reused successful read for %s (FEAT-1036 memo hit)", tool_name)
                    result = _memo_hit
                else:
                    result = await self._observed(
                        observation,
                        tool_name,
                        lambda: self._call_tool_execute(
                            tool, exec_kwargs, parameters, approved, guards=output_guards, route=execution_route
                        ),
                        gated=True,
                    )

                if _eff_guard is not None:
                    # FEAT-1036: store a qualifying success, invalidate the memo on any mutation and
                    # record every trusted dispatch for the round coverage decision (spec §2).
                    if _memo_hit is None and _memo_key is not None and isinstance(result, ToolResult):
                        _eff_guard.memo_put(_memo_key, result)
                    if not getattr(tool, "read_only", False):
                        _eff_guard.memo_invalidate()
                    _eff_guard.record_round_result(tool, result)

                if return_tool_result:
                    # Opt-in complete-result mode (TASK-2937): use the same
                    # dispatch above exactly once — never re-execute the
                    # tool or bypass the manager.
                    return await self._finish_abstract_tool_full_result(
                        tool_name, tool, tool_kind, result, permission_context
                    )

                # Handle ToolResult objects
                if isinstance(result, ToolResult):
                    # Return forbidden results directly without post-processing.
                    # This status is only ever produced by AbstractTool.execute()'s
                    # own Layer 2 resolver check (abstract.py ~875-890) — log it
                    # through the shared helper so resolver denials are uniformly
                    # observable on BOTH branches (FEAT-474 G6/AC-9), even though
                    # the check itself intentionally stays inside AbstractTool
                    # (no duplicate manager-level check — see spec §6).
                    if result.status == "forbidden":
                        self._log_enforcement(
                            tool_name,
                            tool_kind,
                            "resolver",
                            "deny",
                            permission_context,
                            result.error,
                        )
                        return result
                    if result.status == "error":
                        # FEAT-380 (TASK-1953): tee the discarded payload
                        # BEFORE raising — `result.result` would otherwise
                        # be lost entirely with no way to recover it. The
                        # raise below is unchanged (same type/message);
                        # this is purely additive and never observable to
                        # existing callers. Guarded defensively: a broken
                        # tee (e.g. `_bind_compression_tee()` raising while
                        # scanning tools) must never replace/mask the
                        # original `result.error` (code-review fix).
                        try:
                            self._bind_compression_tee()
                            await self._compression_tee.store(tool_name, result.result, "error")
                        except Exception as tee_exc:  # noqa: BLE001
                            self.logger.warning(
                                "Compression tee failed while capturing " "error payload for %s: %s",
                                tool_name,
                                tee_exc,
                            )
                        raise ValueError(result.error)
                    out = result.result
                    # `result.metadata` defaults to `{}` via Pydantic's
                    # `default_factory=dict` — never `None` — but `X or {}`
                    # would still swap it for a NEW dict whenever it's
                    # falsy (i.e. every time it's empty, the common case),
                    # silently breaking the aliasing the comment below
                    # relies on. Only substitute a fresh dict when the
                    # attribute is genuinely absent/`None` (code-review fix).
                    meta = getattr(result, "metadata", None)
                    if meta is None:
                        meta = {}
                else:
                    out = result
                    meta = {}
                self._postprocess_result(tool_name, out, meta)
                # Collect the tool's source_documents for the current turn
                # (no-op when no turn is bound). Direct call, not a result
                # hook: ToolManager.clone() drops hooks, sessions run on clones.
                record_tool_sources(meta)
                self._run_result_hooks(tool_name, out, meta)

                # FEAT-380: compression stage runs AFTER extraction/hooks,
                # which both observed the ORIGINAL payload above (Q1) — this
                # is the only place tool results are compressed (G1). The
                # stage never raises; on any gate/error/passthrough it
                # returns `out` unchanged plus a `compression_skipped`
                # reason. `meta` is the same object as `result.metadata`
                # when `result` is a ToolResult, so merging here makes the
                # `_compressed` marker travel with it.
                self._bind_compression_tee()
                out, comp_meta = await self._compression_stage.run(
                    tool_name,
                    out,
                    status=result.status if isinstance(result, ToolResult) else "success",
                    metadata=meta,
                    return_direct=getattr(tool, "return_direct", False),
                )
                meta.update(comp_meta)
                return out
            else:
                raise ValueError(f"Unknown tool type: {type(tool)}")
        except (AuthorizationRequired, CredentialRequired) as auth_exc:
            payload = (
                auth_exc.to_payload(tool_name=tool_name)
                if isinstance(auth_exc, CredentialRequired)
                else auth_exc.to_payload()
            )
            self.logger.info(
                "Authorization required for tool %s: provider=%s",
                tool_name,
                payload.provider,
            )
            record_auth_requirement(payload)
            return ToolResult(
                success=False,
                status="authorization_required",
                result=None,
                error=payload.message,
                metadata=payload.model_dump(),
            )
        except Exception as e:
            self.logger.error("Error executing tool %s: %s", tool_name, e)
            raise
        finally:
            # FEAT-536 TASK-2938: release the complete-result lock (if this
            # call actually acquired one) on every exit path — normal
            # return, early guard-denial return, or an exception/
            # CancelledError propagating out of the try block above.
            if full_result_lock is not None:
                full_result_lock.release()

    async def register_a2a_agent(self, url: str) -> RegisteredAgent:
        """
        Register an A2A agent by its URL.

        Args:
            url (str): The base URL of the A2A agent.

        Returns:
            RegisteredAgent: The registered agent object.

        Raises:
            Exception: If registration fails or agent is unreachable.
        """
        url = url.rstrip("/")
        agent_url = f"{url}/.well-known/agent.json"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(agent_url) as response:
                    if response.status != 200:
                        raise ValueError(f"Failed to fetch agent card: {response.status}")

                    data = await response.json()
                    card = AgentCard.from_dict(data)
                    card.url = url  # Ensure URL is set to the base URL

                    agent = RegisteredAgent(url=url, card=card)

                    self._registered_agents[card.name] = agent
                    self.logger.info("Registered A2A agent: %s (%s)", card.name, url)
                    return agent

        except Exception as e:
            self.logger.error("Error registering A2A agent from %s: %s", url, e)
            raise

    def get_a2a_agents(self) -> List[RegisteredAgent]:
        """Get all registered A2A agents."""
        return list(self._registered_agents.values())

    def get_by_skill(self, skill: str) -> List[RegisteredAgent]:
        """
        Get agents that have a specific skill (by ID or name substring).
        """
        results = []
        skill_lower = skill.lower()
        for agent in self._registered_agents.values():
            for s in agent.card.skills:
                if skill_lower in s.id.lower() or skill_lower in s.name.lower():
                    results.append(agent)
                    break
        return results

    def get_by_tag(self, tag: str) -> List[RegisteredAgent]:
        """Get agents that have a specific tag."""
        results = []
        tag_lower = tag.lower()
        for agent in self._registered_agents.values():
            # Check agent tags
            if any(tag_lower == t.lower() for t in agent.card.tags):
                results.append(agent)
                continue
            # Check skill tags
            for s in agent.card.skills:
                if any(tag_lower == t.lower() for t in s.tags):
                    results.append(agent)
                    break
        return results

    def search_a2a_agents(self, query: str) -> List[RegisteredAgent]:
        """
        Search agents by name, description, tags, or skills.
        """
        results = []
        q = query.lower()
        for agent in self._registered_agents.values():
            # Search in agent metadata and tags
            if (
                q in agent.card.name.lower()
                or q in agent.card.description.lower()
                or any(q in t.lower() for t in agent.card.tags)
            ):
                results.append(agent)
                continue

            # Search in skills
            found_in_skills = False
            for s in agent.card.skills:
                if q in s.name.lower() or q in s.description.lower() or any(q in t.lower() for t in s.tags):
                    found_in_skills = True
                    break

            if found_in_skills:
                results.append(agent)

        return results

    def list_a2a_agents(self) -> List[str]:
        """List names of registered A2A agents."""
        return list(self._registered_agents.keys())

    async def execute_tool_call(
        self,
        content_block: Dict[str, Any],
        permission_context: Optional["PermissionContext"] = None,
    ) -> Dict[str, Any]:
        """Execute a single tool call and return the result.

        Args:
            content_block: Tool-use content block with ``name``, ``input``,
                and ``id`` keys.
            permission_context: Optional permission context, forwarded to
                ``execute_tool()`` for enforcement (FEAT-474 G7). Fail-open
                default preserved when omitted.
        """
        tool_name = content_block["name"]
        tool_input = content_block["input"]
        tool_id = content_block["id"]

        try:
            tool_result = await self.execute_tool(tool_name, tool_input, permission_context=permission_context)
            return {"type": "tool_result", "tool_use_id": tool_id, "content": str(tool_result)}
        except BudgetError:
            raise  # FEAT-550 §3 M3: never serialize budget control as model input
        except Exception as e:
            # FEAT-951: a failed HITL audit write stops the turn.
            from ..human.journal import HitlAuditUnavailable

            if isinstance(e, HitlAuditUnavailable):
                raise
            return {"type": "tool_result", "tool_use_id": tool_id, "is_error": True, "content": str(e)}

    async def _apply_output_guards(
        self,
        enable_redaction: bool,
        pipeline: Optional[Any],
        tool_name: str,
        voice_text: Optional[str],
        display_data: Optional[Dict[str, Any]],
        meta: Dict[str, Any],
    ) -> tuple[Optional[str], Optional[Dict[str, Any]]]:
        """Run ``voice_text``/``display_data`` through a TOOL_OUTPUT
        guard/redaction pipeline (FEAT-536 TASK-2938; hardened post-review
        to close a guardrail-bypass gap).

        Shared by every ``return_tool_result=True`` code path in this
        module: the success and non-success branches of
        :meth:`_finish_abstract_tool_full_result` (``AbstractTool``/
        ``ToolkitTool``, passing this manager's guards for that tool —
        :meth:`_output_guards_for`, FEAT-932) — so a non-success
        envelope that happens to carry these fields is never returned
        unguarded just because today's in-tree consumers
        (``_map_tool_result_to_nova``, ``LiveToolAdapter.execute_tool``)
        both happen to gate on ``status == "success"`` before reading
        them — and the plain-``ToolDefinition`` (``@tool``-decorated
        function) branch of :meth:`execute_tool`, which has no per-tool
        guard state of its own and passes the MANAGER's own
        ``self.enable_redaction``/``self._tool_output_pipeline`` instead
        (the same values ``register_tool()``/``add_tool()`` stamp onto
        every ``AbstractTool`` instance it owns) — closing the gap where a
        plain-function voice tool previously bypassed output guardrails
        entirely in complete-result mode.

        Args:
            enable_redaction: The caller's (tool- or manager-level) redaction flag.
            pipeline: The caller's (tool- or manager-level) TOOL_OUTPUT pipeline, or ``None``.
            tool_name: Registered tool name (only used for logging/guard
                context, never for dispatch here).
            voice_text: The candidate spoken text, or ``None``.
            display_data: The candidate visual payload, or ``None``.
            meta: Metadata dict to update in place with any
                ``guardrails``/``output_guard_errors`` bookkeeping.

        Returns:
            ``(voice_text, display_data)`` — guarded/redacted, or
            suppressed (``None``) if guard processing failed or changed
            the field's expected shape. Unchanged (pass-through) when no
            guard/redaction is configured.
        """
        if voice_text is None and display_data is None:
            return voice_text, display_data
        has_guardrails = pipeline is not None and pipeline.has_guardrails
        if not (enable_redaction or has_guardrails):
            return voice_text, display_data

        flag_reports: Dict[str, Dict[str, Any]] = {}
        output_guard_errors: Dict[str, str] = {}

        if voice_text is not None:
            try:
                processed_voice, reports = await _run_tool_output_guardrails(pipeline, voice_text, tool_name)
                if isinstance(processed_voice, str):
                    voice_text = processed_voice
                    flag_reports.update(reports)
                else:
                    # Guardrail processing changed the field's shape
                    # (should not happen for a str input, but never
                    # forward an unexpected type) — suppress rather than
                    # risk leaking it raw.
                    voice_text = None
                    output_guard_errors["voice_text"] = "suppressed: unexpected type after guard processing"
            except Exception as guard_exc:  # noqa: BLE001
                self.logger.warning(
                    "Output guardrail failed for voice_text on %s: %s",
                    tool_name,
                    guard_exc,
                )
                voice_text = None
                output_guard_errors["voice_text"] = f"suppressed: {guard_exc}"

        if display_data is not None:
            try:
                processed_display, reports = await _run_tool_output_guardrails(pipeline, display_data, tool_name)
                if isinstance(processed_display, dict):
                    display_data = processed_display
                    flag_reports.update(reports)
                else:
                    # Lost its dict shape after blocking/redaction —
                    # suppress rather than forward the original unsafe
                    # (or now-malformed) value.
                    display_data = None
                    output_guard_errors["display_data"] = "suppressed: not a dict after guard processing"
            except Exception as guard_exc:  # noqa: BLE001
                self.logger.warning(
                    "Output guardrail failed for display_data on %s: %s",
                    tool_name,
                    guard_exc,
                )
                display_data = None
                output_guard_errors["display_data"] = f"suppressed: {guard_exc}"

        if flag_reports:
            meta.setdefault("guardrails", {}).update(flag_reports)
        if output_guard_errors:
            meta["output_guard_errors"] = output_guard_errors

        return voice_text, display_data

    async def _finish_abstract_tool_full_result(
        self,
        tool_name: str,
        tool: "AbstractTool",
        tool_kind: str,
        result: ToolResult,
        permission_context: Optional["PermissionContext"],
    ) -> ToolResult:
        """Opt-in complete-result finish for ``AbstractTool``/``ToolkitTool``.

        (FEAT-536 TASK-2937.) Called once, immediately after
        ``tool.execute()`` in ``execute_tool(..., return_tool_result=True)``
        — never a second dispatch. Mirrors the default-mode postprocess /
        result-hooks / compression pipeline (see the ``isinstance(result,
        ToolResult)`` block right below this method) but returns the full
        envelope instead of the reduced ``result.result`` payload:

        - ``forbidden``: returned as-is (already logged by
          ``AbstractTool.execute()``'s own Layer 2 resolver check —
          logged here the same way the default branch does, for
          uniform observability, FEAT-474 G6).
        - Any other non-success envelope (``status != "success"`` or
          ``success is not True`` — e.g. ``error``, ``pending``,
          ``cancelled``, ``timeout``, ``not_found``,
          ``authorization_required``): returned as-is, full
          status/error/metadata intact. Never turned into success merely
          because ``result`` is empty; no success hooks run. The existing
          error-payload capture (tee) still runs for ``status == "error"``
          — matching the default branch's tee-before-raise — but the
          envelope is *returned*, not raised as ``ValueError``.
        - Successful envelope (``status == "success" and success is
          True``): extraction/result hooks observe the original payload
          exactly once, before compression — on a **copied** metadata
          dict so the tool-owned envelope's ``metadata`` is never
          mutated. Compression runs on ``result`` only;
          ``voice_text``/``display_data`` are never compressed but DO
          run through THIS manager's TOOL_OUTPUT guard/redaction helper
          (FEAT-536 TASK-2938) with ``self._output_guards_for(tool)`` —
          the same guards (FEAT-932) ``AbstractTool.execute()`` already
          applied inside this dispatch to
          ``result``/``error``/``metadata`` (never processed twice here;
          only the two newly-exposed fields are handled in this method).
          A ``display_data`` value that no longer has dict shape after
          guardrail processing is suppressed (``None``) rather than
          forwarded; a field whose processing itself raises is likewise
          suppressed and a controlled note is added to
          ``metadata["output_guard_errors"]`` — the original unsafe value
          is never returned. Returns ``result.model_copy(update=...)`` —
          a new envelope, not the original instance.

        Args:
            tool_name: Registered tool name (dispatch key).
            tool: The ``AbstractTool``/``ToolkitTool`` instance just executed.
            tool_kind: ``"abstract_tool"`` (for ``_log_enforcement``).
            result: The ``ToolResult`` returned by ``tool.execute()``.
            permission_context: The context passed to ``execute_tool()``,
                forwarded to ``_log_enforcement`` for the forbidden case.

        Returns:
            The full ``ToolResult`` envelope to return to the caller.
        """
        if result.status == "forbidden":
            self._log_enforcement(
                tool_name,
                tool_kind,
                "resolver",
                "deny",
                permission_context,
                result.error,
            )
            return result

        is_successful = result.status == "success" and result.success is True
        if not is_successful:
            if result.status == "error":
                # Preserve the existing error-payload capture hook (tee)
                # where it applies — the full-mode envelope is returned
                # (not raised), so the payload would otherwise never be
                # teed anywhere else.
                try:
                    self._bind_compression_tee()
                    await self._compression_tee.store(tool_name, result.result, "error")
                except Exception as tee_exc:  # noqa: BLE001
                    self.logger.warning(
                        "Compression tee failed while capturing error payload for %s: %s",
                        tool_name,
                        tee_exc,
                    )
            # Code-review finding (FEAT-536 completion): a non-success
            # ToolResult is not schema-forbidden from carrying voice_text/
            # display_data. Every current in-tree consumer
            # (_map_tool_result_to_nova, LiveToolAdapter.execute_tool)
            # already gates on status=="success" before ever reading
            # either field, so this is currently unreachable in
            # practice — but this is a public, reusable ToolManager API
            # (return_tool_result=True), so route both fields through the
            # same output-guard helper here too, defensively, rather than
            # relying on every future caller to re-derive that gate.
            if result.voice_text is not None or result.display_data is not None:
                non_success_meta: Dict[str, Any] = dict(result.metadata) if result.metadata else {}
                non_success_guards = self._output_guards_for(tool)
                guarded_voice, guarded_display = await self._apply_output_guards(
                    non_success_guards.enable_redaction,
                    non_success_guards.pipeline,
                    tool_name,
                    result.voice_text,
                    result.display_data,
                    non_success_meta,
                )
                return result.model_copy(
                    update={
                        "voice_text": guarded_voice,
                        "display_data": guarded_display,
                        "metadata": non_success_meta,
                    }
                )
            return result

        out = result.result
        # Distinct metadata dict: hooks/compression mutate this copy, never
        # the tool-owned `result.metadata` object.
        meta: Dict[str, Any] = dict(result.metadata) if result.metadata else {}
        self._postprocess_result(tool_name, out, meta)
        # Collect the tool's source_documents for the current turn (see the
        # default-mode branch above for why this is not a result hook).
        record_tool_sources(meta)
        self._run_result_hooks(tool_name, out, meta)

        self._bind_compression_tee()
        compressed_out, comp_meta = await self._compression_stage.run(
            tool_name,
            out,
            status=result.status,
            metadata=meta,
            return_direct=getattr(tool, "return_direct", False),
        )
        meta.update(comp_meta)

        # voice_text/display_data are intentionally NOT passed through
        # compression, but — when output guardrails/redaction are
        # configured for this tool — DO go through the same TOOL_OUTPUT
        # guard helper `AbstractTool.execute()` already applies to
        # result/error/metadata (FEAT-536 TASK-2938). This is the ONLY
        # place these two newly-exposed fields are processed on the
        # success path; result/error/metadata are never re-processed here
        # (already handled once inside `tool.execute()` above, before this
        # method ran). `_apply_output_guards()` is shared with the
        # non-success branch above and the plain-``ToolDefinition`` full-
        # result path in ``execute_tool()`` (code-review finding). The guards
        # are this manager's (FEAT-932), not whatever the shared instance
        # was last stamped with.
        guards = self._output_guards_for(tool)
        voice_text, display_data = await self._apply_output_guards(
            guards.enable_redaction, guards.pipeline, tool_name, result.voice_text, result.display_data, meta
        )

        return result.model_copy(
            update={
                "result": compressed_out,
                "metadata": meta,
                "voice_text": voice_text,
                "display_data": display_data,
            }
        )

    def _postprocess_result(self, tool_name: str, out: Any, meta: Dict[str, Any]) -> None:
        """Auto-share DataFrame outputs and push to PythonPandasTool."""
        try:
            if not self.auto_share_dataframes:
                return
            # Handle single DF
            if isinstance(out, pd.DataFrame):
                # Prefer a semantic name when metadata exists
                base = meta.get("query_slug") or meta.get("name") or tool_name
                df_name = self._unique_df_name(base)
                self.share_dataframe(df_name, out, meta)
                return
            # Handle tuple or dict containers that embed a DataFrame under 'result'
            if isinstance(out, dict) and "result" in out and isinstance(out["result"], pd.DataFrame):
                base = meta.get("query_slug") or meta.get("name") or tool_name
                df_name = self._unique_df_name(base)
                self.share_dataframe(df_name, out["result"], meta)
        except Exception as e:
            self.logger.debug("No DF shared for %s: %s", tool_name, e)

    def _unique_df_name(self, base: str) -> str:
        base = (base or "df").replace(" ", "_").lower()
        name = base
        i = 1
        while name in self._shared["dataframes"]:
            i += 1
            name = f"{base}_{i}"
        return name

    def _registered_toolkit_owners(self) -> List["AbstractToolkit"]:
        """Return unique toolkit owners of registered tools in registration order."""
        owners: List[Any] = []
        seen: Set[int] = set()
        for tool in self._tools.values():
            owner = get_toolkit_owner(tool)
            if owner is None or id(owner) in seen:
                continue
            seen.add(id(owner))
            owners.append(owner)
        return owners

    def find_registered_toolkit(
        self,
        toolkit_cls: type,
        *,
        tool_prefix: Optional[str] = None,
    ) -> Optional["AbstractToolkit"]:
        """Return the first registered instance of ``toolkit_cls``, or ``None``.

        Matches on the exact class and, when ``tool_prefix`` is given, on an
        equal prefix. A ``None`` prefix means that no prefix filter is applied.

        Args:
            toolkit_cls: The toolkit class to find.
            tool_prefix: Optional prefix filter.

        Returns:
            The first matching registered toolkit, or ``None``.
        """
        for owner in self._registered_toolkit_owners():
            if type(owner) is not toolkit_cls:
                continue
            if tool_prefix is not None and owner.tool_prefix != tool_prefix:
                continue
            return owner
        return None

    def _match_registered_toolkit(self, toolkit_cls: type, tool_prefix: Optional[str]) -> Optional["AbstractToolkit"]:
        """Return an exact-class and exact-prefix registered toolkit, if any."""
        for owner in self._registered_toolkit_owners():
            if type(owner) is toolkit_cls and owner.tool_prefix == tool_prefix:
                return owner
        return None

    def _registered_tools_of(self, owner: "AbstractToolkit") -> List[AbstractTool]:
        """Return tools registered from ``owner`` in registration order."""
        return [tool for tool in self._tools.values() if get_toolkit_owner(tool) is owner]

    def _keep_first(self, existing: "AbstractToolkit", candidate: Optional["AbstractToolkit"]) -> List[AbstractTool]:
        """Log a keep-first skip and return the existing owner's tools."""
        if candidate is not None and candidate is not existing:
            self.logger.warning(
                "Toolkit %s (tool_prefix=%r) is already registered; keeping the first instance "
                "and ignoring the new one.",
                type(existing).__name__,
                existing.tool_prefix,
            )
        else:
            self.logger.debug(
                "Toolkit %s (tool_prefix=%r) is already registered; keeping the first instance.",
                type(existing).__name__,
                existing.tool_prefix,
            )
        return self._registered_tools_of(existing)

    def _find_working_memory_toolkit(self) -> Optional[Any]:
        """Locate an already-registered ``WorkingMemoryToolkit`` instance.

        FEAT-380 (TASK-1953): the compression tee is a CONSUMER of
        ``WorkingMemoryToolkit`` — it never constructs one. A toolkit's
        methods each register as an individual ``ToolkitTool`` whose
        ``bound_method.__self__`` is the owning toolkit instance, so we
        scan the registered tools for one owned by a ``WorkingMemoryToolkit``.

        Returns:
            The registered ``WorkingMemoryToolkit`` instance, or ``None``
            if none is registered.
        """
        from .working_memory import WorkingMemoryToolkit

        for tool in self._tools.values():
            owner = get_toolkit_owner(tool)
            if isinstance(owner, WorkingMemoryToolkit):
                return owner
        return None

    def _bind_compression_tee(self) -> None:
        """(Re)bind the compression tee to the currently-registered
        ``WorkingMemoryToolkit`` (if any).

        Cheap (a scan over ``self._tools``) and called once per
        ``execute_tool()`` invocation that reaches the tee, since a
        ``WorkingMemoryToolkit`` may be registered at any point after the
        manager (and its ``CompressionTee``) is constructed.
        """
        self._compression_tee.bind_working_memory(self._find_working_memory_toolkit())

    def tool_count(self) -> int:
        """Get the number of registered tools."""
        return len(self._tools)

    def clone(self, *, include_search_tool: bool = False) -> "ToolManager":
        """Return a new ``ToolManager`` sharing this manager's tool registrations.

        Designed for per-user session isolation (Telegram, MS Teams, Slack,
        HTTP) where every user must get their own manager so credential
        state cached on the manager cannot leak across concurrent users.
        The cloned manager reuses the same tool *instances* by reference
        so LLM schemas stay identical — credential isolation is expected
        to happen at the tool-invocation layer via ``CredentialResolver``.

        Not cloned (each user gets a fresh, independent copy):
            - ``_shared`` (dataframe registry)
            - ``_registered_agents`` (per-session agent bindings)
            - ``_result_hooks``
            - ``_wired_toolkits`` (auto-wire tracking)
            - MCP state initialised by ``_init_mcp``
            - FEAT-380 compression metrics/circuit-breaker state
              (``_compression_router`` and ``_compression_stage``'s router):
              one user's degraded codec must never leak into another's
              session. The ``_compression_registry`` (parsed TOML config)
              IS shared by reference — schemas must stay identical across
              users, and re-parsing per clone would be wasted I/O.
            - FEAT-380 ``_compression_tee`` (TASK-1953): each clone gets its
              own tee (fresh retention/counters) from its own ``__init__``,
              (re)bound to whatever ``WorkingMemoryToolkit`` THAT clone has
              registered — a shared tee would let one session's teed
              payloads evict another's.

        Carried by reference (the owning bot's guardrail configuration —
        a clone must never be a way around it):
            - ``_tool_call_pipeline`` (PA-10, TOOL_CALL guardrails)
            - ``enable_redaction`` and ``_tool_output_pipeline`` (FEAT-932,
              TOOL_OUTPUT guards; applied per dispatch, never stamped onto
              the shared tool instances)
            - ``_execution_policy`` (FEAT-933, executor routing; resolved per
              dispatch, not owned by the clone, so its ``close_executors()``
              leaves the bot's executors open)

        Registration callbacks are copied into an independent ``_registration_hooks``
        list, so later tools retain the owning agent's lazy bindings without sharing
        mutable hook collections or capturing session catalogs.

        Args:
            include_search_tool: Whether the clone should auto-register the
                ``search_tools`` meta-tool. Defaults to ``False`` so the
                copy inherits exactly the tools the original carries,
                avoiding a duplicate registration when the original
                already included it.

        Returns:
            A new ``ToolManager`` whose ``_tools`` dict holds the same
            references as this one but whose mutable state is independent.
        """
        new_tm = ToolManager(
            logger=self.logger,
            debug=self._debug,
            include_search_tool=include_search_tool,
            resolver=self._resolver,
        )
        # FEAT-264: carry the credential broker so cloned managers retain gating
        if self._broker is not None:
            new_tm._broker = self._broker
        new_tm._server_param_source = self._server_param_source
        new_tm._toolkit_param_binding = self._toolkit_param_binding  # PA-9: a clone keeps constructing through the hook
        # Agent bindings are lazy callbacks, never session data. New registrations on a clone
        # need the same bindings; keep each manager's hook list independently extensible.
        new_tm._registration_hooks = list(self._registration_hooks)
        # PA-10: a per-session clone (user toolkit overrides) must keep the bot's TOOL_CALL guardrails: the pipeline is
        # the bot's, shared by reference, so a clone can never be the way around a host guardrail
        new_tm._tool_call_pipeline = self._tool_call_pipeline
        # FEAT-932: the same holds for TOOL_OUTPUT — a clone applies the bot's redaction flag and TOOL_OUTPUT pipeline
        # (shared by reference) to every result it dispatches; without them a session's tool results skipped the bot's
        # output guardrails
        new_tm.enable_redaction = self.enable_redaction
        new_tm._tool_output_pipeline = self._tool_output_pipeline
        # FEAT-933: and for the execution policy — toolkits registered into the clone (FEAT-593 overrides) and every
        # dispatch through it follow the bot's routing; shared by reference, not owned (close_executors is a no-op here)
        new_tm._execution_policy = self._execution_policy
        # Share tool references. Tools that respect the per-invocation
        # CredentialResolver contract are safe; stateful toolkits caching
        # tokens on ``self`` should implement their own per-user clone.
        for tool_name, tool in self._tools.items():
            if tool_name == "search_tools" and not include_search_tool:
                continue
            new_tm._tools[tool_name] = tool
        new_tm._categories = {cat: list(names) for cat, names in self._categories.items()}
        new_tm.auto_share_dataframes = self.auto_share_dataframes
        new_tm.auto_push_to_pandas = self.auto_push_to_pandas
        new_tm.pandas_tool_name = self.pandas_tool_name
        # FEAT-380: share the parsed compressor registry by reference (the
        # clone's own __init__ already gave it a fresh, independent
        # BudgetRouter/CircuitBreaker — do not touch that).
        new_tm._compression_registry = self._compression_registry
        new_tm._compression_stage._registry = self._compression_registry
        return new_tm

    def share_dataframe(self, name: str, df: "pd.DataFrame", meta: Dict[str, Any] = None) -> str:
        """Store df in shared context and push into python_pandas if present.

        FEAT-380 (TASK-1945): pushing into ``python_pandas`` here only
        updates the tool's host-side ``df_locals`` bookkeeping (via
        ``add_dataframe()`` -> ``_process_dataframes()``) — the actual
        cross-process delivery into the worker's namespace (Arrow IPC/shm,
        pickle fallback) happens lazily, transparently, the next time that
        tool's worker is acquired (``PythonPandasTool._get_worker_handle()``,
        TASK-1944's diff-based seeding, upgraded to Arrow by TASK-1945).
        This method stays synchronous (its own call sites are), so it cannot
        await that round-trip directly.
        """
        if not isinstance(df, pd.DataFrame):
            raise ValueError("share_dataframe expects a pandas.DataFrame")
        safe = name or f"df_{len(self._shared['dataframes'])+1}"
        self._shared["dataframes"][safe] = (df, meta or {})
        # auto-push into python_pandas
        if self.auto_push_to_pandas:
            pandas_tool = self.get_tool(self.pandas_tool_name)
            if pandas_tool:
                try:
                    # FEAT-380 (TASK-1945): `add_dataframe()` takes only
                    # (name, df) — `regenerate_guide` was never a real
                    # parameter (pre-existing bug: this call always raised
                    # TypeError, silently swallowed below, so the auto-push
                    # never actually ran). Fixed as part of this task's own
                    # "share_dataframe()/auto_push_to_pandas deliver frames
                    # into the worker namespace" acceptance criterion.
                    msg = pandas_tool.add_dataframe(safe, df)
                    self.logger.debug("PandasTool: %s", msg)
                except Exception as e:
                    self.logger.warning("Could not push DF into %s: %s", self.pandas_tool_name, e)
        return safe

    def get_shared_dataframe(self, name: str) -> "pd.DataFrame":
        df, _ = self._shared["dataframes"][name]
        return df

    def list_shared_dataframes(self) -> List[str]:
        return list(self._shared["dataframes"].keys())

    def clear_shared(self) -> None:
        self._shared = {"dataframes": {}}

    # == Hooks ==
    def add_result_hook(self, fn: Callable[[str, Any, Dict[str, Any]], None]) -> None:
        """Register a function(tool_name, result, metadata) -> None run after each tool."""
        self._result_hooks.append(fn)

    def _run_result_hooks(self, tool_name: str, result: Any, metadata: Dict[str, Any]) -> None:
        for fn in self._result_hooks:
            try:
                fn(tool_name, result, metadata)
            except Exception as e:
                self.logger.warning("Result hook error in %s: %s", fn, e)

    async def cleanup_toolkits(self) -> None:
        """Close all registered toolkits that hold resources (DB pools, etc.).

        Iterates the registered tools, finds unique parent toolkit instances
        (via ``ToolkitTool.bound_method.__self__``), and calls ``cleanup()``
        or ``stop()`` on each. Failures are logged and isolated so one
        misbehaving toolkit cannot block the rest.

        FEAT-391: before the existing ``cleanup()``/``stop()`` call, releases
        any resources acquired via the ``_open()``/``_ensure_open()`` lazy
        lifecycle by calling ``_close()`` on every toolkit (Phase 1) and on
        every standalone (non-toolkit) tool (Phase 2) that has ``_opened``
        set. ``_close()`` errors are caught and logged, matching the
        existing error-isolation pattern, so one broken toolkit/tool never
        blocks cleanup of the rest.

        Resetting ``_opened`` is framework-enforced here, not merely left
        to each ``_close()`` override's discipline: this method always
        sets ``_opened = False`` after attempting ``_close()`` — whether it
        succeeded, raised, or was a subclass override that forgot to call
        ``super()._close()`` — so a forgetful override cannot permanently
        wedge the toolkit/tool into "always considered open".
        """
        from .toolkit import ToolkitTool

        seen: set[int] = set()

        # --- Phase 1: close and clean up toolkits ---
        for tool in self._tools.values():
            if not isinstance(tool, ToolkitTool):
                continue
            bound = getattr(tool, "bound_method", None)
            if bound is None:
                continue
            toolkit = getattr(bound, "__self__", None)
            if toolkit is None:
                continue
            tk_id = id(toolkit)
            if tk_id in seen:
                continue
            seen.add(tk_id)

            # FEAT-391: release resources acquired via _open() first.
            # _opened is force-reset in `finally` regardless of outcome —
            # framework-owned, not left to the override calling
            # super()._close() (see docstring above).
            if getattr(toolkit, "_opened", False):
                try:
                    await toolkit._close()
                except Exception as exc:
                    self.logger.debug(
                        "Error in _close() for toolkit %s: %s",
                        type(toolkit).__name__,
                        exc,
                    )
                finally:
                    toolkit._opened = False

            cleanup_fn = getattr(toolkit, "cleanup", None) or getattr(toolkit, "stop", None)
            if cleanup_fn and callable(cleanup_fn):
                try:
                    result = cleanup_fn()
                    if asyncio.iscoroutine(result):
                        await result
                except Exception as exc:
                    self.logger.debug(
                        "Error cleaning up toolkit %s: %s",
                        type(toolkit).__name__,
                        exc,
                    )

        # --- Phase 2: close standalone tools (non-ToolkitTool) ---
        for tool in self._tools.values():
            if isinstance(tool, ToolkitTool):
                continue
            # FEAT-391: same framework-enforced reset as Phase 1 above.
            if getattr(tool, "_opened", False):
                try:
                    await tool._close()
                except Exception as exc:
                    self.logger.debug(
                        "Error in _close() for tool %s: %s",
                        tool.name,
                        exc,
                    )
                finally:
                    tool._opened = False
