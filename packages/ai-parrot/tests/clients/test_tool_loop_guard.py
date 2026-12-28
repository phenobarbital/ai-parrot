"""Unit tests for the FEAT-1013 tool-loop guard state machine."""

from __future__ import annotations

import contextvars
import logging
from contextvars import ContextVar, Token
from datetime import datetime
from types import SimpleNamespace
from typing import Any, List, Optional

import pytest
from pydantic import ValidationError

from parrot.clients.tool_loop_guard import (
    ToolEfficiencyPolicy,
    ToolGuardDecision,
    ToolLoopGuard,
    ToolLoopGuardConfig,
    _policy_round_target,
    active_efficiency_guard,
    bind_active_guard,
    canonical_call_signature,
    classify_tool_outcome,
    reset_active_guard,
    take_round_decision,
    tool_loop_guard_entry,
)
from parrot.tools.abstract import ToolResult


@pytest.fixture
def strict_guard_config() -> ToolLoopGuardConfig:
    """Threshold 3, as in spec §4 Test Data."""
    return ToolLoopGuardConfig(
        enabled=True,
        dedup_identical_failures=True,
        max_consecutive_tool_failures=3,
        force_synthesis_on_spiral=True,
        nudge_from_iteration=2,
    )


def test_config_validation_bounds_and_extra_forbid() -> None:
    """Defaults (threshold 5), extra="forbid", and the 1..20 / 1..50 bounds."""
    config = ToolLoopGuardConfig()
    assert config.enabled is True
    assert config.dedup_identical_failures is True
    assert config.max_consecutive_tool_failures == 5
    assert config.force_synthesis_on_spiral is True
    assert config.nudge_from_iteration == 2
    assert config.extra_loop_hint is None

    with pytest.raises(ValidationError):
        ToolLoopGuardConfig(unknown_field=True)
    with pytest.raises(ValidationError):
        ToolLoopGuardConfig(max_consecutive_tool_failures=0)
    with pytest.raises(ValidationError):
        ToolLoopGuardConfig(max_consecutive_tool_failures=21)
    with pytest.raises(ValidationError):
        ToolLoopGuardConfig(nudge_from_iteration=0)
    with pytest.raises(ValidationError):
        ToolLoopGuardConfig(nudge_from_iteration=51)


def test_canonical_signature_key_order_invariant() -> None:
    """Nested key order and non-JSON values (datetime, set) produce one deterministic signature."""
    first = canonical_call_signature("search_docs", {"q": "x", "opts": {"b": 2, "a": 1}})
    second = canonical_call_signature("search_docs", {"opts": {"a": 1, "b": 2}, "q": "x"})
    assert first == second
    assert first.startswith("search_docs:")

    # Non-JSON values fall back to str() and never raise.
    third = canonical_call_signature("search_docs", {"when": datetime(2026, 12, 11), "tags": {"a", "b"}})
    assert isinstance(third, str) and third.startswith("search_docs:")

    # None and non-mapping args are wrapped, never raise, and differ from each other.
    none_sig = canonical_call_signature("tool", None)
    list_sig = canonical_call_signature("tool", [1, 2])
    assert none_sig != list_sig
    assert canonical_call_signature("tool", None) == none_sig

    # Different tools or different args produce different signatures.
    assert first != canonical_call_signature("other_tool", {"q": "x", "opts": {"a": 1, "b": 2}})
    assert first != canonical_call_signature("search_docs", {"q": "y", "opts": {"a": 1, "b": 2}})


def test_classify_outcome_errors_empties_and_ok() -> None:
    """Exception, ToolResult(status="error"), {"error": True}, None, "", [], {}, {"hits": [], "total": 0}, payloads."""
    # Errors
    is_error, is_empty, reason = classify_tool_outcome(ValueError("boom"))
    assert (is_error, is_empty) == (True, False)
    assert reason == "exception: ValueError"

    is_error, is_empty, reason = classify_tool_outcome(ToolResult(result=None, status="error", error="nope"))
    assert (is_error, is_empty) == (True, False)
    assert reason == "tool_result_error"

    is_error, is_empty, reason = classify_tool_outcome({"error": True})
    assert (is_error, is_empty) == (True, False)
    assert reason == "error_key"

    # Empties
    assert classify_tool_outcome(None) == (False, True, "empty")
    assert classify_tool_outcome("") == (False, True, "empty")
    assert classify_tool_outcome("   \n\t ") == (False, True, "empty")
    assert classify_tool_outcome([]) == (False, True, "empty")
    assert classify_tool_outcome({}) == (False, True, "empty")
    assert classify_tool_outcome(()) == (False, True, "empty")
    assert classify_tool_outcome({"hits": [], "total": 0}) == (False, True, "empty")
    assert classify_tool_outcome({"results": []}) == (False, True, "empty")
    assert classify_tool_outcome({"total": 0}) == (False, True, "empty")

    # ToolResult unwrap: a successful ToolResult with an empty payload is empty.
    assert classify_tool_outcome(ToolResult(status="success", result=[])) == (False, True, "empty")
    # ToolResult with a non-error, non-empty payload is ok.
    assert classify_tool_outcome(ToolResult(status="success", result=[{"id": 1}])) == (False, False, "ok")

    # Non-empty payloads are ok.
    assert classify_tool_outcome({"hits": [{"id": 1}], "total": 1}) == (False, False, "ok")
    assert classify_tool_outcome({"hits": [{"id": 1}], "total": 0}) == (False, False, "ok")
    assert classify_tool_outcome({"answer": 42}) == (False, False, "ok")
    assert classify_tool_outcome("some text") == (False, False, "ok")
    assert classify_tool_outcome([1]) == (False, False, "ok")
    assert classify_tool_outcome(0) == (False, False, "ok")


