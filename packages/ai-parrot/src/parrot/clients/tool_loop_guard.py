"""Per-request tool-loop spiral guards shared by every LLM client (FEAT-1013).

Pure, synchronous state machine: classifies tool outcomes, refuses exact repeats of failed or empty calls,
exhausts a tool after N consecutive failures and tells a client when every call of a round was refused.
Never import ``parrot.clients.base`` here: ``base`` imports this module.
"""

from __future__ import annotations

import copy
import functools
import inspect
import json
import logging
from collections import OrderedDict
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Mapping, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field

from parrot.tools.abstract import ToolResult

_COLLECTION_KEYS: Tuple[str, ...] = ("hits", "results", "items", "documents", "rows")
# ToolResult statuses that mean "the tool did not run" (e.g. the user must connect an account first). They are
# neither error nor empty: never cached for duplicate blocking, and they leave the tool's streak unchanged.
_NEUTRAL_TOOL_STATUSES: frozenset[str] = frozenset({"authorization_required"})


class ToolLoopGuardConfig(BaseModel):
    """Validated configuration for per-request tool-loop guards (``extra="forbid"``)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(default=True, description="Master toggle for tool-loop spiral guards.")
    dedup_identical_failures: bool = Field(
        default=True, description="Block re-execution of identical (tool_name, args) calls that failed or were empty."
    )
    max_consecutive_tool_failures: int = Field(
        default=5, ge=1, le=20, description="Consecutive error/empty outcomes on one tool before it is exhausted."
    )
    force_synthesis_on_spiral: bool = Field(
        default=True, description="Disable tool calls when every call of a round is blocked or exhausted."
    )
    nudge_from_iteration: int = Field(
        default=2, ge=1, le=50, description="1-based tool round from which the budget loop_note is attached."
    )
    extra_loop_hint: Optional[str] = Field(default=None, description="Domain-specific suffix for notes and prompts.")


_PROFILE_ROUNDS: Dict[str, int] = {"fast": 2, "balanced": 5, "thorough": 10}
_MEMO_MAX_ENTRIES = 16
_MEMO_MAX_BYTES = 32 * 1024


class ToolEfficiencyPolicy(BaseModel):
    """Validated, immutable tool-efficiency settings (FEAT-1036). Invalid settings fail at configuration time."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["fast", "balanced", "thorough"] = "balanced"
    max_tool_rounds: Optional[int] = Field(default=None, ge=1, le=50)
    prefer_specialized_tools: bool = True


def _policy_round_target(policy: ToolEfficiencyPolicy) -> int:
    """Return the policy's round target: an explicit ``max_tool_rounds`` wins over the profile default."""
    return policy.max_tool_rounds if policy.max_tool_rounds is not None else _PROFILE_ROUNDS[policy.mode]


@dataclass
class _EfficiencyState:
    """Request-local efficiency state owned by one ToolLoopGuard; never shared between requests."""

    policy: ToolEfficiencyPolicy
    max_rounds: int
    coverage: Optional[Callable[[Sequence[Tuple[Any, ToolResult]]], bool]]
    memo: "OrderedDict[str, ToolResult]" = field(default_factory=OrderedDict)
    round_records: List[Tuple[Any, Optional[ToolResult]]] = field(default_factory=list)
    last_verdict: Tuple[bool, bool] = (False, False)


@dataclass(frozen=True)
class ToolGuardDecision:
    """Immutable per-tool-call guard verdict."""

    tool_name: str
    is_error: bool
    is_empty: bool
    duplicate_blocked: bool
    consecutive_failures: int
    exhausted: bool
    reason: str
    call_signature: str = ""


def canonical_call_signature(tool_name: str, args: Mapping[str, Any]) -> str:
    """Return a deterministic key for ``(tool_name, args)``; nested key order never changes it."""
    payload: Any = dict(args) if isinstance(args, Mapping) else {"__args__": args}
    return f"{tool_name}:{json.dumps(payload, sort_keys=True, default=str, separators=(',', ':'))}"


