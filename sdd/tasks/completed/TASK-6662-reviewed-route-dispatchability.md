# TASK-6662: One dispatchability rule for reviewed routes (pool admissibility, retry ladder, one pending filter)

**Feature**: FEAT-1055 — sdd-coder engine fixes 7 (one dispatchability rule for reviewed recovery decisions)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-7.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:27ef2448bf0c`
**Discovered-from**: `issue:d1cfabe8459b`
**Discovered-from**: `issue:93317a35e1f8`

---

## Context

Spec §1 A, C, D and §2 M1. `_reviewed_route_labels` (engine.py:4816) is already the one route rule used when a reviewed
`repair` / `redispatch` is recorded (`_resolve_owned`) and when it is dispatched (`_reviewed_seat`), but:
- it filters `pool.seats` without asking whether the pool can admit a seat, so a `repair` whose seat was suspended
  earlier is accepted and then fails with `seat_busy` on every dispatch (`issue:27ef2448bf0c`, remainder; proof `test_p3`);
- it calls `_eligible_retry_labels_for_id` without `failed_seat`, so under a cheap policy a reviewed redispatch from a
  cheap seat is refused (cheap only) or jumps to strong (cheap + strong), skipping the plain rung of the automatic retry
  ladder (`issue:d1cfabe8459b`, FEAT-1047 shape; proofs `test_p4`, `test_p8`);
- `_require_no_pending_recovery` (engine.py:4545) repeats the filter of `_pending_uids` (engine.py:4541)
  (`issue:93317a35e1f8` item 2; items 1 and 3-6 shipped in `446e16489b` / `32f3cdeede`).

## Scope

**Ladder**: R6 · reuses `ExecutionPool.select_free_seat` per-seat checks (pool.py:596), `_eligible_retry_labels_for_id` `failed_seat` ladder (engine.py:2818), `_reviewed_route_labels` (engine.py:4816), `_pending_uids` (engine.py:4541) · est. 30 LOC

- `pool.py`: add `ExecutionPool.is_dispatchable(seat) -> bool` (sync, lock-free, read-only); `select_free_seat` uses it
  instead of its inline per-seat checks, with unchanged behaviour.
- `engine.py` `_reviewed_route_labels`: every label also satisfies `pool.is_dispatchable(s)`; a `redispatch` of a
  `standard` task whose held seat is in `pool.seats` and is not strong passes that seat as `failed_seat`; docstring updated.
- `engine.py` `_require_no_pending_recovery`: `pending = await self._pending_uids(task_id)`.
- The tests below (test files only; no fixture or conftest change).

**NOT in scope**: returning a recorded handoff to review and cleanup retention (TASK-6663, TASK-6664); any change to
`_eligible_retry_labels_for_id`, `_stage_labels`, `_retry_stage_of` or other tier logic (`issue:929eb6ae03a9`,
`issue:455ae7a3d8ea`, `issue:fcc2dacb12d0` are not this feature's).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | `is_dispatchable`; `select_free_seat` uses it |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `_reviewed_route_labels` dispatchability + ladder; `_require_no_pending_recovery` uses `_pending_uids` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` | MODIFY | `test_is_dispatchable_counts_busy_but_not_suspended_seats` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool_encapsulation.py` | MODIFY | `"is_dispatchable"` in `test_public_api_surface_exists` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | two route-rule tests in `TestComplexityDispatchAdmission` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | `_suspend_seat` helper + `test_reviewed_repair_refused_when_its_seat_is_suspended` |

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `ef39a823bb` (`sdd_coder/` byte-identical to the FEAT-1047 merge
> `dd1f4bafdd`). Use these exact names; VERIFY anything not listed before using it.

### Verified Imports
```python
# engine.py already imports is_strong_seat (roster import block, engine.py:153-162); pool.py defines effective_key (:56).
from parrot.flows.dev_loop.sdd_coder.complexity_models import CheapModelIdentity, ComplexityPolicy, StrongModelIdentity  # :83,103,133
from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey, SuspensionRecord  # :88,110
# test_engine_dispatch.py:16 imports ComplexityPolicy, StrongModelIdentity (add CheapModelIdentity there);
# test_pool.py:13-18 imports ModelKey, SuspensionRecord; it has make_pool (:46), suspension_for (:61), EXEC_A.
```

### Existing Signatures to Use
```python
# pool.py
def effective_key(seat: RosterSeat) -> Optional[ModelKey]  # :56 native -> ("native", model or "haiku"); mcp w/o model -> None
class ExecutionPool:
    feature_id: str; seats: List[RosterSeat]  # properties :207, :232
    async def admit(self, task_id: str, key: ModelKey, *, wait: bool = True) -> str  # :371 (marks the key busy)
    async def suspend(self, record: SuspensionRecord) -> SuspensionReceipt  # :433 (local exclusion for the rest of the execution)
    def is_busy(self, seat: RosterSeat) -> bool  # :542-545
    async def select_free_seat(self, *, kind, tried_seats, eligible_labels=None, wait=False) -> Optional[RosterSeat]  # :547
    # per-seat checks :592-599, then "if key in self._busy_seats:" -> busy_healthy