def test_authorization_required_is_neutral(strict_guard_config: ToolLoopGuardConfig) -> None:
    """authorization_required is neither error nor empty: never cached, streak neither raised nor reset."""
    auth = ToolResult(status="authorization_required", result=None, metadata={"provider": "jira"})
    assert classify_tool_outcome(auth) == (False, False, "authorization_required")

    guard = ToolLoopGuard(strict_guard_config)
    guard.record_outcome("jira_search", {"q": "a"}, None)
    guard.record_outcome("jira_search", {"q": "b"}, None)

    neutral = guard.record_outcome("jira_search", {"q": "c"}, auth)
    assert (neutral.is_error, neutral.is_empty, neutral.duplicate_blocked) == (False, False, False)
    assert neutral.reason == "authorization_required"
    assert neutral.consecutive_failures == 2
    assert neutral.exhausted is False
    # The same call may run again once the user has connected the account.
    assert guard.check_blocked("jira_search", {"q": "c"}) is None

    # The streak kept its value: one more empty call reaches the threshold of 3.
    assert guard.record_outcome("jira_search", {"q": "d"}, None).exhausted is True


def test_duplicate_failure_blocked_but_successful_poll_allowed(strict_guard_config: ToolLoopGuardConfig) -> None:
    """A repeated failing/empty (tool, args) is refused with duplicate_blocked; a repeated success is not."""
    guard = ToolLoopGuard(strict_guard_config)
    args = {"q": "unrecoverable"}

    # First call runs and fails; nothing is blocked yet.
    assert guard.check_blocked("search_docs", args) is None
    decision = guard.record_outcome("search_docs", args, None)
    assert decision.is_empty is True
    assert decision.duplicate_blocked is False
    assert decision.consecutive_failures == 1

    # The identical call is now refused in-band with the exact duplicate_blocked payload.
    refusal = guard.check_blocked("search_docs", args)
    assert refusal is not None
    assert refusal["status"] == "duplicate_blocked"
    assert refusal["tool"] == "search_docs"
    assert refusal["message"] == (
        "This exact call already failed or returned no results in this request, so it was not run again. "
        "Change the arguments, try a different tool, or answer with the information you already have."
    )

    # The refusal itself is recorded as a decision; the refusal payload is not an error/empty tool outcome,
    # so the recorded streak is unchanged.
    round_decisions = guard.drain_round_decisions()
    assert len(round_decisions) == 2
    refusal_decision = round_decisions[-1]
    assert refusal_decision.duplicate_blocked is True
    assert refusal_decision.reason == "duplicate_blocked"
    assert refusal_decision.consecutive_failures == 1

    # A repeated *successful* call is never cached and never refused (polling tools).
    poll_args = {"job_id": "abc"}
    assert guard.check_blocked("plan_status", poll_args) is None
    ok_decision = guard.record_outcome("plan_status", poll_args, {"state": "running"})
    assert (ok_decision.is_error, ok_decision.is_empty) == (False, False)
    assert guard.check_blocked("plan_status", poll_args) is None
    assert guard.check_blocked("plan_status", poll_args) is None