def classify_tool_outcome(result: Any) -> Tuple[bool, bool, str]:
    """Classify a raw tool result as ``(is_error, is_empty, reason)``.

    Error: an ``Exception``, ``ToolResult(status="error")`` or a dict with a truthy ``error``.
    Neutral: a ``ToolResult`` whose status is in ``_NEUTRAL_TOOL_STATUSES`` (``authorization_required``) returns
    ``(False, False, <status>)`` without looking at ``.result``.
    ``ToolResult`` with any other status is unwrapped to ``.result`` before the empty checks.
    Empty: ``None``, a whitespace-only ``str``, an empty ``list``/``dict``/``tuple``, or a dict envelope where at
    least one of ``_COLLECTION_KEYS`` / ``total`` is present, every present collection key is empty and ``total``
    (when present) is ``0``. Anything else is ``(False, False, "ok")``.
    """
    if isinstance(result, Exception):
        return True, False, f"exception: {type(result).__name__}"
    if isinstance(result, ToolResult):
        if result.status == "error":
            return True, False, "tool_result_error"
        if result.status in _NEUTRAL_TOOL_STATUSES:
            return False, False, result.status
        result = result.result
    if isinstance(result, Mapping):
        if result.get("error"):
            return True, False, "error_key"
        if not result or _is_empty_envelope(result):
            return False, True, "empty"
        return False, False, "ok"
    if result is None:
        return False, True, "empty"
    if isinstance(result, str):
        if not result.strip():
            return False, True, "empty"
        return False, False, "ok"
    if isinstance(result, (list, tuple)) and not result:
        return False, True, "empty"
    return False, False, "ok"


def _is_empty_envelope(payload: Mapping[str, Any]) -> bool:
    """Return ``True`` for an empty collection envelope (``{"hits": [], "total": 0}`` and friends).

    Holds when at least one of ``_COLLECTION_KEYS`` / ``total`` is present, every present collection key is
    empty and ``total`` (when present) is ``0``.
    """
    present_collections = [key for key in _COLLECTION_KEYS if key in payload]
    has_total = "total" in payload
    if not present_collections and not has_total:
        return False
    if any(payload[key] for key in present_collections):
        return False
    if has_total and payload["total"] != 0:
        return False
    return True


