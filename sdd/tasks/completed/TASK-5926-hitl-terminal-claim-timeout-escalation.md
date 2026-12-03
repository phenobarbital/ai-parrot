# TASK-5926: Atomic terminal claim — timeout, exhaustion, NOTIFY hand-off and legacy escalation paths

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5925
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 part 3 and §7 "Atomic terminal transition contract". TASK-5925 made `_persist_result` an atomic
first-writer-wins claim and guarded the response/cancel/no-tier paths. Every remaining terminal writer must branch on
that claim before resolving a waiter, publishing rehydration, emitting `exhausted` or scheduling a requester notice:
`_handle_timeout` (CANCEL/DEFAULT and its early check), `_finish_with_timeout`, the chain-exhaustion branch of
`_escalate_to_next_tier`, the non-INTERACT (NOTIFY/TICKET) hand-off, and the legacy `_escalate` (no-target path and
child-to-parent forwarding). A response/timeout race between two workers must leave one outcome.

---

## Scope

**Ladder**: R7 (Module 3, part 3 of 5) · reuses `_finish_with_timeout` (verified: `manager.py:1348`), `_escalate` (verified: `manager.py:1371`) · est. ~50 LOC

- `_handle_timeout`: when a result already exists after the sleep, reconcile the local waiter (TASK-5925 helper — it never
  cancels the running task) instead of returning silently; the CANCEL/DEFAULT branch claims before resolving.
- `_finish_with_timeout(interaction, *, emit_exhausted: bool = False)`: claim; loser reconciles and stops; winner
  resolves/publishes, then emits `hitl.chain.exhausted` when `emit_exhausted`, then schedules the existing timeout notice.
- `_escalate_to_next_tier` "no more tiers" branch: drop its direct exhausted `_emit` and call
  `_finish_with_timeout(interaction, emit_exhausted=True)`; the two other `_finish_with_timeout` calls keep the default.
- NOTIFY/TICKET hand-off: build result → claim → winner resolves/rehydrates → **then** schedules the "notify" notice
  (moved below the claim). The external action still runs before the claim (no exactly-once promise, spec §7).
- Legacy `_escalate`: the no-target terminal path claims first; child-to-parent forwarding persists the forwarded result
  under the **original** interaction id for both BLOCK and SUSPEND and only the winner resolves/publishes.
- Update existing `_persist_result` fakes to return `True`; extend the claim tests; add the response/timeout race.

**NOT in scope**: decision events and the final approved/rejected/no-consensus notice (TASK-5927); the manual
source-tier advance emission (TASK-5928); `_retry` (it writes no result).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | claim-guarded timeout / exhaustion / hand-off / legacy escalation |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | extend `test_terminal_paths_respect_claim` + timeout reconcile; fakes return True |
| `packages/ai-parrot/tests/human/test_requester_confirmation.py` | MODIFY | response/timeout contender in `test_concurrent_terminal_claims` |
| `packages/ai-parrot/tests/human/test_tier_events.py` | MODIFY | `_wire_escalate`'s fake `_persist_result` returns True |
| `packages/ai-parrot/tests/human/test_user_notifications.py` | MODIFY | `_persist_result` mocks return True; notice-after-claim ordering |
| `packages/ai-parrot/tests/human/test_advance_chain_failure.py` | MODIFY | Redis mock adjustments only if the claim ordering requires them |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.human.manager import HumanInteractionManager    # verified: manager.py:51
from parrot.human.events import HitlChainExhaustedEvent      # verified: events.py (last model before __all__)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/manager.py (pre-TASK-5924 line numbers — re-grep)
async def _handle_timeout(self, interaction, channel) -> None        # line 913
        # If a result has already been persisted, nothing to do.      # line 924 (anchor, occurrences: 1)
        # CANCEL or DEFAULT — resolve future if present, else publish event.   # line 951 (anchor, occurrences: 1)
async def _escalate_to_next_tier(self, interaction, channel, cause="timeout", _depth=0) -> None   # line 961
            await self._finish_with_timeout(interaction)             # lines 989, 1000, 1021 — 1021 is the "no more tiers"
                                                                     #   branch, preceded by the exhausted _emit at 1014
            # For non-INTERACT actions (like TICKET, NOTIFY), resume agent immediately   # line 1193 (anchor) — notice
                                                                     #   scheduled at 1198, result persisted at 1219
@staticmethod
def _build_timeout_result(interaction) -> InteractionResult          # line 896
async def _finish_with_timeout(self, interaction: HumanInteraction) -> None:   # line 1348 (anchor)
async def _escalate(self, interaction, channel) -> None              # line 1371 — no-target path persists at 1378;
        # Forward escalated result to the original caller             # line 1422 (anchor); SUSPEND persist at 1428
