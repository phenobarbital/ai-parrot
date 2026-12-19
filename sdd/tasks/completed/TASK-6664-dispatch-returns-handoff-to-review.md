# TASK-6664: Return an undispatchable reviewed handoff to review at dispatch; keep its source in cleanup

**Feature**: FEAT-1055 — sdd-coder engine fixes 7 (one dispatchability rule for reviewed recovery decisions)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-7.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6662, TASK-6663
**Assigned-to**: unassigned
**Discovered-from**: `issue:b3136d2e63e1`
**Discovered-from**: `issue:27ef2448bf0c`

---

## Context

Spec §1 A, B and §2 M3. After TASK-6662 a recorded `repair` / `redispatch` whose seats became undispatchable after the
decision (a suspension later in the execution, a seat gone after a restart) gets an empty route in `_reviewed_seat`
(engine.py:4852), which today still calls `select_free_seat` and raises `seat_busy` forever (engine.py:4873). The
recorded decision cannot be changed (`recovery_conflict`), so the task and its dependents stay blocked
(`issue:b3136d2e63e1`, `issue:27ef2448bf0c`). On top of that, the first `coder_cleanup` after the transfer removes the
released source branch and purges its snapshot (engine.py:4968), and the sdd-worker cleans up after every chunk.

This task uses TASK-6663's `RecoveryStore.return_to_review` at dispatch and `unspent_handoff_branches` in cleanup.

## Scope

**Ladder**: R6 · reuses `_reviewed_seat` (engine.py:4852), `_require_cleanup_clear` (engine.py:4006), `begin_execution` meta mapping (engine.py:880) · est. 45 LOC

- `_recovery_meta_from_hold(uid, rec, execution_id, worktree) -> Optional[Dict[str, str]]` (staticmethod): the mapping
  `begin_execution` builds at engine.py:879-888, extracted; `begin_execution` uses it.
- `_return_handoff_to_review(ctx, task_id, execution_id, seed, cause) -> typing.NoReturn`: returns the handoff to review
  and always raises (`recovery_review_required`, or `recovery_route_unavailable` when the store refuses).
- `_reviewed_seat`: when `_reviewed_route_labels` returns an empty set, call it instead of selecting. A non-empty route
  whose seats are all busy still raises `seat_busy`.
- `_require_cleanup_clear`: also return `await asyncio.to_thread(self._recovery.unspent_handoff_branches, inventory)`.
- Engine-level tests in `test_delivery_recovery.py`.

**NOT in scope**: changing `resolve_recovery` / `_resolve_owned` (decision time never returns anything to review);
`adopt` / `salvage` / `reuse` seeds; worker guidance (messages name the tools); `_reviewed_seed`'s
`recovery_scope_mismatch` dead end (spec Non-Goals, to be filed separately).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `_recovery_meta_from_hold`, `_return_handoff_to_review`, `_reviewed_seat`, `_require_cleanup_clear`, `begin_execution` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | three engine-level tests |

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `ef39a823bb`. TASK-6662 and TASK-6663 add the symbols marked (new).

### Verified Imports
```python
import typing  # engine.py:24 -- annotate "-> typing.NoReturn"; no new import
from parrot.flows.dev_loop.sdd_coder.recovery import RecoveryCaptureError, RecoveryReviewError, RecoveryStore  # engine.py:118
```