def test_consecutive_failure_counter_resets_on_success(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Failures then a success reset the streak; 3 consecutive failures exhaust; later calls get tool_exhausted."""
    guard = ToolLoopGuard(strict_guard_config)

    # Two failures, then a success resets the streak to 0.
    guard.record_outcome("search_docs", {"q": "a"}, None)
    guard.record_outcome("search_docs", {"q": "b"}, ToolResult(result=None, status="error", error="x"))
    reset = guard.record_outcome("search_docs", {"q": "c"}, {"hits": [{"id": 1}], "total": 1})
    assert reset.consecutive_failures == 0
    assert reset.exhausted is False

    # Three consecutive failures (distinct args, so the dedup gate is not what refuses them) exhaust the tool.
    for index in range(3):
        decision = guard.record_outcome("search_docs", {"q": f"d{index}"}, [])
    assert decision.consecutive_failures == 3
    assert decision.exhausted is True

    # The next call — even with brand-new args — is refused with the exact tool_exhausted payload.
    refusal = guard.check_blocked("search_docs", {"q": "brand new"})
    assert refusal is not None
    assert refusal["status"] == "tool_exhausted"
    assert refusal["tool"] == "search_docs"
    assert refusal["message"] == (
        "'search_docs' failed or returned no results 3 times in a row and is disabled for the rest of this "
        "request. Do not call it again: answer with the information you already have and say what is missing."
    )

    # Exhaustion is per-tool: another tool is unaffected.
    assert guard.check_blocked("read_doc", {"id": 1}) is None


def test_should_halt_tools_all_exhausted_or_blocked(strict_guard_config: ToolLoopGuardConfig) -> None:
    """True only for a non-empty round of refused/exhausted decisions and force_synthesis_on_spiral=True."""
    guard = ToolLoopGuard(strict_guard_config)

    def decision(duplicate_blocked: bool, exhausted: bool) -> ToolGuardDecision:
        return ToolGuardDecision(
            tool_name="t",
            is_error=False,
            is_empty=True,
            duplicate_blocked=duplicate_blocked,
            consecutive_failures=1,
            exhausted=exhausted,
            reason="empty",
        )

    assert guard.should_halt_tools([decision(True, False), decision(False, True)]) is True
    # A round with one plain (executed) decision does not halt.
    assert guard.should_halt_tools([decision(True, False), decision(False, False)]) is False
    # An empty round never halts.
    assert guard.should_halt_tools([]) is False

    # force_synthesis_on_spiral=False disables the halt entirely.
    no_halt_config = strict_guard_config.model_copy(update={"force_synthesis_on_spiral": False})
    no_halt_guard = ToolLoopGuard(no_halt_config)
    assert no_halt_guard.should_halt_tools([decision(True, False), decision(False, True)]) is False


def test_drain_round_decisions_starts_new_round(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Decisions are returned once; the next drain is empty."""
    guard = ToolLoopGuard(strict_guard_config)
    assert guard.drain_round_decisions() == []

    guard.record_outcome("search_docs", {"q": "a"}, None)
    guard.record_outcome("read_doc", {"id": 1}, {"text": "ok"})

    drained = guard.drain_round_decisions()
    assert [d.tool_name for d in drained] == ["search_docs", "read_doc"]
    assert guard.drain_round_decisions() == []

    # A new round accumulates fresh decisions after the drain.
    guard.record_outcome("search_docs", {"q": "b"}, None)
    assert [d.tool_name for d in guard.drain_round_decisions()] == ["search_docs"]


def test_check_blocked_leaves_refusal_logging_to_caller(
    strict_guard_config: ToolLoopGuardConfig, caplog: pytest.LogCaptureFixture
) -> None:
    """The guard returns the refusal without logging it; ``_execute_tool`` logs it once."""
    guard = ToolLoopGuard(strict_guard_config)
    guard.record_outcome("search_docs", {"q": "x"}, None)

    with caplog.at_level(logging.DEBUG, logger="parrot.clients.tool_loop_guard"):
        refusal = guard.check_blocked("search_docs", {"q": "x"})

    assert refusal is not None and refusal["status"] == "duplicate_blocked"
    assert not [r for r in caplog.records if "refused" in r.getMessage().lower()]


def test_record_outcome_carries_call_signature(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Every decision carries the canonical signature of the call it was recorded for."""
    guard = ToolLoopGuard(strict_guard_config)
    decision = guard.record_outcome("search_docs", {"q": "a", "k": 1}, None)
    assert decision.call_signature == canonical_call_signature("search_docs", {"k": 1, "q": "a"})

    disabled = ToolLoopGuard(ToolLoopGuardConfig(enabled=False))
    assert disabled.record_outcome("read_doc", {"id": 2}, {"text": "ok"}).call_signature == (
        canonical_call_signature("read_doc", {"id": 2})
    )


def test_take_round_decision_matches_each_parallel_call(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Parallel calls to one tool get their own decision, whatever order the outcomes were recorded in."""
    guard = ToolLoopGuard(strict_guard_config)
    # Completion order differs from call order: the empty "missing" search finishes last.
    guard.record_outcome("search_docs", {"q": "known"}, {"hits": [{"id": 1}], "total": 1})
    guard.record_outcome("search_docs", {"q": "missing"}, {"hits": [], "total": 0})
    guard.record_outcome("search_docs", {"q": "known"}, {"hits": [{"id": 1}], "total": 1})
    pending = guard.drain_round_decisions()

    missing = take_round_decision(pending, "search_docs", {"q": "missing"})
    first_known = take_round_decision(pending, "search_docs", {"q": "known"})
    second_known = take_round_decision(pending, "search_docs", {"q": "known"})

    assert missing is not None and missing.is_empty
    assert first_known is not None and not first_known.is_empty
    assert second_known is not None and second_known is not first_known
    assert pending == []


def test_take_round_decision_falls_back_to_tool_name(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Without an exact signature match the tool's latest decision is returned and kept; unknown tools get None."""
    guard = ToolLoopGuard(strict_guard_config)
    guard.record_outcome("search_docs", {"q": "a"}, {"hits": [{"id": 1}], "total": 1})
    guard.record_outcome("search_docs", {"q": "b"}, None)
    pending = guard.drain_round_decisions()

    fallback = take_round_decision(pending, "search_docs", {"q": "rewritten"})

    assert fallback is pending[-1]
    assert len(pending) == 2
    assert take_round_decision(pending, "read_doc", {"id": 1}) is None


def test_suspend_makes_guard_noop(strict_guard_config: ToolLoopGuardConfig) -> None:
    """After suspend(), check_blocked returns None even for a known failing signature."""
    guard = ToolLoopGuard(strict_guard_config)
    args = {"q": "unrecoverable"}
    guard.record_outcome("search_docs", args, None)
    assert guard.check_blocked("search_docs", args) is not None
    guard.drain_round_decisions()  # clear the pre-suspend round

    guard.suspend()
    assert guard.enabled is False
    # The known failing signature is no longer refused.
    assert guard.check_blocked("search_docs", args) is None

    # record_outcome still classifies but mutates nothing and appends nothing.
    decision = guard.record_outcome("search_docs", {"q": "other"}, None)
    assert decision.is_empty is True
    assert decision.consecutive_failures == 0
    assert decision.exhausted is False
    assert guard.drain_round_decisions() == []
    # State was not mutated: re-enabling is impossible, but a fresh guard proves no leak.
    assert guard.check_blocked("search_docs", {"q": "other"}) is None


class _Owner:
    """Minimal stand-in for AbstractClient's three guard methods (wired for real in TASK-6362)."""

    def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None:
        self._tool_loop_guard_config = config
        self._var: ContextVar = ContextVar("tool_loop_guard_test", default=None)

    def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> Token:
        return self._var.set(guard)

    def reset_tool_loop_guard(self, token: Token) -> None:
        self._var.reset(token)

    def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]:
        return self._var.get()


def _decision(
    tool_name: str = "search_docs",
    *,
    is_error: bool = False,
    is_empty: bool = False,
    duplicate_blocked: bool = False,
    exhausted: bool = False,
) -> ToolGuardDecision:
    return ToolGuardDecision(
        tool_name=tool_name,
        is_error=is_error,
        is_empty=is_empty,
        duplicate_blocked=duplicate_blocked,
        consecutive_failures=1,
        exhausted=exhausted,
        reason="test",
    )


def test_build_loop_note_escalation_and_pandas_hint_gating(strict_guard_config: ToolLoopGuardConfig) -> None:
    """No data_variable by default; included on request; escalates on the last round and on exhaustion."""
    guard = ToolLoopGuard(strict_guard_config)

    # Below the nudge threshold with no decision: no note at all.
    assert guard.build_loop_note(1, 10) is None
    # Below the nudge threshold with a non-failing decision: still no note.
    assert guard.build_loop_note(1, 10, _decision()) is None
    # Below the nudge threshold with a failing decision: the note applies.
    failing_note = guard.build_loop_note(1, 10, _decision(is_error=True))
    assert failing_note is not None
    assert "[1/10 tool rounds used, 9 left]" in failing_note
    assert "failed or returned nothing" in failing_note

    # From nudge_from_iteration on, the budget note is attached without any decision.
    note = guard.build_loop_note(2, 10)
    assert note is not None
    assert note.startswith("[2/10 tool rounds used, 8 left]")
    # Domain-neutral by default: no pandas wording unless requested (spec AC 7).
    assert "data_variable" not in note
    hinted = guard.build_loop_note(2, 10, include_data_variable_hint=True)
    assert hinted is not None
    assert "data_variable" in hinted

    # Non-urgent rounds suggest stopping early; the last round escalates to the urgent wording.
    assert "stop calling tools and answer now" in note
    assert "Answer now with what you have" not in note
    last_round = guard.build_loop_note(9, 10)
    assert last_round is not None
    assert "[9/10 tool rounds used, 1 left]" in last_round
    assert "Answer now with what you have" in last_round

    # An exhausted or duplicate-blocked decision escalates regardless of the remaining budget.
    exhausted_note = guard.build_loop_note(2, 10, _decision(exhausted=True))
    assert exhausted_note is not None
    assert "exhausted for this request" in exhausted_note
    assert "Answer now with what you have" in exhausted_note
    duplicate_note = guard.build_loop_note(2, 10, _decision(duplicate_blocked=True))
    assert duplicate_note is not None
    assert "already refused" in duplicate_note
    assert "Answer now with what you have" in duplicate_note

    # extra_loop_hint is appended whenever it is set.
    hinted_config = strict_guard_config.model_copy(update={"extra_loop_hint": "Prefer the HR ontology."})
    hinted_guard = ToolLoopGuard(hinted_config)
    hinted_note = hinted_guard.build_loop_note(2, 10)
    assert hinted_note is not None
    assert hinted_note.endswith("Prefer the HR ontology.")


def test_build_forced_synthesis_prompt_reason_and_hints(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Both reasons produce different leads; data_variable only on request; extra_loop_hint appended."""
    guard = ToolLoopGuard(strict_guard_config)

    max_prompt = guard.build_forced_synthesis_prompt()
    assert max_prompt.startswith("You have used every tool round allowed for this request.")
    assert "Do NOT request any more tools." in max_prompt
    assert "data_variable" not in max_prompt

    spiral_prompt = guard.build_forced_synthesis_prompt(reason="spiral_guard")
    assert spiral_prompt.startswith("Tool calling is now disabled: the last tool calls were refused or kept failing.")
    assert "Do NOT request any more tools." in spiral_prompt
    assert spiral_prompt != max_prompt

    hinted_prompt = guard.build_forced_synthesis_prompt(include_data_variable_hint=True)
    assert "data_variable" in hinted_prompt
    assert "Only declare variables your executed code actually created." in hinted_prompt

    hinted_config = strict_guard_config.model_copy(update={"extra_loop_hint": "Prefer the HR ontology."})
    hinted_guard = ToolLoopGuard(hinted_config)
    assert hinted_guard.build_forced_synthesis_prompt().endswith("Prefer the HR ontology.")


async def test_entry_adapter_coroutine_binds_fresh_guard_and_resets() -> None:
    """Two calls see two different guards; nothing is bound after each call returns."""
    owner = _Owner()

    async def ask(self: Any) -> Optional[ToolLoopGuard]:
        return self._current_tool_loop_guard()

    wrapped = tool_loop_guard_entry(ask)
    assert getattr(wrapped, "__tool_loop_guarded__", False) is True

    first = await wrapped(owner)
    assert isinstance(first, ToolLoopGuard)
    # The binding is reset when the call returns.
    assert owner._current_tool_loop_guard() is None

    second = await wrapped(owner)
    assert isinstance(second, ToolLoopGuard)
    assert second is not first
    assert owner._current_tool_loop_guard() is None


async def test_entry_adapter_stream_binds_per_step() -> None:
    """Inside each step the guard is bound; between consumer steps the consumer context has none."""
    owner = _Owner()

    async def ask_stream(self: Any) -> Any:
        for _ in range(3):
            yield self._current_tool_loop_guard()

    wrapped = tool_loop_guard_entry(ask_stream)
    assert getattr(wrapped, "__tool_loop_guarded__", False) is True

    stream = wrapped(owner)
    seen: List[Optional[ToolLoopGuard]] = []
    async for guard in stream:
        seen.append(guard)
        # Between consumer steps the consumer context has no guard bound.
        assert owner._current_tool_loop_guard() is None

    assert len(seen) == 3
    assert all(isinstance(guard, ToolLoopGuard) for guard in seen)
    # One guard is bound for the whole stream: every step sees the same instance.
    assert seen[0] is seen[1] is seen[2]
    assert owner._current_tool_loop_guard() is None


async def test_entry_adapter_reuses_bound_guard_and_is_idempotent() -> None:
    """A nested call reuses the outer guard; wrapping an already-wrapped method returns it unchanged."""
    owner = _Owner()

    async def ask(self: Any) -> Optional[ToolLoopGuard]:
        return self._current_tool_loop_guard()

    wrapped = tool_loop_guard_entry(ask)
    # Idempotent: wrapping an already-wrapped method returns it unchanged.
    assert tool_loop_guard_entry(wrapped) is wrapped

    outer_guard = ToolLoopGuard()
    token = owner.bind_tool_loop_guard(outer_guard)
    try:
        # The nested call reuses the bound guard and does not reset it.
        assert await wrapped(owner) is outer_guard
        assert owner._current_tool_loop_guard() is outer_guard
    finally:
        owner.reset_tool_loop_guard(token)
    assert owner._current_tool_loop_guard() is None


def _ok_result(payload: Any = None) -> ToolResult:
    """A trusted, successful ToolResult with a small JSON payload."""
    return ToolResult(success=True, status="success", result={"rows": [1]} if payload is None else payload)


def _sufficient_tool() -> Any:
    """Tool stand-in flagged as sufficient for the final answer (the real flag arrives in TASK-6503)."""
    return SimpleNamespace(name="t", result_sufficient_for_answer=True)


def test_policy_profiles_and_limits() -> None:
    """Profiles map to 2/5/10 rounds, explicit max wins, invalid limits and extra keys are rejected."""
    policy = ToolEfficiencyPolicy()
    assert policy.mode == "balanced"
    assert policy.max_tool_rounds is None
    assert policy.prefer_specialized_tools is True

    assert _policy_round_target(ToolEfficiencyPolicy(mode="fast")) == 2
    assert _policy_round_target(ToolEfficiencyPolicy(mode="balanced")) == 5
    assert _policy_round_target(ToolEfficiencyPolicy(mode="thorough")) == 10
    # An explicit positive limit wins over the profile default.
    assert _policy_round_target(ToolEfficiencyPolicy(mode="fast", max_tool_rounds=7)) == 7
    assert _policy_round_target(ToolEfficiencyPolicy(max_tool_rounds=1)) == 1
    assert _policy_round_target(ToolEfficiencyPolicy(max_tool_rounds=50)) == 50

    with pytest.raises(ValidationError):
        ToolEfficiencyPolicy(max_tool_rounds=0)
    with pytest.raises(ValidationError):
        ToolEfficiencyPolicy(max_tool_rounds=-3)
    with pytest.raises(ValidationError):
        ToolEfficiencyPolicy(max_tool_rounds=51)
    with pytest.raises(ValidationError):
        ToolEfficiencyPolicy(mode="ludicrous")
    with pytest.raises(ValidationError):
        ToolEfficiencyPolicy(unknown_flag=True)

    # Frozen: neither mutation nor extra keys are possible after construction.
    with pytest.raises(ValidationError):
        policy.mode = "fast"


def test_should_synthesize_requires_trusted_coverage() -> None:
    """Disabled/unattached guards never synthesize; pending wins; complete or ceiling triggers synthesis."""
    # A guard without efficiency state never synthesizes (AC1: unchanged behavior).
    guard = ToolLoopGuard()
    assert guard.should_synthesize(round_number=1, complete=True, pending_required=False) is False
    assert guard.should_synthesize(round_number=99, complete=False, pending_required=False) is False

    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=2, coverage=lambda records: True)
    # Round 1 below the ceiling and not complete: keep going.
    assert guard.should_synthesize(round_number=1, complete=False, pending_required=False) is False
    # Trusted completion triggers synthesis immediately.
    assert guard.should_synthesize(round_number=1, complete=True, pending_required=False) is True
    # Pending required work always wins over completion and over the ceiling (AC2).
    assert guard.should_synthesize(round_number=1, complete=True, pending_required=True) is False
    assert guard.should_synthesize(round_number=5, complete=False, pending_required=True) is False
    # The ceiling triggers synthesis on its own.
    assert guard.should_synthesize(round_number=2, complete=False, pending_required=False) is True
    assert guard.should_synthesize(round_number=3, complete=False, pending_required=False) is True

    # A suspended guard behaves exactly as before: never synthesizes.
    guard.suspend()
    assert guard.should_synthesize(round_number=1, complete=True, pending_required=False) is False
    assert guard.should_synthesize(round_number=9, complete=False, pending_required=False) is False

    # A disabled guard never synthesizes either.
    disabled = ToolLoopGuard(ToolLoopGuardConfig(enabled=False))
    disabled.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=1, coverage=lambda records: True)
    assert disabled.should_synthesize(round_number=5, complete=True, pending_required=False) is False


def test_close_round_fails_closed() -> None:
    """Missing coverage, raising coverage, untrusted record or no sufficient tool all yield complete=False."""
    # No efficiency state: the neutral (False, False) answer.
    guard = ToolLoopGuard()
    assert guard.close_efficiency_round() == (False, False)

    # An empty round is never complete.
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=lambda records: True)
    assert guard.close_efficiency_round() == (False, False)

    # Happy path: trusted success, a sufficient tool and a confirming coverage callback.
    guard.record_round_result(_sufficient_tool(), _ok_result())
    assert guard.close_efficiency_round() == (True, False)
    # The round was drained: the next close starts from an empty round.
    assert guard.close_efficiency_round() == (False, False)

    # A missing coverage callback fails closed.
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=None)
    guard.record_round_result(_sufficient_tool(), _ok_result())
    assert guard.close_efficiency_round() == (False, False)

    # A raising coverage callback fails closed (and is logged at debug, not raised).
    def raising_coverage(records: Any) -> bool:
        raise RuntimeError("boom")

    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=raising_coverage)
    guard.record_round_result(_sufficient_tool(), _ok_result())
    assert guard.close_efficiency_round() == (False, False)

    # A coverage callback that does not confirm every deliverable fails closed.
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=lambda records: False)
    guard.record_round_result(_sufficient_tool(), _ok_result())
    assert guard.close_efficiency_round() == (False, False)

    # A non-ToolResult record is untrusted: never complete.
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=lambda records: True)
    guard.record_round_result(_sufficient_tool(), {"hits": [{"id": 1}]})
    assert guard.close_efficiency_round() == (False, False)

    # A failed ToolResult is untrusted: never complete.
    guard.record_round_result(_sufficient_tool(), ToolResult(success=False, status="error", result=None, error="nope"))
    assert guard.close_efficiency_round() == (False, False)

    # No tool flagged result_sufficient_for_answer: never complete.
    guard.record_round_result(SimpleNamespace(name="plain"), _ok_result())
    assert guard.close_efficiency_round() == (False, False)

    # Pending required work wins over everything and is reported (AC2: approvals are never skipped).
    guard.record_round_result(_sufficient_tool(), _ok_result())
    guard.record_round_result(
        _sufficient_tool(), ToolResult(success=False, status="authorization_required", result=None)
    )
    assert guard.close_efficiency_round() == (False, True)

    guard.record_round_result(_sufficient_tool(), ToolResult(success=False, status="pending", result=None))
    assert guard.close_efficiency_round() == (False, True)


def test_success_memo_bounds_and_copies() -> None:
    """Memo keeps 16 entries, rejects >32 KiB / unserializable / file results, and returns deep copies."""
    # No state: get returns None, put returns False, invalidate is a no-op.
    guard = ToolLoopGuard()
    assert guard.memo_get("k") is None
    assert guard.memo_put("k", _ok_result()) is False
    guard.memo_invalidate()

    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=None)

    # Qualifying results are stored and returned as deep copies.
    original = _ok_result({"rows": [{"id": 1}]})
    assert guard.memo_put("read:1", original) is True
    hit = guard.memo_get("read:1")
    assert hit is not None and hit == original and hit is not original
    hit.result["rows"][0]["id"] = 999
    again = guard.memo_get("read:1")
    assert again is not None and again.result["rows"][0]["id"] == 1
    # Mutating the caller's object after put does not leak into the memo either.
    original.result["rows"][0]["id"] = 555
    assert guard.memo_get("read:1").result["rows"][0]["id"] == 1

    # Unsafe or non-qualifying results are never stored.
    assert guard.memo_put("err", ToolResult(success=False, status="error", result=None, error="x")) is False
    assert guard.memo_put("neutral", ToolResult(success=False, status="authorization_required", result=None)) is False
    assert guard.memo_put("with-error", ToolResult(success=True, status="success", result={}, error="x")) is False
    files_result = _ok_result()
    files_result.files = ["/tmp/out.csv"]
    assert guard.memo_put("with-files", files_result) is False
    images_result = _ok_result()
    images_result.images = ["/tmp/out.png"]
    assert guard.memo_put("with-images", images_result) is False
    assert guard.memo_get("err") is None
    assert guard.memo_get("with-files") is None

    # Unserializable payloads (no default= fallback) are rejected.
    assert guard.memo_put("unserializable", _ok_result({"when": datetime(2026, 12, 15)})) is False
    assert guard.memo_get("unserializable") is None

    # Payloads over 32 KiB of JSON are rejected; payloads at the bound are stored.
    oversized = _ok_result({"blob": "x" * (32 * 1024)})
    assert guard.memo_put("oversized", oversized) is False
    assert guard.memo_get("oversized") is None

    # The memo keeps at most 16 entries and evicts the oldest.
    for index in range(18):
        assert guard.memo_put(f"k{index}", _ok_result({"n": index})) is True
    assert guard.memo_get("k0") is None
    assert guard.memo_get("k1") is None
    assert guard.memo_get("k17") is not None

    # Invalidate drops every stored read.
    guard.memo_invalidate()
    assert guard.memo_get("k17") is None

    # A suspended guard behaves as before: no reads, no writes.
    guard.memo_put("after", _ok_result())
    guard.suspend()
    assert guard.memo_get("after") is None
    assert guard.memo_put("never", _ok_result()) is False


def test_active_guard_handoff_is_request_local() -> None:
    """The active-guard ContextVar exposes only enabled guards with efficiency state and resets cleanly."""
    assert active_efficiency_guard() is None

    # A guard without efficiency state is not exposed.
    plain = ToolLoopGuard()
    token = bind_active_guard(plain)
    try:
        assert active_efficiency_guard() is None
    finally:
        reset_active_guard(token)

    guard = ToolLoopGuard()
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=None)
    token = bind_active_guard(guard)
    try:
        assert active_efficiency_guard() is guard
        # A suspended guard is no longer exposed.
        guard.suspend()
        assert active_efficiency_guard() is None
    finally:
        reset_active_guard(token)
    assert active_efficiency_guard() is None

    # A token from another context restores the value it captured instead of raising.
    foreign_token: Optional[Token] = None

    def bind_in_context() -> None:
        nonlocal foreign_token
        foreign_token = bind_active_guard(guard)

    ctx = contextvars.Context()
    ctx.run(bind_in_context)
    assert foreign_token is not None
    assert active_efficiency_guard() is None
    reset_active_guard(foreign_token)  # must not raise
    assert active_efficiency_guard() is None


# ── FEAT-1036 M2: authorized success reuse in ToolManager (TASK-6503) ──────────

import asyncio  # noqa: E402

from parrot.tools.abstract import AbstractTool  # noqa: E402
from parrot.tools.manager import ToolManager  # noqa: E402


class _CountingReadTool(AbstractTool):
    """Minimal read-only, deterministic tool that counts executions and returns a small ToolResult."""

    name = "counting_read"
    description = "Counting read tool."
    read_only = True
    deterministic = True

    def __init__(self, scope: Optional[str] = "v1", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.exec_count = 0
        self._scope = scope

    def evidence_scope(self) -> Optional[str]:
        return self._scope

    async def _execute(self, **kwargs: Any) -> ToolResult:
        self.exec_count += 1
        return ToolResult(success=True, status="success", result={"rows": [self.exec_count]})


class _CountingWriteTool(AbstractTool):
    """Minimal mutating tool (not read-only) that counts executions."""

    name = "counting_write"
    description = "Counting write tool."

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.exec_count = 0

    async def _execute(self, **kwargs: Any) -> ToolResult:
        self.exec_count += 1
        return ToolResult(success=True, status="success", result={"written": self.exec_count})


def _memo_manager(*tools: AbstractTool) -> ToolManager:
    """A fresh ToolManager with the given tools registered and no resolver/output guards."""
    manager = ToolManager()
    for tool in tools:
        manager._tools[tool.name] = tool
    return manager


def _efficiency_guard() -> ToolLoopGuard:
    """A ToolLoopGuard with efficiency state attached, as a request would carry it."""
    guard = ToolLoopGuard()
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=None)
    return guard


@pytest.mark.asyncio
async def test_success_memo() -> None:
    """Same read and argument-order variants reuse one result; write, version, revocation invalidate."""
    read_tool = _CountingReadTool()
    write_tool = _CountingWriteTool()
    manager = _memo_manager(read_tool, write_tool)
    guard = _efficiency_guard()

    token = bind_active_guard(guard)
    try:
        # Two identical dispatches execute the tool once; the second is a memo hit.
        first = await manager.execute_tool("counting_read", {"q": "x", "opts": {"a": 1, "b": 2}})
        second = await manager.execute_tool("counting_read", {"opts": {"b": 2, "a": 1}, "q": "x"})
        assert read_tool.exec_count == 1
        assert first == second == {"rows": [1]}

        # A version change (new evidence scope) re-executes.
        read_tool._scope = "v2"
        third = await manager.execute_tool("counting_read", {"q": "x", "opts": {"a": 1, "b": 2}})
        assert read_tool.exec_count == 2
        assert third == {"rows": [2]}

        # A non-read-only dispatch invalidates the memo: the next identical read re-executes.
        await manager.execute_tool("counting_write", {"q": "x"})
        assert write_tool.exec_count == 1
        fourth = await manager.execute_tool("counting_read", {"q": "x", "opts": {"a": 1, "b": 2}})
        assert read_tool.exec_count == 3
        assert fourth == {"rows": [3]}

        # A different authorization identity (user_id) never reuses another user's entry.
        ctx = SimpleNamespace(user_id="user-2", tenant_id=None, channel=None, trace_context=None)
        fifth = await manager.execute_tool(
            "counting_read", {"q": "x", "opts": {"a": 1, "b": 2}}, permission_context=ctx
        )
        assert read_tool.exec_count == 4
        assert fifth == {"rows": [4]}
        # ...but the same user repeating the same read hits their own entry.
        sixth = await manager.execute_tool(
            "counting_read", {"q": "x", "opts": {"a": 1, "b": 2}}, permission_context=ctx
        )
        assert read_tool.exec_count == 4
        assert sixth == {"rows": [4]}
    finally:
        reset_active_guard(token)


@pytest.mark.asyncio
async def test_unsafe_repeats() -> None:
    """No reuse for scope None, resolver set, output guards, files, oversized, error, refusals, model flags."""
    # evidence_scope() -> None bypasses reuse entirely.
    unscoped = _CountingReadTool(scope=None)
    manager = _memo_manager(unscoped)
    guard = _efficiency_guard()
    token = bind_active_guard(guard)
    try:
        await manager.execute_tool("counting_read", {"q": "x"})
        await manager.execute_tool("counting_read", {"q": "x"})
        assert unscoped.exec_count == 2

        # Model-provided flags in the arguments never grant reuse (AC3).
        flagged = _CountingReadTool()
        flagged.read_only = False  # the server-side class does NOT declare trust
        flagged.deterministic = False
        manager._tools["flagged"] = flagged
        await manager.execute_tool("flagged", {"read_only": True, "deterministic": True})
        await manager.execute_tool("flagged", {"read_only": True, "deterministic": True})
        assert flagged.exec_count == 2

        # A Layer 2 resolver runs inside tool.execute(), so the memo is bypassed.
        resolved = _CountingReadTool()
        manager._tools["resolved"] = resolved
        manager._resolver = object()
        await manager.execute_tool("resolved", {"q": "x"})
        await manager.execute_tool("resolved", {"q": "x"})
        assert resolved.exec_count == 2
        manager._resolver = None

        # Active TOOL_OUTPUT guards (redaction) run inside execution: bypass the memo.
        guarded = _CountingReadTool()
        manager._tools["guarded"] = guarded
        manager.enable_redaction = True
        await manager.execute_tool("guarded", {"q": "x"})
        await manager.execute_tool("guarded", {"q": "x"})
        assert guarded.exec_count == 2
        manager.enable_redaction = False

        # Results carrying files are never stored, so the repeat re-executes.
        class _FileTool(_CountingReadTool):
            name = "file_read"

            async def _execute(self, **kwargs: Any) -> ToolResult:
                self.exec_count += 1
                result = ToolResult(success=True, status="success", result={"rows": [1]})
                result.files = ["/tmp/out.csv"]
                return result

        file_tool = _FileTool()
        manager._tools["file_read"] = file_tool
        await manager.execute_tool("file_read", {"q": "x"})
        await manager.execute_tool("file_read", {"q": "x"})
        assert file_tool.exec_count == 2

        # Oversized payloads (>32 KiB of JSON) are never stored.
        class _BigTool(_CountingReadTool):
            name = "big_read"

            async def _execute(self, **kwargs: Any) -> ToolResult:
                self.exec_count += 1
                return ToolResult(success=True, status="success", result={"blob": "x" * (40 * 1024)})

        big_tool = _BigTool()
        manager._tools["big_read"] = big_tool
        await manager.execute_tool("big_read", {"q": "x"})
        await manager.execute_tool("big_read", {"q": "x"})
        assert big_tool.exec_count == 2

        # Error results are never stored; the repeat re-executes (and raises the same way).
        class _FailTool(_CountingReadTool):
            name = "fail_read"

            async def _execute(self, **kwargs: Any) -> ToolResult:
                self.exec_count += 1
                return ToolResult(success=False, status="error", result=None, error="boom")

        fail_tool = _FailTool()
        manager._tools["fail_read"] = fail_tool
        for _ in range(2):
            with pytest.raises(ValueError, match="boom"):
                await manager.execute_tool("fail_read", {"q": "x"})
        assert fail_tool.exec_count == 2

        # The existing failure dedup still blocks an identical failed call (untouched by the memo).
        blocking_guard = ToolLoopGuard()
        blocking_guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=None)
        blocking_guard.record_outcome("fail_read", {"q": "x"}, ValueError("boom"))
        refusal = blocking_guard.check_blocked("fail_read", {"q": "x"})
        assert refusal is not None and refusal["status"] == "duplicate_blocked"
    finally:
        reset_active_guard(token)


@pytest.mark.asyncio
async def test_budget_and_batch() -> None:
    """Parallel calls form one round, keep call order, explicit stop precedence and cancellation."""
    read_tool = _CountingReadTool()
    write_tool = _CountingWriteTool()
    manager = _memo_manager(read_tool, write_tool)
    guard = _efficiency_guard()

    token = bind_active_guard(guard)
    try:
        # Two different dispatches gathered under one guard are two round records, in call order.
        await asyncio.gather(
            manager.execute_tool("counting_read", {"q": "a"}),
            manager.execute_tool("counting_write", {"q": "b"}),
        )
        records = guard._efficiency.round_records
        assert [tool.name for tool, _ in records] == ["counting_read", "counting_write"]
        assert all(isinstance(record, ToolResult) for _, record in records)

        # A memo hit is still recorded for the round (one tool response per requested call ID).
        guard._efficiency.round_records.clear()
        await asyncio.gather(
            manager.execute_tool("counting_read", {"q": "a"}),
            manager.execute_tool("counting_read", {"q": "c"}),
        )
        records = guard._efficiency.round_records
        assert [tool.name for tool, _ in records] == ["counting_read", "counting_read"]
        # The write above invalidated the memo, so the first call re-executed and re-stored; the
        # second call (different arguments) executed too — both are recorded exactly once.
        assert read_tool.exec_count == 3
    finally:
        reset_active_guard(token)

    # Cancellation propagates and leaves no active guard bound.
    class _SlowTool(_CountingReadTool):
        name = "slow_read"

        async def _execute(self, **kwargs: Any) -> ToolResult:
            await asyncio.sleep(60)
            return ToolResult(success=True, status="success", result={})

    slow_tool = _SlowTool()
    manager._tools["slow_read"] = slow_tool
    token = bind_active_guard(guard)
    try:
        task = asyncio.ensure_future(manager.execute_tool("slow_read", {"q": "x"}))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        reset_active_guard(token)
    assert active_efficiency_guard() is None


# --- FEAT-1036 review fixes: partial rounds, final verdict, nested isolation -------------------------------------


def _efficiency_guard_with(coverage):
    from parrot.clients.tool_loop_guard import ToolEfficiencyPolicy, ToolLoopGuard, ToolLoopGuardConfig

    guard = ToolLoopGuard(ToolLoopGuardConfig())
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=5, coverage=coverage)
    return guard


def test_partial_round_is_never_complete() -> None:
    """A sibling call that was refused (never recorded) keeps the round incomplete."""
    from types import SimpleNamespace

    from parrot.tools.abstract import ToolResult

    guard = _efficiency_guard_with(lambda records: True)
    tool = SimpleNamespace(result_sufficient_for_answer=True)
    guard.record_round_result(tool, ToolResult(status="success", result={"ok": 1}))
    assert guard.close_efficiency_round(expected=2) == (False, False)

    guard.record_round_result(tool, ToolResult(status="success", result={"ok": 1}))
    assert guard.close_efficiency_round(expected=1) == (True, False)


def test_final_round_verdict_reuses_last_closed_round() -> None:
    """After the client closed the round, the request-level verdict still reports it."""
    from types import SimpleNamespace

    from parrot.tools.abstract import ToolResult

    guard = _efficiency_guard_with(lambda records: True)
    guard.record_round_result(
        SimpleNamespace(result_sufficient_for_answer=True), ToolResult(status="success", result={})
    )
    guard.close_efficiency_round(expected=1)
    assert guard.final_round_verdict() == (True, False)


def test_active_guard_binding_can_be_cleared_for_nested_dispatch() -> None:
    """Binding ``None`` hides an outer request's guard from a nested dispatch and restores it afterwards."""
    from parrot.clients.tool_loop_guard import active_efficiency_guard, bind_active_guard, reset_active_guard

    outer = _efficiency_guard_with(None)
    outer_token = bind_active_guard(outer)
    try:
        assert active_efficiency_guard() is outer
        inner_token = bind_active_guard(None)
        try:
            assert active_efficiency_guard() is None
        finally:
            reset_active_guard(inner_token)
        assert active_efficiency_guard() is outer
    finally:
        reset_active_guard(outer_token)
    assert active_efficiency_guard() is None


def test_has_efficiency_tracks_attached_state() -> None:
    """False before attach_efficiency, True after; a disabled guard still reports attached state."""
    guard = ToolLoopGuard(ToolLoopGuardConfig())
    assert guard.has_efficiency is False
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=2, coverage=None)
    assert guard.has_efficiency is True
    disabled = ToolLoopGuard(ToolLoopGuardConfig(enabled=False))
    disabled.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=2, coverage=None)
    assert disabled.has_efficiency is True and disabled.enabled is False
