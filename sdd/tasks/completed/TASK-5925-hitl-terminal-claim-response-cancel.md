# TASK-5925: Atomic terminal claim — `_persist_result` NX, response, cancellation and no-applicable-tier paths

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5924
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 part 2 and §7 "Atomic terminal transition contract" (review finding `issue:a1cbd7fd8160`, closed by
spec 0.2). Today `_persist_result` overwrites with SETEX, so a second respondent (FIRST_RESPONSE with two targets) or
a cancel racing a response can produce a second terminal outcome on another worker. The result key itself becomes the
atomic claim (`SET NX EX 86400`); only the first writer may resolve waiters, publish rehydration and emit terminal
events. This task converts `_persist_result` and the three entry paths that callers hit directly: `receive_response`,
`cancel_pending` and `_terminate_no_applicable_tier`. TASK-5926 converts the timeout/escalation writers.

---

## Scope

**Ladder**: R7 (Module 3, part 2 of 5) · reuses `_persist_result` (verified: `manager.py:226`), `get_result` (verified: `manager.py:563`) · est. ~60 LOC

- `_persist_result(result) -> bool`: `redis.set(key, json, nx=True, ex=86400)`, normalised to `bool`; Redis errors propagate.
- Add a private `_reconcile_local_waiter(interaction_id)` helper: load the stored winner, resolve a still-pending local
  future with it, pop/cancel the local timeout task **unless it is `asyncio.current_task()`**; no publish, no events, no notice.
- `receive_response`: early existing-result check (reconcile, then return) right after the interaction loads; claim the
  result after consensus; only the winner cancels the timer and resolves the future / triggers rehydration.
- `cancel_pending`: return `False` for unknown / already-terminal / losing attempts (reconcile when a stored winner exists);
  the winner resolves the waiter or rehydrates, emits `hitl.interaction.cancelled` with
  `HitlTierEvent(kind="cancelled", action_metadata={"reason": reason})`, returns `True`.
- `_terminate_no_applicable_tier`: claim first; the winner emits `hitl.chain.exhausted` (moved below the claim) and returns
  its result; a loser returns the stored winner.
- Fix existing tests whose Redis mock breaks under the new contract (listed in Implementation Notes).
- Add the isolated real-Redis fixture and the first cross-manager race test.

**NOT in scope**: `_handle_timeout`, `_finish_with_timeout`, NOTIFY hand-off, legacy `_escalate` (TASK-5926);
`hitl.tier.decided` and requester notices (TASK-5927); manual advance emission (TASK-5928).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | NX claim, reconcile helper, three guarded paths, cancelled emission |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | claim/late-response/cancel/reconcile tests; key-aware Redis mocks |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | `test_callback_fires_cancelled` |
| `packages/ai-parrot/tests/human/test_requester_confirmation.py` | CREATE | `test_concurrent_terminal_claims` (response/response, response/cancel) |
| `packages/ai-parrot/tests/human/conftest.py` | MODIFY | `isolated_redis` fixture (real Redis db 15, skip if unreachable) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import redis.asyncio as aioredis          # used lazily in manager._get_redis (manager.py:142); declared dependency
from parrot.human.events import HitlTierEvent              # TASK-5920
from parrot.human.manager import HumanInteractionManager    # verified: manager.py:51
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/manager.py
async def _get_redis(self)                                          # line 136 — decode_responses=True client
async def _persist_result(self, result: InteractionResult) -> None:  # line 226 — CURRENT: redis.setex(key, 86400, json)
async def _terminate_no_applicable_tier(self, interaction) -> InteractionResult   # line 283; _emit exhausted at 306 BEFORE the write at 318
async def get_result(self, interaction_id: str) -> Optional[InteractionResult]    # line 563 — GET hitl:result:{id}
async def receive_response(self, response: HumanResponse) -> None    # line 632
    interaction = await self._load_interaction(response.interaction_id)   # line 640; `if interaction is None: ... return` at 641-646
    # Escalate-sentinel interception at 648; validation 667; reject-intent 679; accumulate at 696 ("# Accumulate: ...")
    await self._persist_result(result)                              # line 728
    # Cancel timeout task in both modes — suspend/resume also schedules one.   # line 730 (anchor)