### Existing Signatures to Use
```python
# engine.py
class CoderFailure(Exception):  # :201  __init__(self, code: str, message: str, **details: Any)
class SddCoderEngine:
    self._recovery: RecoveryStore; self._recovery_meta: Dict[str, Dict[str, str]]; self._executions: Dict[str, ExecutionPool]
    async def begin_execution(self, feature, worktree, execution_id) -> "ExecutionPoolView"  # :866 ; canonical :874 ; mapping :879-888
    async def _require_cleanup_clear(self, execution_id: str, inventory=None) -> Set[str]  # :4006 ; return :4049
    async def _require_no_pending_recovery(self, task_id: str) -> None  # :4545 (raises recovery_review_required with attempt_uid, attempt_uids)
    async def _reviewed_seed(self, ctx, task, execution_id) -> Optional[Dict[str, Any]]  # :4695 (seed keys: uid, seat, decision, brief, transfer)
    async def _reviewed_route_labels(self, ctx, task_id, decision, original_seat, pool, execution_id) -> Set[str]  # :4816 (TASK-6662: dispatchable seats only)
    async def _reviewed_seat(self, ctx, task: PlannedTask, seat, pool, execution_id) -> RosterSeat  # :4852 ; labels :4866 ; select :4869 ; seat_busy :4873
    async def cleanup(self, feature, worktree, keep_conflicted=True, execution_id=None) -> CleanupReport  # :4923 ; _require_cleanup_clear :4946 ; purge :4966-4972
    # callers of _reviewed_seat: prepare_native (:3153), run_chunk (:6858); _require_cleanup_clear is also called by end_execution (:1279, result unused)
# pool.py: ExecutionPool.worktree_path (:212, property)
# recovery.py (new, TASK-6663)
async def return_to_review(self, attempt_uid: str, execution_id: str, *, code: str, cause: str) -> Dict[str, Any]
def unspent_handoff_branches(self, inventory: Dict[str, Dict[str, Any]]) -> Set[str]
# models.py: class CleanupReport(BaseModel): removed: List[str]; kept: List[str]  # :708
# tests: test_delivery_recovery.py _engine (:104), _CountingBuilder (:59; "leave_then_fail", "verify_seed"), EXEC_ID (:601),
#   _read_pages (:604), _decision (:614), test_resolution_replay_and_dispatch (:981, the decide -> run_chunk -> merge flow),
#   _suspend_seat (new, TASK-6662)
```