# engine.py (class SddCoderEngine)
async def _eligible_retry_labels_for_id(self, ctx, task_id, *, execution_id=None, failed_seat=None) -> Optional[Set[str]]  # :2818
    # no cheap_models: ignores failed_seat; cheap_models + failed_seat=None: legacy strong-only; cheap_models +
    # failed_seat: next rung (cheap -> plain -> strong, an empty plain rung skips to strong; strong failed_seat -> set())
async def _pending_uids(self, task_id: str) -> List[str]  # :4541
async def _require_no_pending_recovery(self, task_id: str) -> None  # :4545 ; filter :4551-4553
async def _reviewed_route_labels(self, ctx, task_id, decision, original_seat, pool, execution_id) -> Set[str]  # :4816
    # locals standard (:4833), planned (:4834), original (:4835), native (:4838); allowed (:4841)
async def _reviewed_seat(self, ctx, task, seat, pool, execution_id) -> RosterSeat  # :4852 (route rule at :4866)
# roster.py: def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool  # :316
# tests: test_delivery_recovery.py _CountingBuilder (:59, "leave_then_fail"), _engine (:104; seats a=nova/model-a,
#   b=codex/model-b), EXEC_ID (:601), _read_pages (:604), _decision (:614);
#   test_engine_dispatch.py TestComplexityDispatchAdmission (:922), _escalation_roster (:1333; plain-a nova/qwen, plain-b
#   google-compat/gemini, strong codex/gpt-5.6-sol), test_reviewed_route_labels_match_dispatchable_seats (:1551)
```

### Does NOT Exist
- ~~`ExecutionPool.is_dispatchable`~~ — added here; `is_busy` is not an admissibility check
- ~~a public pool accessor for `_seat_views` / `_local_exclusions`~~ — the engine never reads pool privates
  (`test_pool_encapsulation.py::test_engine_has_no_private_pool_access` greps for `pool._`)
- ~~a new engine helper for the ladder seat~~ — the condition is inline in `_reviewed_route_labels`
- ~~`from tests.flows...` imports between test modules~~ — the root `tests/__init__.py` shadows them; define helpers locally

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool_encapsulation.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#effective_key",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.is_busy",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.suspend",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._pending_uids",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_no_pending_recovery",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#is_strong_seat"
  ]
}
```

## Implementation Notes

- A **busy** seat is dispatchable: `_reviewed_seat` still raises the transient `seat_busy` when the route is non-empty but
  all its seats are busy. Only an empty route is a refusal (`recovery_route_unavailable` at decision time).
- The ladder seat applies only to `decision == "redispatch"`, a `standard` assessment, a held seat found in `pool.seats`
  and that seat not strong. A strong-held redispatch keeps `failed_seat=None` (strong-only minus the held seat); a strong
  `failed_seat` would return `set()`. Restricted (`complex` / `unknown`) tasks are untouched (`standard` is False).