async def cancel_pending(self, interaction_id: str, reason: str = "user_cancelled") -> bool   # line 747
    # hot-wait path resolves the future BEFORE persisting (line 783-784) — must change to claim-first
async def _trigger_rehydration(self, interaction, result) -> None   # line 1467 — publishes "hitl:completed"
self._pending_futures: Dict[str, asyncio.Future]                    # line 84
self._timeout_tasks: Dict[str, asyncio.Task]                        # line 85
# TASK-5924 adds: _emit(..., interaction=), _tier_name(interaction, level), _callback_tasks
```

### Does NOT Exist
- ~~a terminal-result guard in `receive_response`~~ — per-respondent dedup (line 700) does not stop a second respondent
- ~~a separate lock/claim key~~ — forbidden by spec §7: the result key itself is the claim
- ~~`fakeredis`~~ — not installed; the race test uses the real local Redis on db 15 and skips when unreachable
- ~~`InteractionResult` with `extra="forbid"`~~ — it ignores extra keys, so an interaction JSON returned for a result key
  parses as a bogus result (status `pending`); mocks MUST be key-aware

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_human_manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tier_callbacks.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_requester_confirmation.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/human/conftest.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._persist_result",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.cancel_pending",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._terminate_no_applicable_tier",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.get_result",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._trigger_rehydration"
  ]
}
```

---

## Implementation Notes

### Ordering (spec §7, binding)
`receive_response`: load → **early check** (existing result ⇒ reconcile local waiter, return — before the escalate
sentinel and before accumulating) → validate/accumulate/evaluate as today → build result → **claim** → loser:
reconcile, return → winner: cancel timer, resolve future or rehydrate. (TASK-5927 adds decision events + notice after
this point.) `cancel_pending`: load interaction; existing result ⇒ reconcile, `False`; no interaction and no pending
future ⇒ `False`; claim; loser ⇒ reconcile, `False`; winner ⇒ cancel timer, resolve future (or rehydrate when there is
no local future and the interaction is known), emit cancelled, `True`.

### Storage failures
A Redis error in `_persist_result` propagates — never resolve a waiter with an unpersisted result. When a claim fails
and no winner can be loaded, log an error (storage inconsistency) and invent nothing: the reconcile helper returns
`None` and leaves the future pending; `_terminate_no_applicable_tier` raises `RuntimeError`.

### Existing tests that MUST be adjusted (same task — do not work around them)
- `tests/test_human_manager.py` — mocks that return the interaction JSON for **every** key now look like a stored result
  to the early check: line 233 (`request_human_input` + simulated response) and the `TestRejectDetectorIntegration`
  (line 1025) / `TestEscalateButtonInterception` (line 1119) classes (lines 1042-1218). Make them key-aware, e.g.
  `AsyncMock(side_effect=lambda key: payload if key.startswith("hitl:interaction:") else None)`.
- `tests/test_human_manager.py` line 387-390 (`test_no_applicable_tier_terminates_without_dispatch`): the in-memory store is
  fed through `setex`; also back `redis.set` with NX semantics (`set(key, val, nx=True, ex=...)`).
- Other `AsyncMock()` Redis clients return a truthy mock from `set(...)` (claim wins) — leave them.

### Race test (spec §4 Integration)
Two `HumanInteractionManager(redis_url=<isolated db 15 url>)` instances; persist the interaction once; gate both
contenders' `_persist_result` with `asyncio.Barrier(2)` so they reach the claim together; assert exactly one terminal
outcome stored, and only the winner resolves/publishes/emits. Unique interaction ids; the fixture deletes only the
`hitl:*:{id}` keys it tracked — never `FLUSHDB`. If Redis is unreachable the test skips; then record in the Completion
Note that AC31's cross-worker evidence is missing (spec §4) — do not report it as passed.

---

## Implementation Blueprint

