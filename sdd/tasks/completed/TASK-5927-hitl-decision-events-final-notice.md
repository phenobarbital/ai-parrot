# TASK-5927: Decision events (`approved` / `rejected`) and the final requester notice

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5926
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 part 4, goals G2 and G4 (review finding `issue:0a21555fa7a2`, closed by spec 0.2). Today
`receive_response` resolves a decision without emitting anything and never tells the requester the outcome. After
the winning claim (TASK-5925) has resolved the waiter or triggered rehydration, an APPROVAL interaction must:
emit `hitl.tier.decided` for a **literal** `True` / `False` and schedule the matching final notice; for a conflict
dictionary (ALL_REQUIRED disagreement, MAJORITY/QUORUM tie) or any other non-boolean value, emit no decision and
schedule one neutral no-consensus notice. A conflict dict is truthy — never use truthiness.

---

## Scope

**Ladder**: R7 (Module 3, part 4 of 5) · reuses `_notify_originator` (verified: `manager.py:1272`) and the override convention of `_build_user_escalation_message` (verified: `manager.py:1232`) · est. ~45 LOC

- Add `_build_user_decision_message(interaction, approved: Optional[bool]) -> str`.
- In `receive_response`, after the winner resolves the future / triggers rehydration: classify APPROVAL outcomes, emit
  `hitl.tier.decided` with a `HitlTierEvent` payload (booleans only), schedule the final notice (booleans and neutral).
- Non-APPROVAL interactions keep their result semantics and get no decision event / notice.
- Tests for decisions, conflicts, notices.

**NOT in scope**: consensus algorithm changes (forbidden, AC32); choice/multi-choice decision events (deferred
`hitl-decision-events-choice-types`); the manual advance emission (TASK-5928); the tool-side `[no-response]`
formatting (TASK-5929).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `_build_user_decision_message`; decision/notice block in `receive_response` |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | decision-event tests |
| `packages/ai-parrot/tests/human/test_requester_confirmation.py` | MODIFY | final-notice tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# manager.py `from .models import (...)` block (manager.py:24-34) — add InteractionType (models.py:60, APPROVAL = "approval")
from .models import InteractionType
from .events import HitlTierEvent          # TASK-5920 (already imported by TASK-5924)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/manager.py (pre-feature numbers — re-grep)
async def receive_response(self, response: HumanResponse) -> None   # line 632; TASK-5925 claim + winner block
@staticmethod
def _evaluate_consensus(interaction, responses) -> tuple[bool, Any] # line 824 — conflict = {"conflict": True, "responses": [...]}
                                                                    #   at lines 843 (ALL_REQUIRED), 855 (MAJORITY), 871 (QUORUM)
def _build_user_escalation_message(self, interaction, tier, landed: str) -> str   # line 1232 — tier.action_metadata["user_message"] override
async def _notify_originator(self, interaction, message: str) -> None             # line 1272 — no-op without notify_channel / recipient
# HumanInteraction: interaction_type, current_tier_level, policy, originator, source_agent, question, notify_channel
# TASK-5924: self._emit(name, payload, interaction=...), self._tier_name(interaction, level)
```
Default texts (spec §7, binding): approved "Tu solicitud fue aprobada."; rejected "Tu solicitud fue rechazada.";
conflict "No se alcanzó un consenso sobre tu solicitud.". Overrides on the deciding tier's `action_metadata`:
`approved_message`, `rejected_message`, `conflict_message`.

### Does NOT Exist
- ~~originator notification on `COMPLETED`~~ — added here (today only escalation and timeout notify)
- ~~a boolean-only `consolidated_value` for APPROVAL~~ — conflict dicts exist; handle them explicitly
- ~~`hitl.tier.decided` for SINGLE_CHOICE / MULTI_CHOICE~~ — deferred follow-up

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tier_callbacks.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_requester_confirmation.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._evaluate_consensus",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._build_user_escalation_message",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._notify_originator",
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionType"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Classification uses identity: `value is True` / `value is False`. Anything else on a completed APPROVAL ⇒ neutral; log
  a warning when it is not a `{"conflict": True, ...}` dict. Preserve the dict in the result (do not rewrite it).
- Placement: strictly after the winner has resolved its future or triggered rehydration (AC11); a loser (TASK-5925
  already returns early) never reaches this code.
- `respondent` = `response.respondent` (the answer that completed consensus); `value` = the boolean;
  `tier_level` = `interaction.current_tier_level`; `tier_name` via `self._tier_name(...)`.
- The notice is fire-and-forget (`asyncio.create_task(self._notify_originator(...))`) like the existing notices;
  `_notify_originator` already no-ops without `notify_channel` or recipient.

---

## Implementation Blueprint

### Steps (in order)
1. Add `InteractionType` to the models import — *why*: the APPROVAL check.
2. Add `_build_user_decision_message` next to `_build_user_escalation_message` — *why*: same override convention.
3. Append the decision/notice block to the winner path of `receive_response` — *why*: AC2, AC11, AC32.
4. Write the tests — *why*: spec §4 rows listed in the FILL IN checklist.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)
```python
# AFTER the end of `_build_user_escalation_message` (verified: manager.py:1232, occurrences: 1), insert:
    def _build_user_decision_message(self, interaction: HumanInteraction,
                                     approved: Optional[bool]) -> str:
        """Final requester notice. True / False / None select approved / rejected / no-consensus.

        The deciding tier's ``action_metadata["approved_message"]`` / ``["rejected_message"]`` /
        ``["conflict_message"]`` overrides the corresponding default Spanish text (same
        convention as ``user_message`` in ``_build_user_escalation_message``).
        """
        key, default = {
            True: ("approved_message", "Tu solicitud fue aprobada."),
            False: ("rejected_message", "Tu solicitud fue rechazada."),
            None: ("conflict_message", "No se alcanzó un consenso sobre tu solicitud."),
        }[approved]
        # FILL IN: find the tier with level == interaction.current_tier_level in interaction.policy (if any) and return
        #   str(tier.action_metadata[key]) when set, else default — bounded by spec §7 default texts/overrides