# TASK-5925 adds: _persist_result(...) -> bool, _reconcile_local_waiter(interaction_id) -> Optional[InteractionResult]
```
Existing test fakes to update: `test_human_manager.py` lines 816 and 853 (`fake_persist_result`), `test_tier_events.py`
line 87 (`_wire_escalate`), `test_user_notifications.py` line 193 (`mgr._persist_result = AsyncMock()`).

### Does NOT Exist
- ~~`emit_exhausted` on `_finish_with_timeout`~~ — added here (keyword-only, default False)
- ~~an exactly-once guarantee for NOTIFY/TICKET actions~~ — spec §7: the action still runs before the claim
- ~~a parent result persisted on the legacy hot-wait forwarding branch~~ — missing today; added here

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_human_manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_requester_confirmation.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tier_events.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_user_notifications.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_advance_chain_failure.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._handle_timeout",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._finish_with_timeout",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._escalate_to_next_tier",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._escalate",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._build_timeout_result",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlChainExhaustedEvent"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Order after a winning claim (spec §7, "Unblock the waiting agent FIRST" comment in `_finish_with_timeout`): resolve the
  future or rehydrate → terminal lifecycle event (`exhausted`) → schedule the requester notice.
- A loser publishes nothing, emits no terminal event, sends no notice and never resolves a future with its own proposed
  result — it adopts the stored winner through `_reconcile_local_waiter`.
- `_handle_timeout` runs *as* the timeout task: reconcile must not cancel `asyncio.current_task()` (TASK-5925 helper
  already guards this — reuse it, do not duplicate).
- Preserve which paths emitted exhaustion before: only the "no more tiers" branch (`emit_exhausted=True`); the
  no-policy-tiers and depth-limit branches did not and still do not.
- Legacy forwarding: keep `original_future.set_result(escalated_result)` (existing public return semantics) but only after
  the forwarded parent result won its claim; a loser resolves `original_future` with the stored winner instead (it was
  popped from `_pending_futures` before the child request, so the reconcile helper cannot reach it).

---

## Implementation Blueprint

### Steps (in order)
1. `_finish_with_timeout` with `emit_exhausted` — *why*: the other edits call it.
2. "No more tiers" branch → `emit_exhausted=True` — *why*: exhausted only from the winner.
3. `_handle_timeout` early-check reconcile + CANCEL/DEFAULT claim — *why*: AC31 response/timeout.
4. NOTIFY/TICKET hand-off claim + notice moved below — *why*: spec §7 hand-off bullet.
5. Legacy `_escalate` both paths — *why*: spec §7 legacy bullet.
6. Tests and fakes — *why*: AC30/AC31 evidence; old fakes returning None would now exercise the losing path.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)
```python
# REPLACE `_finish_with_timeout` (verified: manager.py:1348, occurrences: 1) with:
    async def _finish_with_timeout(self, interaction: HumanInteraction, *,
                                   emit_exhausted: bool = False) -> None:
        """Claim the terminal timeout, resolve/publish, optionally emit the existing exhausted
        event, and schedule the timeout notice. Losing attempts honor spec §7 and emit nothing."""
        result = self._build_timeout_result(interaction)
        if not await self._persist_result(result):
            await self._reconcile_local_waiter(interaction.interaction_id)
            return
        # Unblock the waiting agent FIRST — notification I/O must not delay the caller.
        future = self._pending_futures.pop(interaction.interaction_id, None)
        if future is not None and not future.done():
            future.set_result(result)
        else:
            await self._trigger_rehydration(interaction, result)
        if emit_exhausted:
            await self._emit(
                "hitl.chain.exhausted",
                HitlChainExhaustedEvent(interaction_id=interaction.interaction_id, policy_id=interaction.policy_id),
                interaction=interaction,
            )
        asyncio.create_task(
            self._notify_originator(
                interaction, self._build_user_escalation_message(interaction, None, "exhausted"),
            )
        )

# _escalate_to_next_tier, "no more tiers" branch: delete the hitl.chain.exhausted `await self._emit(...)` and replace
#   the following `await self._finish_with_timeout(interaction)` with
#   `await self._finish_with_timeout(interaction, emit_exhausted=True)`
#   FILL IN: disambiguate — `await self._finish_with_timeout(interaction)` occurs 3 times; the target is the one inside
#   `if not next_tier:` after `"Level %d reached for interaction %s. No more tiers."`

# _handle_timeout — REPLACE the body of `if await self.get_result(interaction.interaction_id) is not None:`
#   (below the comment `# If a result has already been persisted, nothing to do.`, verified: manager.py:924) with:
            await self._reconcile_local_waiter(interaction.interaction_id)
            return
