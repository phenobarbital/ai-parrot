"""
Abstract Tool base class for all function-calling tools.in ai-parrot framework.
"""

from typing import TYPE_CHECKING, ClassVar, Dict, Any, Generator, NamedTuple, Union, Optional, Type
from abc import ABC, abstractmethod
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from datetime import datetime
import asyncio
import os
import re
import time
import traceback
from urllib.parse import urlparse, urlunparse
from pydantic import BaseModel, Field
from datamodel.parsers.json import json_decoder, json_encoder, JSONContent  # noqa  pylint: disable=E0611
from navconfig.logging import logging
from ..conf import BASE_STATIC_URL, STATIC_DIR, OUTPUT_DIR
from ..auth.context import _pctx_var
from ..auth.retry_safety import current_turn_tracker

# FEAT-176: Lifecycle Events System
# FEAT-317: EventEmitterMixin/TraceContext moved to navigator_eventbus.lifecycle;
# imported here via the parrot.core.events.lifecycle re-export facade. (Not in
# spec's Module 5 census — same mechanical pattern as bots/clients; fixed here
# because it blocks import of every AbstractTool subclass. See Completion Note.)
from ..core.events.lifecycle import EventEmitterMixin, TraceContext
from . import execution_gates as gates
from ..core.events.lifecycle.events import (
    BeforeToolCallEvent,
    AfterToolCallEvent,
    ToolCallFailedEvent,
)

if TYPE_CHECKING:
    from .executors.abstract import AbstractToolExecutor
    from ..auth.broker import CredentialBroker

# FEAT-264: per-call credential ContextVar.
# Set by AbstractTool.execute() when the tool declares credential_provider;
# read by tool implementations via current_credential().
# NEVER log or include in LLM-visible kwargs.
_CREDENTIAL_VAR: ContextVar[Optional[Any]] = ContextVar("_parrot_credential", default=None)


def current_credential() -> Optional[Any]:
    """Return the per-call credential injected by the broker, or ``None``.

    Tools that declare ``credential_provider`` can call this inside
    ``_execute()`` to obtain the resolved per-user credential material.
    The value is set by the tool-loop seam (FEAT-264) just before
    ``_execute()`` is called and reset in the ``finally`` block.

    Returns:
        The resolved credential (token, API-key dict, …) or ``None`` if
        not in a credentialed execution context.
    """
    return _CREDENTIAL_VAR.get()


# FEAT-469 (A2UI Agent Functions runtime, spec §3 Module 8): per-call surface
# state ContextVar. `_a2ui_surface_state` cannot be threaded through
# `ToolManager.execute_tool()`'s keyword arguments the way `_permission_context`
# is (that hop lives in tools/manager.py + every LLM client, out of this
# feature's scope) — a ContextVar set by `AbstractBot.ask()` and read here
# achieves the same "reserved kwarg" observable behavior (a tool receives it,
# the LLM never sees it) without touching either of those files. `execute()`
# still accepts an explicit `_a2ui_surface_state` kwarg first (e.g. direct/
# test callers); when given, it is applied to THIS ContextVar for the
# duration of the call (set/reset, mirroring `_CREDENTIAL_VAR`) rather than
# stashed on `self` — a `ToolkitTool`/toolkit-shared instance can be awaited
# concurrently by different sessions, and an unguarded instance attribute
# would let one session's surface state leak into another's concurrent call
# (code review finding on this feature; `_current_pctx` below accepts this
# same risk deliberately for a narrower, already-audited convention — do not
# extend that pattern to new state without the same review).
_A2UI_SURFACE_STATE_VAR: ContextVar[Optional[Any]] = ContextVar("_parrot_a2ui_surface_state", default=None)

# PermissionContext per tool instance, per task: one tool instance serves many concurrent callers.
# The mapping is replaced on every write and never mutated, so tasks cannot see each other's entries.
_TOOL_PCTX_VAR: ContextVar[Dict[int, Any]] = ContextVar("_parrot_tool_pctx", default={})


def current_a2ui_surface_state() -> Optional[Any]:
    """Return the per-call A2UI ``SurfaceState`` for this turn, or ``None``.

    Tools can call this inside ``_execute()`` to read the ``SurfaceState``
    (FEAT-469 spec §3 Module 8) associated with the turn that triggered this
    call, set either by ``AbstractBot.ask(a2ui_surface_state=...)`` (ambient,
    the common case) or by an explicit ``execute(_a2ui_surface_state=...)``
    kwarg (direct/test callers). Reads a ``ContextVar`` — safe under
    concurrent invocations of the same shared tool instance, unlike an
    instance attribute.

    Returns:
        The resolved ``SurfaceState``, or ``None`` outside an A2UI-triggered
        turn.
    """
    return _A2UI_SURFACE_STATE_VAR.get()


class ToolOutputGuards(NamedTuple):
    """TOOL_OUTPUT guard settings one ``ToolManager`` dispatch applies to a tool's result.

    Attributes:
        enable_redaction: Whether the legacy secret/PII redaction opt-in is on
            for this call.
        pipeline: The owning bot's TOOL_OUTPUT ``GuardrailPipeline``, or
            ``None`` (the default ``SecretsGuardrail`` fallback applies).
    """

    enable_redaction: bool
    pipeline: Optional[Any]


# FEAT-932: per-dispatch TOOL_OUTPUT guard state. A tool instance is shared by
# reference across managers (`ToolManager.clone()`, per-user sessions), so the
# dispatching manager's redaction flag and pipeline cannot live on the instance:
# `execute()` reads them after awaiting the tool body, by which time a
# concurrent dispatch through another manager could have replaced them.
# `ToolManager._call_tool_execute()` binds them here for the duration of one
# `tool.execute()`; outside a dispatch (direct calls) the instance's own
# `enable_redaction` / `_tool_output_pipeline` apply.
_TOOL_OUTPUT_GUARDS_VAR: ContextVar[Optional[ToolOutputGuards]] = ContextVar("_parrot_tool_output_guards", default=None)


def current_tool_output_guards() -> Optional[ToolOutputGuards]:
    """Return the dispatching manager's TOOL_OUTPUT guards for the running call.

    Returns:
        The guards bound by ``ToolManager`` for the current ``tool.execute()``,
        or ``None`` outside a manager dispatch.
    """
    return _TOOL_OUTPUT_GUARDS_VAR.get()


@contextmanager
def tool_output_guards_scope(guards: ToolOutputGuards) -> Generator[ToolOutputGuards, None, None]:
    """Bind ``guards`` for the enclosed ``tool.execute()`` call.

    Enter and exit in the same task (``ToolManager._call_tool_execute()`` wraps
    the awaited ``tool.execute()``); the previous value is restored with the
    ``set()`` token, so a nested dispatch through another manager restores the
    outer manager's guards on exit.

    Args:
        guards: The dispatching manager's guards for this call.

    Yields:
        ``guards``, unchanged.
    """
    token = _TOOL_OUTPUT_GUARDS_VAR.set(guards)
    try:
        yield guards
    finally:
        _TOOL_OUTPUT_GUARDS_VAR.reset(token)


class ToolExecutionRoute(NamedTuple):
    """Where one tool call runs: the remote executor and the envelope settings it receives.

    Attributes:
        executor: The executor the call is handed to.
        remote_timeout_seconds: The envelope's ``timeout_seconds``.
        webhook_callback_url: The envelope's ``webhook_callback_url``, or ``None``.
    """

    executor: "AbstractToolExecutor"
    remote_timeout_seconds: int
    webhook_callback_url: Optional[str]