### Does NOT Exist
- ~~`SddCoderEngine._return_handoff_to_review` / `_recovery_meta_from_hold`~~ — added by this task
- ~~a new `ERROR_CODES` entry~~ — `recovery_review_required` and `recovery_route_unavailable` already exist
- ~~`typing.NoReturn` imported by name~~ — use `typing.NoReturn` through the existing `import typing`
- ~~a re-route to another seat at dispatch~~ — never override the reviewer; only return to review

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#CoderFailure",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.begin_execution",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seed",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_cleanup_clear",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.cleanup"
  ]
}
```

## Implementation Notes

- `_reviewed_seat` runs before admission in both callers, so raising there reserves no seat and creates no worktree.
- Restoring `self._recovery_meta[uid]` matters: `_resolve_owned` popped it after the first decision, and `_recovery_target`
  reads `task_file` from it to classify paths as declared / undeclared for the new report.
- The `recovery_review_required` message must say what to do: name the task, the decision, the held seat, why no seat can
  run it, and "read every page with coder_recovery_report, then record a new decision with coder_resolve_recovery".
- When `return_to_review` refuses (e.g. `recovery_stale`: snapshot purged before this fix shipped), raise
  `recovery_route_unavailable` naming the cause, the store's refusal and the remaining exit: `coder_end_execution`, then a
  new execution.
- Cleanup keeps more: a manager holding an unspent handoff's source stays in `kept` until the handoff is seeded. No existing
  test asserts its removal (the `report.removed` assertions in `test_engine_plan_merge.py` concern native reservations).

## Implementation Blueprint

### Steps (in order)
1. Extract `_recovery_meta_from_hold` and use it in `begin_execution` — *why*: one mapping for adopted and returned holds.
2. Add `_return_handoff_to_review` next to `_reviewed_seat` and call it on an empty route — *why*: AC1, AC2.
3. Extend `_require_cleanup_clear`'s return value — *why*: AC3 (the snapshot must survive until seeded).
4. Add the tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            if uid not in self._recovery_meta and meta.get("task_file"):' engine.py) — :880
# REPLACE the loop body :879-888 ("meta = rec.get(...)" through the closing "}") WITH:
            entry = self._recovery_meta_from_hold(uid, rec, execution_id, canonical)
            if uid not in self._recovery_meta and entry is not None:
                self._recovery_meta[uid] = entry

# new staticmethod, placed right before _reviewed_seat (:4852):
    @staticmethod
    def _recovery_meta_from_hold(
        uid: str, rec: Dict[str, Any], execution_id: str, worktree: str
    ) -> Optional[Dict[str, str]]:
        """The _recovery_meta entry begin_execution builds for an adopted hold; None without a task_file (FEAT-1055)."""
        meta = rec.get("meta") or {}
        if not meta.get("task_file"):
            return None
        return {
            "task_id": str(rec.get("task_id", "")),
            "task_file": meta["task_file"],
            "branch": str(rec.get("branch", "")),
            "path": str(rec.get("path", "")),
            "feature_worktree": meta.get("feature_worktree", worktree),
            "feature_branch": meta.get("feature_branch", ""),
            "execution_id": execution_id,
        }

    async def _return_handoff_to_review(
        self, ctx: _FeatureCtx, task_id: str, execution_id: str, seed: Dict[str, Any], cause: str
    ) -> typing.NoReturn:
        """Send a recorded handoff that can no longer dispatch back to review (FEAT-1055); always raises CoderFailure.

        Raises:
            CoderFailure: recovery_review_required (returned; review it again), or recovery_route_unavailable when the
                store refuses the return (the only exit left is coder_end_execution, then a new execution).
        """
        uid = seed["uid"]
        try:
            record = await self._recovery.return_to_review(
                uid, execution_id, code="recovery_route_unavailable", cause=cause
            )
        except RecoveryReviewError as exc:
            # FILL IN: raise CoderFailure("recovery_route_unavailable", <cause + exc.code/exc.message + "end the execution
            #   with coder_end_execution and start a new one">, attempt_uid=uid) from exc -- bounded by AC2
            ...
        worktree = self._executions[execution_id].worktree_path if execution_id in self._executions else ctx.worktree
        entry = self._recovery_meta_from_hold(uid, record, execution_id, worktree)
        if entry is not None:
            self._recovery_meta[uid] = dict(entry, diagnostic=f"returned to review: {cause}"[:1000])
        # FILL IN: raise CoderFailure("recovery_review_required", <message per Implementation Notes>, attempt_uid=uid,
        #   attempt_uids=[uid]) -- bounded by AC1

# occurrences: 1 (verified: grep -c '        chosen = await pool.select_free_seat(' engine.py) — :4869
# in _reviewed_seat, right after "labels = await self._reviewed_route_labels(...)" (:4866-4868) and BEFORE this line, insert:
        if not labels:
            # FILL IN: cause = f"no dispatchable seat for the reviewed {seed['decision']} of {task.task_id} held on
            #   {seed['seat']} (its route's seats are suspended, excluded, probe-failed or gone)"
            await self._return_handoff_to_review(ctx, task.task_id, execution_id, seed, cause)

# occurrences: 1 (verified: grep -c '        return {str(rec.get("branch", "")) for rec in held.values()} - {""}' engine.py) — :4049
# REPLACE WITH:
        kept = {str(rec.get("branch", "")) for rec in held.values()}
        kept |= await asyncio.to_thread(self._recovery.unspent_handoff_branches, inventory)
        return kept - {""}
# and add one Returns sentence to its docstring: the branches of held attempts and of unspent reviewed handoffs.
```
**Why**: dispatch never re-routes a reviewed decision (that would override the reviewer); it hands the attempt back with
the existing review tools. `execution_id` is never `None` here: `_reviewed_seed` returns no seed without one.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)
```python
# append at the end (reuse _engine, _CountingBuilder, _read_pages, _decision, EXEC_ID and TASK-6662's _suspend_seat):

async def test_undispatchable_recorded_repair_returns_to_review(git_sandbox_feature, noop_probe) -> None:
    """FEAT-1055: hold -> repair recorded and transferred -> its seat suspended -> returned to review -> redispatch merges."""
    # FILL IN: builder = _CountingBuilder({"nova": "leave_then_fail"}); _engine; begin_execution; run_chunk TASK-0001 +
    #   wait -> captured on seat "a"; _read_pages; resolve_recovery(_decision(..., "req-ret-000001", {"pkg/t1.py"})
    #   .model_copy(update={"decision": "repair"})) -> accepted, transfer verified; await _suspend_seat(engine, "a", ...);
    #   await engine.plan(..., execution_id=EXEC_ID); run_chunk raises CoderFailure "recovery_review_required" with
    #   details["attempt_uids"] == [task.attempt_uid]; _read_pages again -> last["revision"] == previous + 1;
    #   resolve_recovery(_decision(..., "req-ret-000002", {"pkg/t1.py"}).model_copy(update={"decision": "redispatch",
    #   "repair_unsuitable": "seat a is suspended"})) -> accepted; builder.behaviour = {"codex": "verify_seed"};
    #   run_chunk + wait -> outcome "merged" on seat "b"; pending_seed(EXEC_ID, ...) is None -- bounded by AC1
    #   (on dev: seat_busy forever, proof test_p3)

async def test_return_falls_back_to_route_unavailable_without_snapshot(git_sandbox_feature, noop_probe) -> None:
    """Same as above, but snapshots/ of the attempt is deleted before dispatch -> recovery_route_unavailable whose
    message names coder_end_execution; the decision is unchanged (no hold.json state change)."""

async def test_cleanup_keeps_the_source_of_an_unspent_handoff(git_sandbox_feature, noop_probe) -> None:
    """After the repair's transfer, engine.cleanup(..., execution_id=EXEC_ID) keeps the source branch (report.kept) and
    the snapshot directory; after the seeded attempt merges, the next cleanup removes it (report.removed) and the snapshot
    is purged (audit.json written). On dev the first cleanup already removes and purges it."""
```