# receive_response — at the END of the winner block (after the existing
#   `future.set_result(result)` / `await self._trigger_rehydration(interaction, result)` branch), append:
        if interaction.interaction_type == InteractionType.APPROVAL:
            value = result.consolidated_value
            approved: Optional[bool] = value if (value is True or value is False) else None
            if approved is None and not (isinstance(value, dict) and value.get("conflict") is True):
                self.logger.warning("HITL %s: non-boolean approval outcome %r treated as no-consensus",
                                    interaction.interaction_id, value)
            if approved is not None:
                # FILL IN: await self._emit("hitl.tier.decided", HitlTierEvent(kind="approved" if approved else
                #   "rejected", ...fields per Implementation Notes...), interaction=interaction) — bounded by AC2
                pass
            asyncio.create_task(
                self._notify_originator(interaction, self._build_user_decision_message(interaction, approved))
            )
```
**Why this shape**: the method signature and docstring are the spec §3 Module 3 skeleton; the `value is True/False`
test is the whole point of review finding `issue:0a21555fa7a2` — a truthy conflict dict must never read as approval.

### Tests (MODIFY — append)
```python
# test_tier_callbacks.py
# FILL IN: test_callback_fires_approved_and_rejected — APPROVAL True ⇒ one `approved`, False ⇒ one `rejected`, with
#   respondent, value and tier_name (AC2)
# FILL IN: test_conflicting_approval_is_not_a_decision — split ALL_REQUIRED votes and a terminal MAJORITY/QUORUM tie keep
#   their conflict dict in the result, emit neither decision kind; an unexpected non-boolean value logs a warning (AC32)
# FILL IN: test_no_decision_event_for_non_approval — SINGLE_CHOICE completion emits no approved/rejected (AC2)

# test_requester_confirmation.py
# FILL IN: test_final_notice_on_approval_and_rejection — winning boolean result schedules exactly one notice AFTER the
#   waiter resolved; approved_message/rejected_message overrides honoured; a losing result schedules nothing (AC11)
# FILL IN: test_final_notice_on_conflict — neutral notice once, after waiter resolution; conflict_message override (AC11, AC32)
# FILL IN: test_no_final_notice_without_notify_channel — no channel/recipient ⇒ nothing sent
```

### FILL IN checklist
- [ ] `_build_user_decision_message` tier override lookup — bounded by spec §7
- [ ] `hitl.tier.decided` payload — bounded by AC2 and the Implementation Notes
- [ ] six tests above — bounded by spec §4 rows and AC2, AC11, AC32

---

## Acceptance Criteria

- [ ] AC2: literal True/False emit `approved`/`rejected` with respondent and value; conflicts / non-boolean / non-APPROVAL emit neither
- [ ] AC11: one final notice per winning APPROVAL result, scheduled after the waiter is unblocked or rehydration published
- [ ] AC32: conflict dicts survive unchanged and produce the neutral notice
- [ ] AC10: the manager-wide subscriber receives the new `hitl.tier.decided` additively; legacy names unchanged
- [ ] `ruff check` clean on all touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`
- `pytest packages/ai-parrot/tests/human/test_requester_confirmation.py -q`
- `pytest packages/ai-parrot/tests/test_human_manager.py -q`
- `pytest packages/ai-parrot/tests/human/test_user_notifications.py -q`

---

## Test Specification

See the Tests block and FILL IN checklist above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§2 Overview "When an APPROVAL interaction completes", §3 Module 3, §7 Patterns) and check `Depends-on`.
3. Re-grep every anchor (earlier manager tasks shifted line numbers); fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5927 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task.
Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra (2 attempts) · Attempts: 1 · Duration: 949s · Tokens: n/a
Review: coder-review:2284f71d4900f99633eb577c

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 165 passed, 0 failed, 1 skipped;
the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