- Without `cheap_models` the helper ignores `failed_seat`: `test_reviewed_route_labels_match_dispatchable_seats` stays
  green unchanged.
- After `pool.suspend(...)` call `engine.plan(...)` again before `run_chunk` (the generation moved);
  `_reviewed_route_labels` / `resolve_recovery` work without a re-plan (scratch proof `test_p3` did exactly this).

## Implementation Blueprint

### Steps (in order)
1. Add `is_dispatchable` after `is_busy`; switch `select_free_seat` to it — *why*: one admissibility predicate, so the
   engine's route rule and the pool's selection cannot disagree again.
2. Change `_reviewed_route_labels` (ladder seat, `is_dispatchable` filter, docstring) — *why*: the decision-time check must
   reject exactly what dispatch rejects (AC2-AC4).
3. Replace the duplicated filter in `_require_no_pending_recovery` — *why*: `issue:93317a35e1f8` item 2 (AC5).
4. Add the tests, confirm the three engine tests fail without steps 1-2, run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def is_busy(self, seat: RosterSeat) -> bool:' pool.py) — :542
# AFTER the whole is_busy method (it ends at :545), insert:
    def is_dispatchable(self, seat: RosterSeat) -> bool:
        """Whether *seat* could be admitted now or once it is free (FEAT-1055).

        True when the seat has a model identity, its seat view exists and is available, not suspended and not
        probe-failed, and its key is in neither the initial nor the local exclusions. A busy seat is dispatchable:
        busy is transient, the other conditions last for the rest of the execution. Sync and lock-free (read-only).
        """
        key = effective_key(seat)
        if key is None:
            return False
        view = self._seat_views.get(key)
        if view is None or not view.available or view.suspended or view.probe_unavailable:
            return False
        return key not in self._initial_exclusions and key not in self._local_exclusions

# occurrences: 1 each (verified: grep -c; pool.py:592 "key = effective_key(seat)", :596 "if view is None or not
# view.available ...", :598 "if key in self._initial_exclusions ...") — in select_free_seat's loop, REPLACE lines
# :592-599 (the key / view / exclusion checks and their three "continue"s) WITH:
                    if not self.is_dispatchable(seat):
                        continue
                    key = effective_key(seat)