class _ToolRouteBinding:
    """One dispatch's route decision for one tool instance (FEAT-933).

    ``active`` is cleared when the dispatch ends. A task the tool body spawns
    copies the context, and so this binding; clearing the flag (rather than
    relying on the token reset, which only touches the dispatching task's
    context) makes such a task fall back to the registration route once the
    dispatch has returned.

    Attributes:
        tool: The dispatched tool instance; only it reads the binding.
        route: The dispatch's route, or ``None`` to run in-process.
        active: ``True`` while the dispatch runs.
    """

    __slots__ = ("tool", "route", "active")

    def __init__(self, tool: "AbstractTool", route: Optional[ToolExecutionRoute]) -> None:
        self.tool = tool
        self.route = route
        self.active = True


# FEAT-933: per-dispatch execution routing. A ToolManager dispatch resolves the route for the tool
# (its own policy's route when that policy matches, otherwise the tool's registration fallback) and
# binds it here around one ``tool.execute()``; a ``None`` route means in-process. The binding names
# the dispatched instance, so a nested direct ``execute()`` of another tool inside the body does not
# inherit a route chosen for this one.
_TOOL_EXECUTION_ROUTE_VAR: ContextVar[Optional[_ToolRouteBinding]] = ContextVar(
    "_parrot_tool_execution_route", default=None
)


@contextmanager
def tool_execution_route_scope(
    tool: "AbstractTool", route: Optional[ToolExecutionRoute]
) -> Generator[Optional[ToolExecutionRoute], None, None]:
    """Bind a dispatch's route decision for ``tool`` around the enclosed ``tool.execute()``.

    Enter and exit in the same task (``ToolManager._call_tool_execute()`` wraps
    the awaited ``tool.execute()``); the previous binding is restored with the
    ``set()`` token, so a nested dispatch through another manager restores the
    outer one on exit. Only ``tool`` itself reads the binding
    (:meth:`AbstractTool._execution_route`), and only while the dispatch runs:
    on exit the binding is deactivated, so a task spawned inside the dispatch
    that calls ``tool`` afterwards uses its registration route.

    Args:
        tool: The tool instance this dispatch runs.
        route: The dispatching manager's route, or ``None`` to run in-process.

    Yields:
        ``route``, unchanged.
    """
    binding = _ToolRouteBinding(tool, route)
    token = _TOOL_EXECUTION_ROUTE_VAR.set(binding)
    try:
        yield route
    finally:
        binding.active = False
        _TOOL_EXECUTION_ROUTE_VAR.reset(token)


# FEAT-252 (TASK-1612) — lazy import to avoid circular deps at module level
def _get_output_scrubber():
    """Lazy import of OutputScrubber (avoids circular import at import-time)."""
    from ..security.redaction import OutputScrubber, ScrubPolicy  # noqa: PLC0415

    return OutputScrubber, ScrubPolicy


logger = logging.getLogger(__name__)

_DEFAULT_SCRUBBER = None  # initialised on first use (module-level singleton)


def _default_scrubber():
    """Return the module-level singleton OutputScrubber with default policy."""
    global _DEFAULT_SCRUBBER  # noqa: PLW0603
    if _DEFAULT_SCRUBBER is None:
        OutputScrubber, ScrubPolicy = _get_output_scrubber()
        _DEFAULT_SCRUBBER = OutputScrubber(ScrubPolicy())
    return _DEFAULT_SCRUBBER


# FEAT-396 (TASK-2029) — lazy import, same reasoning as _get_output_scrubber()
# above. Fallback-only default guardrail: used when a tool has no
# `_tool_output_pipeline` stamped on it (e.g. constructed/executed outside
# a guardrails-aware bot). The normal, per-bot-config-respecting path is
# `_run_tool_output_guardrails()` below, which resolves the tool's
# `_tool_output_pipeline` — the OWNING BOT's real TOOL_OUTPUT
# `GuardrailPipeline` (`AbstractBot._guardrail_pipelines[GuardrailStage.
# TOOL_OUTPUT]`, stamped onto the tool by `ToolManager` — see
# `tools/manager.py`) — so a bot's `guardrails=[...]` registrations
# (custom Guardrail subclasses, a non-default SecretsGuardrail policy) are
# actually honored here, not silently ignored.
_DEFAULT_SECRETS_GUARDRAIL = None  # initialised on first use (module-level singleton)


def _default_secrets_guardrail():
    """Return the module-level singleton SecretsGuardrail (FEAT-396 TASK-2029)."""
    global _DEFAULT_SECRETS_GUARDRAIL  # noqa: PLW0603
    if _DEFAULT_SECRETS_GUARDRAIL is None:
        from ..bots.guardrails.builtin.secrets import SecretsGuardrail  # noqa: PLC0415

        _DEFAULT_SECRETS_GUARDRAIL = SecretsGuardrail()
    return _DEFAULT_SECRETS_GUARDRAIL


async def _run_tool_output_guardrails(
    pipeline: Optional[Any], value: Any, tool_name: str
) -> tuple[Any, dict[str, dict[str, Any]]]:
    """Apply TOOL_OUTPUT guardrails to a single `ToolResult` field.

    Resolves ``pipeline`` (the calling tool's ``_tool_output_pipeline`` —
    the owning bot's real `GuardrailPipeline`, or ``None``) rather than a
    hardcoded default, so a bot's own `guardrails=[...]` config is
    actually honored.

    ``value`` may be ``str`` (routed through the real pipeline — full
    BLOCK/TRANSFORM/FLAG semantics via `Guardrail.check()`) or non-``str``
    (``ToolResult.result``/``.metadata`` are frequently dict/list —
    `Guardrail.check(content: str)`/`GuardrailResult.content` are
    Pydantic-typed ``str``-only, TASK-2024, so non-string values are
    instead routed to each registered guardrail's ``scrub(value,
    tool_name)`` escape hatch when it exposes one — e.g. `SecretsGuardrail`
    — and left untouched by guardrails that don't).

    ``on_error`` is honored for BOTH content shapes (code review fix,
    post-TASK-2029): a ``fail_closed`` guardrail whose ``scrub()`` raises
    on non-string content now blocks that field (type-preserving
    placeholder — dict/list stay dict/list) instead of silently passing
    the unscrubbed value through, matching the acceptance criterion "a
    raising `fail_closed` [guardrail] blocks it" for the string path.

    Args:
        pipeline: The tool's `_tool_output_pipeline`, or ``None`` (falls
            back to the process-wide default `SecretsGuardrail`).
        value: The field value to scrub.
        tool_name: Audit-log tool-name hint.

    Returns:
        A ``(value, flag_reports)`` tuple. ``value`` is the (possibly
        transformed) field content — on BLOCK, a canned placeholder, never
        the offending content. ``flag_reports`` carries FLAG-stage reports
        keyed by guardrail name (string path only — the ``scrub()`` escape
        hatch has no report concept), for the caller to attach to
        ``ToolResult.metadata["guardrails"]``.
    """
    if pipeline is None or not pipeline.has_guardrails:
        return _default_secrets_guardrail().scrub(value, tool_name=tool_name), {}

    if isinstance(value, str):
        from ..bots.guardrails.base import GuardrailContext, GuardrailStage  # noqa: PLC0415

        ctx = GuardrailContext(
            stage=GuardrailStage.TOOL_OUTPUT,
            agent_name=tool_name,
            tool_name=tool_name,
        )
        outcome = await pipeline.run(value, ctx)
        if outcome.blocked:
            return f"[content removed by guardrail: {outcome.reason}]", {}
        return (outcome.content if outcome.content is not None else value), outcome.flag_reports

    for guardrail in pipeline.guardrails:
        scrub = getattr(guardrail, "scrub", None)
        if not callable(scrub):
            continue
        try:
            value = scrub(value, tool_name=tool_name)
        except Exception as exc:  # noqa: BLE001 - guardrail error contract, see on_error
            if getattr(guardrail, "on_error", "fail_open") == "fail_closed":
                logger.error(
                    "Guardrail '%s' raised %s while scrubbing non-string TOOL_OUTPUT "
                    "content for tool %s; on_error=fail_closed -> blocking",
                    guardrail.name,
                    type(exc).__name__,
                    tool_name,
                )
                placeholder = f"[content removed by guardrail: {guardrail.name}]"
                if isinstance(value, dict):
                    return {"_blocked_by_guardrail": guardrail.name}, {}
                if isinstance(value, list):
                    return [placeholder], {}
                return placeholder, {}
            logger.warning(
                "Guardrail '%s' raised %s while scrubbing non-string TOOL_OUTPUT "
                "content for tool %s; on_error=fail_open -> leaving unchanged",
                guardrail.name,
                type(exc).__name__,
                tool_name,
            )
            continue
    return value, {}


