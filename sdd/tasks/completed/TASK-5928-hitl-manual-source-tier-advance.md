# TASK-5928: Manual source-tier advance event and end-to-end chain tests

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5927
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 part 5 and §7 "Manual source-tier advance contract" (review finding `issue:0ffc62b0be2a`, closed by
spec 0.2). When an approver presses Escalate, `receive_response` → `advance_chain(cause="reject")` →
`_escalate_to_next_tier` emits only the destination `entered`; nothing says the source tier was left, so tier 1's
callback never sees `escalated`. This task emits the missing source-tier `hitl.tier.advanced(cause="reject")` once,
before the destination is entered or the chain exhausts, without duplicating it in the off-hours branch. It closes the
manager work with the spec's two end-to-end integration tests.

---

## Scope

**Ladder**: R7 (Module 3, part 5 of 5) · reuses `_escalate_to_next_tier` (verified: `manager.py:961`), `HitlTierAdvancedEvent` (verified: `events.py:59`) · est. ~15 LOC

- In `_escalate_to_next_tier`, after the no-policy and depth guards and before the next-tier lookup: when
  `cause == "reject"` and `_depth == 0`, emit `HitlTierAdvancedEvent(from_level=source, to_level=source + 1, cause="reject")`.
- In the off-hours branch, skip its own `hitl.tier.advanced` emission for that same manual step (`cause == "reject"`
  and `_depth == 0`); keep it for every other cause and keep the traversal unchanged.
- Do not add any timeout emission here (`_handle_timeout` already emits one); action-failure keeps its own site.
- Update `test_tier_events.py::test_emits_tier_advanced_on_advance_chain` to the real path; add the callback and
  integration tests.

**NOT in scope**: anything else in the manager; channel changes (the Teams card is unchanged).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | source-tier reject emission; off-hours duplicate suppressed |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | escalated/timeout, skip/exhaustion, source-callback tests |
| `packages/ai-parrot/tests/human/test_tier_events.py` | MODIFY | real manual-advance assertions |
| `packages/ai-parrot/tests/human/test_requester_confirmation.py` | MODIFY | `test_three_tier_chain_end_to_end`, `test_manual_escalation_then_approval` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.human.channels.base import ESCALATE_OPTION_KEY    # verified: channels/base.py:16
from parrot.human.events import HitlTierAdvancedEvent          # verified: events.py:59
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/manager.py (pre-feature numbers — re-grep)
async def advance_chain(self, interaction_id, cause="timeout") -> None   # line 573 — loads, checks get_result, cancels timer,
                                                                          #   calls _escalate_to_next_tier(interaction, channel, cause=cause)
async def receive_response(self, response) -> None                       # line 632 — ESCALATE_OPTION_KEY sentinel ⇒ advance_chain("reject")
async def _escalate_to_next_tier(self, interaction, channel, cause="timeout", _depth=0) -> None   # line 961
        # no-policy guard (983-990) and depth guard (992-1001) come first
        next_level = interaction.current_tier_level + 1                   # line 1003 (anchor, occurrences: 1)
        # off-hours branch: `# Advance the cursor and recurse to skip this tier` (1033), its _emit at 1036
        #   uses from_level=next_level - 1, to_level=next_level, cause=cause
async def _handle_timeout(...)                                            # line 913 — emits advanced(cause="timeout") at 932
HitlTierAdvancedEvent(interaction_id, policy_id, from_level: int, to_level: int, cause: str)   # events.py:59
# TASK-5924: _emit(..., interaction=), mapping cause "reject" ⇒ kind "escalated" at from_level
# TASK-5926: exhaustion goes through _finish_with_timeout(interaction, emit_exhausted=True)
# tests/human/conftest.py (TASK-5924/5925): tier_events, FakeHumanChannel, InMemoryRedis, hitl_manager, notify_log
```

### Does NOT Exist
- ~~a normal manual-advance `hitl.tier.advanced` emission~~ — `advance_chain` delegates without emitting (its comment
  "Issue 8" explains why it must not emit itself); added inside `_escalate_to_next_tier` here
- ~~a second timeout `advanced` emission in `_escalate_to_next_tier`~~ — must not be added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tier_callbacks.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tier_events.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_requester_confirmation.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._escalate_to_next_tier",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.advance_chain",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierAdvancedEvent",
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#ESCALATE_OPTION_KEY"
  ]
}
```

---

## Implementation Notes

### Expected sequences (spec §4, binding)
- Manual: tier 1 Escalate → `escalated` (level 1) → `entered` (level 2) → approval → `approved` (level 2).
- Timeout: exactly one `timeout` per expired tier, before the destination `entered`.
- Manual advance from the final tier: source `escalated`, then `exhausted` (if its timeout result wins the claim).
- Off-hours: a manual advance into an off-hours tier emits the source `escalated` once (no second event for the same step).
- Three-tier chain by timeouts: callback kinds `entered, timeout, entered, timeout, entered, action_executed`; the requester
  gets the tier-2 escalation notice and the terminal hand-off notice.