class ToolLoopGuard:
    """Per-request stateful tool-loop spiral guard (one instance per ``ask()`` / ``ask_stream()`` call)."""

    def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None:
        """Initialize empty request state from ``config`` (defaults to ``ToolLoopGuardConfig()``)."""
        self.logger = logging.getLogger(__name__)
        self._config: ToolLoopGuardConfig = config if config is not None else ToolLoopGuardConfig()
        self._suspended: bool = False
        self._failed_signatures: Set[str] = set()
        self._consecutive: Dict[str, int] = {}
        self._exhausted: Set[str] = set()
        self._round: List[ToolGuardDecision] = []
        self._efficiency: Optional[_EfficiencyState] = None

    @property
    def enabled(self) -> bool:
        """Return ``True`` when the config is enabled and the guard was not suspended."""
        return self._config.enabled and not self._suspended

    @property
    def has_efficiency(self) -> bool:
        """Return ``True`` when request-local efficiency state is attached (whatever ``enabled`` says)."""
        return self._efficiency is not None

    @property
    def config(self) -> ToolLoopGuardConfig:
        """Return the active ``ToolLoopGuardConfig``."""
        return self._config

    def suspend(self) -> None:
        """Turn this instance into a no-op for the rest of the request (computer-use loops)."""
        self._suspended = True

    def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """Return an in-band refusal dict when the call must not run, else ``None`` (see Implementation Notes)."""
        if not self.enabled:
            return None
        refusal: Optional[Dict[str, Any]] = None
        if tool_name in self._exhausted:
            refusal = {
                "status": "tool_exhausted",
                "tool": tool_name,
                "message": (
                    f"'{tool_name}' failed or returned no results {self._consecutive.get(tool_name, 0)} times in a "
                    "row and is disabled for the rest of this request. Do not call it again: answer with the "
                    "information you already have and say what is missing."
                ),
            }
        elif (
            self._config.dedup_identical_failures
            and canonical_call_signature(tool_name, args) in self._failed_signatures
        ):
            refusal = {
                "status": "duplicate_blocked",
                "tool": tool_name,
                "message": (
                    "This exact call already failed or returned no results in this request, so it was not run "
                    "again. Change the arguments, try a different tool, or answer with the information you "
                    "already have."
                ),
            }
        if refusal is None:
            return None
        # AbstractClient._execute_tool logs the refusal (info); logging it here too doubled every refusal.
        self.record_outcome(tool_name, args, refusal, was_blocked=True)
        return refusal

    def record_outcome(
        self, tool_name: str, args: Mapping[str, Any], result: Any, *, was_blocked: bool = False
    ) -> ToolGuardDecision:
        """Update streak, failure cache and exhaustion for one call; append the decision to the current round.

        A neutral outcome (``authorization_required``) is recorded in the round but neither caches the signature nor
        changes the tool's consecutive-failure streak.
        """
        is_error, is_empty, reason = classify_tool_outcome(result)
        signature = canonical_call_signature(tool_name, args)
        if was_blocked:
            reason = result.get("status", reason) if isinstance(result, Mapping) else reason
        if not self.enabled:
            return ToolGuardDecision(
                tool_name=tool_name,
                is_error=is_error,
                is_empty=is_empty,
                duplicate_blocked=was_blocked,
                consecutive_failures=0,
                exhausted=False,
                reason=reason,
                call_signature=signature,
            )
        consecutive = self._consecutive.get(tool_name, 0)
        if is_error or is_empty:
            consecutive += 1
            if self._config.dedup_identical_failures:
                self._failed_signatures.add(signature)
        elif not was_blocked and reason not in _NEUTRAL_TOOL_STATUSES:
            consecutive = 0
        self._consecutive[tool_name] = consecutive
        exhausted = consecutive >= self._config.max_consecutive_tool_failures
        if exhausted:
            self._exhausted.add(tool_name)
        decision = ToolGuardDecision(
            tool_name=tool_name,
            is_error=is_error,
            is_empty=is_empty,
            duplicate_blocked=was_blocked,
            consecutive_failures=consecutive,
            exhausted=exhausted,
            reason=reason,
            call_signature=signature,
        )
        self._round.append(decision)
        return decision

    def drain_round_decisions(self) -> List[ToolGuardDecision]:
        """Return the decisions recorded since the last drain and start a new round."""
        decisions, self._round = self._round, []
        return decisions

    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:
        """Return ``True`` when every decision of a non-empty round was refused or exhausted."""
        return (
            self.enabled
            and self._config.force_synthesis_on_spiral
            and bool(round_decisions)
            and all(d.duplicate_blocked or d.exhausted for d in round_decisions)
        )

    def attach_efficiency(
        self,
        policy: ToolEfficiencyPolicy,
        *,
        max_rounds: int,
        coverage: Optional[Callable[[Sequence[Tuple[Any, ToolResult]]], bool]],
    ) -> None:
        """Attach request-local efficiency state; ``max_rounds`` is already the minimum of every ceiling."""
        self._efficiency = _EfficiencyState(policy=policy, max_rounds=max(1, max_rounds), coverage=coverage)

    def memo_get(self, key: str) -> Optional[ToolResult]:
        """Return a deep copy of a stored successful read, or ``None`` (no state, disabled, or miss)."""
        if not self.enabled or self._efficiency is None:
            return None
        stored = self._efficiency.memo.get(key)
        if stored is None:
            return None
        return stored.model_copy(deep=True)

    def memo_put(self, key: str, result: ToolResult) -> bool:
        """Store a qualifying result; return ``False`` when it is not stored (unsafe, oversized or unserializable)."""
        if not self.enabled or self._efficiency is None:
            return False
        if (
            not result.success
            or result.status != "success"
            or result.error is not None
            or result.files
            or result.images
        ):
            return False
        try:
            payload = json.dumps(result.result)
        except (TypeError, ValueError):
            return False
        if len(payload.encode("utf-8")) > _MEMO_MAX_BYTES:
            return False
        memo = self._efficiency.memo
        memo[key] = copy.deepcopy(result)
        memo.move_to_end(key)
        while len(memo) > _MEMO_MAX_ENTRIES:
            memo.popitem(last=False)
        return True

    def memo_invalidate(self) -> None:
        """Drop every stored read (a mutation, manifest or scope change happened)."""
        if self._efficiency is not None:
            self._efficiency.memo.clear()

    def record_round_result(self, tool: Any, result: Any) -> None:
        """Record one dispatch of the current round; a non-ToolResult is recorded as untrusted (``None``)."""
        if self._efficiency is not None:
            self._efficiency.round_records.append((tool, result if isinstance(result, ToolResult) else None))

    def close_efficiency_round(self, expected: Optional[int] = None) -> Tuple[bool, bool]:
        """Return ``(complete, pending_required)`` for the round just executed and start a new round.

        ``expected`` is the number of calls the model requested this round. A call that never reached the
        recording point (refused, blocked, raised or unknown) leaves fewer records than ``expected``: that
        is a partial round and is never complete.
        """
        if self._efficiency is None:
            return False, False
        records, self._efficiency.round_records = self._efficiency.round_records, []
        verdict = self._judge_round(records, expected)
        self._efficiency.last_verdict = verdict
        return verdict

    def final_round_verdict(self) -> Tuple[bool, bool]:
        """Verdict for the request's last round: close pending records, else reuse the last closed verdict."""
        if self._efficiency is None:
            return False, False
        if self._efficiency.round_records:
            return self.close_efficiency_round()
        return self._efficiency.last_verdict

    def _judge_round(
        self, records: List[Tuple[Any, Optional[ToolResult]]], expected: Optional[int]
    ) -> Tuple[bool, bool]:
        """Judge one round's trusted records (fail closed)."""
        pending_required = any(
            record is not None and (record.status in _NEUTRAL_TOOL_STATUSES or record.status == "pending")
            for _, record in records
        )
        if pending_required or not records:
            return False, pending_required
        if expected is not None and len(records) < expected:
            return False, False
        if any(record is None or not record.success or record.status != "success" for _, record in records):
            return False, False
        if not any(getattr(tool, "result_sufficient_for_answer", False) is True for tool, _ in records):
            return False, False
        coverage = self._efficiency.coverage
        if coverage is None:
            return False, False
        try:
            complete = bool(coverage(records))
        except Exception as exc:  # fail closed: an untrusted coverage callback never completes a round
            self.logger.warning("Efficiency coverage callback raised; treating the round as incomplete: %s", exc)
            complete = False
        return complete, False

    def should_synthesize(self, *, round_number: int, complete: bool, pending_required: bool) -> bool:
        """Return ``True`` when tools must be disabled for one final synthesis generation.

        Honors stricter ceilings and pending actions. Never converts a refusal or a pending approval into success.
        """
        if not self.enabled or self._efficiency is None or pending_required:
            return False
        return complete or round_number >= self._efficiency.max_rounds

    def build_loop_note(
        self,
        iteration: int,
        max_iterations: int,
        decision: Optional[ToolGuardDecision] = None,
        *,
        include_data_variable_hint: bool = False,
    ) -> Optional[str]:
        """Build the in-band ``loop_note`` for a dict tool-response payload, or ``None`` when no nudge applies.

        Returns ``None`` only when ``iteration < config.nudge_from_iteration`` and ``decision`` is ``None`` or
        carries no failure (``is_error``, ``is_empty``, ``duplicate_blocked``, ``exhausted`` all false).
        Escalates to the urgent wording when ``max_iterations - iteration <= 1`` or the decision is
        ``exhausted`` / ``duplicate_blocked``. The ``data_variable`` sentence is appended only when
        ``include_data_variable_hint=True``; ``config.extra_loop_hint`` is appended whenever it is set.
        """
        failing = decision is not None and (
            decision.is_error or decision.is_empty or decision.duplicate_blocked or decision.exhausted
        )
        if iteration < self._config.nudge_from_iteration and not failing:
            return None
        remaining = max(max_iterations - iteration, 0)
        parts: List[str] = [f"[{iteration}/{max_iterations} tool rounds used, {remaining} left]"]
        if decision is not None and decision.exhausted:
            parts.append(f"'{decision.tool_name}' is exhausted for this request: do not call it again.")
        elif decision is not None and decision.duplicate_blocked:
            parts.append("The identical call was already refused: do not repeat it with the same arguments.")
        elif decision is not None and (decision.is_error or decision.is_empty):
            parts.append(
                f"The last call to '{decision.tool_name}' failed or returned nothing: "
                "change the arguments or the approach."
            )
        if remaining <= 1 or (decision is not None and (decision.exhausted or decision.duplicate_blocked)):
            parts.append("Answer now with what you have and say what you could not find.")
        else:
            parts.append("If you already have what the user asked for, stop calling tools and answer now.")
        if include_data_variable_hint:
            parts.append(
                "If your response format includes data_variable, set it to the exact variable name "
                "your executed code assigned the result to."
            )
        if self._config.extra_loop_hint:
            parts.append(self._config.extra_loop_hint)
        return " ".join(parts)

    def build_forced_synthesis_prompt(
        self,
        *,
        reason: Literal["max_iterations", "spiral_guard"] = "max_iterations",
        include_data_variable_hint: bool = False,
    ) -> str:
        """Return the tool-free final synthesis prompt shared by ``ask()`` and ``ask_stream()``."""
        lead = (
            "You have used every tool round allowed for this request."
            if reason == "max_iterations"
            else "Tool calling is now disabled: the last tool calls were refused or kept failing."
        )
        parts: List[str] = [
            lead,
            "Do NOT request any more tools. Using ONLY the information already gathered from the tool outputs "
            "above, write your final answer to the user's original question now. If what you gathered is not "
            "enough to fully answer, say so explicitly and summarize what you did find.",
        ]
        if include_data_variable_hint:
            parts.append(
                "If your Python code already ASSIGNED the result to a variable, set data_variable (or "
                "data_variables) to that exact variable name — the system will attach the full DataFrame for you; "
                "do NOT re-print or inline the table. Only declare variables your executed code actually created."
            )
        if self._config.extra_loop_hint:
            parts.append(self._config.extra_loop_hint)
        return " ".join(parts)