# (the "if key in self._busy_seats:" lines after them stay as they are)
```
**Why**: the checks move verbatim, so `select_free_seat` picks the same seat in every case (existing `test_pool.py` /
`test_execution_pool_integration.py` prove it). Add one docstring sentence there: the health checks are `is_dispatchable`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        allowed = await self._eligible_retry_labels_for_id(ctx, task_id, execution_id=execution_id)' engine.py) — :4841
# REPLACE that line WITH:
        policy = self.roster.complexity
        ladder_seat = (
            original
            if decision == "redispatch" and standard and original is not None and not is_strong_seat(original, policy)
            else None
        )
        allowed = await self._eligible_retry_labels_for_id(
            ctx, task_id, execution_id=execution_id, failed_seat=ladder_seat
        )

# occurrences: 1 (verified: grep -c '            and not (native and standard and is_strong_seat(s, self.roster.complexity))' engine.py) — :4849
# AFTER it (still inside the set comprehension), add:
            and pool.is_dispatchable(s)

# FILL IN: _reviewed_route_labels docstring (:4825-4830) gains two sentences -- labels are only seats the pool can admit
#   (a busy seat counts; a suspended, excluded, probe-failed or model-less one does not); a redispatch of a standard task
#   held on a cheap or plain seat targets the next rung of the automatic retry ladder -- bounded by AC2, AC4

# occurrences: 1 (verified: grep -c '            uid for uid, other_task in (await self._recovery.pending_attempts()).items() if other_task == task_id' engine.py) — :4552
# REPLACE the three lines :4551-4553 ("pending = sorted(" ... ")") WITH:
        pending = await self._pending_uids(task_id)
```
**Why**: `_resolve_owned` and `_reviewed_seat` both call `_reviewed_route_labels`, so one change makes the decision-time
refusal and the dispatch route identical. `ladder_seat` reuses the automatic ladder instead of adding tier logic.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)
```python
# imports: "from datetime import datetime, timedelta, timezone" (stdlib block) and, after the coder_feedback import (:29),
# "from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey, SuspensionRecord". Append at the end of the file:
async def _suspend_seat(engine: SddCoderEngine, label: str, task_id: str) -> None:
    """Suspend *label*'s model in EXEC_ID's pool for the rest of the execution (FEAT-1055 tests)."""
    pool = engine._executions[EXEC_ID]  # noqa: SLF001
    seat = next(s for s in pool.seats if s.label == label)
    key = ModelKey(backend=seat.backend, model=seat.model)
    now = datetime.now(timezone.utc)
    record = SuspensionRecord(
        execution_id=EXEC_ID, feature_id=pool.feature_id, task_id=task_id, attempt_uid="s" * 32, source="engine",
        seat_label=label, backend=seat.backend, configured_model=seat.model, blocked_keys=[key],
        reason="dispatch_error", occurred_at=now, expires_at=now + timedelta(hours=1), duration_s=0.0,
        explanation="FEAT-1055 test suspension",
    )
    await pool.suspend(record)


async def test_reviewed_repair_refused_when_its_seat_is_suspended(git_sandbox_feature, noop_probe) -> None:
    """FEAT-1055 AC3: a repair whose only seat is suspended is refused at decision time, before any receipt."""
    # FILL IN: _engine(base_path, _CountingBuilder({"nova": "leave_then_fail"}), noop_probe); begin_execution(EXEC_ID);
    #   run_chunk TASK-0001 + wait -> recovery_state "captured"; seat = task.attempts[-1].seat_label;
    #   await _suspend_seat(engine, seat, task.task_id); items, last = await _read_pages(...);
    #   _decision(items, last, "req-susp-000001", {"pkg/t1.py"}).model_copy(update={"decision": "repair"}) ->
    #   resolve_recovery raises CoderFailure "recovery_route_unavailable"; no decision.json under
    #   engine._recovery._attempt_dir(task.attempt_uid) -- bounded by AC3 (proof test_p3 shows today's acceptance)
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        assert await labels("redispatch", "plain-a") == {"strong"}' test_engine_dispatch.py) — :1577
# AFTER it (end of test_reviewed_route_labels_match_dispatchable_seats), add to TestComplexityDispatchAdmission:
    async def test_reviewed_route_labels_skip_undispatchable_seats(self, git_sandbox_feature, noop_probe):
        """FEAT-1055: a suspended seat never counts for a reviewed route; a busy one does."""
        # FILL IN: engine/ctx/pool/labels() as in test_reviewed_route_labels_match_dispatchable_seats (no native seat).
        #   labels("redispatch", "plain-a") == {"strong"}; await pool.admit("TASK-9", ModelKey(backend="codex",
        #   model="gpt-5.6-sol")) -> still {"strong"} (busy counts); suspend plain-a (SuspensionRecord as in
        #   test_delivery_recovery._suspend_seat, execution_id=exec_id) -> labels("repair", "plain-a") == set();
        #   suspend strong -> labels("redispatch", "plain-b") == set() -- bounded by AC2, AC3

    async def test_reviewed_redispatch_follows_the_retry_ladder(self, git_sandbox_feature, noop_probe):
        """FEAT-1055 AC4: a reviewed redispatch held on a cheap or plain seat targets the ladder's next rung."""
        # FILL IN: seats plain-a (nova/qwen), cheap (codex/cheap-model), strong (google-compat/gpt-5.6-sol);
        #   cheap=(CheapModelIdentity(canonical_model="cheap", backend="codex", model="cheap-model"),),
        #   strong=(StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="google-compat", model="gpt-5.6-sol"),).
        #   cheap only: labels("redispatch", "cheap") == {"plain-a", "strong"} (no strong identity: both plain);
        #   cheap + strong: "cheap" -> {"plain-a"}, "plain-a" -> {"strong"}, "strong" -> set();
        #   strong only (no cheap): "plain-a" -> {"strong"} (unchanged) -- bounded by AC4; dev gives set() / {"strong"}
        #   for the cheap-held cases (proof test_p8)
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` (MODIFY)
```python
# append at the end of the file:
async def test_is_dispatchable_counts_busy_but_not_suspended_seats(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """FEAT-1055: busy is still dispatchable; suspended or model-less is not."""
    # FILL IN: pool = make_pool(EXEC_A, ...); qwen seat; is_dispatchable True; await pool.admit("TASK-1",
    #   ModelKey(backend="nova", model="qwen3")) -> still True; stub mock_suspension_store.record.return_value as in
    #   test_suspend_first_failure, await pool.suspend(suspension_for(EXEC_A, key)) -> False;
    #   RosterSeat(label="nomodel", kind="mcp", backend="nova", model="") -> False -- bounded by AC1
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool_encapsulation.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        "mark_recovery_required",' test_pool_encapsulation.py) — :36 ; AFTER it:
        "is_dispatchable",
```