### Steps (in order)
1. Replace `_persist_result` — *why*: the claim every other step branches on.
2. Add `_reconcile_local_waiter` right after it — *why*: shared by every losing / early-exit path.
3. Guard `receive_response` (early check + claim) — *why*: AC30, AC31, `test_late_response_has_no_terminal_effects`.
4. Rewrite `cancel_pending` claim-first with the cancelled emission — *why*: AC3, `test_cancel_already_completed_or_unknown`.
5. Reorder `_terminate_no_applicable_tier` — *why*: spec §7 "Move the no-applicable-tier exhausted emission after its claim".
6. Adjust the existing tests, add the fixture and the new tests — *why*: AC30/AC31 evidence.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)
```python
# REPLACE `_persist_result` (verified: manager.py:226, occurrences: 1) with:
    async def _persist_result(self, result: InteractionResult) -> bool:
        """Atomically create ``hitl:result:{interaction_id}`` using Redis SET NX EX 86400.

        Return True only for the first successful writer; False when a result already exists.
        Never overwrite or refresh an existing result. Redis errors propagate, so callers do
        not resolve a new outcome or schedule terminal effects without a successful claim.
        """
        redis = await self._get_redis()
        key = f"hitl:result:{result.interaction_id}"
        written = await redis.set(key, result.model_dump_json(), nx=True, ex=86400)
        return bool(written)

    async def _reconcile_local_waiter(self, interaction_id: str) -> Optional[InteractionResult]:
        """Adopt the stored terminal winner for a local waiter; no publish, event or notice.

        Resolves a still-pending local future with the stored result and drops its local
        timeout task (never cancelling the task that is running this code).
        """
        stored = await self.get_result(interaction_id)
        if stored is None:
            self.logger.error("HITL %s: terminal claim lost but no stored result (storage inconsistency)",
                              interaction_id)
            return None
        # FILL IN: pop self._timeout_tasks[interaction_id]; cancel it only if not done and not asyncio.current_task();
        #   pop self._pending_futures[interaction_id] and set_result(stored) when not done — bounded by spec §7
        return stored

# receive_response — AFTER the `if interaction is None: ... return` block (manager.py:641-646), BEFORE the sentinel check:
        if await self.get_result(interaction.interaction_id) is not None:
            await self._reconcile_local_waiter(interaction.interaction_id)
            return

# receive_response — REPLACE `        await self._persist_result(result)` (manager.py:728; this exact 8-space line occurs
#   more than once — FILL IN: disambiguate by the preceding `consolidated_value=consolidated,\n        )` lines) with:
        if not await self._persist_result(result):
            await self._reconcile_local_waiter(interaction.interaction_id)
            return

# cancel_pending (verified: manager.py:747) — REPLACE the body after the docstring:
        interaction = await self._load_interaction(interaction_id)
        if await self.get_result(interaction_id) is not None:
            await self._reconcile_local_waiter(interaction_id)
            return False
        if interaction is None and interaction_id not in self._pending_futures:
            return False
        result = InteractionResult(interaction_id=interaction_id, status=InteractionStatus.CANCELLED)
        if not await self._persist_result(result):
            await self._reconcile_local_waiter(interaction_id)
            return False
        # FILL IN: winner path — cancel the timeout task; resolve the pending future, else _trigger_rehydration when
        #   interaction is known; emit "hitl.interaction.cancelled" with HitlTierEvent(kind="cancelled",
        #   interaction_id, policy_id, tier_level=current, tier_name=self._tier_name(...), originator, source_agent,
        #   question, action_metadata={"reason": reason}) and interaction=interaction (omit the kwarg when the
        #   interaction is unknown); keep the two existing info logs; return True — bounded by AC3 and spec §3 M3

# _terminate_no_applicable_tier (verified: manager.py:283) — move the exhausted _emit below a successful claim:
        # FILL IN: build the TIMEOUT result; `if await self._persist_result(result):` emit hitl.chain.exhausted
        #   (interaction=interaction) and return result; else return the stored winner via get_result, raising
        #   RuntimeError when none can be loaded — bounded by spec §7 "returns the stored winner when it loses"
```
**Why this shape**: spec §3 Module 3 `_persist_result` docstring verbatim; the early check placement makes a late
response — or a late Escalate button — inert once any worker has stored an outcome.

