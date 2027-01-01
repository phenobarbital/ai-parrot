# TASK-7018: Pick a free attempt number for every new native preparation

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-7017
**Assigned-to**: unassigned
**Discovered-from**: `issue:60fd9709fa73`

## Context

Seen on FEAT-1104 TASK-6979 and on execution 84a676aa: a native attempt ended `empty_delivery`;
`coder_cleanup` removed the sub-worktree but kept the zero-commit branch `…--TASK-NNNN-a1-<execution>`. The
next `coder_prepare_native` in the same execution failed with `internal_error` "git worktree add failed for
worker 'TASK-NNNN.a1…'": the attempt number was not advanced. Only a new execution unblocked the task.

Cause (verified on `dev`): `SddCoderEngine._reserve_native_attempt` asks `_free_attempt` for a free number
only when a reviewed seed or a released recovery snapshot exists. A plain new preparation always uses the
number its caller passed (`1` from `prepare_native`), even when a kept branch or directory holds it.
Spec Module 9.

## Scope

**Ladder**: R6 · reuses `_free_attempt` (`engine.py:3536`) · est. 6 LOC

- `_reserve_native_attempt` calls `_free_attempt` whenever the call creates a **new** reservation and is not
  a repair, and when a reused reservation's sub-worktree directory is gone.

**NOT in scope**: `_free_attempt`, `_taken_attempt_numbers`, `cleanup`, `coder_retry_native`'s
`attempt_not_found` answer, MCP attempts (`_run_task` already uses `_free_attempt`).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | attempt-number selection in `_reserve_native_attempt` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py` | MODIFY | regression test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new import. `engine.py` already imports `asyncio` and `os`. The test file already imports `uuid`, `pytest`,
`SddCoderEngine`, `RosterConfig`, `RosterSeat`, `fake_builder_factory`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3536` — `async def _free_attempt(self, ctx: _FeatureCtx, task_id: str, requested: int, execution_id: Optional[str]) -> int:` returns `requested` when its branch and directory are both free, else the first number above every used one (up to `_MAX_ATTEMPT_NUMBER = 20`).
- `engine.py:3802` — `async def _reserve_native_attempt(self, ctx, task: PlannedTask, seat: RosterSeat, *, model: str, assessment_id: str, execution_id: Optional[str], pool: Optional[ExecutionPool], attempt: int, repair_from: Optional[str] = None) -> NativePrep:`. Inside `async with lock:` it currently reads:
  ```python
  if seed or (
      not repair_from
      and any(
          rec.get("state") == "released"
          ...
          for rec in (await self._recovery.inventory()).values()
      )
  ):
      attempt = await self._free_attempt(ctx, task.task_id, attempt, execution_id)
  reused_reservation = False
  if pool is not None:
      assert execution_id is not None
      reservation_key = (execution_id, task.task_id)
      existing_uid = self._native_reservations.get(reservation_key)
      ...
  if reused_reservation:
      attempt = next(
          (number for uid, _, _, number in self._branch_attempts.values() if uid == attempt_uid), attempt
      )
  ```
- `self._native_reservations: Dict[Tuple[str, str], str]` — key `(execution_id, task_id)` → attempt uid of a live native reservation.
- `self._path_for(ctx, task_id, attempt, execution_id) -> str` and `self._branch_for(ctx, task_id, attempt, execution_id) -> str` — names of attempt *n*.
- `async def prepare_native(self, feature, worktree, task_id, execution_id=None) -> NativePrep:` (line 3693) passes `attempt=1` (or `2` with `repair_from` after a red task-tier gate).
- `NativePrep` (`models.py:662`): `branch`, `worktree_path`, `attempt_uid`, `model`.
- `async def cleanup(self, feature: str, worktree: str, keep_conflicted: bool = True, execution_id: Optional[str] = None) -> CleanupReport:` (line 6271).
- Model test: `test_engine_retry_native.py` lines 160-180 (begin → plan → `prepare_native` → `merge` → second `prepare_native`).