# and in the CANCEL/DEFAULT tail (below `# CANCEL or DEFAULT — resolve future if present, else publish event.`,
#   verified: manager.py:951):
        # FILL IN: claim with _persist_result; loser ⇒ _reconcile_local_waiter and return; winner ⇒ existing
        #   resolve-future-or-rehydrate lines — bounded by spec §7

# NOTIFY/TICKET hand-off (below `# For non-INTERACT actions (like TICKET, NOTIFY), resume agent immediately`,
#   verified: manager.py:1193):
            # FILL IN: move the `asyncio.create_task(self._notify_originator(... "notify" ...))` block below the
            #   result handling; build the COMPLETED/escalated result as today; claim; loser ⇒ reconcile and return;
            #   winner ⇒ resolve future or _trigger_rehydration, THEN schedule the notify notice — bounded by spec §7

# _escalate (verified: manager.py:1371):
        # FILL IN: (a) no-target path: claim before resolving/publishing, loser ⇒ reconcile and return;
        #   (b) after `# Forward escalated result to the original caller` (manager.py:1422): build the parent
        #   InteractionResult under interaction.interaction_id (status/responses/consolidated_value/timed_out from the
        #   child, escalated=True) for BOTH modes; claim it; winner ⇒ original_future.set_result(escalated_result) when
        #   pending, else _trigger_rehydration(interaction, escalated_result); loser ⇒ resolve a pending original_future
        #   with the stored winner (get_result), no publish — bounded by spec §7 legacy bullet
```
**Why this shape**: the `_finish_with_timeout` signature is the spec §3 Module 3 skeleton; centralising the exhausted
emission there is the coordination spec §7 asks for, so a timeout and an exhaustion on two workers emit it once.

### Tests (MODIFY)
```python
# tests/test_human_manager.py — make lines 816 and 853 `async def fake_persist_result(result): persisted.append(result); return True`
# tests/human/test_tier_events.py — same change in `_wire_escalate` (line 87)
# tests/human/test_user_notifications.py — line 193: `mgr._persist_result = AsyncMock(return_value=True)`
# FILL IN: extend test_terminal_paths_respect_claim (test_human_manager.py) with timeout CANCEL/DEFAULT,
#   _finish_with_timeout (winner emits exhausted+notice once; loser nothing), NOTIFY hand-off (notice only after the
#   winning claim), legacy _escalate no-target and forwarding (parent result stored under the original id, BLOCK and SUSPEND)
# FILL IN: test_existing_result_reconciles_local_waiter — timeout path: another manager stored a result; the local BLOCK
#   future resolves with it, the running timeout task is not cancelled, nothing is published or notified
# FILL IN: test_requester_confirmation.py::test_concurrent_terminal_claims — add the response/timeout contender pair
```

### FILL IN checklist
- [ ] "no more tiers" anchor disambiguation (3 occurrences)
- [ ] `_handle_timeout` CANCEL/DEFAULT claim — bounded by spec §7
- [ ] hand-off reorder — bounded by spec §7 ("Move the non-INTERACT terminal hand-off requester notice below ...")
- [ ] legacy `_escalate` both paths — bounded by spec §7 legacy bullet
- [ ] the three test additions above; mark in the Completion Note whether the Redis race ran or skipped

---

## Acceptance Criteria

- [ ] AC30: every terminal writer in `manager.py` branches on the claim before side effects (no unconditional write left —
      `grep -n "setex" manager.py` shows no `hitl:result:` write)
- [ ] AC31: response/timeout contenders keep one outcome; the timeout path reconciles a local waiter without self-cancelling
- [ ] AC11 (interim notices): hand-off and timeout notices keep their content and are scheduled only by the winner
- [ ] AC10: `hitl.chain.exhausted` still reaches the manager-wide subscriber on the same paths as before
- [ ] `ruff check` clean on all touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_human_manager.py -q`
- `pytest packages/ai-parrot/tests/human/test_requester_confirmation.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_user_notifications.py -q`
- `pytest packages/ai-parrot/tests/human/test_advance_chain_failure.py -q`

---

## Test Specification

See the Tests block and FILL IN checklist above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§7 "Atomic terminal transition contract" in full) and check `Depends-on`.
3. Re-grep every anchor (TASK-5924/5925 shifted the line numbers); fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5926 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task.
Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra (2 attempts; one reviewer test fix 2d7b19d716) · Attempts: 1 · Duration: 631s · Tokens: n/a
Review: coder-review:df6d07021bc06c887bcec103

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 159 passed, 0 failed, 1 skipped;
the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.


Feature code review correction: exhausted effects lost to waiter cancellation (test_exhausted_effects_survive_waiter_cancellation); advance_chain waiter reconcile also fixed — fix 3bc29635fe. Feedback: coder-feedback:78c1c42c0b0d927ac30175d0