### `packages/ai-parrot/tests/human/conftest.py` (MODIFY — append)
```python
@pytest.fixture
async def isolated_redis():
    """Real local Redis db 15 for cross-manager claim races; skips when unreachable.

    Yields an object with ``url`` and ``track(interaction_id)``; teardown deletes only the tracked ``hitl:*:{id}`` keys.
    """
    # FILL IN: redis.asyncio.from_url("redis://localhost:6379/15", decode_responses=True); ping inside try/except ⇒
    #   pytest.skip(...); track ids in a set; on teardown delete hitl:result/interaction/responses/callback:{id}
    #   for each tracked id and close the client — never FLUSHDB (other sessions share the server)
```

### `packages/ai-parrot/tests/human/test_requester_confirmation.py` (CREATE)
```python
"""FEAT-940: requester confirmation and terminal ownership across managers.

TASK-5925 adds the cross-manager race; TASK-5926/5927/5928 append notice and end-to-end tests.
"""
from __future__ import annotations

import asyncio

import pytest

from parrot.human.manager import HumanInteractionManager
from parrot.human.models import (ConsensusMode, HumanInteraction, HumanResponse, InteractionStatus,
                                 InteractionType)


@pytest.mark.asyncio
async def test_concurrent_terminal_claims(isolated_redis) -> None:
    """AC31: response/response and response/cancel contenders on two managers keep exactly one outcome."""
    # FILL IN: two managers on isolated_redis.url; gate both _persist_result calls with asyncio.Barrier(2);
    #   case 1: FIRST_RESPONSE, two targets, both managers receive a different respondent's answer concurrently;
    #   case 2: one receives a response while the other cancels; assert get_result is the single winner,
    #   the loser published nothing (patch _trigger_rehydration) and emitted no terminal event
```

### FILL IN checklist
- [ ] `_reconcile_local_waiter` timer/future handling — bounded by spec §7 (never cancel the current task)
- [ ] `receive_response` second anchor disambiguation — quote 2–3 surrounding lines
- [ ] `cancel_pending` winner path + cancelled emission — bounded by AC3
- [ ] `_terminate_no_applicable_tier` — bounded by spec §7
- [ ] `isolated_redis` fixture and the race test — bounded by spec §4 Integration paragraph
- [ ] new `test_human_manager.py` tests: `test_terminal_result_claim`, `test_late_response_has_no_terminal_effects`,
      `test_cancel_already_completed_or_unknown`, `test_existing_result_reconciles_local_waiter` (response + cancel paths),
      and `test_terminal_paths_respect_claim` for the response / cancel / no-applicable-tier paths (TASK-5926 extends it)
- [ ] `test_tier_callbacks.py::test_callback_fires_cancelled` — `cancelled` with `action_metadata == {"reason": ...}`

---

## Acceptance Criteria

- [ ] AC3: only a winning `cancel_pending` emits `hitl.interaction.cancelled` and returns True
- [ ] AC30 (these paths): NX claim, boolean winner, no overwrite, no terminal effects without a successful claim
- [ ] AC31 (response/response, response/cancel): one outcome; losers reconcile local waiters without republishing
- [ ] All previously passing tests in `test_human_manager.py` still pass after the mock adjustments
- [ ] `ruff check` clean on all touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_human_manager.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`
- `pytest packages/ai-parrot/tests/human/test_requester_confirmation.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_user_notifications.py -q`

---

## Test Specification

See the blocks above and the FILL IN checklist.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 3 behavioural contract, §7 "Atomic terminal transition contract") and check `Depends-on`.
3. Verify the Codebase Contract before writing code (line numbers shift after TASK-5924 — re-grep each anchor).
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`. A local Redis on `localhost:6379` makes the race
   test run instead of skip — report which happened.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5925 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task.
Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 542s · Tokens: n/a
Review: coder-review:5cb82ac94ecae6c6c2b60d41

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 150 passed, 0 failed, 1 skipped;
the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