logging.getLogger(name="matplotlib").setLevel(logging.INFO)
logging.getLogger(name="h5py").setLevel(logging.INFO)
logging.getLogger(name="datasets").setLevel(logging.WARNING)
logging.getLogger(name="numexpr").setLevel(logging.WARNING)
logging.getLogger(name="pymongo").setLevel(logging.WARNING)


class AbstractToolArgsSchema(BaseModel):
    """Base schema for tool arguments.

    Subclasses can list field names in ``_context_fields`` that represent
    runtime context injected by the framework (e.g. ``user_id``,
    ``session_id``).  These fields are **excluded** from the JSON schema
    sent to the LLM so the model is never asked to provide them.  The
    framework injects them before validation at execution time.
    """

    _context_fields: ClassVar[frozenset[str]] = frozenset()


class ToolResult(BaseModel):
    """Standardized tool result format."""

    success: bool = Field(default=True, description="Indicates if the tool executed successfully")
    status: str = Field(default="success", description="Status of the operation")
    result: Any = Field(description="The actual result of the tool operation")
    error: Optional[str] = Field(default=None, description="Error message if any")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Additional metadata")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())

    # File output fields for tools that generate files/images
    files: Optional[list] = Field(default_factory=list, description="List of file paths generated by the tool")
    images: Optional[list] = Field(default_factory=list, description="List of image paths generated by the tool")

    # Voice-aware fields
    voice_text: Optional[str] = Field(default=None, description="Text optimized for speech")
    display_data: Optional[Dict[str, Any]] = Field(default=None, description="Visual content to display")

    @property
    def spoken_content(self) -> str:
        """Returns content for voice synthesis."""
        if self.voice_text:
            return self.voice_text
        return str(self.result) if self.result else ""

    @property
    def has_display_content(self) -> bool:
        """Check if there's visual content to display."""
        return self.display_data is not None


