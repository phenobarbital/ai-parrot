"""
BaseBot - Concrete implementation of AbstractBot.

This module provides BaseBot, a concrete implementation of the AbstractBot
abstract base class. It implements all required abstract methods.
"""

from typing import Optional, Union, Type, AsyncIterator, Any, Dict, List, NamedTuple, Sequence, Tuple
from collections.abc import Callable
from contextlib import aclosing
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import UTC, datetime
import functools
import inspect
import logging
import uuid
import asyncio
import time
import warnings
from pydantic import BaseModel
from ..memory import ConversationTurn
from ..models import AIMessage, CompletionUsage, StructuredOutputConfig
from ..core.exceptions import BudgetExhausted
from ..exceptions import find_public_error
from ..models.outputs import OutputMode
from ..outputs.a2ui.emission import _wrap_create_surface, finalize_a2ui_response  # FEAT-273 (TASK-1738), FEAT-611 M5
from ..utils.helpers import RequestContext, _current_ctx
from .prompts import OUTPUT_SYSTEM_PROMPT
from .prompts.segments import CacheableSegment
from .abstract import AbstractBot, measured_turn
from ..models.status import AgentStatus
from parrot.memory.agent_memory.models import MemoryEvent, MemoryRequestScope
from parrot.memory.agent_memory.attribution import (
    bind_tool_event_capture,
    flush_tool_events,
    note_memory_exposure,
    reset_tool_event_capture,
)
from parrot.memory.agent_memory.runtime import (
    bind_memory_exposure,
    bind_memory_scope,
    reset_memory_exposure,
    reset_memory_scope,
)
from parrot.human.ingress import _stream_in_hitl_scope, current_hitl_message, hitl_message_scope
from parrot.human.journal import HitlEventJournal

# FEAT-176: Lifecycle Events
# FEAT-317: TraceContext moved to navigator_eventbus.lifecycle; imported here
# via the parrot.core.events.lifecycle re-export facade.
from parrot.core.events.lifecycle import TraceContext
from parrot.core.events.lifecycle.events import (
    BeforeInvokeEvent,
    AfterInvokeEvent,
    InvokeFailedEvent,
)

# FEAT-228: Per-agent cost & usage metrics — bind agent identity around each invocation
# user_id/session_id ContextVars: per-user usage attribution in OTEL span attributes
# current_memory_key_id (FEAT-525): scopes read_omitted_content's omission-store lookup
from parrot.observability.cost import backfill_estimated_cost as _backfill_estimated_cost
from parrot.observability.cost import last_call_cost as _last_call_cost
from ..tools.ambient_context import bind_ambient_permission_context, scoped_permission_context
from ..tools.manager import protected_turn_denied
from ..tools.sources import bind_tool_sources, merge_source_documents, reset_tool_sources
from .internal_call import in_internal_llm_call
from parrot.observability.context import (
    current_agent_name,
    current_memory_key_id,
    current_session_id,
    current_tenant,
    current_user_id,
)


def _get_interactive_result_class() -> Optional[type]:
    """Lazy import of ``InteractiveRenderResult`` (avoids circular deps)."""
    try:
        from ..models.interactive import InteractiveRenderResult as _cls

        return _cls
    except ImportError:
        return None


def _get_infographic_result_class() -> Optional[type]:
    """Lazy import of ``InfographicRenderResult`` (avoids circular deps)."""
    try:
        from ..tools.infographic_toolkit import InfographicRenderResult as _cls

        return _cls
    except ImportError:
        return None


def _resolve_call_tenant(tenant: Optional[str], ctx: Any) -> Optional[str]:
    """Resolve the tenant bound for a bot invocation.

    Explicit call input takes precedence over the request context. Returning
    ``None`` tells callers to preserve an enclosing tenant binding.
    """
    if tenant is not None:
        return tenant
    ctx_kwargs = getattr(ctx, "kwargs", None) if ctx is not None else None
    if isinstance(ctx_kwargs, dict):
        return ctx_kwargs.get("tenant")
    return None


class CallIdentityTokens(NamedTuple):
    """Context tokens created while binding one bot call's identity."""

    agent: Token
    tenant: Optional[Token]


@dataclass
class RequestToolPreparation:
    """Request-local tool/output options a bot decides before a streamed LLM call is built (FEAT-931).

    Attributes:
        use_tools: Effective tool switch for this call (drives ``tools_enabled`` and the client kwarg).
        structured_output: Structured-output request to forward; the caller's value when unchanged.
        request_tools: Request-only tools sent as the client ``tools=`` overlay. ``None`` = send no overlay key.
        prompt_addition: Extra system-prompt text for this call (e.g. a dataset catalog line), or ``None``.
        route: Label of the decision (a ``str``, or a ``str`` Enum such as PandasAgent's ``DataToolRoute``), or
            ``None`` when no routing ran. The base ``ask_stream()`` does not read it; subclasses may branch on it.
    """

    use_tools: bool
    structured_output: Any = None
    request_tools: Optional[List[Any]] = None
    prompt_addition: Optional[str] = None
    route: Optional[str] = None


def with_call_identity(method: Callable[..., Any]) -> Callable[..., Any]:
    """Bind agent and tenant identity around a coroutine entry point."""
    signature = inspect.signature(method)
    var_keyword_name = next(
        (
            parameter.name
            for parameter in signature.parameters.values()
            if parameter.kind is inspect.Parameter.VAR_KEYWORD
        ),
        None,
    )

    @functools.wraps(method)
    async def wrapper(self: "BaseBot", *args: Any, **kwargs: Any) -> Any:
        bound = signature.bind_partial(self, *args, **kwargs)
        call_kwargs = bound.arguments.get(var_keyword_name, {}) if var_keyword_name is not None else {}
        tenant = bound.arguments.get("tenant") if "tenant" in signature.parameters else call_kwargs.get("tenant")
        ctx = bound.arguments.get("ctx") if "ctx" in signature.parameters else call_kwargs.get("ctx")
        tokens = self._bind_call_identity(tenant, ctx)
        try:
            return await method(self, *args, **kwargs)
        finally:
            self._reset_call_identity(tokens)

    return wrapper


# FEAT-252 (TASK-1612): the module-level egress scrubber singleton that used
# to live here was removed in FEAT-396 (TASK-2029) — the unified OUTPUT
# GuardrailPipeline (SecretsGuardrail) now covers channel egress for ALL
# output modes, superseding the 4-chat-mode-only scrub this singleton served.

#: FEAT-611 linked-surface results and FEAT-753 ``render_mermaid_diagram`` results share the dict-lift shape.
_LIFTABLE_SURFACE_ARTIFACT_TYPES = frozenset({"a2ui_linked_surface", "a2ui_surface"})


_skill_direct_response: ContextVar[Optional[str]] = ContextVar("_skill_direct_response", default=None)


#: FEAT-971 — terminal invoke-event dispatches still running; holds a strong ref until each finishes.
_TERMINAL_DISPATCHES: set["asyncio.Task[None]"] = set()


async def _emit_terminal(events: Any, event: Any) -> None:
    """Dispatch a terminal invoke event to every subscriber even if the caller is cancelled (FEAT-971).

    Runs ``events.emit(event)`` as a task kept in ``_TERMINAL_DISPATCHES`` until done and awaits
    it through ``asyncio.shield``: a cancellation of the caller propagates at once, the dispatch
    completes. Never raises anything but the caller's own cancellation.
    """
    task = asyncio.ensure_future(events.emit(event))
    _TERMINAL_DISPATCHES.add(task)
    task.add_done_callback(_TERMINAL_DISPATCHES.discard)
    await asyncio.shield(task)


def _invoke_content(
    question: Any, message: Any, text: Optional[str] = None, *, has_text: bool = True
) -> dict[str, Optional[str]]:
    """Return the ``question``, ``response`` and ``turn_id`` fields for ``AfterInvokeEvent`` (FEAT-971).

    ``question`` is ``str(question)`` when ``question`` is not None, else None — it never depends
    on ``message``. ``response`` is None when ``has_text`` is False (the client returned no text
    answer before formatting), or when ``message.output`` is not a ``str`` and ``message.response``
    is not a non-empty ``str`` (structured output — never stringified). Otherwise it is ``text``
    whenever ``text`` is a ``str`` — the persisted answer, authoritative even when ``""`` — else
    ``message.response`` when a non-empty string, else ``message.output`` when a non-empty string,
    else None. ``message.to_text`` is never read. ``turn_id`` is ``str(message.turn_id)`` when set.
    Any attribute that is missing or raises yields None for that field; ``message=None`` yields
    ``response=text`` (when ``has_text`` and ``text`` is a ``str``, else None) and ``turn_id=None``
    and keeps ``question``. Never raises.
    """

    def _attr(name: str) -> Any:
        try:
            return getattr(message, name, None)
        except Exception:  # a property may raise — the event field then stays None
            return None

    try:
        question_text: Optional[str] = None if question is None else str(question)
    except Exception:
        question_text = None

    response: Optional[str] = None
    if has_text:
        if message is None:
            response = text if isinstance(text, str) else None
        else:
            output = _attr("output")
            answer = _attr("response")
            has_answer = isinstance(answer, str) and bool(answer)
            if not isinstance(output, str) and not has_answer:
                response = None
            elif isinstance(text, str):
                response = text
            elif has_answer:
                response = answer
            elif isinstance(output, str) and output:
                response = output

    turn_id: Optional[str] = None
    if message is not None:
        raw_turn_id = _attr("turn_id")
        if raw_turn_id:
            try:
                turn_id = str(raw_turn_id)
            except Exception:
                turn_id = None
    return {"question": question_text, "response": response, "turn_id": turn_id}