### Does NOT Exist

- `_reserve_native_attempt(..., force_new=)` — no new argument.
- `self._native_attempt_numbers` — there is no per-task counter; `_free_attempt` derives the number from live branches and directories.
- Reusing the kept empty branch — the fix advances the number; it never deletes or reuses a branch.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reserve_native_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._free_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# anchor: `                attempt = await self._free_attempt(ctx, task.task_id, attempt, execution_id)`
# (verified: engine.py:3835, occurrences: 1 — re-check with grep -c; it is the call inside _reserve_native_attempt)

# 1. Directly BEFORE the `if seed or (` statement that guards the anchor, add:
            holds_reservation = (
                pool is not None and self._native_reservations.get((execution_id or "", task.task_id)) is not None
            )
# 2. Change the condition so a new, non-repair reservation always asks for a free number. Put the cheap test
#    first and keep the existing two alternatives unchanged:
            if (not repair_from and not holds_reservation) or seed or (
                not repair_from
                and any(...)   # existing generator, unchanged
            ):
                attempt = await self._free_attempt(ctx, task.task_id, attempt, execution_id)

# 3. In the later block `if reused_reservation:` (it restores the attempt number of the live reservation),
#    add after the `attempt = next(...)` statement, inside that `if`:
                if not repair_from and not await asyncio.to_thread(
                    os.path.isdir, self._path_for(ctx, task.task_id, attempt, execution_id)
                ):
                    # The reservation outlived its sub-worktree (removed by cleanup): the kept branch still holds
                    # this number, so a new sub-worktree needs the next free one.
                    attempt = await self._free_attempt(ctx, task.task_id, attempt, execution_id)
```

**Why**: `_free_attempt` returns the requested number when it is free, so a first preparation and a duplicate
call for a live attempt behave exactly as before. A repair keeps its explicit number because it forks from
the red branch of the previous attempt.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py`

```python
async def test_prepare_native_after_empty_delivery(git_sandbox_feature, noop_probe):
    """FEAT-1107 AC13: an empty native attempt must not block the next native preparation."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="n1", kind="native", model="sonnet")])
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=fake_builder_factory({})
    )
    execution_id = str(uuid.uuid4())
    await engine.begin_execution("demo", str(worktree), execution_id)
    await engine.plan("demo", str(worktree), execution_id=execution_id)

    first = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    empty = await engine.merge("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    assert "empty_delivery" in empty.diagnostics

    second = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    assert second.branch != first.branch

    await engine.merge("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    await engine.cleanup("demo", str(worktree), execution_id=execution_id)
    third = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    assert third.branch not in {first.branch, second.branch}
```

### Steps (in order)

1. Write the test first and run it: it must fail on the second or third `prepare_native` with
   "git worktree add failed" (that is the reported defect).
2. Apply the three edits; run the Validation Commands.

### FILL IN checklist

- [ ] If step 1 fails for a **different** reason before any source change (for example `task_not_in_plan`,
  `recovery_review_required` or `seat_busy`), add the minimal extra call the engine asks for in its message
  (for example `await engine.plan(...)` again) and keep the branch assertions — bounded by AC13. If no such
  call makes the flow reach the worktree creation, stop and describe the blocker in the Completion Note.
- [ ] Do not assert attempt numbers literally; assert only that the branches differ.

## Acceptance Criteria

Covers: AC13

- [ ] A second `prepare_native` after an empty native delivery in the same execution returns a different branch, with and without an intervening `cleanup`.
- [ ] A duplicate `prepare_native` for a live attempt still returns the same sub-worktree (existing tests pass).
- [ ] `ruff check` is clean on `engine.py`.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_prepare_native_after_empty_delivery` | `test_engine_retry_native.py` | distinct branches across three preparations |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the two listed files.

## Completion Note

*(filled at close)*