class AbstractTool(EventEmitterMixin, ABC):
    """
    Abstract base class for all tools in the ai-parrot framework.

    This class provides a unified interface for tools that can be used by both
    conversational bots and agents. It includes common functionality like:
    - Name and description management
    - JSON schema generation
    - File path management
    - Logging and error handling
    - Async/sync execution support
    - Lifecycle event emission (FEAT-176)
    """

    # Class attributes that should be set by subclasses
    name: str = None
    description: str = None
    args_schema: Type[BaseModel] = AbstractToolArgsSchema
    return_direct: bool = False
    # FEAT-1036: server-side trust declarations. Independent opt-ins; the model can never assert them.
    read_only: bool = False
    deterministic: bool = False
    result_sufficient_for_answer: bool = False
    routing_meta: Dict = None  # Set per-instance in __init__ to avoid mutable default
    # FEAT-264: optional credential provider ID.  When set, the tool-loop
    # seam resolves a per-user credential via CredentialBroker before calling
    # _execute() and makes it available via current_credential().
    # Tools without this attribute (default None) are unaffected.
    credential_provider: Optional[str] = None
    # FEAT-252 follow-up: secret/PII redaction is OPT-IN per agent. The owning
    # agent (via ToolManager) stamps this flag on its tools at registration
    # when the agent is created with ``enable_redaction=True``; unflagged
    # agents skip scrubbing. FEAT-932: this instance value is the default for
    # direct ``execute()`` calls only — a ToolManager dispatch binds its own
    # flag per call (`tool_output_guards_scope`) and never writes it here.
    enable_redaction: bool = False
    # FEAT-396 (TASK-2029, corrected post-review): the owning bot's
    # TOOL_OUTPUT GuardrailPipeline, stamped by ToolManager at registration
    # alongside enable_redaction above (tools have no bot back-reference by
    # design — see `parrot.bots.guardrails`). ``None`` for tools not owned by
    # a guardrails-aware bot (e.g. constructed standalone); the FEAT-252 hook
    # falls back to `_default_secrets_guardrail()` in that case. FEAT-932:
    # like enable_redaction, a ToolManager dispatch uses its own pipeline
    # per call; this value applies to direct ``execute()`` calls.
    _tool_output_pipeline: Optional[Any] = None
    # FEAT-933: the route ExecutionPolicy.apply_to_tool chose at registration. A direct
    # ``execute()`` outside any ToolManager dispatch uses it, and so does a dispatch through a
    # manager whose policy has no rule for this tool (the fail-safe fallback); a manager whose
    # policy matches uses its own route. Never an explicit executor: ``self.executor`` holds only
    # the constructor's ``executor=``.
    _policy_route: Optional["ToolExecutionRoute"] = None
    # FEAT-391: opt-in lazy resource lifecycle. When True, execute() calls
    # _ensure_open() (which calls _open() at most once) before the first
    # _execute(). Tools that don't manage external resources leave this
    # False (default) — fully backward compatible, no automatic I/O.
    auto_open: bool = False
    # FEAT-469 (A2UI Agent Functions runtime, spec §3 Module 4): whether
    # invoking this tool as an A2UI function requires a direct user gesture.
    # Surfaced as FunctionDefinition.requiresUserActivation in the exported
    # catalog; enforced by the RENDERER, never by the agent (spec §8).
    a2ui_requires_user_activation: bool = False
    # FEAT-469: opt-OUT escape hatch — exclude this tool from the exported
    # A2UI function catalog and from callAgentFunction dispatch. Default
    # False: every ToolManager tool is exposed by default (spec §8 resolved
    # OQ — this stays opt-OUT, not opt-in). Use for destructive/return_direct
    # tools an operator wants to hide from renderers without reverting the
    # whole catalog to an opt-in model.
    a2ui_hidden: bool = False
    # FEAT-590 (Tool-Call Delegate, spec §3 Module 2): read-only or
    # idempotent tools opt IN to being chosen by a tool-call delegate inside
    # an ExecutionPlan. Default False — existing tools are unaffected, and a
    # plan listing a non-safe tool in a delegate node is rejected unless the
    # node and the host both allow side effects.
    delegate_safe: bool = False
    # FEAT-590: optional short description tuned for tiny local models;
    # tool_specs() falls back to `description` when None.
    delegate_description: Optional[str] = None
    # FEAT-622: standalone tools that read tenant data set this; see parrot.tools.scope.
    tenant_bound: ClassVar[bool] = False
    # FEAT-622: "read" | "write" | None (unknown). Host standalone tools with None are treated as "write".
    access: ClassVar[Optional[str]] = None
    # FEAT-622: Mapping[str, ServerParam] — params the server fills (see parrot.tools.server_params).
    server_managed_params: ClassVar[Dict[str, Any]] = {}
    studio_hidden_args: ClassVar[frozenset] = frozenset()
    """Arguments the host's store-only mode (:mod:`parrot.tools.exports_mode`) removes from the LLM schema and drops
    from a call. Empty = the tool is not affected; with the mode off nothing here has any effect."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        gates.validate_tool_subclass(cls)

    def evidence_scope(self) -> Optional[str]:
        """Return a trusted, stable dataset/version identity for result reuse, or ``None`` to bypass reuse.

        Must exclude credentials and user data. The default ``None`` disables reuse for this tool.
        """
        return None

    @property
    def _current_pctx(self) -> Optional[Any]:
        """The PermissionContext of this tool's call in the running task, or ``None``."""
        return _TOOL_PCTX_VAR.get().get(id(self))

    @_current_pctx.setter
    def _current_pctx(self, value: Optional[Any]) -> None:
        entries = dict(_TOOL_PCTX_VAR.get())
        if value is None:
            entries.pop(id(self), None)
        else:
            entries[id(self)] = value
        _TOOL_PCTX_VAR.set(entries)

    def __init__(
        self,
        name: Optional[str] = None,
        description: Optional[str] = None,
        output_dir: Optional[Union[str, Path]] = None,
        base_url: Optional[str] = None,
        static_dir: Optional[Union[str, Path]] = None,
        routing_meta: Optional[Dict] = None,
        executor: Optional["AbstractToolExecutor"] = None,
        webhook_callback_url: Optional[str] = None,
        remote_timeout_seconds: int = 300,
        **kwargs,
    ):
        """
        Initialize the tool.

        Args:
            name: Tool name (defaults to class name)
            description: Tool description
            output_dir: Directory for output files (if tool generates files)
            base_url: Base URL for serving static files
            static_dir: Static directory path
            routing_meta: Optional routing hints dict for CapabilityRegistry.
                Supported keys: ``"description"``, ``"not_for"``.
            executor: Optional :class:`AbstractToolExecutor` that runs the
                tool off-process (Kubernetes pod, Qworker, etc.). When
                ``None`` (the default), the tool executes in-process —
                identical to the legacy behaviour.
            webhook_callback_url: When set, the executor returns a
                ``ToolResult(status="pending")`` immediately and the
                final result arrives at this URL out-of-band. Only
                honoured by executors that support async delivery.
            remote_timeout_seconds: Max wall-clock seconds the executor
                waits for the remote runtime to return. Ignored when
                ``executor`` is ``None``.
            **kwargs: Additional configuration
        """
        # routing_meta — per-instance to avoid shared mutable default
        self.routing_meta: Dict = routing_meta if routing_meta is not None else {}
        gates.mark_host_write(self)

        # Remote execution wiring (None = legacy in-process behaviour)
        self.executor: Optional["AbstractToolExecutor"] = executor
        gates.refuse_remote_executor(self, executor)
        self.webhook_callback_url: Optional[str] = webhook_callback_url
        self.remote_timeout_seconds: int = int(remote_timeout_seconds)

        # Store initialization parameters for cloning. The live executor
        # instance is captured so clone() reuses the same transport;
        # ToolExecutionEnvelope serialization strips it before sending.
        self._init_kwargs = {
            "name": name,
            "description": description,
            "output_dir": output_dir,
            "base_url": base_url,
            "static_dir": static_dir,
            "executor": executor,
            "webhook_callback_url": webhook_callback_url,
            "remote_timeout_seconds": remote_timeout_seconds,
            **kwargs,
        }

        # Set name and description
        self.name = name or self.name or self.__class__.__name__
        self.description = description or self.__class__.__doc__ or f"Tool: {self.name}"

        # Initialize permission context (per-call, set in execute())
        self._current_pctx: Optional[Any] = None

        # FEAT-391: per-instance lazy-resource-lifecycle flag. Must be set
        # here (not as a class attribute) so it is never shared across
        # instances of the same tool class.
        self._opened: bool = False
        # Guards _ensure_open() against a first-open race: two coroutines
        # calling execute() concurrently on the same instance before either
        # has set _opened=True must not both invoke _open(). asyncio.Lock()
        # is safe to construct here without a running loop (3.10+).
        self._open_lock: asyncio.Lock = asyncio.Lock()

        # Set up logging
        self.logger = logging.getLogger(f"{self.name}.Tool")

        # JSON encoders/decoders
        self._json_encoder = json_encoder
        self._json_decoder = json_decoder
        self._json = JSONContent()

        # File and URL configuration
        self.base_url = base_url or BASE_STATIC_URL
        self.static_url = base_url or BASE_STATIC_URL
        parsed = urlparse(self.static_url)
        self._base_scheme_netloc = (parsed.scheme, parsed.netloc)

        # Set up directories
        self.static_dir = Path(static_dir or STATIC_DIR).resolve()

        # Security: resolve output_dir and verify it stays under an allowed
        # base (STATIC_DIR or OUTPUT_DIR) to prevent path-traversal attacks.
        if output_dir:
            resolved_output = Path(output_dir).resolve()
            allowed_bases = (
                Path(STATIC_DIR).resolve(),
                Path(OUTPUT_DIR).resolve() if OUTPUT_DIR else None,
            )
            if not any(
                base and (resolved_output == base or str(resolved_output).startswith(str(base) + os.sep))
                for base in allowed_bases
            ):
                raise ValueError(f"output_dir escapes allowed directories: {output_dir}")
            self.output_dir = resolved_output
        else:
            self.output_dir = self._default_output_dir()

        # Ensure output directory exists if specified
        if self.output_dir and not self.output_dir.exists():
            self.output_dir.mkdir(parents=True, exist_ok=True)  # nosec

        # FEAT-176: initialise per-instance event registry
        self._init_events()

    def _default_output_dir(self) -> Optional[Path]:
        """Get the default output directory for this tool type.

        Returns OUTPUT_DIR from parrot.conf as base directory.
        Subclasses can override to append tool-specific subdirectories.
        """
        return OUTPUT_DIR

    def _get_clone_kwargs(self) -> Dict[str, Any]:
        """
        Get the keyword arguments to use when cloning this tool.

        Subclasses can override this method to customize which parameters
        are cloned and which are not. By default, all initialization
        parameters stored in _init_kwargs are returned.

        Returns:
            Dictionary of keyword arguments for tool initialization
        """
        return self._init_kwargs.copy()

    def clone(self):
        """
        Create a new instance of this tool with the same configuration.

        This method creates a new instance of the tool class with all the
        initialization parameters that were passed to the current instance.
        Subclasses can override _get_clone_kwargs() to customize which
        parameters are cloned and which are not.

        Returns:
            New instance of the same tool class with cloned configuration

        Example:
            >>> dbtool = DatabaseTool(connection_string="postgresql://...")
            >>> new_tool = dbtool.clone()
            >>> # new_tool is a fresh instance with the same configuration
        """
        clone_kwargs = self._get_clone_kwargs()
        return self.__class__(**clone_kwargs)

    # ── FEAT-391: per-tool connection lifecycle ─────────────────────────────

    async def _open(self) -> None:
        """
        Acquire external resources (connections, sessions, pools).

        No-op by default. Subclasses that need a resource lifecycle
        (database connections, HTTP sessions, broker channels, etc.)
        should override this. Called at most once per instance lifetime
        via :meth:`_ensure_open`, and only when ``auto_open`` is True.

        If this raises after partially acquiring a resource, ``_opened``
        stays ``False`` (see :meth:`_ensure_open`), so ``_close()`` will
        NOT be invoked automatically for the partial state. Overrides that
        can partially succeed before raising are responsible for releasing
        whatever they already acquired before re-raising.
        """

    async def _close(self) -> None:
        """
        Release external resources acquired by :meth:`_open`.

        No-op by default. Subclasses that override :meth:`_open` should
        override this to release the corresponding resources. Always
        resets ``_opened`` to ``False`` so the tool can be re-opened
        (via :meth:`_ensure_open`) afterwards. Overrides MUST call
        ``await super()._close()`` (or reset ``self._opened = False``
        themselves) — otherwise the tool can never be re-opened.
        """
        self._opened = False

    async def _ensure_open(self) -> None:
        """
        Idempotent gate that calls :meth:`_open` at most once.

        Guarded by :attr:`_open_lock` so two coroutines racing into this
        method concurrently (e.g. two tool calls fired in the same agent
        turn) cannot both observe ``_opened is False`` and both invoke
        :meth:`_open` (double-acquiring the underlying resource).

        If ``_open()`` raises, ``_opened`` is left ``False`` so the next
        call retries resource acquisition (recovers from transient
        errors automatically).
        """
        async with self._open_lock:
            if not self._opened:
                await self._open()
                self._opened = True

    # ── FEAT-536 TASK-2938: complete-result (opt-in) instance lock ─────────

    def _get_full_result_lock(self) -> asyncio.Lock:
        """Return this instance's lazily-created complete-result lock.

        ``ToolManager.execute_tool(..., return_tool_result=True)``
        (FEAT-536 Module 1) serializes complete-result calls to the SAME
        ``AbstractTool`` instance — through ``execute()`` (which sets the
        shared, unlocked :attr:`_current_pctx`) through result copying —
        because managers created via :meth:`ToolManager.clone`
        share the same tool *instances* by reference (per-user session
        isolation clones the manager, not its tools). Different tool
        instances are never serialized against each other, and ordinary
        (non-opt-in) calls never touch this lock at all — concurrency
        semantics there are unchanged. The TOOL_OUTPUT guards
        (``enable_redaction``/``_tool_output_pipeline``) need no lock: since
        FEAT-932 the manager binds them per call
        (:func:`tool_output_guards_scope`) instead of stamping the instance.

        Lazily created (not a class attribute, not eagerly built in
        ``__init__``): only instances that actually receive an opt-in
        complete-result call ever allocate one. Safe to create with a
        plain attribute check-and-set here — this runs on a single
        cooperatively-scheduled event loop thread with no ``await``
        between the check and the assignment, so there is no race window
        for two coroutines to each create and install their own lock.

        Returns:
            The per-instance ``asyncio.Lock`` guarding complete-result calls.
        """
        lock = getattr(self, "_full_result_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            self._full_result_lock = lock
        return lock

    @abstractmethod
    async def _execute(self, **kwargs) -> Any:
        """
        Execute the tool with the given arguments.
        This is the main method that subclasses must implement.

        Args:
            **kwargs: Tool arguments

        Returns:
            Tool execution result
        """

    def get_schema(self) -> Dict[str, Any]:
        """
        Get the JSON schema for this tool.

        Returns:
            JSON schema dictionary compatible with LLM tool registration
        """

        def _enforce_no_extra_fields(definition: Any) -> None:
            """Recursively set ``additionalProperties`` to ``False`` for objects.

            OpenAI tools require every object schema (including nested ones) to
            explicitly disallow extra properties. Pydantic's generated schema only
            sets this flag at the top level, so we walk the entire schema tree and
            ensure every object definition is strict.
            """

            if not isinstance(definition, dict):
                return

            if definition.get("type") == "object":
                definition.setdefault("properties", {})
                definition.setdefault("additionalProperties", False)

            # Recurse into common schema containers
            for key in ("properties", "patternProperties"):
                if isinstance(definition.get(key), dict):
                    for sub in definition[key].values():
                        _enforce_no_extra_fields(sub)

            for key in ("items", "additionalItems"):
                _enforce_no_extra_fields(definition.get(key))

            for key in ("anyOf", "oneOf", "allOf"):
                if isinstance(definition.get(key), list):
                    for sub in definition[key]:
                        _enforce_no_extra_fields(sub)

            # Handle $defs/definitions used by Pydantic
            for key in ("$defs", "definitions"):
                if isinstance(definition.get(key), dict):
                    for sub in definition[key].values():
                        _enforce_no_extra_fields(sub)

        schema = {
            "name": self.name,
            "description": self.description,
            "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        }

        # If args_schema is defined, use it to build the parameters
        if self.args_schema and self.args_schema != AbstractToolArgsSchema:
            pydantic_schema = self.args_schema.model_json_schema()
            properties = pydantic_schema.get("properties", {})
            required = pydantic_schema.get("required", [])

            # Strip context fields (injected at runtime, not by the LLM)
            ctx = getattr(self.args_schema, "_context_fields", frozenset())
            if ctx:
                properties = {k: v for k, v in properties.items() if k not in ctx}
                required = [r for r in required if r not in ctx]

            schema["parameters"] = {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
                "$defs": pydantic_schema.get("$defs", {}),
            }

        hidden = self._hidden_args()
        if hidden:
            params = schema["parameters"]
            params["properties"] = {k: v for k, v in params.get("properties", {}).items() if k not in hidden}
            params["required"] = [r for r in params.get("required", []) if r not in hidden]

        _enforce_no_extra_fields(schema["parameters"])
        return schema

    def _hidden_args(self) -> frozenset:
        """The arguments hidden from the LLM right now (``studio_hidden_args`` while the host's store-only mode is on)."""
        if not self.studio_hidden_args:
            return frozenset()
        import parrot.tools.exports_mode as exports_mode

        return self.studio_hidden_args if exports_mode.is_enabled() else frozenset()

    def get_tool_schema(self) -> Dict[str, Any]:
        """
        Get the JSON schema for the tool's arguments.
        Alias for get_schema() for backward compatibility.

        Returns:
            Dictionary containing the JSON schema
        """
        return self.get_schema()

    def _coerce_json_strings(self, kwargs: dict) -> dict:
        """Pre-parse string values that should be dict/list according to the schema.

        LLMs sometimes serialize JSON objects as strings (e.g. ``'{"k": "v"}'``
        instead of ``{"k": "v"}``).  This method detects those cases by
        inspecting the ``args_schema`` field annotations and parses them before
        Pydantic validation.
        """
        if not self.args_schema or self.args_schema == AbstractToolArgsSchema:
            return kwargs

        annotations = getattr(self.args_schema, "__annotations__", {})
        if not annotations:
            return kwargs

        coerced = dict(kwargs)
        for key, value in coerced.items():
            if not isinstance(value, str):
                continue
            ann = annotations.get(key)
            if ann is None:
                continue
            # Unwrap Optional[X] → X
            origin = getattr(ann, "__origin__", None)
            if origin is Union:
                args = [a for a in ann.__args__ if a is not type(None)]
                ann = args[0] if len(args) == 1 else ann
                origin = getattr(ann, "__origin__", None)
            # Check if the expected type is dict or list
            if ann is dict or origin is dict or ann is Dict:
                try:
                    parsed = json_decoder(value)
                    if isinstance(parsed, dict):
                        coerced[key] = parsed
                except Exception:
                    pass
            elif ann is list or origin is list:
                try:
                    parsed = json_decoder(value)
                    if isinstance(parsed, list):
                        coerced[key] = parsed
                except Exception:
                    pass
        return coerced

    def validate_args(self, **kwargs) -> BaseModel:
        """
        Validate arguments using the tool's schema.

        Args:
            **kwargs: Arguments to validate

        Returns:
            Validated arguments as Pydantic model instance
        """
        if not self.args_schema or self.args_schema == AbstractToolArgsSchema:
            # If no schema is defined, return a basic model with the kwargs
            return AbstractToolArgsSchema()
        try:
            kwargs = self._coerce_json_strings(kwargs)
            result = self.args_schema(**kwargs)
            if not result:
                redacted = self._redact_keys(kwargs)  # noqa: S106
                self.logger.warning(
                    "Validation failed for %s with args: %s",
                    self.name,
                    redacted,  # CodeQL[py/clear-text-logging-sensitive-data] — values are already redacted by _redact_keys
                )
            return result
        except Exception as e:
            self.logger.error("Validation error in %s: %s", self.name, e)
            raise ValueError(f"Invalid arguments for {self.name}: {e}") from e

    @staticmethod
    def _shallow_dump(validated: BaseModel) -> Dict[str, Any]:
        """Turn validated args into kwargs while keeping nested models intact.

        ``validate_args`` coerces the raw JSON an LLM emits into the types the
        tool declared, so a field annotated ``List[DerivedMetric]`` really does
        hold ``DerivedMetric`` instances afterwards. ``model_dump()`` would
        immediately undo that: it serialises *recursively*, so every nested
        model collapses back into a plain dict and the tool body then fails on
        attribute access (``'dict' object has no attribute 'name'``).

        Reading the fields straight off the validated instance keeps this a
        one-level conversion: the result is a plain kwargs dict, but each value
        stays the type the tool's signature asked for.

        Args:
            validated: The Pydantic instance returned by ``validate_args``.

        Returns:
            A kwargs dict mapping field names to their validated values,
            including any extra fields the schema allowed.
        """
        model_cls = type(validated)
        data = {name: getattr(validated, name) for name in model_cls.model_fields}
        # The two things model_dump() also included, kept for parity so this
        # stays a drop-in replacement: computed fields, and the unknown keys
        # that schemas declared with extra="allow" collect in model_extra.
        for name in getattr(model_cls, "model_computed_fields", {}):
            data[name] = getattr(validated, name)
        extra = getattr(validated, "model_extra", None)
        if extra:
            data.update(extra)
        return data

    # ── Sensitive-key redaction for logging ─────────────────────────────────

    _REDACT_PATTERNS = re.compile(
        r"password|passwd|secret|token|api_key|apikey|credential|auth",
        re.IGNORECASE,
    )

    @classmethod
    def _redact_keys(cls, kwargs: dict) -> dict:
        """Return a shallow copy of *kwargs* with sensitive-looking values masked.

        Keys whose names match common credential patterns are replaced with
        ``'***'`` so the dict is safe for logging without leaking secrets.
        """
        return {k: "***" if cls._REDACT_PATTERNS.search(k) else v for k, v in kwargs.items()}

    # ── FEAT-176 lifecycle helpers ────────────────────────────────────────────

    def _args_summary(self, kwargs: dict) -> dict:
        """Build a JSON-safe, bounded summary of tool kwargs for lifecycle events.

        Strings longer than 200 characters are truncated.  Binary/opaque values
        are replaced with a type placeholder.  Private kwargs (``_``-prefixed)
        are skipped.

        This method is designed to be overridden by subclasses that need to
        customise what appears in ``BeforeToolCallEvent.args_summary`` — for
        example, to redact sensitive fields, include additional context, or
        apply domain-specific truncation rules.  When overriding, return a
        JSON-serialisable dict.

        Args:
            kwargs: The tool keyword arguments (already stripped of
                ``_permission_context``, ``_resolver``, and
                ``_a2ui_surface_state`` by ``execute()``).

        Returns:
            A JSON-serialisable dict suitable for
            ``BeforeToolCallEvent.args_summary``.  Override this method in
            subclasses to customise the summary for specific tools.
        """
        out: dict = {}
        for k, v in kwargs.items():
            if k.startswith("_"):
                continue
            if isinstance(v, str):
                out[k] = (v[:200] + "…") if len(v) > 200 else v
            elif isinstance(v, (int, float, bool)) or v is None:
                out[k] = v
            elif isinstance(v, (list, dict, tuple)):
                out[k] = f"<{type(v).__name__} len={len(v)}>"
            else:
                out[k] = f"<{type(v).__name__}>"
        return out

    def _result_size(self, result: Any) -> int:
        """Return an approximate byte size of a ToolResult for lifecycle events.

        Args:
            result: A ToolResult (or any object).

        Returns:
            Byte length of the serialised result, or ``0`` on any error.
        """
        try:
            if hasattr(result, "value"):
                return len(str(result.value).encode("utf-8"))
            if hasattr(result, "content"):
                return len(str(result.content).encode("utf-8"))
            if hasattr(result, "result"):
                return len(str(result.result).encode("utf-8"))
            return len(str(result).encode("utf-8"))
        except Exception:
            return 0

    def _execution_route(self) -> Optional[ToolExecutionRoute]:
        """The route the current call takes (FEAT-933).

        In order: the constructor's ``executor=`` (explicit configuration always
        wins); inside an active ``ToolManager`` dispatch of THIS instance, the
        dispatch's decision (bound by :func:`tool_execution_route_scope`, ``None``
        meaning in-process); otherwise — a direct ``execute()`` call, including one
        from a task that outlived the dispatch that spawned it — the
        registration-time ``_policy_route``.

        Returns:
            The effective :class:`ToolExecutionRoute`, or ``None`` to run in-process.
        """
        if self.executor is not None:
            return ToolExecutionRoute(self.executor, int(self.remote_timeout_seconds), self.webhook_callback_url)
        bound = _TOOL_EXECUTION_ROUTE_VAR.get()
        if bound is not None and bound.active and bound.tool is self:
            return bound.route
        return self._policy_route

    def _output_guards(self) -> ToolOutputGuards:
        """The TOOL_OUTPUT guards that apply to the current call.

        Inside a ``ToolManager`` dispatch, the dispatching manager's guards
        (bound by :func:`tool_output_guards_scope`); otherwise — a direct
        ``execute()`` call — this instance's own ``enable_redaction`` and
        ``_tool_output_pipeline`` (FEAT-932).

        Returns:
            The effective :class:`ToolOutputGuards`.
        """
        guards = _TOOL_OUTPUT_GUARDS_VAR.get()
        if guards is not None:
            return guards
        return ToolOutputGuards(self.enable_redaction, self._tool_output_pipeline)

    def _has_tool_output_guardrails(self) -> bool:
        """Whether the owning bot registered real TOOL_OUTPUT guardrails.

        FEAT-396 (TASK-2029, corrected post-review): a bot may register a
        custom TOOL_OUTPUT `Guardrail` via `guardrails=[...]` without also
        setting the legacy `enable_redaction` flag — the FEAT-252 hook must
        still run in that case, not only when `enable_redaction` is True.

        Returns:
            True if the effective pipeline (:meth:`_output_guards`) is set
            and non-empty.
        """
        pipeline = self._output_guards().pipeline
        return pipeline is not None and pipeline.has_guardrails

    # ── Core execution ────────────────────────────────────────────────────────

    def _resolve_call_kwargs(self, validated_args: Any, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        """The kwargs ``_execute`` receives: the validated args plus the server-managed scope values."""
        resolved = self._shallow_dump(validated_args) if hasattr(validated_args, "model_dump") else dict(kwargs)
        return gates.inject_server_managed(self, resolved)

    async def execute(self, *args, **kwargs) -> ToolResult:
        """
        Execute the tool with error handling and result standardization.

        Args:
            *args: Positional arguments for the tool.
            **kwargs: Tool arguments. Special kwargs are:
                - _permission_context: PermissionContext for Layer 2 enforcement
                - _resolver: AbstractPermissionResolver for permission checks
                - _a2ui_surface_state: The A2UI SurfaceState for the turn that
                  triggered this call, if any (FEAT-469 spec §3 Module 8).
                  When given, applied to the per-call ``_A2UI_SURFACE_STATE_VAR``
                  ContextVar for the duration of this call; otherwise the
                  ambient value (set by ``AbstractBot.ask()``) is used as-is.
                  A tool's ``_execute()`` reads it via
                  ``current_a2ui_surface_state()``. Never forwarded to the LLM.

        Returns:
            Standardized ToolResult. Returns status='forbidden' if permission denied.

        TODO: Use the Global Registry to share data between tools.
        """
        # ── Permission check (Layer 2 safety net) ────────────────────────────
        pctx = kwargs.pop("_permission_context", None)
        resolver = kwargs.pop("_resolver", None)

        # FEAT-469: an explicit override for the triggering A2UI turn's
        # surface state, if any. Applied to `_A2UI_SURFACE_STATE_VAR` for the
        # duration of the call below (set/reset) rather than stashed on
        # `self` — see the ContextVar's own module-level comment for why an
        # instance attribute is unsafe here.
        _a2ui_surface_state_explicit = kwargs.pop("_a2ui_surface_state", None)

        # FEAT-264: credential broker kwargs (never enter LLM-visible args_schema)
        _broker: Optional["CredentialBroker"] = kwargs.pop("_broker", None)
        _cred_channel: str = kwargs.pop("_cred_channel", "unknown")
        _cred_user_id: Optional[str] = kwargs.pop("_cred_user_id", None)

        refused = await gates.pre_execute_refusal(self, kwargs, pctx, resolver)
        if refused is not None:
            return refused

        # Store for lifecycle hooks.  ToolkitTool._execute reads ``_current_pctx``
        # and injects it back into the ``_pre_execute`` / ``_post_execute`` calls
        # so toolkits can access the request context (FEAT-107 oauth2_3lo mode).
        # The property keeps this per task.
        self._current_pctx = pctx

        # ── FEAT-176: lifecycle — derive / mint trace context ─────────────────
        _tool_name = self.name or type(self).__name__
        parent_tc = pctx.trace_context if pctx is not None else None
        tool_tc: TraceContext = parent_tc.child() if parent_tc is not None else TraceContext.new_root()
        # Propagate updated trace to sub-agents: write back BEFORE _execute so
        # any AgentB invoked inside the tool sees tool_tc as its parent span.
        if pctx is not None:
            pctx.trace_context = tool_tc

        # Emit BeforeToolCallEvent (sync — low-overhead hot path)
        self.events.emit_nowait(
            BeforeToolCallEvent(
                trace_context=tool_tc,
                tool_name=_tool_name,
                tool_class=type(self).__name__,
                args_summary=self._args_summary(kwargs),
                source_type="tool",
                source_name=_tool_name,
            )
        )
        _lc_t0 = time.perf_counter()

        # FEAT-932: resolve the TOOL_OUTPUT guards ONCE, before the body runs —
        # the dispatching manager's (scoped per call) or, for a direct call,
        # this instance's own. Both scrub paths below use this captured value;
        # nothing is read back from `self` after the await.
        _guards = self._output_guards()
        _guards_active = _guards.enable_redaction or (_guards.pipeline is not None and _guards.pipeline.has_guardrails)
        # FEAT-933: resolve the execution route ONCE as well — the constructor
        # executor, the dispatching manager's decision for this instance, or the
        # registration fallback of a direct call (see `_execution_route`).
        _route = self._execution_route()

        # ── Normal execution ─────────────────────────────────────────────────
        try:
            # FEAT-391: lazy resource acquisition (opt-in via auto_open).
            # Skipped when the call is routed to a remote executor — _execute()
            # runs inside the worker process in that case (see the
            # `_route is not None` branch below), so opening
            # resources here (the caller/local process) would be both
            # pointless and wrong. The worker opens its own resources via
            # run_envelope_inprocess() (executors/runner.py) instead.
            if self.auto_open and _route is None:
                await self._ensure_open()

            self.logger.info("Executing tool: %s", self.name)

            # Validate arguments (FEAT-622: an LLM-supplied server-managed value is dropped first)
            kwargs = gates.drop_server_managed(self, kwargs)
            if hidden := self._hidden_args():
                kwargs = {key: value for key, value in kwargs.items() if key not in hidden}
            validated_args = self.validate_args(**kwargs)

            # Resolve the kwargs dict that the tool actually receives (+ server-managed scope values).
            resolved_kwargs = self._resolve_call_kwargs(validated_args, kwargs)

            # ── FEAT-264: credential seam ─────────────────────────────────────
            # Gate is active only when the tool declares credential_provider
            # AND a broker is available.  Tools without credential_provider
            # (the vast majority) are unaffected — this branch is never entered.
            _cred_token = _CREDENTIAL_VAR.set(None)  # establish reset point
            _pctx_token = None
            _a2ui_token = (
                _A2UI_SURFACE_STATE_VAR.set(_a2ui_surface_state_explicit)
                if _a2ui_surface_state_explicit is not None
                else None
            )
            try:
                if self.credential_provider and _broker is not None:
                    from ..auth.credentials import NeedsAuth, CredentialRequired
                    from ..auth.broker import CredentialBroker  # noqa: F401

                    if not _cred_user_id:
                        raise ValueError(
                            f"Tool {self.name!r} requires credential_provider="
                            f"{self.credential_provider!r} but no user identity was "
                            "provided by the caller (fail closed — no service identity)."
                        )

                    resolution = await _broker.resolve(
                        self.credential_provider,
                        _cred_channel,
                        _cred_user_id,
                        tool_name=self.name,
                    )

                    if isinstance(resolution, NeedsAuth):
                        _turn = current_turn_tracker()
                        if _turn is not None:
                            _turn.mark_pre_body_auth_failure()
                        raise CredentialRequired(
                            resolution.provider,
                            resolution.auth_url,
                            resolution.auth_kind,
                        )

                    # Hit — inject credential onto per-call ContextVar
                    _CREDENTIAL_VAR.set(resolution.secret)

                _turn = current_turn_tracker()
                if _turn is not None:
                    _turn.mark_body_started()

                # ── Remote execution dispatch (executor= or policy route) ─────
                # Expose this call's identity to nested data gates; reset below.
                _pctx_token = _pctx_var.set(pctx) if pctx is not None else None
                # When the call is routed to an executor we package it as an
                # envelope and hand it off; permission checks, lifecycle
                # events and result normalisation continue to run here so
                # remote and local tools look identical to the agent loop.
                if _route is not None and not args:
                    from .executors.abstract import build_envelope_from_tool

                    envelope = build_envelope_from_tool(
                        self,
                        arguments=resolved_kwargs,
                        permission_context=pctx,
                        trace_context=tool_tc,
                        timeout_seconds=_route.remote_timeout_seconds,
                        webhook_callback_url=_route.webhook_callback_url,
                    )
                    raw_result = await _route.executor.execute(envelope)
                elif hasattr(validated_args, "model_dump"):
                    raw_result = await self._execute(*args, **resolved_kwargs)
                else:
                    raw_result = await self._execute(*args, **kwargs)
            finally:
                # Always reset the ContextVar so the credential never leaks
                # to other concurrent tasks sharing the same context.
                _CREDENTIAL_VAR.reset(_cred_token)
                if _pctx_token is not None:
                    _pctx_var.reset(_pctx_token)
                if _a2ui_token is not None:
                    _A2UI_SURFACE_STATE_VAR.reset(_a2ui_token)

            # Normalise to ToolResult
            if isinstance(raw_result, ToolResult):
                tool_result = raw_result
            elif isinstance(raw_result, dict) and "status" in raw_result and "result" in raw_result:
                try:
                    tool_result = ToolResult(**raw_result)
                except Exception as e:
                    self.logger.error("Error creating ToolResult from dict: %s", e)
                    tool_result = ToolResult(
                        status="done_with_errors",
                        result=raw_result.get("result", []),
                        error=f"Error creating ToolResult: {e}",
                        metadata=raw_result.get("metadata", {}),
                    )
            elif raw_result is None:
                raise ValueError("Tool execution returned None, expected a result.")
            else:
                self.logger.info("Tool %s executed successfully", self.name)
                tool_result = ToolResult(
                    status="success",
                    result=raw_result,
                    metadata={"tool_name": self.name, "execution_time": datetime.now().isoformat()},
                )

            # ── FEAT-252 (TASK-1612): single-seam OutputScrubber hook ─────────
            # Scrub tool_result.result (and error/metadata) ONCE before return
            # so every tool — including python_repl — inherits secret redaction.
            # This is the ONLY place scrubbing happens on the way out; all
            # downstream callers receive a pre-scrubbed ToolResult.
            # Redaction is opt-in per agent: only tools stamped with
            # enable_redaction=True (flagged agents) are scrubbed — OR
            # whose owning bot registered real TOOL_OUTPUT guardrails via
            # `guardrails=[...]` (FEAT-396, corrected post-review: a bot
            # can register a custom TOOL_OUTPUT guardrail WITHOUT also
            # setting the legacy enable_redaction flag; gating on that flag
            # alone would silently skip it).
            # `_run_tool_output_guardrails()` resolves the OWNING BOT's real
            # TOOL_OUTPUT `GuardrailPipeline` — the dispatching manager's,
            # bound per call (FEAT-932), or this instance's registration
            # stamp for a direct call — honoring per-bot `guardrails=[...]`
            # config, and falls back to the process-wide default
            # `SecretsGuardrail` only when there is none (tool used outside
            # a bot context). Both come from `_guards`, captured above.
            if _guards_active:
                try:
                    _pipeline = _guards.pipeline
                    # FEAT-396 code review fix: FLAG reports were computed
                    # by the TOOL_OUTPUT pipeline and then discarded — no
                    # caller ever surfaced them, unlike the OUTPUT stage's
                    # `AIMessage.metadata["guardrails"]` handling. Accumulate
                    # them here and attach below, same shape/key convention.
                    _tool_flag_reports: dict[str, dict[str, Any]] = {}
                    if tool_result.result is not None:
                        _scrubbed_result, _reports = await _run_tool_output_guardrails(
                            _pipeline, tool_result.result, _tool_name
                        )
                        tool_result = tool_result.model_copy(update={"result": _scrubbed_result})
                        _tool_flag_reports.update(_reports)
                    if tool_result.error is not None:
                        _scrubbed_error, _reports = await _run_tool_output_guardrails(
                            _pipeline, tool_result.error, _tool_name
                        )
                        tool_result = tool_result.model_copy(update={"error": _scrubbed_error})
                        _tool_flag_reports.update(_reports)
                    if tool_result.metadata:
                        _scrubbed_metadata, _reports = await _run_tool_output_guardrails(
                            _pipeline, tool_result.metadata, _tool_name
                        )
                        tool_result = tool_result.model_copy(update={"metadata": _scrubbed_metadata})
                        _tool_flag_reports.update(_reports)
                    if _tool_flag_reports:
                        _merged_metadata = dict(tool_result.metadata)
                        _merged_metadata.setdefault("guardrails", {}).update(_tool_flag_reports)
                        tool_result = tool_result.model_copy(update={"metadata": _merged_metadata})
                except Exception as _scrub_exc:  # never let scrub errors break tool execution
                    self.logger.warning(
                        "OutputScrubber error in tool %s (non-fatal): %s",
                        _tool_name,
                        _scrub_exc,
                    )

            # ── FEAT-176: emit AfterToolCallEvent on success ──────────────────
            _lc_dur = (time.perf_counter() - _lc_t0) * 1000
            await self.events.emit(
                AfterToolCallEvent(
                    trace_context=tool_tc,
                    tool_name=_tool_name,
                    duration_ms=_lc_dur,
                    result_status=tool_result.status,
                    result_size_bytes=self._result_size(tool_result),
                    source_type="tool",
                    source_name=_tool_name,
                )
            )
            return tool_result

        except Exception as e:
            # FEAT-550 §3 M3: budget control is never converted into a ToolResult —
            # it propagates to the question's answer owner.
            from ..core.exceptions import BudgetError

            if isinstance(e, BudgetError):
                raise

            # FEAT-940: a human-interaction interrupt is control flow (suspend/resume),
            # not a tool failure — the orchestrator must receive the exception itself.
            from ..core.exceptions import HumanInteractionInterrupt

            if isinstance(e, HumanInteractionInterrupt):
                raise

            # FEAT-951: a failed HITL audit write must stop the turn, never
            # become a tool result the model can continue from.
            from ..human.journal import HitlAuditUnavailable

            if isinstance(e, HitlAuditUnavailable):
                raise

            # Let ``AuthorizationRequired`` bubble up to ``ToolManager`` so it
            # can be converted into a structured ``authorization_required``
            # ToolResult (FEAT-107, TASK-748).  Imported lazily to avoid a
            # circular import with ``parrot.auth``.
            from ..auth.exceptions import AuthorizationRequired

            if isinstance(e, AuthorizationRequired):
                raise

            # FEAT-264: Let CredentialRequired bubble up to the surface so it
            # can render the appropriate UX (A2A suspend+link, Adaptive Card,
            # CLI URL).  Imported lazily to match the pattern above.
            from ..auth.credentials import CredentialRequired as _CR

            if isinstance(e, _CR):
                raise

            # ── FEAT-176: emit ToolCallFailedEvent before returning error ─────
            _lc_dur = (time.perf_counter() - _lc_t0) * 1000
            await self.events.emit(
                ToolCallFailedEvent(
                    trace_context=tool_tc,
                    tool_name=_tool_name,
                    duration_ms=_lc_dur,
                    error_type=type(e).__name__,
                    error_message=str(e),
                    source_type="tool",
                    source_name=_tool_name,
                )
            )

            error_msg = f"Error in {self.name}: {str(e)}"
            self.logger.error("%s", error_msg)
            self.logger.debug("%s", traceback.format_exc())

            if _guards_active:
                try:
                    error_msg, _ = await _run_tool_output_guardrails(_guards.pipeline, error_msg, _tool_name)
                except Exception:
                    pass

            return ToolResult(
                status="error",
                result=None,
                error=error_msg,
                metadata=gates.scope_metadata(self, e),
            )
        finally:
            # Always clear the per-call context so stale references don't linger.
            self._current_pctx = None

    async def run(self, *args, **kwargs) -> Any:
        """
        Public alias for executing the tool directly without the ToolResult wrapper.
        Provides a direct way to get raw results instead of calling _execute().
        """
        gates.require_run_gate(self, kwargs)
        return await self._execute(*args, **kwargs)

    # Utility methods for file handling (inherited from BaseAbstractTool)
    def to_static_url(self, file_path: Union[str, Path]) -> str:
        """
        Convert an absolute file path to a static URL.

        Args:
            file_path: Absolute path to the file

        Returns:
            URL-based path for serving the static file
        """
        if not self.static_dir:
            return str(file_path)

        file_path = Path(file_path)

        try:
            relative_path = file_path.relative_to(self.static_dir)
            return f"{self.static_url.rstrip('/')}/{relative_path}"
        except ValueError:
            self.logger.warning("File %s is not within static directory %s", file_path, self.static_dir)
            return str(file_path)

    def relative_url(self, url: str) -> str:
        """
        Convert an absolute URL to a relative URL based on the base URL.

        Args:
            url: Absolute URL to convert

        Returns:
            Relative URL based on the base URL
        """
        parts = urlparse(url)
        if not parts.scheme or not parts.netloc:
            return url

        if (parts.scheme, parts.netloc) == self._base_scheme_netloc:
            return urlunparse(("", "", parts.path, parts.params, parts.query, parts.fragment))
        return url

    def generate_filename(self, prefix: str = "output", extension: str = "", include_timestamp: bool = True) -> str:
        """
        Generate a unique filename with optional timestamp.

        Args:
            prefix: File prefix
            extension: File extension (with or without dot)
            include_timestamp: Whether to include timestamp

        Returns:
            Generated filename
        """
        if include_timestamp:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{prefix}_{timestamp}"
        else:
            filename = prefix

        if extension:
            if not extension.startswith("."):
                extension = f".{extension}"
            filename += extension

        return filename

    def validate_output_path(self, file_path: Union[str, Path]) -> Path:
        """
        Validate and ensure the output path is within allowed directories.

        Args:
            file_path: Path to validate

        Returns:
            Validated Path object

        Raises:
            ValueError: If path is outside allowed directories
        """
        if not self.static_dir:
            return Path(file_path).resolve()

        file_path = Path(file_path).resolve()

        try:
            file_path.relative_to(self.static_dir.resolve())
        except ValueError as e:
            raise ValueError(f"Output path {file_path} must be within static directory {self.static_dir}") from e

        return file_path

    def __str__(self) -> str:
        return f"{self.name}: {self.description}"

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}(name='{self.name}')>"
