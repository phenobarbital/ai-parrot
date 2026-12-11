"""Unit tests for the FEAT-1013 tool-loop guard state machine."""

from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from parrot.clients.tool_loop_guard import (
    ToolGuardDecision,
    ToolLoopGuard,
    ToolLoopGuardConfig,
    canonical_call_signature,
    classify_tool_outcome,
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