### FILL IN checklist
- [ ] `_reviewed_route_labels` docstring — AC2, AC4
- [ ] `test_reviewed_repair_refused_when_its_seat_is_suspended` — AC3
- [ ] `test_reviewed_route_labels_skip_undispatchable_seats` — AC2, AC3
- [ ] `test_reviewed_redispatch_follows_the_retry_ladder` — AC4
- [ ] `test_is_dispatchable_counts_busy_but_not_suspended_seats` — AC1

## Acceptance Criteria

- [ ] AC1 (spec AC1) `ExecutionPool.is_dispatchable` exists, ignores busy state; `select_free_seat` uses it, behaviour unchanged.
- [ ] AC2 (spec AC2) `_reviewed_route_labels` returns only seats for which `pool.is_dispatchable` is True.
- [ ] AC3 (spec AC3) `resolve_recovery` refuses a `repair` / `redispatch` whose seats are all undispatchable with
      `recovery_route_unavailable` and writes no `decision.json`; a busy seat is never a refusal.
- [ ] AC4 (spec AC4) a reviewed redispatch of a standard task held on a cheap or plain seat targets the ladder rung from
      that seat; without `cheap_models` the labels are unchanged.
- [ ] AC5 (spec AC5) `_require_no_pending_recovery` uses `_pending_uids`; its message and `attempt_uids` are unchanged.
- [ ] AC6 the three engine tests fail without the source change; every Validation Command passes; `ruff check` and
      `black --check` are clean on the changed files; engine.py gains no `pool._` access.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool_encapsulation.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py -q`

## Test Specification

```python
# test_pool.py
async def test_is_dispatchable_counts_busy_but_not_suspended_seats(mock_suspension_store, sample_roster, sample_seats): ...
# test_pool_encapsulation.py: test_public_api_surface_exists gains "is_dispatchable"
# test_engine_dispatch.py (class TestComplexityDispatchAdmission)
async def test_reviewed_route_labels_skip_undispatchable_seats(self, git_sandbox_feature, noop_probe): ...
async def test_reviewed_redispatch_follows_the_retry_ladder(self, git_sandbox_feature, noop_probe): ...
# test_delivery_recovery.py (_suspend_seat is reused by TASK-6664)
async def test_reviewed_repair_refused_when_its_seat_is_suspended(git_sandbox_feature, noop_probe): ...
```

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-fixes-7 --feature-id FEAT-1055`)
2. **Read the spec** at the path listed above for full context (§2 is the design, §7 the constraints)
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/sdd-coder-engine-fixes-7.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6662 sdd-coder-engine-fixes-7 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

## Completion Note


- Task: TASK-6662
- Feature: sdd-coder-engine-fixes-7
- Implementation SHA: 8ae13990e53eca7761e220128afee662eaab9165
- Closed at (UTC): 2026-12-19T19:08:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 291s · Tokens: 3656310 in / 13565 out |