class BaseBot(AbstractBot):
    """
    Base Bot implementation providing concrete implementations of
    abstract methods defined in AbstractBot.

    This is the recommended base class for creating custom bots. It provides
    full implementations of ask, ask_stream, invoke, and conversation methods
    with support for:
    - Vector store context retrieval
    - Knowledge base integration
    - Conversation history management
    - Tool usage (agentic mode)
    - Multiple output formats
    - Security and prompt injection detection

    Subclasses can override these methods to customize behavior or use them
    as-is for standard bot functionality.
    """

    def bind_hitl_journal(self, journal: HitlEventJournal) -> None:
        """Bind the shared journal service without storing request-scoped identity.

        Public method overrides that do not call ``super()`` must open
        :func:`hitl_message_scope` at their trusted adapter boundary.
        """

        self._hitl_journal = journal

    @property
    def hitl_journal(self) -> Optional[HitlEventJournal]:
        """Return the bound HITL journal without exposing writable storage.

        Unbound bots return ``None`` so journal-aware ingress stays a no-op.
        """

        return getattr(self, "_hitl_journal", None)

    def _bind_call_tenant(self, tenant: Optional[str], ctx: Any) -> Optional[Token]:
        """Bind the tenant resolved for a call, preserving an enclosing value."""
        call_tenant = _resolve_call_tenant(tenant, ctx)
        if call_tenant is None:
            return None
        return current_tenant.set(call_tenant)

    def _memory_request_scope(
        self,
        *,
        user_id: Optional[str],
        session_id: Optional[str],
        turn_id: str,
    ) -> MemoryRequestScope:
        """Build one immutable memory scope without assigning an anonymous profile."""
        tenant_id = current_tenant.get() or getattr(self, "tenant_id", None) or "default"
        scoped_user_id = user_id.strip() if isinstance(user_id, str) and user_id.strip() else None
        return MemoryRequestScope(
            tenant_id=str(tenant_id),
            agent_id=self.name,
            user_id=scoped_user_id,
            session_id=session_id,
            turn_id=turn_id,
            identity_provenance="server_resolved" if current_tenant.get() is not None else "runtime_derived",
        )

    async def _prepare_agent_memory(self, question: str, scope: MemoryRequestScope) -> tuple[str, Optional[str]]:
        """Prepare one optional memory context for a public invocation boundary."""
        prepare_memory = getattr(self, "prepare_memory", None)
        if not callable(prepare_memory):
            return "", None
        try:
            context = await prepare_memory(question, scope=scope)
        except Exception as exc:  # noqa: BLE001 - optional memory cannot fail the primary response path
            self.logger.warning("memory preparation failed: %s", type(exc).__name__)
            return "", None
        manager = getattr(self, "_memory_manager", None)
        commit_exposure = getattr(manager, "commit_memory_exposure", None)
        if callable(commit_exposure):
            try:
                context = commit_exposure(context, scope=scope)
            except Exception as exc:  # noqa: BLE001 - context remains useful without review admission
                self.logger.warning("memory exposure commit failed: %s", type(exc).__name__)
        note_memory_exposure(context.exposure_id)
        return context.to_prompt_string(), context.exposure_id

    async def _complete_agent_memory(
        self,
        *,
        scope: MemoryRequestScope,
        question: str,
        response_text: Optional[str],
    ) -> None:
        """Record the one completed response event owned by an invocation boundary.

        Runs as a unit shielded from cancellation (issue:f36630fccd91 finding i): callers await it right after the
        shielded turn save, so a cancel there must not leave a persisted turn without its episode. A failure inside
        the detached unit is logged (type name only) and re-raised to a still-awaiting caller.

        Args:
            scope: The agent-memory request scope of this invocation.
            question: The user question of this turn.
            response_text: The persisted assistant text, or ``None``.
        """
        if protected_turn_denied():
            return
        unit = asyncio.ensure_future(
            self._complete_agent_memory_unit(scope=scope, question=question, response_text=response_text)
        )

        def _log_failure(task: "asyncio.Future[Any]") -> None:
            if task.cancelled():
                return
            exc = task.exception()  # retrieving it also silences "exception was never retrieved"
            if exc is not None:
                self.logger.error("agent-memory completion failed: %s", type(exc).__name__)

        unit.add_done_callback(_log_failure)
        await asyncio.shield(unit)

    async def _complete_agent_memory_unit(
        self,
        *,
        scope: MemoryRequestScope,
        question: str,
        response_text: Optional[str],
    ) -> None:
        """Flush buffered tool events and record the completed response event (see :meth:`_complete_agent_memory`).

        Args:
            scope: The agent-memory request scope of this invocation.
            question: The user question of this turn.
            response_text: The persisted assistant text, or ``None``.
        """
        await flush_tool_events()
        complete_memory = getattr(self, "complete_memory", None)
        if not callable(complete_memory):
            return
        event = MemoryEvent(
            event_id=scope.response_event_id(),
            kind="response",
            scope=scope,
            observed_at=datetime.now(UTC),
            payload={"query": question, "response": response_text or ""},
        )
        try:
            await complete_memory(event)
        except Exception as exc:  # noqa: BLE001 - memory failures must not discard a finalized answer
            self.logger.warning("memory completion failed: %s", type(exc).__name__)

    def _bind_call_identity(self, tenant: Optional[str] = None, ctx: Any = None) -> CallIdentityTokens:
        """Bind this bot's agent name and resolved tenant for one call."""
        if ctx is None:
            ctx = _current_ctx.get()
        agent_token = current_agent_name.set(self.name)
        tenant_token = self._bind_call_tenant(tenant, ctx)
        return CallIdentityTokens(agent=agent_token, tenant=tenant_token)

    @staticmethod
    def _reset_call_identity(tokens: Optional[CallIdentityTokens]) -> None:
        """Reset call identity tokens in reverse binding order."""
        if tokens is None:
            return
        if tokens.tenant is not None:
            current_tenant.reset(tokens.tenant)
        current_agent_name.reset(tokens.agent)

    def _resolve_metric_type(self, metric_type: Optional[str]) -> str:
        """Resolve which vector-search metric to use.

        Precedence: explicit call argument → vector_store_config.metric_type
        (from BD via the bot config) → self._metric_type → 'COSINE'.

        Without this, the hardcoded ``metric_type='EUCLIDEAN_DISTANCE'``
        defaults on ask/conversation/ask_stream would silently override
        whatever the agent's vector_store_config declared.
        """
        if metric_type:
            return metric_type
        cfg = getattr(self, "_vector_store", None) or {}
        if isinstance(cfg, dict) and cfg.get("metric_type"):
            return cfg["metric_type"]
        return getattr(self, "_metric_type", None) or "COSINE"

    def _debug_prompt_dump(
        self,
        method: str,
        system_prompt: str,
        prompt_for_llm: str,
        vector_context: str = "",
        kb_context: str = "",
        user_context: str = "",
        memory_context: str = "",
        vector_metadata: Optional[dict] = None,
    ) -> None:
        """Dump the assembled system prompt and context sizes when DEBUG is on.

        Zero-cost when the bot's logger is not at DEBUG level. Intended for
        diagnosing RAG/grounding issues — e.g. confirming that
        `rag_grounding`/`knowledge_scope` layers are present and that
        `vector_context` actually carries retrieved chunks before the call
        to ``client.ask(...)``.
        """
        if not self.logger.isEnabledFor(logging.DEBUG):
            return

        # self.logger.debug(
        #     "[%s] %s() prompt builder layers: %s",
        #     self.name, method, layer_names,
        # )
        # self.logger.debug(
        #     "[%s] %s() context sizes: system_prompt=%d, prompt=%d, "
        #     "vector=%d (chunks=%d, sources=%d), kb=%d, user=%d, "
        #     "history=%d, memory=%d",
        #     self.name, method,
        #     len(system_prompt or ""),
        #     len(prompt_for_llm or ""),
        #     len(vector_context or ""), search_results, len(sources),
        #     len(kb_context or ""),
        #     len(user_context or ""),
        #     len(memory_context or ""),
        # )

    async def conversation(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        search_type: str = "similarity",
        search_kwargs: dict = None,
        metric_type: Optional[str] = None,
        use_vector_context: bool = True,
        use_conversation_history: bool = True,
        return_sources: bool = True,
        return_context: bool = False,
        memory: Optional[Callable] = None,
        ensemble_config: dict = None,
        mode: str = "adaptive",
        ctx: Optional[RequestContext] = None,
        output_mode: OutputMode = OutputMode.DEFAULT,
        format_kwargs: dict = None,
        system_prompt: Optional[str] = None,
        use_tools: Optional[bool] = None,
        trace_context=None,
        **kwargs,
    ) -> AIMessage:
        """
        Conversation method with vector store and history integration.

        .. deprecated::
            ``conversation()`` is deprecated and will be removed in a future
            release. Use :meth:`ask` instead — it provides the same retrieval
            pipeline plus tool support, prompt-injection sanitization, and
            long-term memory hooks.

        Args:
            question: The user's question
            session_id: Session identifier for conversation history
            user_id: User identifier
            search_type: Type of search to perform ('similarity', 'mmr', 'ensemble')
            search_kwargs: Additional search parameters
            metric_type: Metric type for vector search (e.g., 'EUCLIDEAN_DISTANCE', 'EUCLIDEAN')
            limit: Maximum number of context items to retrieve
            score_threshold: Minimum score for context relevance
            use_vector_context: Whether to retrieve context from vector store
            use_conversation_history: Whether to use conversation history
            use_tools: Explicit tool switch for this call. ``None`` (default)
                lets ``mode`` decide; ``True``/``False`` overrides it, with
                the same contract as :meth:`ask` (``False`` sends no function
                declarations and drops the tool-dependent prompt layers).
            **kwargs: Additional arguments for LLM

        Returns:
            AIMessage: The response from the LLM
        """
        async def run_in_scope() -> AIMessage:
            return await self._conversation_in_scope(
                question=question,
                session_id=session_id,
                user_id=user_id,
                search_type=search_type,
                search_kwargs=search_kwargs,
                metric_type=metric_type,
                use_vector_context=use_vector_context,
                use_conversation_history=use_conversation_history,
                return_sources=return_sources,
                return_context=return_context,
                memory=memory,
                ensemble_config=ensemble_config,
                mode=mode,
                ctx=ctx,
                output_mode=output_mode,
                format_kwargs=format_kwargs,
                system_prompt=system_prompt,
                use_tools=use_tools,
                trace_context=trace_context,
                **kwargs,
            )

        journal = getattr(self, "_hitl_journal", None)
        if journal is not None and current_hitl_message() is None:
            async with hitl_message_scope(
                journal,
                question=question,
                source_agent=self.name,
                user_id=user_id,
                session_id=session_id,
            ):
                return await run_in_scope()
        return await run_in_scope()

    async def _conversation_in_scope(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        search_type: str = "similarity",
        search_kwargs: dict = None,
        metric_type: Optional[str] = None,
        use_vector_context: bool = True,
        use_conversation_history: bool = True,
        return_sources: bool = True,
        return_context: bool = False,
        memory: Optional[Callable] = None,
        ensemble_config: dict = None,
        mode: str = "adaptive",
        ctx: Optional[RequestContext] = None,
        output_mode: OutputMode = OutputMode.DEFAULT,
        format_kwargs: dict = None,
        system_prompt: Optional[str] = None,
        use_tools: Optional[bool] = None,
        trace_context=None,
        **kwargs,
    ) -> AIMessage:
        """Run one conversation turn after public ingress has resolved its HITL scope."""
        # FEAT-525: default the ids HERE, before binding, so
        # current_user_id/current_session_id/current_memory_key_id never
        # observe a call that hasn't been scoped yet (binding-order hazard,
        # spec §7). _conversation_body's own defaulting lines become no-ops
        # once it receives already-defaulted ids.
        session_id = session_id or str(uuid.uuid4())
        user_id = user_id or "anonymous"

        # FEAT-228: bind agent identity for per-agent cost/usage attribution.
        # Token-based set/reset is nested-safe (inner agents restore outer value).
        # user_id/session_id ContextVars: per-user usage attribution in OTEL spans.
        _agent_token = current_agent_name.set(self.name)
        _user_token = current_user_id.set(user_id)
        _session_token = current_session_id.set(session_id)
        _memkey_token = current_memory_key_id.set(self.memory_key_id)
        _tenant_token = self._bind_call_tenant(kwargs.get("tenant"), ctx if ctx is not None else _current_ctx.get())
        _tool_sources_list, _tool_sources_token = bind_tool_sources()
        try:
            return await self._conversation_body(
                question=question,
                session_id=session_id,
                user_id=user_id,
                search_type=search_type,
                search_kwargs=search_kwargs,
                metric_type=metric_type,
                use_vector_context=use_vector_context,
                use_conversation_history=use_conversation_history,
                return_sources=return_sources,
                return_context=return_context,
                memory=memory,
                ensemble_config=ensemble_config,
                mode=mode,
                ctx=ctx,
                output_mode=output_mode,
                format_kwargs=format_kwargs,
                system_prompt=system_prompt,
                use_tools=use_tools,
                trace_context=trace_context,
                _tool_sources=_tool_sources_list,
                **kwargs,
            )
        finally:
            reset_tool_sources(_tool_sources_token)
            if _tenant_token is not None:
                current_tenant.reset(_tenant_token)
            current_memory_key_id.reset(_memkey_token)
            current_session_id.reset(_session_token)
            current_user_id.reset(_user_token)
            current_agent_name.reset(_agent_token)

    async def _conversation_body(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        search_type: str = "similarity",
        search_kwargs: dict = None,
        metric_type: Optional[str] = None,
        use_vector_context: bool = True,
        use_conversation_history: bool = True,
        return_sources: bool = True,
        return_context: bool = False,
        memory: Optional[Callable] = None,
        ensemble_config: dict = None,
        mode: str = "adaptive",
        ctx: Optional[RequestContext] = None,
        output_mode: OutputMode = OutputMode.DEFAULT,
        format_kwargs: dict = None,
        system_prompt: Optional[str] = None,
        use_tools: Optional[bool] = None,
        trace_context=None,
        _tool_sources: Optional[List[Any]] = None,
        **kwargs,
    ) -> AIMessage:
        """Internal implementation of conversation(); called inside agent_identity scope."""
        if ctx is None:
            ctx = _current_ctx.get()
        # FEAT-224: pre-LLM output-mode routing. Runs once, and only when the
        # caller did not specify a mode (precedence: explicit > router > default).
        # No-op unless a routing mixin (IntentRouterMixin) is present.
        if output_mode == OutputMode.DEFAULT:
            _resolved_mode = await self._resolve_output_mode(question, ctx)
            if _resolved_mode is not None:
                output_mode = _resolved_mode
                if ctx is not None:
                    ctx.output_mode = _resolved_mode
            else:
                # Agent-level default (constructor output_mode=...) applies when
                # neither the caller nor the router picked a mode.
                output_mode = self._apply_default_output_mode(output_mode)
        warnings.warn(
            "BaseBot.conversation() is deprecated and will be removed in a "
            "future release. Use BaseBot.ask() instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        # Generate session ID if not provided
        if not session_id:
            session_id = str(uuid.uuid4())
        user_id = user_id or "anonymous"
        turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())

        # FEAT-176: resolve trace context and emit BeforeInvokeEvent.
        _trace_ctx_conv = trace_context or TraceContext.new_root()
        self._current_trace_context = _trace_ctx_conv
        _conv_started_ms = time.perf_counter()
        await self.events.emit(
            BeforeInvokeEvent(
                trace_context=_trace_ctx_conv,
                agent_name=self.name,
                method="conversation",
                question=question[:512],
                user_id=user_id,
                session_id=session_id,
                source_type="agent",
                source_name=self.name,
            )
        )

        limit = kwargs.get("limit", self.context_search_limit)
        score_threshold = kwargs.get("score_threshold", self.context_score_threshold)
        metric_type = self._resolve_metric_type(metric_type)
        self.logger.debug(
            "[%s] conversation() resolved metric_type=%s, score_threshold=%s",
            self.name,
            metric_type,
            score_threshold,
        )

        # ── Intent Router: pop routing kwargs before any downstream processing ──
        injected_context = kwargs.pop("injected_context", None)
        routing_decision = kwargs.pop("routing_decision", None)
        routing_trace = kwargs.pop("routing_trace", None)

        _invoke_terminal = False  # FEAT-971: one terminal invoke event per turn
        _task_turn = None  # FEAT-538: safe for the `finally` even if the try raises early
        try:
            # FEAT-538: bracket the whole turn. Inert (returns None) when
            # task memory is disabled; the matching reset lives in this
            # method's existing `finally`, so scope cannot survive an
            # exception or a cancelled stream.
            _task_turn = self._enter_task_turn(user_id, session_id)
            # Get conversation history using unified memory
            conversation_history = None
            rendered_history = []
            compaction_result = None

            memory = memory or self.conversation_memory

            if not (use_conversation_history and memory):
                await self._guard_session(user_id, session_id)
            if use_conversation_history and memory:
                conversation_history = await self._load_or_hydrate_history(memory, user_id, session_id)
                # FEAT-524: history reaches the provider exactly once, as
                # alternating user/assistant messages — never as a system-prompt
                # digest. `rendered_history` also feeds the AIMessage's
                # conversation-context metadata below.
                # FEAT-525: budgeted when a context_budget is active; byte
                # identical to the FEAT-524 plain render otherwise.
                rendered_history, compaction_result = await self.render_context_history(conversation_history)

            # Build context from different sources
            vector_metadata = {"activated_kbs": []}

            if injected_context:
                # IntentRouterMixin pre-fetched context — skip RAG retrieval.
                vector_context = injected_context
                vector_meta = {}
            else:
                # Get vector context (method handles use_vectors check internally)
                vector_context, vector_meta = await self._build_vector_context(
                    question,
                    use_vectors=use_vector_context,
                    search_type=search_type,
                    search_kwargs=search_kwargs,
                    ensemble_config=ensemble_config,
                    metric_type=metric_type,
                    limit=limit,
                    score_threshold=score_threshold,
                    return_sources=return_sources,
                )
            if vector_meta:
                vector_metadata["vector"] = vector_meta

            # Get user-specific context
            user_context = await self._build_user_context(
                user_id=user_id,
                session_id=session_id,
            )

            # Get knowledge base context
            kb_context, kb_meta = await self._build_kb_context(
                question,
                user_id=user_id,
                session_id=session_id,
                ctx=ctx,
            )
            if kb_meta.get("activated_kbs"):
                vector_metadata["activated_kbs"] = kb_meta["activated_kbs"]

            # Determine if tools should be used
            requested_use_tools = use_tools
            use_tools = self._use_tools(question)
            if mode == "adaptive":
                effective_mode = "agentic" if use_tools else "conversational"
            elif mode == "agentic":
                use_tools = True
                effective_mode = "agentic"
            else:  # conversational
                use_tools = False
                effective_mode = "conversational"
            # An explicit use_tools wins over the mode heuristic (same contract as ask()).
            if requested_use_tools is not None:
                use_tools = requested_use_tools
                effective_mode = "agentic" if use_tools else "conversational"

            # Log tool usage decision
            self.logger.info(
                f"Tool usage decision: use_tools={use_tools}, mode={mode}, "
                f"effective_mode={effective_mode}, available_tools={self.tool_manager.tool_count()}"
            )

            # Handle output mode in system prompt
            _mode = output_mode if isinstance(output_mode, str) else output_mode.value
            if output_mode != OutputMode.DEFAULT:
                # Append output mode system prompt
                if system_prompt_addon := self.formatter.get_system_prompt(output_mode):
                    if "system_prompt" in kwargs:
                        kwargs["system_prompt"] += f"\n\n{system_prompt_addon}"
                    else:
                        # added to the user_context
                        user_context += system_prompt_addon
                else:
                    # Using default Output prompt:
                    user_context += OUTPUT_SYSTEM_PROMPT.format(output_mode=_mode)
            # Create system prompt
            system_prompt_addition = system_prompt
            system_prompt = await self.create_system_prompt(
                kb_context=kb_context,
                vector_context=vector_context,
                metadata=vector_metadata,
                user_context=user_context,
                user_id=user_id,
                session_id=session_id,
                tools_enabled=use_tools,
                **kwargs,
            )
            system_prompt = self._with_prompt_addition(system_prompt, system_prompt_addition)
            system_prompt = self._with_tool_activity_guard(system_prompt, rendered_history)

            self._capture_rendered_prompt(system_prompt)
            self._debug_prompt_dump(
                method="conversation",
                system_prompt=system_prompt,
                prompt_for_llm=question,
                vector_context=vector_context,
                kb_context=kb_context,
                user_context=user_context,
                vector_metadata=vector_metadata,
            )

            # Configure LLM if needed
            llm = self.get_client()
            if new_llm := kwargs.pop("llm", None):
                llm = self.configure_llm(llm=new_llm, model=kwargs.get("model", None), **kwargs.pop("llm_config", {}))

            # Ensure model is set, falling back to client default if needed
            try:
                if not kwargs.get("model"):
                    if hasattr(llm, "default_model") and llm.default_model:
                        kwargs["model"] = llm.default_model
                    elif llm.client_type == "google":
                        kwargs["model"] = "gemini-3.8-flash"
            except Exception:
                kwargs["model"] = "gemini-3.8-flash"
            # Make the LLM call — retries and fallback are handled at the client level
            try:
                async with llm as client:
                    llm_kwargs = {
                        "prompt": question,
                        "system_prompt": system_prompt,
                        "temperature": kwargs.get("temperature", None),
                        "history": rendered_history,
                        "use_tools": use_tools,
                    }

                    if _model := kwargs.get("model", None):
                        llm_kwargs["model"] = _model

                    max_tokens = kwargs.get("max_tokens", self._llm_kwargs.get("max_tokens"))
                    if max_tokens is not None:
                        llm_kwargs["max_tokens"] = max_tokens

                    response = await self.execute_llm_call(client, "ask", **llm_kwargs)
                    # FEAT-971: did the client return a text answer? (before any formatter / get_response wrapper)
                    _has_text_answer = isinstance(response.output, str) or (
                        isinstance(response.response, str) and bool(response.response)
                    )

                    # Extract the vector-specific metadata
                    vector_info = vector_metadata.get("vector", {})
                    response.set_vector_context_info(
                        used=bool(vector_context),
                        context_length=len(vector_context) if vector_context else 0,
                        search_results_count=vector_info.get("search_results_count", 0),
                        search_type=vector_info.get("search_type", search_type) if vector_context else None,
                        score_threshold=vector_info.get("score_threshold", score_threshold),
                        sources=vector_info.get("sources", []),
                        source_documents=vector_info.get("source_documents", []),
                    )
                    response.set_conversation_context_info(
                        used=bool(rendered_history),
                        context_length=len(rendered_history),
                    )

                    # Set additional metadata
                    response.session_id = session_id
                    response.turn_id = turn_id

                    # ── Intent Router: attach routing trace/decision to metadata ──
                    if routing_trace is not None:
                        if response.metadata is None:
                            response.metadata = {}
                        response.metadata["routing_trace"] = routing_trace.model_dump()
                    if routing_decision is not None:
                        if response.metadata is None:
                            response.metadata = {}
                        response.metadata["routing_decision"] = routing_decision.model_dump()

                    # Determine output mode
                    format_kwargs = format_kwargs or {}
                    if output_mode == OutputMode.A2UI:
                        # FEAT-273: A2UI envelopes bypass the legacy formatter entirely.
                        finalize_a2ui_response(response)
                    elif output_mode in (
                        OutputMode.DEFAULT,
                        OutputMode.TERMINAL,
                        OutputMode.TELEGRAM,
                        OutputMode.MSTEAMS,
                        OutputMode.SLACK,
                        OutputMode.WHATSAPP,
                    ):
                        # Passthrough modes: TERMINAL is rendered by the CLI
                        # REPL; chat-channel modes are handled by their
                        # respective integrations — neither needs the
                        # formatter pipeline.
                        if output_mode != OutputMode.DEFAULT:
                            response.output_mode = output_mode
                    else:
                        # Check if data is empty and try to extract it from output
                        extracted_data = None
                        if not response.data:
                            extracted_data = self.formatter.extract_data(response)

                        content, wrapped = await self.formatter.format(output_mode, response, **format_kwargs)
                        response.output = content
                        response.response = wrapped
                        response.output_mode = output_mode

                        # Assign extracted data if we found any
                        if extracted_data and not response.data:
                            response.data = extracted_data

                    # Merge the turn's tool sources (vector store first) before
                    # get_response renders the sources block (FEAT tool-source-documents).
                    self._apply_tool_source_documents(response, _tool_sources, return_sources)
                    # `get_response` runs the output pipeline: save + publish AFTER it, once, from the response
                    # the caller receives (single shared step, FEAT-886).
                    _plain_answer = response.to_text  # before get_response writes its markdown wrapper
                    final = await self.get_response(response, return_sources, return_context)
                    _commit = None
                    if compaction_result is not None:
                        _commit = self.build_compaction_commit(
                            compaction_result,
                            self.estimate_prompt_tokens(rendered_history, system_prompt, question),
                        )
                    _stored_text = await self._stored_turn_text(final, _plain_answer)
                    await self._persist_finalized_turn(
                        final,
                        question=question,
                        user_id=user_id,
                        session_id=session_id,
                        turn_id=turn_id,
                        use_history=bool(use_conversation_history and memory),
                        context_used=vector_context if use_vector_context else None,
                        compaction=_commit,
                        output_mode=output_mode,
                        started=_conv_started_ms,
                        assistant_text=_stored_text,
                    )
            finally:
                await self._llm.close()
            # FEAT-971: the turn is final (guardrails ran, turn persisted, LLM closed) — emit on success.
            _conv_duration_ms = (time.perf_counter() - _conv_started_ms) * 1000
            _invoke_terminal = True  # success commit point
            await _emit_terminal(
                self.events,
                AfterInvokeEvent(
                    trace_context=_trace_ctx_conv,
                    agent_name=self.name,
                    method="conversation",
                    duration_ms=_conv_duration_ms,
                    source_type="agent",
                    source_name=self.name,
                    tenant=current_tenant.get(),
                    user_id=current_user_id.get(),
                    session_id=current_session_id.get(),
                    **_invoke_content(question, final, _stored_text, has_text=_has_text_answer),
                ),
            )
            return final

        except asyncio.CancelledError:
            self.logger.info("Conversation task was cancelled.")
            # FEAT-176: emit InvokeFailedEvent on cancellation.
            _conv_duration_ms = (time.perf_counter() - _conv_started_ms) * 1000
            if not _invoke_terminal:
                _invoke_terminal = True
                await _emit_terminal(
                    self.events,
                    InvokeFailedEvent(
                        trace_context=_trace_ctx_conv,
                        agent_name=self.name,
                        method="conversation",
                        duration_ms=_conv_duration_ms,
                        error_type="CancelledError",
                        error_message="Cancelled",
                        source_type="agent",
                        source_name=self.name,
                        tenant=current_tenant.get(),
                        user_id=current_user_id.get(),
                        session_id=current_session_id.get(),
                        question=_invoke_content(question, None)["question"],
                        turn_id=turn_id,
                    ),
                )
            raise
        except Exception as e:
            self.logger.error(f"Error in conversation: {e}")
            # FEAT-176: emit InvokeFailedEvent on exception.
            _conv_duration_ms = (time.perf_counter() - _conv_started_ms) * 1000
            if not _invoke_terminal:
                _invoke_terminal = True
                await _emit_terminal(
                    self.events,
                    InvokeFailedEvent(
                        trace_context=_trace_ctx_conv,
                        agent_name=self.name,
                        method="conversation",
                        duration_ms=_conv_duration_ms,
                        error_type=type(e).__name__,
                        error_message=str(e),
                        source_type="agent",
                        source_name=self.name,
                        tenant=current_tenant.get(),
                        user_id=current_user_id.get(),
                        session_id=current_session_id.get(),
                        question=_invoke_content(question, None)["question"],
                        turn_id=turn_id,
                    ),
                )
            raise
        finally:
            self._exit_task_turn(_task_turn)
            self._current_trace_context = None

    # Alias for conversation method
    async def chat(self, *args, **kwargs) -> AIMessage:
        """Alias for conversation method for backward compatibility."""
        return await self.conversation(*args, **kwargs)

    @scoped_permission_context
    async def invoke(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        use_conversation_history: bool = True,
        memory: Optional[Callable] = None,
        ctx: Optional[RequestContext] = None,
        response_model: Optional[Type[BaseModel]] = None,
        permission_context: Optional[Any] = None,
        **kwargs,
    ) -> AIMessage:
        """Delegate to :meth:`ask` with the ``invoke()`` defaults pinned.

        ``invoke()`` is a thin wrapper over ``self.ask`` (subclass and mixin
        ``ask()`` overrides apply): it pins ``use_vector_context=False`` and
        ``return_sources=False`` unless the caller passes them, and maps
        ``response_model`` onto ``ask()``'s ``structured_output`` (an explicit
        ``structured_output=`` keyword wins). Every other ``ask()`` keyword is
        accepted and forwarded unchanged. Intent routing runs as it does for
        ``ask()``.

        A call made inside :func:`parrot.bots.internal_call.internal_llm_call`
        is framework-internal (a routing decision) and does not reach ``ask()``:
        it runs :meth:`_internal_completion` instead.

        Args:
            question: The user's question
            session_id: Session identifier for conversation history
            user_id: User identifier
            use_conversation_history: Whether to use conversation history
            memory: Optional memory callable override
            ctx: Request context
            response_model: Pydantic model for structured output; forwarded to
                ``ask()`` as ``structured_output``.
            permission_context: Caller identity bound for the call (and
                restored after it) by ``@scoped_permission_context``.
            **kwargs: Additional arguments for ``ask()`` / the LLM

        Returns:
            AIMessage: The response from the LLM
        """
        if in_internal_llm_call():
            return await self._internal_completion(
                question,
                session_id=session_id,
                user_id=user_id,
                response_model=response_model,
            )
        kwargs.setdefault("use_vector_context", False)
        kwargs.setdefault("return_sources", False)
        if response_model is not None and "structured_output" not in kwargs:
            kwargs["structured_output"] = response_model
        return await self._invoke_turn(
            question,
            session_id=session_id,
            user_id=user_id,
            use_conversation_history=use_conversation_history,
            memory=memory,
            ctx=ctx,
            permission_context=permission_context,
            **kwargs,
        )

    async def _invoke_turn(self, question: str, **kwargs: Any) -> AIMessage:
        """Run the text turn behind :meth:`invoke`.

        Bots whose ``ask()`` does not return an ``AIMessage`` (``VoiceBot``
        streams audio) override this.

        Args:
            question: The user's question.
            **kwargs: Arguments for :meth:`ask`.

        Returns:
            AIMessage: The response of the turn.
        """
        return await self.ask(question, **kwargs)

    async def _internal_completion(
        self,
        prompt: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        response_model: Optional[Type[BaseModel]] = None,
    ) -> AIMessage:
        """Make one bare LLM call for the framework's own use.

        Routing prompts embed user text, so the call sends no tools. It also has
        no history, memory, knowledge context, ask hooks, invoke events or
        persistence, and subclass ``ask()`` overrides do not apply. The INPUT
        guardrails still run.

        Args:
            prompt: The framework-built prompt.
            session_id: Session identifier, for the guardrail context.
            user_id: User identifier, for the guardrail context.
            response_model: Pydantic model for structured output.

        Returns:
            AIMessage: The raw response from the LLM client.
        """
        outcome = await self._run_input_pipeline(
            question=prompt,
            user_id=user_id or "anonymous",
            session_id=session_id or str(uuid.uuid4()),
            method="invoke",
        )
        if outcome.blocked:
            return AIMessage(
                input=prompt,
                output="Your request could not be processed due to security concerns.",
                model="",
                provider="",
                usage=CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
                metadata={"error": "security_block"},
            )
        llm_kwargs: Dict[str, Any] = {"prompt": outcome.content, "history": [], "use_tools": False}
        if (max_tokens := self._llm_kwargs.get("max_tokens")) is not None:
            llm_kwargs["max_tokens"] = max_tokens
        if response_model is not None:
            llm_kwargs["structured_output"] = StructuredOutputConfig(output_type=response_model)
        async with self.get_client() as client:
            return await self.execute_llm_call(client, "ask", **llm_kwargs)

    # ── ask() lifecycle hooks (overridden by mixins) ──

    async def _on_pre_ask(
        self,
        question: str,
        user_id: str | None = None,
        session_id: str | None = None,
        **kwargs,
    ) -> str:
        """Hook called before the LLM call in ask().

        Override in mixins (e.g. AgentMemoryMixin) to inject additional
        context into the system prompt.

        Returns:
            Additional context string to append to the system prompt,
            or empty string.
        """
        return ""

    @staticmethod
    def _with_prompt_addition(system_prompt: Any, addition: Optional[str]) -> Any:
        """Append caller text to a string prompt or to a list of cache segments."""
        if not addition:
            return system_prompt
        if isinstance(system_prompt, list):
            return [*system_prompt, CacheableSegment(text=addition, cacheable=False)]
        return system_prompt + addition

    _TOOL_ACTIVITY_HISTORY_GUARD = (
        "\n\nHISTORY FORMAT NOTE:\n"
        "- Earlier assistant turns in conversation history may include `<tool-activity>...</tool-activity>`, "
        "`<tool-output-omitted .../>`, or `Omitted content can be recovered...` notes.\n"
        "- Those tags are system-generated read-only logs of past tool executions. "
        "NEVER write `<tool-activity>`, `<tool-output-omitted>`, or recovery-note text in your reply.\n"
        "- When you need data or calculations, invoke the declared tools via real function calls and answer in normal prose."
    )

    @classmethod
    def _with_tool_activity_guard(
        cls,
        system_prompt: Any,
        rendered_history: Optional[Sequence[Any]],
    ) -> Any:
        """Append an anti-mimicry rule when history contains ``<tool-activity>`` logs."""
        if not rendered_history:
            return system_prompt
        if any("<tool-activity>" in (getattr(msg, "content", "") or "") for msg in rendered_history):
            return cls._with_prompt_addition(system_prompt, cls._TOOL_ACTIVITY_HISTORY_GUARD)
        return system_prompt

    async def _skill_turn_for(self, question: str) -> Tuple[str, str]:
        """Return model-facing text and routing tail, failing open without a resolver."""
        _skill_direct_response.set(None)
        resolver = getattr(self, "_resolve_skill_turn", None)
        if resolver is None:
            return question, ""
        try:
            turn = await resolver(question)
            _skill_direct_response.set(getattr(turn, "direct_response", None))
            return turn.question, turn.routed_context
        except Exception as exc:
            _skill_direct_response.set(None)
            self.logger.debug("Skill resolution failed: %s", exc)
            return question, ""

    @staticmethod
    def _consume_direct_skill_response() -> Optional[str]:
        """Return and clear any direct listing reply produced by ``_skill_turn_for``."""
        direct = _skill_direct_response.get()
        if direct is not None:
            _skill_direct_response.set(None)
        return direct

    @staticmethod
    def _build_direct_skill_response(
        *,
        question: str,
        content: str,
        user_id: str,
        session_id: str,
        turn_id: str,
    ) -> AIMessage:
        """Build a zero-token AIMessage for deterministic slash commands like ``/skills``."""
        return AIMessage(
            input=question,
            output=content,
            response=content,
            model="system",
            provider="skills",
            usage=CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            user_id=user_id,
            session_id=session_id,
            turn_id=turn_id,
            finish_reason="completed",
            stop_reason="completed",
            metadata={"skill_command": True},
        )

    async def _on_post_ask(
        self,
        question: str,
        response: "AIMessage",
        user_id: str | None = None,
        session_id: str | None = None,
        **kwargs,
    ) -> None:
        """Hook called after ask() produces a successful response.

        Override in mixins (e.g. AgentMemoryMixin) to record episodes
        or perform other post-response processing. Called fire-and-forget.
        """

    def _extract_last_interactive_result(
        self,
        tool_calls: Optional[List[Any]],
    ) -> Optional[Any]:
        """Return the last ``InteractiveRenderResult`` from the tool calls list."""
        if not tool_calls:
            return None
        cls = _get_interactive_result_class()
        if cls is None:
            return None
        for tc in reversed(tool_calls):
            result = getattr(tc, "result", None)
            if isinstance(result, cls):
                return result
        return None

    def _finalize_interactive_response(
        self,
        response: Any,
        envelope: Any,
    ) -> Optional[str]:
        """Apply an ``InteractiveRenderResult`` to the agent response in place.

        Sets ``OutputMode.HTML`` (there is no ``interactive`` renderer — the
        ``interactive_*`` tools produce the artifact) and records
        ``libraries_used`` in metadata.
        """
        explanation = getattr(response, "response", None)
        if not explanation and isinstance(response.output, str):
            explanation = response.output

        response.output = envelope.html_inline or envelope.html_url
        response.output_mode = OutputMode.HTML
        response.artifact_id = envelope.artifact_id
        if explanation:
            response.response = explanation

        meta = dict(getattr(response, "metadata", None) or {})
        meta.update(
            {
                "html_url": envelope.html_url,
                "html_inline_omitted": envelope.html_inline is None,
                "enhanced": envelope.enhanced,
                "template_name": envelope.template_name,
                "theme": envelope.theme,
                "libraries_used": getattr(envelope, "libraries_used", []),
                "explanation": explanation,
            }
        )
        if hasattr(response, "metadata"):
            response.metadata = meta

        return explanation

    def _extract_last_infographic_result(
        self,
        tool_calls: Optional[List[Any]],
    ) -> Optional[Any]:
        """Return the last ``InfographicRenderResult`` from the tool calls list.

        Generalises FEAT-197 beyond ``PandasAgent``: any agent whose
        ``infographic_render`` / ``infographic_render_template`` tool produced an
        ``InfographicRenderResult`` can have it finalized to an HTML artifact.
        When multiple render calls occurred in the same turn, only the LAST one
        is returned.
        """
        if not tool_calls:
            return None
        cls = _get_infographic_result_class()
        if cls is None:
            return None
        for tc in reversed(tool_calls):
            result = getattr(tc, "result", None)
            if isinstance(result, cls):
                return result
        return None

    def _finalize_infographic_response(
        self,
        response: Any,
        envelope: Any,
    ) -> Optional[str]:
        """Apply an ``InfographicRenderResult`` to the agent response in place.

        Mirrors ``PandasAgent._finalize_infographic_response`` (FEAT-197): the
        natural-language explanation is preserved on ``response.response`` (the
        chat bubble) while ``response.output`` carries the infographic HTML
        (inline when small, otherwise the signed URL). The explanation MUST be
        captured before ``response.output`` is overwritten, because
        ``AIMessage.content`` aliases ``output``.
        """
        explanation = getattr(response, "response", None)
        if not explanation and isinstance(response.output, str):
            explanation = response.output

        response.output = envelope.html_inline or envelope.html_url
        response.output_mode = OutputMode.INFOGRAPHIC
        response.artifact_id = envelope.artifact_id
        if explanation:
            response.response = explanation

        meta = dict(getattr(response, "metadata", None) or {})
        meta.update(
            {
                "html_url": envelope.html_url,
                "html_inline_omitted": envelope.html_inline is None,
                "enhanced": envelope.enhanced,
                "template_name": envelope.template_name,
                "theme": envelope.theme,
                "explanation": explanation,
            }
        )
        if hasattr(response, "metadata"):
            response.metadata = meta

        return explanation

    def _extract_last_linked_surface_result(
        self,
        tool_calls: Optional[List[Any]],
    ) -> Optional[dict]:
        """Return the v1.0-wrapped envelope of the last successful linked-surface tool result, else None.

        Matches dict results shaped ``{"a2ui_envelope": {...}, "artifacts": [{"type": "a2ui_linked_surface", ...}]}``
        — the shape of ``qs_build_linked_surface`` (toolkit.py:410-413) and the FEAT-611 example TOOL (FEAT-611 M5).
        Also lifts the FEAT-753 ``render_mermaid_diagram`` tool (``type: "a2ui_surface"``).
        """
        if not tool_calls:
            return None
        for tc in reversed(tool_calls):
            if getattr(tc, "error", None) is not None:
                continue
            result = getattr(tc, "result", None)
            if not isinstance(result, dict) or not isinstance(result.get("a2ui_envelope"), dict):
                continue
            artifacts = result.get("artifacts")
            if isinstance(artifacts, list) and any(
                isinstance(a, dict) and a.get("type") in _LIFTABLE_SURFACE_ARTIFACT_TYPES for a in artifacts
            ):
                return _wrap_create_surface(result["a2ui_envelope"])
        return None

    def _extract_last_published_surface_id(
        self,
        tool_calls: Optional[List[Any]],
    ) -> Optional[str]:
        """Return ``surface_id`` of the last successful ``publish_surface`` tool call, else None (FEAT-611 M5)."""
        if not tool_calls:
            return None
        for tc in reversed(tool_calls):
            if getattr(tc, "name", None) != "publish_surface" or getattr(tc, "error", None) is not None:
                continue
            result = getattr(tc, "result", None)
            surface_id = result.get("surface_id") if isinstance(result, dict) else None
            if isinstance(surface_id, str) and surface_id:
                return surface_id
        return None

    def _apply_tool_source_documents(
        self,
        response: AIMessage,
        tool_sources: Optional[List[Any]],
        return_sources: bool,
    ) -> None:
        """Merge the turn's tool sources into the response (vector store first).

        Sets ``response.source_documents`` to the deduplicated merge of the
        vector-store sources (already on the response) and the sources the
        tools collected during this turn, and ``response.context_sources`` to
        the file names of the merged list without repeats. With
        ``return_sources=False`` no tool sources are added.
        """
        if not return_sources or not tool_sources:
            return
        merged = merge_source_documents(list(response.source_documents or []), list(tool_sources))
        response.source_documents = merged
        filenames: List[str] = []
        for entry in merged:
            if isinstance(entry, dict):
                filename = entry.get("filename") or entry.get("source")
            else:
                filename = getattr(entry, "filename", None) or getattr(entry, "source", None)
            if filename and filename not in filenames:
                filenames.append(filename)
        response.context_sources = filenames

    async def _finalize_clarification(
        self,
        routed: Any,
        *,
        question: str,
        user_id: str,
        session_id: str,
        turn_id: str,
        use_history: bool,
        persist_turn: bool,
        method: str,
        started: float,
    ) -> AIMessage:
        """Build, guard and persist the router's direct reply, shared by ``ask`` and ``ask_stream``.

        Follows the order of a provider turn: deletion guard (or history load, which guards), OUTPUT
        guardrails, then persistence. Memory drops a turn for a session that has no history yet.

        Args:
            routed: The routed context carrying ``direct_reply`` and the optional decision and trace.
            question: The caller's original question.
            user_id: Conversation owner.
            session_id: Conversation session.
            turn_id: Identifier of this turn.
            use_history: Whether this round reads and writes conversation history.
            persist_turn: When False the turn is neither saved nor published.
            method: Calling entry point, carried on the guardrail context.
            started: ``time.perf_counter()`` value taken when the request began.

        Returns:
            The reply as the caller must receive it.
        """
        reply = self._build_direct_skill_response(
            question=question,
            content=routed.direct_reply,
            user_id=user_id,
            session_id=session_id,
            turn_id=turn_id,
        )
        reply.provider = "intent-router"
        reply.metadata = {}
        if routed.decision is not None:
            reply.metadata["routing_decision"] = routed.decision.model_dump()
        if routed.trace is not None:
            reply.metadata["routing_trace"] = routed.trace.model_dump()
        if use_history and self.conversation_memory:
            await self._load_or_hydrate_history(self.conversation_memory, user_id, session_id)
        else:
            await self._guard_session(user_id, session_id)
        reply = await self._run_output_pipeline(reply, method=method)
        if persist_turn:
            await self._persist_finalized_turn(
                reply,
                question=question,
                user_id=user_id,
                session_id=session_id,
                turn_id=turn_id,
                use_history=use_history,
                started=started,
                assistant_text=await self._stored_turn_text(reply, routed.direct_reply),
            )
        return reply

    @scoped_permission_context
    @measured_turn(streaming=False)
    async def ask(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        search_type: str = "similarity",
        search_kwargs: dict = None,
        metric_type: Optional[str] = None,
        use_vector_context: bool = True,
        use_conversation_history: bool = True,
        return_sources: bool = True,
        memory: Optional[Callable] = None,
        ensemble_config: dict = None,
        ctx: Optional[RequestContext] = None,
        permission_context: Optional[Any] = None,
        a2ui_surface_state: Optional[Any] = None,
        structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None,
        system_prompt: Optional[str] = None,
        output_mode: OutputMode = OutputMode.DEFAULT,
        format_kwargs: dict = None,
        use_tools: bool = True,
        trace_context=None,
        tenant: Optional[str] = None,
        *,
        persist_turn: bool = True,
        **kwargs,
    ) -> AIMessage:
        """
        Ask method with tools always enabled and output formatting support.

        Args:
            question: The user's question
            session_id: Session identifier for conversation history
            user_id: User identifier
            search_type: Type of search to perform ('similarity', 'mmr', 'ensemble')
            search_kwargs: Additional search parameters
            system_prompt: System prompt to append to the generated system prompt
            metric_type: Metric type for vector search
            use_vector_context: Whether to retrieve context from vector store
            use_conversation_history: Whether to use conversation history
            return_sources: Whether to return sources in response
            memory: Optional memory handler
            ensemble_config: Configuration for ensemble search
            ctx: Request context
            tenant: Per-tenant skill scope (FEAT-707); consumed here, never forwarded.
                Ignored by bots without SkillRegistryMixin.
            persist_turn: When False the turn is neither saved to conversation memory nor published
                to the turn bus, and its agent-memory response event is not recorded — whatever
                ``use_conversation_history`` says. Everything else (LLM input, guardrails, tools,
                lifecycle events, usage) is unchanged. For internal passes such as a repair
                prompt; never set it from a client request.
            output_mode: Output formatting mode ('default', 'terminal', 'html', 'json')
            structured_output: Structured output configuration or model
            format_kwargs: Additional kwargs for formatter (show_metadata, show_sources, etc.)
            a2ui_surface_state: Optional ``SurfaceState`` for the A2UI turn
                that produced ``question`` (FEAT-469 spec §3 Module 8, G3) —
                e.g. from ``DispatchResult.surface_state`` when the turn came
                from ``A2UIRuntime.dispatch``. Made available to tools during
                this call via a reserved ``_a2ui_surface_state`` kwarg
                (``AbstractTool.execute`` pops it); never sent to the LLM.
            **kwargs: Additional arguments for LLM

        Returns:
            AIMessage or formatted output based on output_mode
        """
        async def run_in_scope() -> AIMessage:
            return await self._ask_in_scope(
                question=question,
                session_id=session_id,
                user_id=user_id,
                search_type=search_type,
                search_kwargs=search_kwargs,
                metric_type=metric_type,
                use_vector_context=use_vector_context,
                use_conversation_history=use_conversation_history,
                return_sources=return_sources,
                memory=memory,
                ensemble_config=ensemble_config,
                ctx=ctx,
                permission_context=permission_context,
                a2ui_surface_state=a2ui_surface_state,
                structured_output=structured_output,
                system_prompt=system_prompt,
                output_mode=output_mode,
                format_kwargs=format_kwargs,
                use_tools=use_tools,
                trace_context=trace_context,
                tenant=tenant,
                persist_turn=persist_turn,
                **kwargs,
            )

        journal = getattr(self, "_hitl_journal", None)
        if journal is not None and current_hitl_message() is None:
            async with hitl_message_scope(
                journal,
                question=question,
                source_agent=self.name,
                user_id=user_id,
                session_id=session_id,
            ):
                return await run_in_scope()
        return await run_in_scope()

    async def _ask_in_scope(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        search_type: str = "similarity",
        search_kwargs: dict = None,
        metric_type: Optional[str] = None,
        use_vector_context: bool = True,
        use_conversation_history: bool = True,
        return_sources: bool = True,
        memory: Optional[Callable] = None,
        ensemble_config: dict = None,
        ctx: Optional[RequestContext] = None,
        permission_context: Optional[Any] = None,
        a2ui_surface_state: Optional[Any] = None,
        structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None,
        system_prompt: Optional[str] = None,
        output_mode: OutputMode = OutputMode.DEFAULT,
        format_kwargs: dict = None,
        use_tools: bool = True,
        trace_context=None,
        tenant: Optional[str] = None,
        *,
        persist_turn: bool = True,
        **kwargs,
    ) -> AIMessage:
        """Run one ask turn after public ingress has resolved its HITL scope."""
        # FEAT-228: bind agent identity for per-agent cost/usage attribution.
        _agent_token = current_agent_name.set(self.name)
        # Pre-declared so `finally` below can safely no-op if an exception is
        # raised before the ContextVars are bound (they are bound AFTER the
        # id defaults, per the FEAT-525 binding-order fix, spec §7).
        _user_token = _session_token = _memkey_token = None
        _tenant_token = None
        _generic_tenant_token = None
        _memory_scope_token = _memory_exposure_token = _memory_context_exposure_token = None
        _memory_tool_capture_token = None
        # FEAT-707: a /trigger skill set during this call never outlives it,
        # even when the call fails before create_system_prompt() consumes it.
        from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope

        _skill_scope = enter_active_skill_scope()
        # FEAT-176 bookkeeping, bound BEFORE the try because every `except`
        # branch below reads both. Anything that raises earlier than their
        # original in-try assignment — the input guardrail pipeline, for one —
        # would otherwise make the handler itself raise UnboundLocalError and
        # replace the real exception with a misleading one.
        _trace_ctx = trace_context or TraceContext.new_root()
        _ask_started_ms = time.perf_counter()
        _invoke_terminal = False  # FEAT-971: one terminal invoke event per turn
        _router_turn = False  # True while routing, or answering directly: that turn has no invoke events
        turn_id = None  # FEAT-971: assigned inside the try; the failure handlers read it
        _task_turn = None  # FEAT-538: safe for the `finally` even if the try raises early
        _tool_sources_list, _tool_sources_token = bind_tool_sources()
        try:
            if ctx is None:
                ctx = _current_ctx.get()
            _generic_tenant_token = self._bind_call_tenant(tenant, ctx)
            _enter = getattr(self, "_enter_skill_tenant", None)
            if _enter is not None:
                _tenant_token = _enter(tenant, ctx)
            # FEAT-224: pre-LLM output-mode routing. Runs once, and only when the
            # caller did not specify a mode (precedence: explicit > router > default).
            # No-op unless a routing mixin (IntentRouterMixin) is present.
            # An internal LLM call (parrot.bots.internal_call) skips the whole
            # step: it needs the raw LLM text, not a resolved/applied mode.
            if output_mode == OutputMode.DEFAULT and not in_internal_llm_call():
                _resolved_mode = await self._resolve_output_mode(question, ctx)
                if _resolved_mode is not None:
                    output_mode = _resolved_mode
                    if ctx is not None:
                        ctx.output_mode = _resolved_mode
                else:
                    # Agent-level default (constructor output_mode=...) applies
                    # when neither the caller nor the router picked a mode.
                    output_mode = self._apply_default_output_mode(output_mode)
            # After output-mode routing: its internal LLM call must not take the /trigger skill.
            _skill_question, _routed_skill_context = await self._skill_turn_for(question)
            _direct_skill_reply = self._consume_direct_skill_response()
            # Retain transport identity before the history-only anonymous fallback.
            _memory_user_id = user_id
            # Generate session ID if not provided
            session_id = session_id or str(uuid.uuid4())
            user_id = user_id or "anonymous"
            turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())
            if _direct_skill_reply is not None:
                return self._build_direct_skill_response(
                    question=question,
                    content=_direct_skill_reply,
                    user_id=user_id,
                    session_id=session_id,
                    turn_id=turn_id,
                )
            # FEAT-538: bracket the whole turn. Inert (returns None) when
            # task memory is disabled; the matching reset lives in this
            # method's existing `finally`, so scope cannot survive an
            # exception or a cancelled stream.
            _task_turn = self._enter_task_turn(user_id, session_id)
            _memory_scope = self._memory_request_scope(
                user_id=_memory_user_id,
                session_id=session_id,
                turn_id=turn_id,
            )
            _memory_scope_token = bind_memory_scope(_memory_scope)
            _memory_exposure_token = bind_memory_exposure(None)
            _memory_tool_capture_token = bind_tool_event_capture(
                _memory_scope,
                getattr(self, "_memory_manager", None),
            )
            # FEAT-525: bind AFTER defaulting (binding-order hazard, spec §7) —
            # user_id/session_id ContextVars: per-user usage attribution in OTEL spans.
            _user_token = current_user_id.set(user_id)
            _session_token = current_session_id.set(session_id)
            _memkey_token = current_memory_key_id.set(self.memory_key_id)
            _trusted_source = kwargs.pop("_trusted_source", False)

            # SECURITY (FEAT-396): run the unified INPUT guardrail pipeline
            # (prompt-injection detection + legacy PromptPipeline
            # transforms). The wrap/transform is for the LLM call ONLY —
            # keep ``question`` clean so events, conversation memory, vector
            # retrieval and downstream agents see the canonical input.
            _input_outcome = await self._run_input_pipeline(
                question=_skill_question,
                user_id=user_id,
                session_id=session_id,
                method="ask",
                _trusted_source=_trusted_source,
            )
            if _input_outcome.blocked:
                # Same canned shape as the legacy PromptInjectionException
                # catch, including `threats_detected` — now sourced from the
                # blocking guardrail's report (see PromptInjectionGuardrail).
                # NOTE (FEAT-396 TASK-2028): see the `invoke()` seam above for
                # why this uses `input=`/`output=`/`model=`/`provider=`/
                # `usage=` instead of the invalid `content=` kwarg the
                # pre-migration code used here.
                _threats_detected = _input_outcome.flag_reports.get("prompt_injection", {}).get("threats_detected", 0)
                return AIMessage(
                    input=question,
                    output="Your request could not be processed due to security concerns. Please rephrase your question.",
                    model="",
                    provider="",
                    usage=CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
                    metadata={"error": "security_block", "threats_detected": _threats_detected},
                )
            prompt_for_llm = _input_outcome.content

            # FEAT-1003: pre-LLM intent routing, after the INPUT guardrail (a blocked input never
            # routes) and with the caller identity bound (restored by @scoped_permission_context).
            # An internal LLM call never routes: it IS the router's own fallback.
            bind_ambient_permission_context(permission_context)
            if in_internal_llm_call():
                _intent_routed = None
            else:
                _router_turn = True
                _intent_routed = await self._resolve_routed_context(_skill_question)
                _router_turn = _intent_routed is not None and _intent_routed.direct_reply is not None
            if _intent_routed is not None and _intent_routed.direct_reply is not None:
                # HITL clarification: no LLM call, and returned before BeforeInvokeEvent so the
                # turn emits no invoke event (FEAT-971), like a guardrail-blocked input.
                # Saved turns are published under this request's trace (an internal call never routes).
                self._current_trace_context = _trace_ctx
                _hitl_reply = await self._finalize_clarification(
                    _intent_routed,
                    question=question,
                    user_id=user_id,
                    session_id=session_id,
                    turn_id=turn_id,
                    use_history=bool(use_conversation_history),
                    persist_turn=persist_turn,
                    method="ask",
                    started=_ask_started_ms,
                )
                return _hitl_reply

            # FEAT-176: publish the trace context resolved above and emit
            # BeforeInvokeEvent. An internal LLM call runs inside an outer
            # turn and must leave that turn's trace context in place.
            if not in_internal_llm_call():
                self._current_trace_context = _trace_ctx
            await self.events.emit(
                BeforeInvokeEvent(
                    trace_context=_trace_ctx,
                    agent_name=self.name,
                    method="ask",
                    question=question[:512],
                    user_id=user_id,
                    session_id=session_id,
                    source_type="agent",
                    source_name=self.name,
                )
            )

            # Update status and trigger start event
            self.status = AgentStatus.WORKING
            self._trigger_event(self.EVENT_TASK_STARTED, agent_name=self.name, task=question, session_id=session_id)

            # Set max_tokens using bot default when provided
            default_max_tokens = self._llm_kwargs.get("max_tokens", None)
            max_tokens = kwargs.get("max_tokens", default_max_tokens)
            limit = kwargs.get("limit", self.context_search_limit)
            if limit <= 5:
                self.logger.warning(
                    f"Context search limit is set to {limit}, which may result in insufficient context for the LLM. Consider increasing the limit for better responses."
                )
                limit = 10  # enforce a minimum limit to ensure some context is retrieved
            score_threshold = kwargs.get("score_threshold", self.context_score_threshold)
            metric_type = self._resolve_metric_type(metric_type)
            self.logger.debug(
                "[%s] ask() resolved metric_type=%s, score_threshold=%s, limit=%s",
                self.name,
                metric_type,
                score_threshold,
                limit,
            )
            ask_started = time.perf_counter()

            # Get conversation history
            conversation_history = None
            rendered_history = []
            compaction_result = None
            memory = memory or self.conversation_memory

            phase_started = time.perf_counter()
            if not (use_conversation_history and memory):
                await self._guard_session(user_id, session_id)
            if use_conversation_history and memory:
                conversation_history = await self._load_or_hydrate_history(memory, user_id, session_id)
                # FEAT-524: history reaches the provider exactly once, as
                # alternating user/assistant messages — never as a system-prompt
                # digest. `rendered_history` also feeds the AIMessage's
                # conversation-context metadata below.
                # FEAT-525: budgeted when a context_budget is active; byte
                # identical to the FEAT-524 plain render otherwise.
                rendered_history, compaction_result = await self.render_context_history(conversation_history)
            self.logger.debug(
                "[%s] ask timing: conversation_history_ms=%.1f",
                self.name,
                (time.perf_counter() - phase_started) * 1000,
            )

            # Build context from different sources
            vector_metadata = {"activated_kbs": []}

            # Get vector context (method handles use_vectors check internally)
            phase_started = time.perf_counter()
            if _intent_routed is not None and _intent_routed.context:
                # FEAT-1003: routed context replaces retrieval, as conversation() does with injected_context.
                vector_context, vector_meta = _intent_routed.context, {}
            else:
                vector_context, vector_meta = await self._build_vector_context(
                    question,
                    use_vectors=use_vector_context,
                    search_type=search_type,
                    search_kwargs=search_kwargs,
                    ensemble_config=ensemble_config,
                    metric_type=metric_type,
                    limit=limit,
                    score_threshold=score_threshold,
                    return_sources=return_sources,
                )
            if vector_meta:
                vector_metadata["vector"] = vector_meta
            self.logger.debug(
                "[%s] ask timing: vector_context_ms=%.1f context_chars=%d",
                self.name,
                (time.perf_counter() - phase_started) * 1000,
                len(vector_context or ""),
            )

            # Get user-specific context
            phase_started = time.perf_counter()
            user_context = await self._build_user_context(
                user_id=user_id,
                session_id=session_id,
            )
            self.logger.debug(
                "[%s] ask timing: user_context_ms=%.1f context_chars=%d",
                self.name,
                (time.perf_counter() - phase_started) * 1000,
                len(user_context or ""),
            )

            # Get knowledge base context
            phase_started = time.perf_counter()
            kb_context, kb_meta = await self._build_kb_context(
                question,
                user_id=user_id,
                session_id=session_id,
                ctx=ctx,
            )
            if kb_meta.get("activated_kbs"):
                vector_metadata["activated_kbs"] = kb_meta["activated_kbs"]
            self.logger.debug(
                "[%s] ask timing: kb_context_ms=%.1f context_chars=%d",
                self.name,
                (time.perf_counter() - phase_started) * 1000,
                len(kb_context or ""),
            )

            # Pre-LLM: retrieve the one scoped supplementary memory context.
            phase_started = time.perf_counter()
            memory_context, memory_exposure_id = await self._prepare_agent_memory(question, _memory_scope)
            if memory_exposure_id is not None:
                _memory_context_exposure_token = bind_memory_exposure(memory_exposure_id)
            self.logger.debug(
                "[%s] ask timing: long_term_memory_ms=%.1f context_chars=%d",
                self.name,
                (time.perf_counter() - phase_started) * 1000,
                len(memory_context or ""),
            )

            # Pre-LLM: episodic / mixin-provided context
            episodic_context = ""
            phase_started = time.perf_counter()
            try:
                episodic_context = await self._on_pre_ask(
                    question,
                    user_id=user_id,
                    session_id=session_id,
                )
            except Exception as _pre_exc:
                self.logger.debug("_on_pre_ask hook failed: %s", _pre_exc)

            if episodic_context:
                memory_context = f"{memory_context}\n\n{episodic_context}" if memory_context else episodic_context
            if _routed_skill_context:
                memory_context = (
                    f"{memory_context}\n\n{_routed_skill_context}" if memory_context else _routed_skill_context
                )
            self.logger.debug(
                "[%s] ask timing: pre_ask_hook_ms=%.1f episodic_chars=%d",
                self.name,
                (time.perf_counter() - phase_started) * 1000,
                len(episodic_context or ""),
            )

            _mode = output_mode if isinstance(output_mode, str) else output_mode.value

            # Handle output mode in system prompt
            if output_mode != OutputMode.DEFAULT:
                # Append output mode system prompt
                if system_prompt_addon := self.formatter.get_system_prompt(output_mode):
                    if "system_prompt" in kwargs:
                        kwargs["system_prompt"] += f"\n\n{system_prompt_addon}"
                    else:
                        # added to the user_context
                        user_context += system_prompt_addon
                else:
                    # Using default Output prompt:
                    user_context += OUTPUT_SYSTEM_PROMPT.format(output_mode=_mode)
            # Create system prompt
            system_prompt_addition = system_prompt
            phase_started = time.perf_counter()
            system_prompt = await self.create_system_prompt(
                kb_context=kb_context,
                vector_context=vector_context,
                metadata=vector_metadata,
                user_context=user_context,
                memory_context=memory_context or None,
                permission_context=permission_context,
                user_id=user_id,
                session_id=session_id,
                tools_enabled=use_tools,
                **self._tool_efficiency_prompt_kwargs(use_tools, kwargs),
                **kwargs,
            )
            system_prompt = self._with_prompt_addition(system_prompt, system_prompt_addition)
            system_prompt = self._with_tool_activity_guard(system_prompt, rendered_history)
            self.logger.debug(
                "[%s] ask timing: create_system_prompt_ms=%.1f system_prompt_chars=%d",
                self.name,
                (time.perf_counter() - phase_started) * 1000,
                len(system_prompt or ""),
            )

            self._capture_rendered_prompt(system_prompt)
            self._debug_prompt_dump(
                method="ask",
                system_prompt=system_prompt,
                prompt_for_llm=prompt_for_llm,
                vector_context=vector_context,
                kb_context=kb_context,
                user_context=user_context,
                memory_context=memory_context,
                vector_metadata=vector_metadata,
            )

            # Configure LLM if needed
            llm = self.get_client()
            if new_llm := kwargs.pop("llm", None):
                llm = self.configure_llm(llm=new_llm, model=kwargs.get("model", None), **kwargs.pop("llm_config", {}))

            # Make the LLM call — retries and fallback are handled at the client level
            async with llm as client:
                self.logger.debug(
                    "[%s] ask timing: pre_llm_total_ms=%.1f prompt_chars=%d",
                    self.name,
                    (time.perf_counter() - ask_started) * 1000,
                    len(prompt_for_llm or ""),
                )
                # Forward caller identity to the tool manager so per-user
                # credential resolvers (e.g. Jira OAuth2 3LO) can look up
                # the right token. Attached as an instance attribute so it
                # survives across tool-loop iterations inside the client.
                client._permission_context = bind_ambient_permission_context(permission_context)

                # FEAT-469 (spec §3 Module 8): surface the A2UI SurfaceState
                # to any tool invoked during this call's tool loop. Cannot
                # reuse the client-attribute route above (that hop requires
                # ToolManager.execute_tool()/each LLM client to read a NEW
                # attribute — out of this feature's scope); a ContextVar
                # achieves the same effect without touching either. Set
                # unconditionally (including to None) so a stale value from
                # a PRIOR ask() on the same task/coroutine never leaks
                # forward — see AbstractTool.execute()'s docstring.
                from ..tools.abstract import _A2UI_SURFACE_STATE_VAR

                _A2UI_SURFACE_STATE_VAR.set(a2ui_surface_state)

                # FEAT-550: bind the whole-question token budget scope before LLM
                # kwargs are assembled (spec §2.1). Child (inherited) scopes re-raise
                # BudgetExhausted to their owner; roots translate it (spec §2.3).
                _budget_request = self._resolve_bot_budget(kwargs)
                _budget_is_child = _budget_request.scope is not None
                async with self._bind_question_scope(_budget_request) as _budget_scope:

                    llm_kwargs = {
                        "prompt": prompt_for_llm,
                        "system_prompt": system_prompt,
                        "temperature": kwargs.get("temperature", None),
                        "history": rendered_history,
                        "use_tools": use_tools,
                    }

                    if "tool_type" in kwargs:
                        llm_kwargs["tool_type"] = kwargs["tool_type"]

                    if max_tokens is not None:
                        llm_kwargs["max_tokens"] = max_tokens

                    # Forward max_iterations only when the active LLM client
                    # advertises it (currently only the Google client). Other
                    # backends (OpenAI, Groq, etc.) have no max_iterations param
                    # on ask(), so blindly forwarding would raise TypeError.
                    # FEAT-182: this is the primary enforcement path for the
                    # GitHubReviewer tool-call cap (max_review_tool_calls).
                    if "max_iterations" in kwargs:
                        try:
                            ask_params = inspect.signature(client.ask).parameters
                        except (TypeError, ValueError):
                            ask_params = {}
                        if "max_iterations" in ask_params:
                            llm_kwargs["max_iterations"] = kwargs["max_iterations"]

                    if structured_output:
                        if isinstance(structured_output, type) and issubclass(structured_output, BaseModel):
                            llm_kwargs["structured_output"] = StructuredOutputConfig(output_type=structured_output)
                        elif isinstance(structured_output, StructuredOutputConfig):
                            llm_kwargs["structured_output"] = structured_output

                    phase_started = time.perf_counter()
                    try:
                        _eff_token = self._bind_tool_efficiency(
                            client, question, use_tools=use_tools, caller_max_rounds=kwargs.get("max_iterations")
                        )
                        try:
                            response = await self.execute_llm_call(client, "ask", **llm_kwargs)
                        finally:
                            self._reset_tool_efficiency(client, _eff_token)
                    except BudgetExhausted as _bx:
                        if _budget_is_child:
                            raise  # propagate budget control to the owner (spec §2.3)
                        response = self._budget_partial_message(
                            prompt_for_llm,
                            _bx,
                            model=str(getattr(client, "model", "")),
                            provider=getattr(client, "client_type", ""),
                        )
                    if _budget_scope is not None and not response.metadata.get("token_budget"):
                        # code-reviewer finding, FEAT-550 wrap-up: `_budget_partial_message`
                        # ALWAYS sets metadata["token_budget"] (even to {} when the child
                        # scope's BudgetExhausted.report carried nothing but partial_text),
                        # so a bare `not in` presence check never fires and the real ledger
                        # report was silently dropped for every bot-level exhaustion.
                        response.metadata["token_budget"] = (await _budget_scope.ledger.report()).model_dump()

                    self.logger.info(
                        "[%s] ask timing: client.ask_ms=%.1f model=%s use_tools=%s",
                        self.name,
                        (time.perf_counter() - phase_started) * 1000,
                        getattr(response, "model", None),
                        use_tools,
                    )

                # FEAT-396 code review fix: surface INPUT-stage FLAG reports
                # (computed above by `_run_input_pipeline`, previously
                # discarded) the same way `_run_output_pipeline` already
                # does for OUTPUT-stage ones.
                self._merge_guardrail_reports(response, _input_outcome.flag_reports)

                phase_started = time.perf_counter()
                # The answer as the LLM gave it, before a formatter / envelope finalizer writes its
                # presentation wrapper to `response.response` (what the conversation keeps, FEAT-886).
                _plain_answer = response.to_text if isinstance(response.output, str) or response.response else None
                # FEAT-971: did the client return a text answer? (before any formatter / envelope finalizer)
                _has_text_answer = isinstance(response.output, str) or (
                    isinstance(response.response, str) and bool(response.response)
                )

                # Enhance response with metadata
                vector_info = vector_metadata.get("vector", {})
                response.set_vector_context_info(
                    used=bool(vector_context),
                    context_length=len(vector_context) if vector_context else 0,
                    search_results_count=vector_info.get("search_results_count", 0),
                    search_type=vector_info.get("search_type", search_type) if vector_context else None,
                    score_threshold=vector_info.get("score_threshold", score_threshold),
                    sources=vector_info.get("sources", []),
                    source_documents=vector_info.get("source_documents", []),
                )

                response.set_conversation_context_info(
                    used=bool(rendered_history),
                    context_length=len(rendered_history),
                )

                if return_sources and vector_info.get("source_documents"):
                    response.source_documents = vector_info["source_documents"]
                    response.context_sources = vector_info.get("context_sources", [])

                # Merge the turn's tool sources (vector store first, no duplicates).
                self._apply_tool_source_documents(response, _tool_sources_list, return_sources)

                response.session_id = session_id
                response.turn_id = turn_id

                # FEAT-1003: expose the routing outcome, as conversation() does.
                if _intent_routed is not None:
                    if response.metadata is None:
                        response.metadata = {}
                    if _intent_routed.decision is not None:
                        response.metadata["routing_decision"] = _intent_routed.decision.model_dump()
                    if _intent_routed.trace is not None:
                        response.metadata["routing_trace"] = _intent_routed.trace.model_dump()

                # Extract data from last tool execution if response.data is None
                # and tools were executed
                if response.data is None and response.has_tools and return_sources:
                    # Get the last tool call that has a result
                    for tool_call in reversed(response.tool_calls):
                        if tool_call.result is not None and tool_call.error is None:
                            # Sanitize the result for JSON serialization
                            response.data = self._sanitize_tool_data(tool_call.result)
                            break

                # Tool-driven interactive HTML artifact: when the agent's
                # ``interactive_render`` tool produced an InteractiveRenderResult,
                # finalize it to an HTML artifact and bypass the renderer dispatch
                # entirely. There is NO ``interactive`` renderer — the mode is a
                # request-side signal handled by the ``interactive_*`` tools.
                interactive_envelope = self._extract_last_interactive_result(getattr(response, "tool_calls", None))
                if interactive_envelope is not None:
                    if getattr(interactive_envelope, "a2ui_envelope", None) is not None:
                        response.a2ui_envelope = interactive_envelope.a2ui_envelope
                        finalize_a2ui_response(response)
                    else:
                        self._finalize_interactive_response(response, interactive_envelope)
                    self.logger.info(
                        "InteractiveRenderResult detected — bypassing formatter: " "artifact_id=%s enhanced=%s a2ui=%s",
                        interactive_envelope.artifact_id,
                        interactive_envelope.enhanced,
                        interactive_envelope.a2ui_envelope is not None,
                    )
                elif output_mode == OutputMode.INTERACTIVE:
                    # Interactive mode was requested but no artifact was produced
                    # (toolkit not registered, or the LLM answered in prose).
                    # Downgrade to DEFAULT so we don't dispatch to a renderer
                    # that doesn't exist.
                    self.logger.warning(
                        "output_mode=interactive requested but no interactive "
                        "artifact was produced; falling back to plain response."
                    )
                    output_mode = OutputMode.DEFAULT
                    response.output_mode = OutputMode.DEFAULT

                # Tool-driven infographic HTML artifact (FEAT-197, generalized):
                # when any agent's ``infographic_render`` /
                # ``infographic_render_template`` tool produced an
                # ``InfographicRenderResult``, finalize it to an HTML artifact and
                # bypass the formatter — the same contract ``PandasAgent`` uses,
                # now available to every ``Agent``.
                infographic_envelope = self._extract_last_infographic_result(getattr(response, "tool_calls", None))
                if infographic_envelope is not None:
                    # FEAT-527: dual-emit routing. Every render now carries an
                    # A2UI envelope by default (emit_a2ui=True), so the
                    # requested output_mode decides the PRIMARY shape and the
                    # other emission rides along additively — neither lane is
                    # dropped on the floor.
                    a2ui_envelope = getattr(infographic_envelope, "a2ui_envelope", None)
                    if output_mode == OutputMode.A2UI and a2ui_envelope is not None:
                        explanation = getattr(response, "response", None)
                        if not explanation and isinstance(response.output, str):
                            explanation = response.output
                        response.a2ui_envelope = a2ui_envelope
                        response.artifact_id = infographic_envelope.artifact_id
                        finalize_a2ui_response(response)
                        meta = dict(getattr(response, "metadata", None) or {})
                        meta.update(
                            {
                                "html_url": infographic_envelope.html_url,
                                "artifact_id": infographic_envelope.artifact_id,
                                "template_name": infographic_envelope.template_name,
                                "theme": infographic_envelope.theme,
                                "enhanced": infographic_envelope.enhanced,
                            }
                        )
                        response.metadata = meta
                        if explanation:
                            response.response = explanation
                    else:
                        if output_mode == OutputMode.A2UI and a2ui_envelope is None:
                            self.logger.warning(
                                "InfographicRenderResult requested output_mode=A2UI but "
                                "no A2UI envelope was produced; falling back to the HTML "
                                "lane. artifact_id=%s",
                                infographic_envelope.artifact_id,
                            )
                        # HTML-primary (default mode, or A2UI-requested-but-no-envelope
                        # fallback): keep the documented HTML envelope and additionally
                        # carry a2ui_envelope when one is available (G2/G6).
                        self._finalize_infographic_response(response, infographic_envelope)
                        if a2ui_envelope is not None:
                            response.a2ui_envelope = a2ui_envelope
                    self.logger.info(
                        "InfographicRenderResult detected — bypassing formatter: " "artifact_id=%s a2ui=%s",
                        infographic_envelope.artifact_id,
                        a2ui_envelope is not None,
                    )
                elif output_mode == OutputMode.INFOGRAPHIC:
                    self.logger.warning(
                        "output_mode=infographic requested but no infographic "
                        "artifact was produced; falling back to plain response."
                    )
                    output_mode = OutputMode.DEFAULT
                    response.output_mode = OutputMode.DEFAULT

                # FEAT-611 M5: linked-surface lift (precedence interactive > infographic > linked).
                # Dict tool results ({"a2ui_envelope", "artifacts":[{"type":"a2ui_linked_surface"}]}) are only
                # lifted when neither typed lift ran and nothing else already set an envelope.
                if (
                    interactive_envelope is None
                    and infographic_envelope is None
                    and getattr(response, "a2ui_envelope", None) is None
                ):
                    linked_envelope = self._extract_last_linked_surface_result(getattr(response, "tool_calls", None))
                    if linked_envelope is not None:
                        response.a2ui_envelope = linked_envelope
                        self.logger.info(
                            "Linked A2UI surface lifted from tool result: surface=%s",
                            linked_envelope.get("createSurface", {}).get("surfaceId"),
                        )
                published_surface_id = self._extract_last_published_surface_id(getattr(response, "tool_calls", None))
                if published_surface_id is not None:
                    meta = dict(getattr(response, "metadata", None) or {})
                    meta["a2ui_surface_id"] = published_surface_id
                    response.metadata = meta

                # Determine output mode
                format_kwargs = format_kwargs or {}
                if interactive_envelope is not None or infographic_envelope is not None:
                    pass  # already finalized above — skip the formatter
                elif output_mode in [
                    OutputMode.TERMINAL,
                    OutputMode.TELEGRAM,
                    OutputMode.MSTEAMS,
                    OutputMode.SLACK,
                    OutputMode.WHATSAPP,
                ]:
                    # FEAT-252 (TASK-1612) channel-egress scrub used to run
                    # HERE, gated to these 4 chat modes only. FEAT-396
                    # (TASK-2029) folds it into the general OUTPUT
                    # GuardrailPipeline call below, which now runs for ALL
                    # output modes (a deliberate behavior extension — spec
                    # §2) — nothing mode-specific left to do here.
                    response.output_mode = output_mode

                elif output_mode == OutputMode.A2UI:
                    # FEAT-273: A2UI envelopes bypass the legacy formatter entirely.
                    finalize_a2ui_response(response)

                elif output_mode != OutputMode.DEFAULT:
                    # Check if data is empty and try to extract it from output
                    extracted_data = None
                    if not response.data:
                        extracted_data = self.formatter.extract_data(response)

                    content, wrapped = await self.formatter.format(output_mode, response, **format_kwargs)
                    response.output = content
                    response.response = wrapped
                    response.output_mode = output_mode

                    # Assign extracted data if we found any
                    if extracted_data and not response.data:
                        response.data = extracted_data

                # FEAT-396 (TASK-2029): unified OUTPUT guardrail pipeline —
                # runs for every output_mode (supersedes the old 4-chat-mode-only
                # channel-egress scrub branch above).
                response = await self._run_output_pipeline(response, method="ask")
                # Save + publish ONCE, from the finalized response (single shared step, FEAT-886).
                _commit = None
                if compaction_result is not None:
                    _commit = self.build_compaction_commit(
                        compaction_result,
                        self.estimate_prompt_tokens(rendered_history, system_prompt, question),
                    )
                _stored_text = await self._stored_turn_text(response, _plain_answer)
                if persist_turn:
                    await self._persist_finalized_turn(
                        response,
                        question=question,
                        user_id=user_id,
                        session_id=session_id,
                        turn_id=turn_id,
                        use_history=bool(use_conversation_history and memory),
                        context_used=vector_context if use_vector_context else None,
                        compaction=_commit,
                        output_mode=output_mode,
                        started=_ask_started_ms,
                        assistant_text=_stored_text,
                    )
                    await self._complete_agent_memory(
                        scope=_memory_scope,
                        question=question,
                        response_text=_stored_text,
                    )
                self.logger.debug(
                    "[%s] ask timing: memory_add_turn_ms=%.1f",
                    self.name,
                    (time.perf_counter() - phase_started) * 1000,
                )
                # FEAT-752: follow-up chips, attached once the answer is final.
                response = await self._attach_suggestions(
                    question, response, output_mode=output_mode, user_id=user_id, session_id=session_id
                )

                self._trigger_event(
                    self.EVENT_TASK_COMPLETED, agent_name=self.name, session_id=session_id, result=response.output
                )

                # Post-response: fire-and-forget long-term memory recording
                if (
                    hasattr(self, "_post_response_memory_hook")
                    and hasattr(self, "_memory_manager")
                    and self._memory_manager
                ):
                    _resp = response
                    _q, _uid, _sid = question, user_id, session_id

                    async def _fire_memory_hook() -> None:
                        try:
                            await self._post_response_memory_hook(_q, _resp, _uid, _sid)
                        except Exception as _hook_exc:
                            self.logger.warning(
                                "post_response_memory_hook failed: %s",
                                _hook_exc,
                            )

                    asyncio.create_task(_fire_memory_hook())

                # Post-response: episodic / mixin-provided hook
                _post_q, _post_resp = question, response
                _post_uid, _post_sid = user_id, session_id

                async def _fire_post_ask() -> None:
                    try:
                        await self._on_post_ask(
                            _post_q,
                            _post_resp,
                            user_id=_post_uid,
                            session_id=_post_sid,
                        )
                    except Exception as _post_exc:
                        self.logger.debug("_on_post_ask hook failed: %s", _post_exc)

                asyncio.create_task(_fire_post_ask())

                self.logger.debug(
                    "[%s] ask timing: total_ms=%.1f",
                    self.name,
                    (time.perf_counter() - ask_started) * 1000,
                )

            # FEAT-176/FEAT-971: emit AfterInvokeEvent on success, once the LLM context and budget scope
            # have exited and the turn is final.
            _ask_duration_ms = (time.perf_counter() - _ask_started_ms) * 1000
            _usage = getattr(response, "usage", None)
            _invoke_terminal = True  # success commit point
            await _emit_terminal(
                self.events,
                AfterInvokeEvent(
                    trace_context=_trace_ctx,
                    agent_name=self.name,
                    method="ask",
                    duration_ms=_ask_duration_ms,
                    input_tokens=getattr(_usage, "prompt_tokens", None) if _usage else None,
                    output_tokens=getattr(_usage, "completion_tokens", None) if _usage else None,
                    source_type="agent",
                    source_name=self.name,
                    tenant=current_tenant.get(),
                    user_id=current_user_id.get(),
                    session_id=current_session_id.get(),
                    **_invoke_content(question, response, _stored_text, has_text=_has_text_answer),
                ),
            )
            return response

        except asyncio.CancelledError:
            self.logger.info("Ask task was cancelled.")
            # FEAT-176: emit InvokeFailedEvent on cancellation.
            _ask_duration_ms = (time.perf_counter() - _ask_started_ms) * 1000
            if not _router_turn and not _invoke_terminal:
                _invoke_terminal = True
                await _emit_terminal(
                    self.events,
                    InvokeFailedEvent(
                        trace_context=_trace_ctx,
                        agent_name=self.name,
                        method="ask",
                        duration_ms=_ask_duration_ms,
                        error_type="CancelledError",
                        error_message="Cancelled",
                        source_type="agent",
                        source_name=self.name,
                        tenant=current_tenant.get(),
                        user_id=current_user_id.get(),
                        session_id=current_session_id.get(),
                        question=_invoke_content(question, None)["question"],
                        turn_id=turn_id,
                    ),
                )
            self.status = AgentStatus.FAILED
            self._trigger_event(self.EVENT_TASK_FAILED, agent_name=self.name, error="Cancelled", session_id=session_id)
            raise
        except Exception as e:
            self.logger.error(f"Error in ask: {e}")
            # FEAT-176: emit InvokeFailedEvent on exception.
            _ask_duration_ms = (time.perf_counter() - _ask_started_ms) * 1000
            if not _router_turn and not _invoke_terminal:
                _invoke_terminal = True
                await _emit_terminal(
                    self.events,
                    InvokeFailedEvent(
                        trace_context=_trace_ctx,
                        agent_name=self.name,
                        method="ask",
                        duration_ms=_ask_duration_ms,
                        error_type=type(e).__name__,
                        error_message=str(e),
                        source_type="agent",
                        source_name=self.name,
                        tenant=current_tenant.get(),
                        user_id=current_user_id.get(),
                        session_id=current_session_id.get(),
                        question=_invoke_content(question, None)["question"],
                        turn_id=turn_id,
                    ),
                )
            self.status = AgentStatus.FAILED
            self._trigger_event(self.EVENT_TASK_FAILED, agent_name=self.name, error=str(e), session_id=session_id)
            raise
        finally:
            if _memory_tool_capture_token is not None:
                reset_tool_event_capture(_memory_tool_capture_token)
            if _memory_context_exposure_token is not None:
                reset_memory_exposure(_memory_context_exposure_token)
            if _memory_exposure_token is not None:
                reset_memory_exposure(_memory_exposure_token)
            if _memory_scope_token is not None:
                reset_memory_scope(_memory_scope_token)
            # FEAT-707: tenant + active-skill resets run first, so a failing
            # reset below can never leave them bound.
            _exit = getattr(self, "_exit_skill_tenant", None)
            if _exit is not None and _tenant_token is not None:
                _exit(_tenant_token)
            if _generic_tenant_token is not None:
                current_tenant.reset(_generic_tenant_token)
            exit_active_skill_scope(_skill_scope)
            self._exit_task_turn(_task_turn)
            self.status = AgentStatus.IDLE
            if not in_internal_llm_call():
                self._current_trace_context = None
            if _memkey_token is not None:
                current_memory_key_id.reset(_memkey_token)
            if _session_token is not None:
                current_session_id.reset(_session_token)
            if _user_token is not None:
                current_user_id.reset(_user_token)
            current_agent_name.reset(_agent_token)  # FEAT-228
            reset_tool_sources(_tool_sources_token)

    async def _prepare_stream_request(
        self,
        question: str,
        *,
        llm: Any,
        rendered_history: Any,
        output_mode: Any,
        use_tools: bool,
        structured_output: Any,
        ctx: Optional[RequestContext] = None,
    ) -> RequestToolPreparation:
        """Decide request-local tool and output options for one ``ask_stream()`` call.

        Called after the effective client, the rendered history and the output mode are resolved and
        before the system prompt is built. The default returns the caller's options unchanged.
        """
        return RequestToolPreparation(use_tools=use_tools, structured_output=structured_output)

    @scoped_permission_context
    @measured_turn(streaming=True)
    async def ask_stream(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        search_type: str = "similarity",
        search_kwargs: dict = None,
        metric_type: Optional[str] = None,
        use_vector_context: bool = True,
        use_conversation_history: bool = True,
        return_sources: bool = True,
        memory: Optional[Callable] = None,
        ensemble_config: dict = None,
        ctx: Optional[RequestContext] = None,
        permission_context: Optional[Any] = None,
        structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None,
        output_mode: OutputMode = OutputMode.DEFAULT,
        system_prompt: Optional[str] = None,
        use_tools: bool = True,
        trace_context=None,
        *,
        persist_turn: bool = True,
        tenant: Optional[str] = None,
        **kwargs,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream responses using the same preparation logic as :meth:`ask`.

        ``use_tools`` follows the :meth:`ask` contract: ``False`` sends no
        function declarations and drops the tool-dependent prompt layers.

        Args:
            tenant: Per-tenant skill scope (FEAT-707); consumed here, never
                forwarded. Ignored by bots without SkillRegistryMixin.
            persist_turn: When False the turn is neither saved to conversation memory nor published
                to the turn bus, and its agent-memory response event is not recorded — whatever
                ``use_conversation_history`` says. Everything else (LLM input, guardrails, tools,
                lifecycle events, usage) is unchanged. For internal passes such as a repair
                prompt; never set it from a client request.
        """
        def build_stream() -> AsyncIterator[Union[str, AIMessage]]:
            """Build the turn stream with the caller's arguments."""
            return self._ask_stream_in_scope(
                question=question,
                session_id=session_id,
                user_id=user_id,
                search_type=search_type,
                search_kwargs=search_kwargs,
                metric_type=metric_type,
                use_vector_context=use_vector_context,
                use_conversation_history=use_conversation_history,
                return_sources=return_sources,
                memory=memory,
                ensemble_config=ensemble_config,
                ctx=ctx,
                permission_context=permission_context,
                structured_output=structured_output,
                output_mode=output_mode,
                system_prompt=system_prompt,
                use_tools=use_tools,
                trace_context=trace_context,
                persist_turn=persist_turn,
                tenant=tenant,
                **kwargs,
            )

        journal = getattr(self, "_hitl_journal", None)
        if journal is not None and current_hitl_message() is None:
            stream = _stream_in_hitl_scope(
                journal,
                build_stream,
                question=question,
                source_agent=self.name,
                user_id=user_id,
                session_id=session_id,
            )
        else:
            stream = build_stream()
        async with aclosing(stream):
            async for item in stream:
                yield item

    async def _ask_stream_in_scope(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        search_type: str = "similarity",
        search_kwargs: dict = None,
        metric_type: Optional[str] = None,
        use_vector_context: bool = True,
        use_conversation_history: bool = True,
        return_sources: bool = True,
        memory: Optional[Callable] = None,
        ensemble_config: dict = None,
        ctx: Optional[RequestContext] = None,
        permission_context: Optional[Any] = None,
        structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None,
        output_mode: OutputMode = OutputMode.DEFAULT,
        system_prompt: Optional[str] = None,
        use_tools: bool = True,
        trace_context=None,
        *,
        persist_turn: bool = True,
        tenant: Optional[str] = None,
        **kwargs,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Run one streamed turn after public ingress has resolved its HITL scope."""
        # FEAT-228: bind agent identity for per-agent cost/usage attribution.
        _agent_token = current_agent_name.set(self.name)
        # Pre-declared so `finally` below can safely no-op if an exception is
        # raised before the ContextVars are bound (they are bound AFTER the
        # id defaults, per the FEAT-525 binding-order fix, spec §7).
        _user_token = _session_token = _memkey_token = None
        _tenant_token = None
        _generic_tenant_token = None
        _memory_scope_token = _memory_exposure_token = _memory_context_exposure_token = None
        _memory_tool_capture_token = None
        # FEAT-707: a /trigger skill set during this call never outlives it,
        # even when the call fails before create_system_prompt() consumes it.
        from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope

        _skill_scope = enter_active_skill_scope()
        # FEAT-971: bound BEFORE the try because every failure handler reads them.
        _invoke_terminal = False  # one terminal invoke event per turn
        _invoke_open = False  # True once BeforeInvokeEvent was emitted
        _router_turn = False  # True while routing, or answering directly: that turn has no invoke events
        _turn_id = None
        _trace_ctx_stream = trace_context or TraceContext.new_root()
        _stream_started_ms = time.perf_counter()
        _task_turn = None  # FEAT-538: safe for the `finally` even if the try raises early
        _tool_sources_list, _tool_sources_token = bind_tool_sources()
        try:
            if ctx is None:
                ctx = _current_ctx.get()
            _generic_tenant_token = self._bind_call_tenant(tenant, ctx)
            _enter = getattr(self, "_enter_skill_tenant", None)
            if _enter is not None:
                _tenant_token = _enter(tenant, ctx)
            _skill_question, _routed_skill_context = await self._skill_turn_for(question)
            _direct_skill_reply = self._consume_direct_skill_response()
            # Agent-level default output mode (constructor output_mode=...)
            # applies when the caller did not specify one. ask_stream has no
            # router pass, so the agent default is the only fallback here.
            # An internal LLM call skips it: it needs the raw LLM text.
            if not in_internal_llm_call():
                output_mode = self._apply_default_output_mode(output_mode)
            _memory_user_id = user_id
            session_id = session_id or str(uuid.uuid4())
            user_id = user_id or "anonymous"
            # Maintain turn identifier generation for parity with ask()
            _turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())
            if _direct_skill_reply is not None:
                yield _direct_skill_reply
                yield self._build_direct_skill_response(
                    question=question,
                    content=_direct_skill_reply,
                    user_id=user_id,
                    session_id=session_id,
                    turn_id=_turn_id,
                )
                return
            # FEAT-538: bracket the whole turn. Inert (returns None) when
            # task memory is disabled; the matching reset lives in this
            # method's existing `finally`, so scope cannot survive an
            # exception or a cancelled stream.
            _task_turn = self._enter_task_turn(user_id, session_id)
            # FEAT-525: bind AFTER defaulting (binding-order hazard, spec §7) —
            # user_id/session_id ContextVars: per-user usage attribution in OTEL spans.
            _user_token = current_user_id.set(user_id)
            _session_token = current_session_id.set(session_id)
            _memkey_token = current_memory_key_id.set(self.memory_key_id)
            _memory_scope = self._memory_request_scope(
                user_id=_memory_user_id,
                session_id=session_id,
                turn_id=_turn_id,
            )
            _memory_scope_token = bind_memory_scope(_memory_scope)
            _memory_exposure_token = bind_memory_exposure(None)
            _memory_tool_capture_token = bind_tool_event_capture(
                _memory_scope,
                getattr(self, "_memory_manager", None),
            )
            _trusted_source = kwargs.pop("_trusted_source", False)
            # FEAT-752 rev 0.3: stream trailer — compute chips after the final envelope (handler opt-in).
            _defer_suggestions = bool(kwargs.pop("defer_suggestions", False))

            self._current_trace_context = _trace_ctx_stream

            # SECURITY (FEAT-396): run the unified INPUT guardrail pipeline
            # (prompt-injection detection + legacy PromptPipeline
            # transforms). The wrap/transform is for the LLM call ONLY;
            # keep ``question`` clean.
            _input_outcome = await self._run_input_pipeline(
                question=_skill_question,
                user_id=user_id,
                session_id=session_id,
                method="ask_stream",
                _trusted_source=_trusted_source,
            )
            if _input_outcome.blocked:
                yield (
                    "Your request could not be processed due to security concerns. " "Please rephrase your question."
                )
                return
            prompt_for_llm = _input_outcome.content

            # FEAT-1003: same routing step as ask(). An internal LLM call
            # never routes: it IS the router's own fallback.
            bind_ambient_permission_context(permission_context)
            if in_internal_llm_call():
                _intent_routed = None
            else:
                _router_turn = True
                _intent_routed = await self._resolve_routed_context(_skill_question)
                _router_turn = _intent_routed is not None and _intent_routed.direct_reply is not None
            if _intent_routed is not None and _intent_routed.direct_reply is not None:
                # HITL clarification: no LLM call, and returned before BeforeInvokeEvent so the
                # turn emits no invoke event (FEAT-971), like a guardrail-blocked input.
                _hitl_reply = await self._finalize_clarification(
                    _intent_routed,
                    question=question,
                    user_id=user_id,
                    session_id=session_id,
                    turn_id=_turn_id,
                    use_history=bool(use_conversation_history),
                    persist_turn=persist_turn,
                    method="ask_stream",
                    started=_stream_started_ms,
                )
                yield _hitl_reply.output
                yield _hitl_reply
                return

            # FEAT-176: emit BeforeInvokeEvent (FEAT-971: after the INPUT guardrail, as `ask` does, so a
            # blocked request emits no invoke event).
            await self.events.emit(
                BeforeInvokeEvent(
                    trace_context=_trace_ctx_stream,
                    agent_name=self.name,
                    method="ask_stream",
                    question=question[:512],
                    user_id=user_id,
                    session_id=session_id,
                    source_type="agent",
                    source_name=self.name,
                )
            )
            _invoke_open = True

            default_max_tokens = self._llm_kwargs.get("max_tokens", None)
            max_tokens = kwargs.get("max_tokens", default_max_tokens)
            limit = kwargs.get("limit", self.context_search_limit)
            score_threshold = kwargs.get("score_threshold", self.context_score_threshold)
            metric_type = self._resolve_metric_type(metric_type)
            self.logger.debug(
                "[%s] ask_stream() resolved metric_type=%s, score_threshold=%s",
                self.name,
                metric_type,
                score_threshold,
            )

            search_kwargs = search_kwargs or {}

            rendered_history = []
            compaction_result = None
            memory = memory or self.conversation_memory

            if not (use_conversation_history and memory):
                await self._guard_session(user_id, session_id)
            if use_conversation_history and memory:
                conversation_history = await self._load_or_hydrate_history(memory, user_id, session_id)
                # FEAT-524: history reaches the provider exactly once, as
                # alternating user/assistant messages — never as a system-prompt
                # digest. `rendered_history` also feeds the AIMessage's
                # conversation-context metadata below.
                # FEAT-525: budgeted when a context_budget is active; byte
                # identical to the FEAT-524 plain render otherwise.
                rendered_history, compaction_result = await self.render_context_history(conversation_history)

            memory_context, memory_exposure_id = await self._prepare_agent_memory(question, _memory_scope)
            if memory_exposure_id is not None:
                _memory_context_exposure_token = bind_memory_exposure(memory_exposure_id)

            # Build context from different sources
            vector_metadata = {"activated_kbs": []}

            # Get vector context (method handles use_vectors check internally)
            if _intent_routed is not None and _intent_routed.context:
                # FEAT-1003: routed context replaces retrieval, as conversation() does with injected_context.
                vector_context, vector_meta = _intent_routed.context, {}
            else:
                vector_context, vector_meta = await self._build_vector_context(
                    question,
                    use_vectors=use_vector_context,
                    search_type=search_type,
                    search_kwargs=search_kwargs,
                    ensemble_config=ensemble_config,
                    metric_type=metric_type,
                    limit=limit,
                    score_threshold=score_threshold,
                    return_sources=return_sources,
                )
            if vector_meta:
                vector_metadata["vector"] = vector_meta

            # Get user-specific context
            user_context = await self._build_user_context(
                user_id=user_id,
                session_id=session_id,
            )
            if memory_context:
                user_context = f"{user_context}\n\n{memory_context}" if user_context else memory_context

            # Get knowledge base context
            kb_context, kb_meta = await self._build_kb_context(
                question,
                user_id=user_id,
                session_id=session_id,
                ctx=ctx,
            )
            if kb_meta.get("activated_kbs"):
                vector_metadata["activated_kbs"] = kb_meta["activated_kbs"]

            _mode = output_mode if isinstance(output_mode, str) else output_mode.value

            if output_mode != OutputMode.DEFAULT:
                if "system_prompt" in kwargs:
                    kwargs["system_prompt"] += OUTPUT_SYSTEM_PROMPT.format(output_mode=_mode)
                else:
                    user_context += OUTPUT_SYSTEM_PROMPT.format(output_mode=_mode)

            llm = self._llm
            if new_llm := kwargs.pop("llm", None):
                llm = self.configure_llm(llm=new_llm, **kwargs.pop("llm_config", {}))
            _prep = await self._prepare_stream_request(
                question,
                llm=llm,
                rendered_history=rendered_history,
                output_mode=output_mode,
                use_tools=use_tools,
                structured_output=structured_output,
                ctx=ctx,
            )
            use_tools = _prep.use_tools
            structured_output = _prep.structured_output

            system_prompt_addition = system_prompt
            system_prompt = await self.create_system_prompt(
                kb_context=kb_context,
                vector_context=vector_context,
                metadata=vector_metadata,
                user_context=user_context,
                memory_context=_routed_skill_context or None,
                permission_context=permission_context,
                tools_enabled=use_tools,
                **self._tool_efficiency_prompt_kwargs(use_tools, kwargs),
                **kwargs,
            )
            system_prompt = self._with_prompt_addition(system_prompt, system_prompt_addition)
            if _prep.prompt_addition:
                system_prompt = self._with_prompt_addition(system_prompt, _prep.prompt_addition)
            system_prompt = self._with_tool_activity_guard(system_prompt, rendered_history)

            self._capture_rendered_prompt(system_prompt)
            self._debug_prompt_dump(
                method="ask_stream",
                system_prompt=system_prompt,
                prompt_for_llm=prompt_for_llm,
                vector_context=vector_context,
                kb_context=kb_context,
                user_context=user_context,
                memory_context=_routed_skill_context,
                vector_metadata=vector_metadata,
            )

            async with llm as client:
                # FEAT-266: forward caller identity to the tool manager so
                # per-user credential resolvers (e.g. O365 device-code) can
                # look up the right token — mirrors the propagation in
                # ask() (client._permission_context, consumed by
                # tool_manager.execute_tool's permission_context= kwarg).
                client._permission_context = bind_ambient_permission_context(permission_context)

                # FEAT-550: bind the whole-question token budget scope before LLM
                # kwargs are assembled (spec §2.1). Child (inherited) scopes re-raise
                # BudgetExhausted to their owner; roots translate it (spec §2.3).
                _budget_request = self._resolve_bot_budget(kwargs)
                _budget_is_child = _budget_request.scope is not None
                async with self._bind_question_scope(_budget_request) as _budget_scope:

                    llm_kwargs = {
                        "prompt": prompt_for_llm,
                        "system_prompt": system_prompt,
                        "model": kwargs.get("model", self._llm_model),
                        "temperature": kwargs.get("temperature", 0),
                        "history": rendered_history,
                        "use_tools": use_tools,
                    }

                    if _prep.request_tools is not None:
                        llm_kwargs["tools"] = _prep.request_tools

                    if "tool_type" in kwargs:
                        llm_kwargs["tool_type"] = kwargs["tool_type"]

                    if max_tokens is not None:
                        llm_kwargs["max_tokens"] = max_tokens

                    if structured_output:
                        if isinstance(structured_output, type) and issubclass(structured_output, BaseModel):
                            llm_kwargs["structured_output"] = StructuredOutputConfig(output_type=structured_output)
                        elif isinstance(structured_output, StructuredOutputConfig):
                            llm_kwargs["structured_output"] = structured_output

                    # Forward turn_id when the client accepts it so streamed envelopes
                    # echo the caller's turn/message ID rather than a fresh random UUID.
                    _stream_sig = inspect.signature(client.ask_stream)
                    if "turn_id" in _stream_sig.parameters or any(
                        p.kind == inspect.Parameter.VAR_KEYWORD for p in _stream_sig.parameters.values()
                    ):
                        llm_kwargs["turn_id"] = _turn_id

                    # Forward max_iterations when the client's ask_stream() names it
                    # (same rule as ask()). Without it the Google streaming loop
                    # falls back to its default round cap whatever the caller asked.
                    if "max_iterations" in kwargs and "max_iterations" in _stream_sig.parameters:
                        llm_kwargs["max_iterations"] = kwargs["max_iterations"]

                    # Owner designation for streaming path
                    from ..clients.budget_scope import current_budget_scope

                    _scope = current_budget_scope()
                    if _scope is not None and _scope.is_root and not _scope.owner_designated:
                        _scope.designate_owner(_scope.owner_call_id)
                        if "budget_scope" in _stream_sig.parameters:
                            llm_kwargs["budget_scope"] = _scope

                    full_response = ""
                    ai_message = None
                    stream_error: Optional[Exception] = None
                    _stream_saved = False

                    async def _save_stream_turn(error_text: Optional[str], commit: Any = None) -> None:
                        """Persist the (possibly partial) streamed turn exactly once (FEAT-524 single writer)."""
                        nonlocal _stream_saved
                        if (
                            _stream_saved
                            or not persist_turn
                            or not (
                                (use_conversation_history and memory or self._publishes_turns(user_id, session_id))
                                and full_response
                            )
                        ):
                            return
                        _stream_saved = True
                        # `full_response` — the text actually streamed to the caller — stays
                        # authoritative, which preserves the partial-save-on-error behaviour: this
                        # runs even when the stream died before an AIMessage sentinel arrived.
                        turn = ConversationTurn(
                            turn_id=_turn_id,
                            user_id=user_id,
                            user_message=question,
                            assistant_response=full_response,
                            context_used=vector_context if use_vector_context else None,
                            tools_used=[],
                            metadata={"model": kwargs.get("model", self._llm_model)},
                            chatbot_id=self.memory_key_id,
                            # FEAT-538: this path builds the turn by hand, so without this an observed
                            # stream would persist no invocations at all.
                            tool_invocations=self.observed_tool_invocations() or [],
                            error=error_text,
                        )
                        # What is stored is what was STREAMED: a TRANSFORM verdict at stream close cannot
                        # unsend chunks the caller already has, so `full_response` stays authoritative
                        # (single shared save+publish unit, FEAT-886).
                        await self._persist_turn_unit(
                            user_id,
                            session_id,
                            turn,
                            use_history=bool(use_conversation_history and memory),
                            compaction=commit,
                            presentation=self._turn_presentation(
                                ai_message,
                                output_mode=output_mode,
                                started=_stream_started_ms,
                                fallback_output=full_response,
                            ),
                        )

                    # FEAT-550: True only when this ask_stream() ended via the
                    # BudgetExhausted->partial-AIMessage translation below —
                    # NOT whenever `ai_message` merely holds a normal terminal
                    # AIMessage sentinel (every successful stream sets that).
                    # Conflating the two used to skip the streaming-guardrail
                    # flush on every ordinary completion (regression fixed
                    # here; see the code-reviewer finding at FEAT-550 wrap-up).
                    _budget_exhausted_stream = False
                    # FEAT-396 code review fix: OUTPUT_STREAM FLAG reports were
                    # computed per-chunk by `_feed_streaming_guardrails` and
                    # then discarded — accumulate them here and merge onto the
                    # final `ai_message.metadata['guardrails']` below, same as
                    # `_run_output_pipeline` already does for the OUTPUT stage.
                    _stream_flag_reports: dict[str, dict[str, Any]] = {}
                    try:
                        _stream_blocked = False
                        try:
                            _last_call_cost.set(None)
                            async for chunk in self._scoped_tool_efficiency_stream(
                                client,
                                question,
                                self.execute_llm_stream(client, **llm_kwargs),
                                use_tools=use_tools,
                                caller_max_rounds=kwargs.get("max_iterations"),
                            ):
                                if isinstance(chunk, AIMessage):
                                    ai_message = chunk
                                    _backfill_estimated_cost(ai_message)
                                else:
                                    # FEAT-396 (TASK-2029): wrap chunk yields through
                                    # registered StreamingGuardrail adapters + the
                                    # OUTPUT_STREAM GuardrailPipeline (both empty by
                                    # default today — zero-overhead passthrough; see
                                    # `_feed_streaming_guardrails`).
                                    transformed_chunk, _stream_blocked, _chunk_flags = (
                                        await self._feed_streaming_guardrails(chunk)
                                    )
                                    if _chunk_flags:
                                        _stream_flag_reports.update(_chunk_flags)
                                    if _stream_blocked:
                                        break
                                    full_response += transformed_chunk
                                    if transformed_chunk:
                                        yield transformed_chunk
                        except BudgetExhausted as _bx:
                            if _budget_is_child:
                                raise
                            # Translate BudgetExhausted raised by the stream into a terminal partial
                            # AIMessage yielded exactly once (spec §2.4) — do NOT also yield its text
                            # as a chunk here; the tail code below yields `ai_message` itself once.
                            ai_message = self._budget_partial_message(
                                prompt_for_llm,
                                _bx,
                                model=str(getattr(client, "model", "")),
                                provider=getattr(client, "client_type", ""),
                            )
                            full_response = ai_message.output
                            _budget_exhausted_stream = True
                        if not _stream_blocked and not _budget_exhausted_stream:
                            # Flush any content a StreamingGuardrail adapter withheld.
                            _stream_tail = self._flush_streaming_guardrails()
                            if _stream_tail:
                                full_response += _stream_tail
                                yield _stream_tail
                    except (asyncio.CancelledError, GeneratorExit):
                        # The caller went away mid-stream: the handler persists nothing, so the bot
                        # saves the partial turn (error state), shielded so the save and the publish
                        # complete, then re-raises the cancellation.
                        if full_response:
                            await asyncio.shield(_save_stream_turn("stream cancelled by the caller"))
                        raise
                    except Exception as exc:
                        if find_public_error(exc) is not None:
                            # FEAT-973 M6: a public error leaves ask_stream (no fallback AIMessage);
                            # the partial turn is still saved once, exactly as the fallback path would.
                            if (
                                use_conversation_history and memory or self._publishes_turns(user_id, session_id)
                            ) and full_response:
                                await _save_stream_turn(str(exc))
                            raise
                        # Capture so the partial text already yielded to the caller
                        # is preserved as a fallback AIMessage instead of being lost.
                        stream_error = exc
                        self.logger.error(
                            "ask_stream: client stream raised after %d chars; " "synthesizing fallback AIMessage: %s",
                            len(full_response),
                            exc,
                        )

                    # Save conversation turn — also runs on partial/error so the
                    # accumulated text is not lost from memory.
                    if (
                        use_conversation_history and memory or self._publishes_turns(user_id, session_id)
                    ) and full_response:
                        commit = None
                        if compaction_result is not None and stream_error is None:
                            commit = self.build_compaction_commit(
                                compaction_result,
                                self.estimate_prompt_tokens(rendered_history, system_prompt, question),
                            )
                        await _save_stream_turn(str(stream_error) if stream_error else None, commit)
                    if (
                        persist_turn
                        and full_response
                        and stream_error is None
                        and not _stream_blocked
                        and not _budget_exhausted_stream
                    ):
                        await self._complete_agent_memory(
                            scope=_memory_scope,
                            question=question,
                            response_text=full_response,
                        )

                    # FEAT-971: did the client return a text answer? (the fallback is built from the streamed str)
                    _has_text_answer = ai_message is None or (
                        isinstance(ai_message.output, str)
                        or (isinstance(ai_message.response, str) and bool(ai_message.response))
                    )
                    if ai_message is None:
                        # Defensive fallback: client did not yield an AIMessage sentinel
                        # (either because it errored mid-stream, because a
                        # guardrail blocked the stream (FEAT-396 TASK-2029), or
                        # because the client implementation forgot to yield the
                        # final envelope).
                        # Use prompt_for_llm (the actual text sent to the LLM) so that
                        # ai_message.input is consistent with what client-yielded
                        # AIMessages carry.
                        ai_message = AIMessage(
                            input=prompt_for_llm,
                            output=full_response,
                            response=full_response,
                            model=kwargs.get("model", self._llm_model) or "",
                            provider=getattr(client, "provider", "") or type(client).__name__,
                            usage=CompletionUsage(
                                prompt_tokens=0,
                                completion_tokens=0,
                                total_tokens=0,
                            ),
                            user_id=user_id,
                            session_id=session_id,
                            turn_id=_turn_id,
                            finish_reason="blocked" if _stream_blocked else ("error" if stream_error else "completed"),
                            stop_reason="blocked" if _stream_blocked else ("error" if stream_error else "completed"),
                            metadata={"error": "security_block"} if _stream_blocked else {},
                        )
                    elif stream_error and not (ai_message.response or "").strip():
                        # Client yielded an AIMessage but it carries no text (e.g.
                        # validation built it before the chunks were attached).
                        # Patch the accumulated text in so the final envelope still
                        # reflects what was actually streamed to the caller.
                        ai_message.response = full_response
                        ai_message.output = ai_message.output or full_response
                        ai_message.finish_reason = "error"
                        ai_message.stop_reason = "error"

                    # FEAT-971: the final message carries the bot's turn id, whatever id the client produced.
                    ai_message.turn_id = _turn_id

                    # tool-source-documents: ask_stream fills the vector context info
                    # with the same arguments as ask(), then merges the turn's tool
                    # sources (vector store first, no duplicates).
                    _stream_vector_info = vector_metadata.get("vector", {})
                    ai_message.set_vector_context_info(
                        used=bool(vector_context),
                        context_length=len(vector_context) if vector_context else 0,
                        search_results_count=_stream_vector_info.get("search_results_count", 0),
                        search_type=_stream_vector_info.get("search_type", search_type) if vector_context else None,
                        score_threshold=_stream_vector_info.get("score_threshold", score_threshold),
                        sources=_stream_vector_info.get("sources", []),
                        source_documents=_stream_vector_info.get("source_documents", []),
                    )
                    self._apply_tool_source_documents(ai_message, _tool_sources_list, return_sources)

                    # FEAT-1003: expose the routing outcome on the final AIMessage.
                    if _intent_routed is not None:
                        if ai_message.metadata is None:
                            ai_message.metadata = {}
                        if _intent_routed.decision is not None:
                            ai_message.metadata["routing_decision"] = _intent_routed.decision.model_dump()
                        if _intent_routed.trace is not None:
                            ai_message.metadata["routing_trace"] = _intent_routed.trace.model_dump()
                    if _budget_scope is not None and not ai_message.metadata.get("token_budget"):
                        # Same fix as the ask() site above (code-reviewer finding, FEAT-550 wrap-up).
                        ai_message.metadata["token_budget"] = (await _budget_scope.ledger.report()).model_dump()

                    # FEAT-396 code review fix: surface INPUT-stage and
                    # accumulated OUTPUT_STREAM-stage FLAG reports (previously
                    # discarded) onto the final envelope, same as the OUTPUT
                    # stage already gets via `_run_output_pipeline` below.
                    self._merge_guardrail_reports(ai_message, _input_outcome.flag_reports)
                    self._merge_guardrail_reports(ai_message, _stream_flag_reports)

                    # FEAT-970: same tool-result data fill as ask() (base.py:2000), so a streamed
                    # turn carries data under the same rule as a non-streamed one.
                    if ai_message.data is None and ai_message.has_tools and return_sources:
                        for tool_call in reversed(ai_message.tool_calls):
                            if tool_call.result is not None and tool_call.error is None:
                                ai_message.data = self._sanitize_tool_data(tool_call.result)
                                break

                    # FEAT-396 (TASK-2029): run the OUTPUT guardrail pipeline on
                    # the final AIMessage at stream close (chunks were already
                    # covered by the StreamingGuardrail adapters above).
                    ai_message = await self._run_output_pipeline(ai_message, method="ask_stream")

                    # FEAT-611 (live S4): ask_stream never ran the linked-surface lift ask() does, so a
                    # streamed turn whose tool built a linked surface reached the UI without an envelope.
                    if getattr(ai_message, "a2ui_envelope", None) is None:
                        _linked = self._extract_last_linked_surface_result(getattr(ai_message, "tool_calls", None))
                        if _linked is not None:
                            ai_message.a2ui_envelope = _linked
                    _published = self._extract_last_published_surface_id(getattr(ai_message, "tool_calls", None))
                    if _published is not None:
                        ai_message.metadata = {
                            **(getattr(ai_message, "metadata", None) or {}),
                            "a2ui_surface_id": _published,
                        }

                    # FEAT-752: chips travel only in the final AIMessage (final stream envelope), never in text
                    # chunks. With defer_suggestions the handler sends them later as a trailer frame (rev 0.3).
                    _attach = self._attach_suggestions(
                        question, ai_message, output_mode=output_mode, user_id=user_id, session_id=session_id
                    )
                    if _defer_suggestions:
                        # create_task copies the current context: turn skill + tenant ContextVars stay bound.
                        ai_message._suggestions_task = asyncio.create_task(_attach)
                    else:
                        ai_message = await _attach

            # FEAT-176/FEAT-971: emit AfterInvokeEvent on success once the LLM context and budget scope have
            # exited and the turn is final; the final envelope is yielded after it.
            _stream_duration_ms = (time.perf_counter() - _stream_started_ms) * 1000
            _invoke_terminal = True  # success commit point
            await _emit_terminal(
                self.events,
                AfterInvokeEvent(
                    trace_context=_trace_ctx_stream,
                    agent_name=self.name,
                    method="ask_stream",
                    duration_ms=_stream_duration_ms,
                    source_type="agent",
                    source_name=self.name,
                    tenant=current_tenant.get(),
                    user_id=current_user_id.get(),
                    session_id=current_session_id.get(),
                    **_invoke_content(question, ai_message, full_response or None, has_text=_has_text_answer),
                ),
            )
            yield ai_message

        except asyncio.CancelledError:
            self.logger.info("Ask stream task was cancelled.")
            # FEAT-176: emit InvokeFailedEvent on cancellation.
            _stream_duration_ms = (time.perf_counter() - _stream_started_ms) * 1000
            if not _router_turn and not _invoke_terminal:
                _invoke_terminal = True
                await _emit_terminal(
                    self.events,
                    InvokeFailedEvent(
                        trace_context=_trace_ctx_stream,
                        agent_name=self.name,
                        method="ask_stream",
                        duration_ms=_stream_duration_ms,
                        error_type="CancelledError",
                        error_message="Cancelled",
                        source_type="agent",
                        source_name=self.name,
                        tenant=current_tenant.get(),
                        user_id=current_user_id.get(),
                        session_id=current_session_id.get(),
                        question=_invoke_content(question, None)["question"],
                        turn_id=_turn_id,
                    ),
                )
            raise
        except GeneratorExit:
            # FEAT-971: the consumer closed the stream mid-turn. Must not yield; re-raised unchanged.
            if _invoke_open and not _invoke_terminal:
                _invoke_terminal = True
                _stream_duration_ms = (time.perf_counter() - _stream_started_ms) * 1000
                await _emit_terminal(
                    self.events,
                    InvokeFailedEvent(
                        trace_context=_trace_ctx_stream,
                        agent_name=self.name,
                        method="ask_stream",
                        duration_ms=_stream_duration_ms,
                        error_type="GeneratorExit",
                        error_message="Closed by caller",
                        source_type="agent",
                        source_name=self.name,
                        tenant=current_tenant.get(),
                        user_id=current_user_id.get(),
                        session_id=current_session_id.get(),
                        question=_invoke_content(question, None)["question"],
                        turn_id=_turn_id,
                    ),
                )
            raise
        except Exception as e:
            self.logger.error(f"Error in ask_stream: {e}")
            # FEAT-176: emit InvokeFailedEvent on exception.
            _stream_duration_ms = (time.perf_counter() - _stream_started_ms) * 1000
            if not _router_turn and not _invoke_terminal:
                _invoke_terminal = True
                await _emit_terminal(
                    self.events,
                    InvokeFailedEvent(
                        trace_context=_trace_ctx_stream,
                        agent_name=self.name,
                        method="ask_stream",
                        duration_ms=_stream_duration_ms,
                        error_type=type(e).__name__,
                        error_message=str(e),
                        source_type="agent",
                        source_name=self.name,
                        tenant=current_tenant.get(),
                        user_id=current_user_id.get(),
                        session_id=current_session_id.get(),
                        question=_invoke_content(question, None)["question"],
                        turn_id=_turn_id,
                    ),
                )
            raise
        finally:
            if _memory_tool_capture_token is not None:
                reset_tool_event_capture(_memory_tool_capture_token)
            if _memory_context_exposure_token is not None:
                reset_memory_exposure(_memory_context_exposure_token)
            if _memory_exposure_token is not None:
                reset_memory_exposure(_memory_exposure_token)
            if _memory_scope_token is not None:
                reset_memory_scope(_memory_scope_token)
            # FEAT-707: tenant + active-skill resets run first, so a failing
            # reset below can never leave them bound.
            _exit = getattr(self, "_exit_skill_tenant", None)
            if _exit is not None and _tenant_token is not None:
                _exit(_tenant_token)
            if _generic_tenant_token is not None:
                current_tenant.reset(_generic_tenant_token)
            exit_active_skill_scope(_skill_scope)
            self._exit_task_turn(_task_turn)
            self._current_trace_context = None
            if _memkey_token is not None:
                current_memory_key_id.reset(_memkey_token)
            if _session_token is not None:
                current_session_id.reset(_session_token)
            if _user_token is not None:
                current_user_id.reset(_user_token)
            current_agent_name.reset(_agent_token)  # FEAT-228
            reset_tool_sources(_tool_sources_token)