def take_round_decision(pending: List[ToolGuardDecision], tool_name: str, args: Any) -> Optional[ToolGuardDecision]:
    """Return the round decision recorded for one call, matched on its canonical signature.

    Parallel calls finish (and are recorded) in completion order, so a provider loop cannot pair decisions with its
    calls by position or by tool name alone. The first decision whose ``call_signature`` equals
    ``canonical_call_signature(tool_name, args)`` is removed from ``pending`` and returned, so two identical calls
    consume one decision each.

    Args:
        pending: The round's not-yet-matched decisions (a copy of ``drain_round_decisions()``); mutated in place.
        tool_name: The real (unsanitized) tool name the call was dispatched under.
        args: The arguments the call was dispatched with.

    Returns:
        The matched decision. Without an exact match (the gate recorded rewritten arguments) the latest decision for
        ``tool_name`` is returned and left in ``pending``; ``None`` when the tool has no decision this round.
    """
    signature = canonical_call_signature(tool_name, args)
    for index, decision in enumerate(pending):
        if decision.call_signature == signature:
            return pending.pop(index)
    return next((d for d in reversed(pending) if d.tool_name == tool_name), None)


_ACTIVE_EFFICIENCY_GUARD: ContextVar[Optional["ToolLoopGuard"]] = ContextVar(
    "parrot_active_efficiency_guard", default=None
)