### Key Constraints
- Use the **real** Escalate-sentinel path in tests — do not stub `_escalate_to_next_tier` (spec §4).
- Integration tests: `InMemoryRedis` + `FakeHumanChannel` + `notify_log`, tier timeouts of a few hundredths of a second built
  with `EscalationTier.interact(..., timeout=0.05, channel="fake")` and `EscalationTier.notify(...)`, policy via
  `EscalationPolicy.build`, registered with `register_policy(policy, notify=NotifyConfig(...))`.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the source-tier emission before `next_level = ...` — *why*: it describes leaving the source tier even when the chain then exhausts.
2. Guard the off-hours emission — *why*: no duplicate for the same manual step (AC33).
3. Rewrite `test_emits_tier_advanced_on_advance_chain` and add the new tests — *why*: AC1, AC22, AC33.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        next_level = interaction.current_tier_level + 1' manager.py)
# BEFORE — insert above `        next_level = interaction.current_tier_level + 1` (verified: manager.py:1003)
        source_level = interaction.current_tier_level
        manual_step = cause == "reject" and _depth == 0
        if manual_step:
            await self._emit(
                "hitl.tier.advanced",
                HitlTierAdvancedEvent(
                    interaction_id=interaction.interaction_id,
                    policy_id=interaction.policy_id,
                    from_level=source_level,
                    to_level=source_level + 1,
                    cause="reject",
                ),
                interaction=interaction,
            )

# off-hours branch (below `            # Advance the cursor and recurse to skip this tier`, verified: manager.py:1033):
            # FILL IN: wrap the existing `await self._emit("hitl.tier.advanced", ...)` of this branch in
            #   `if not manual_step:` — traversal (cursor update, _update_status, recursion with
            #   cause="business_hours_off") stays exactly as it is — bounded by spec §7 manual advance contract
```
**Why this shape**: spec §7 fixes the placement (after the guards, before the lookup, before the cursor moves) and the
payload; mapping `cause="reject"` to `escalated` at `from_level` (TASK-5924) delivers it to the source tier's callback.

### Tests (MODIFY — append / rewrite)
```python
# test_tier_events.py — rewrite test_emits_tier_advanced_on_advance_chain:
#   FILL IN: drop the _escalate_to_next_tier stub; run advance_chain(cause="reject") on a 2-tier policy at level 1 with a
#   key-aware Redis mock; assert exactly one hitl.tier.advanced with from_level=1, to_level=2, cause="reject" and that it
#   precedes hitl.tier.entered(level 2)

# test_tier_callbacks.py
# FILL IN: test_callback_fires_escalated_and_timeout — real sentinel: receive_response(HumanResponse(value=ESCALATE_OPTION_KEY,
#   response_type=FREE_TEXT, ...)) ⇒ one `escalated` at level 1 before `entered` at level 2; a tier timeout ⇒ one `timeout`
# FILL IN: test_manual_advance_skip_and_exhaustion — manual advance into an off-hours tier: one source event only;
#   manual advance from the final tier: `escalated` then `exhausted`
# FILL IN: test_source_tier_callback_receives_advance — distinct tier callbacks: tier 1 gets escalated/timeout, tier 2
#   gets its own entered, never tier 1's events

# test_requester_confirmation.py
# FILL IN: test_three_tier_chain_end_to_end — sequence and requester notices listed in Implementation Notes (AC22)
# FILL IN: test_manual_escalation_then_approval — `escalated` level 1, then `entered` + `approved` level 2; the requester
#   gets the approved notice (AC22, AC11)
```

### FILL IN checklist
- [ ] off-hours guard — bounded by spec §7
- [ ] the rewritten test and five new tests — bounded by spec §4 rows and the Expected sequences above

---

## Acceptance Criteria

- [ ] AC33: one source-tier `advanced(cause="reject")` per top-level manual advance, before destination entry or exhaustion;
      no duplicate in the off-hours branch; timeouts keep exactly one `timeout`
- [ ] AC1: all ten kinds are now reachable (entered, approved, rejected, escalated, timeout, advanced, action_executed,
      action_failed, exhausted, cancelled)
- [ ] AC22: tier 1 escalates on timeout and on the Escalate button; tier 3 fires after tiers 1 and 2 time out
- [ ] AC10: legacy names and payload types unchanged (the new event is additive)
- [ ] `ruff check` clean on all touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_requester_confirmation.py -q`
- `pytest packages/ai-parrot/tests/test_human_manager.py -q`
- `pytest packages/ai-parrot/tests/human/test_advance_chain_failure.py -q`

---

## Test Specification

See the Tests block and FILL IN checklist above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§7 "Manual source-tier advance contract", §4 integration paragraph) and check `Depends-on`.
3. Re-grep every anchor; fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5928 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task.
Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 427s · Tokens: n/a
Review: coder-review:88ef0282c80a1b7f6c2e81ca

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 170 passed, 0 failed, 1 skipped;
the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.


Feature code review correction: duplicate timeout callback on off-hours skip (test_timeout_into_off_hours_tier_reports_one_timeout) — fix 3bc29635fe. Feedback: coder-feedback:d294f6aac376db52c9d27617