### FILL IN checklist
- [ ] `recovery_route_unavailable` fallback raise — AC2
- [ ] `recovery_review_required` raise and its message — AC1
- [ ] the `cause` text in `_reviewed_seat` — AC1
- [ ] the three tests — AC1-AC3

## Acceptance Criteria

- [ ] AC1 (spec AC10) at dispatch (`coder_run_chunk` and `coder_prepare_native`), a recorded repair/redispatch with an empty
      route returns to review and raises `recovery_review_required` with `attempt_uids == [uid]`; `_recovery_meta` is
      restored; a busy-only route still raises `seat_busy`.
- [ ] AC2 (spec AC11) when the store refuses the return, dispatch raises `recovery_route_unavailable` naming `coder_end_execution`.
- [ ] AC3 (spec AC12) `coder_cleanup` keeps the source of an unspent handoff and purges it only after the handoff is seeded
      and the source removed.
- [ ] AC4 `begin_execution` builds `_recovery_meta` through `_recovery_meta_from_hold` with an unchanged result.
- [ ] AC5 (spec AC13) the three tests exist and the first and third fail on dev; every Validation Command passes;
      `ruff check` and `black --check` are clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py -q`

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
async def test_undispatchable_recorded_repair_returns_to_review(git_sandbox_feature, noop_probe): ...
async def test_return_falls_back_to_route_unavailable_without_snapshot(git_sandbox_feature, noop_probe): ...
async def test_cleanup_keeps_the_source_of_an_unspent_handoff(git_sandbox_feature, noop_probe): ...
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
9. **Close the task** with `parrot sdd task close TASK-6664 sdd-coder-engine-fixes-7 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

## Completion Note


- Task: TASK-6664
- Feature: sdd-coder-engine-fixes-7
- Implementation SHA: 77ff960c303e24ea9453f3f3ac3f6489bae4eba4
- Closed at (UTC): 2026-12-19T19:40:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 1029s · Tokens: 3077423 in / 11902 out |