def bind_active_guard(guard: Optional[ToolLoopGuard]) -> Token:
    """Expose ``guard`` to ToolManager for one dispatch; return the reset token."""
    return _ACTIVE_EFFICIENCY_GUARD.set(guard)


def reset_active_guard(token: Token) -> None:
    """Restore the previous active guard; tolerate a token from another context."""
    try:
        _ACTIVE_EFFICIENCY_GUARD.reset(token)
    except ValueError:
        # The token belongs to another Context: restore the guard it captured rather than clearing an
        # outer scope's binding (mirrors AbstractClient.reset_tool_loop_guard, clients/base.py:1945).
        previous = token.old_value
        _ACTIVE_EFFICIENCY_GUARD.set(None if previous is Token.MISSING else previous)


def active_efficiency_guard() -> Optional[ToolLoopGuard]:
    """Return the guard of the current dispatch only when it carries enabled efficiency state."""
    guard = _ACTIVE_EFFICIENCY_GUARD.get()
    if guard is None or not guard.enabled or guard._efficiency is None:
        return None
    return guard


def tool_loop_guard_entry(method: Callable) -> Callable:
    """Bind one fresh ``ToolLoopGuard`` for the duration of a client ``ask()`` / ``ask_stream()`` call.

    A coroutine is bound for its whole duration; an async generator around each ``__anext__()`` and
    ``aclose()``, never across a ``yield``. A guard already bound in the current context (nested call)
    is reused, not reset. The wrapper is marked ``__tool_loop_guarded__ = True`` so it is never applied
    twice. The owner methods (``bind_tool_loop_guard`` / ``reset_tool_loop_guard`` /
    ``_current_tool_loop_guard``) are provided by ``AbstractClient`` (TASK-6362); this adapter only calls
    them through ``self`` and never imports ``parrot.clients.base``.
    """
    if getattr(method, "__tool_loop_guarded__", False):
        return method

    def _guard_for(client: Any) -> Tuple[ToolLoopGuard, bool]:
        current = client._current_tool_loop_guard()
        if current is not None:
            return current, False
        return ToolLoopGuard(getattr(client, "_tool_loop_guard_config", None)), True

    if inspect.isasyncgenfunction(method):

        @functools.wraps(method)
        async def stream_wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            guard, owns = _guard_for(self)
            stream = method(self, *args, **kwargs)
            try:
                while True:
                    # Bound around each step, not across the yield: a ContextVar set inside a generator
                    # belongs to whichever task pulled the chunk, and interleaved streams would share it.
                    token = self.bind_tool_loop_guard(guard) if owns else None
                    try:
                        try:
                            item = await stream.__anext__()
                        except StopAsyncIteration:
                            return
                    finally:
                        if token is not None:
                            self.reset_tool_loop_guard(token)
                    yield item
            finally:
                token = self.bind_tool_loop_guard(guard) if owns else None
                try:
                    await stream.aclose()
                finally:
                    if token is not None:
                        self.reset_tool_loop_guard(token)

        stream_wrapper.__tool_loop_guarded__ = True  # type: ignore[attr-defined]
        return stream_wrapper

    @functools.wraps(method)
    async def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        guard, owns = _guard_for(self)
        if not owns:
            return await method(self, *args, **kwargs)
        token = self.bind_tool_loop_guard(guard)
        try:
            return await method(self, *args, **kwargs)
        finally:
            self.reset_tool_loop_guard(token)

    wrapper.__tool_loop_guarded__ = True  # type: ignore[attr-defined]
    return wrapper
