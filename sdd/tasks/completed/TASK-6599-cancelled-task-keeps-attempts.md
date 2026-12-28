# TASK-6599: A cancelled task keeps every attempt record

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6598
**Assigned-to**: unassigned
**Discovered-from**: `issue:f7e5ddb6f88b`
**Discovered-from**: `issue:18cc0239f9a7`

---

## Context

Spec §1 E, §2 M6. `_run_task_attempts` keeps its attempt list in a local variable, so a cancel loses it. `run_chunk`'s
`runner()` then rebuilds the `TaskResult` from `self._latest_attempt` alone: a cancelled retry or repair drops the
earlier attempt, and a cancel after a finished dispatch gives `attempts=[]`. TASK-6598 lets `_run_attempt` append its
record to a caller list (`attempts_log`) before any await. This task owns that list and hands it to `runner()`.

---

## Scope

**Ladder**: R6 · reuses `_run_task`'s try/finally (engine.py:5492), `runner()`'s result loop (engine.py:5928), TASK-6598's `attempts_log` registration · est. 50 LOC

- `_run_task` owns `attempts: List[AttemptRecord] = []` and passes it to `_run_task_attempts` as `attempts_log=`.
- `_run_task_attempts` gains keyword `attempts_log: Optional[List[AttemptRecord]] = None` and drops its local list. It
  makes a fresh list only when called without one (three tests do: test_engine_dispatch.py:1136, :1154, :1177).
- Both `_run_attempt` calls (:5530, :5760) pass `attempts_log=attempts`. `_repair_on_same_seat` gains the same keyword
  and passes it to its `_run_attempt` call (:5453).
- The three `attempts.append(rec)` (:5533, :5558, :5770) become `self._log_attempt(attempts, rec)`: replace the last
  entry when it is the same attempt (`attempt_uid`), else append. The existing `attempts[-1] = rec` re-stamps stay.
- `_run_task`: on `CancelledError`, store `list(attempts)` in `self._cancelled_attempts[(job_id, task.task_id)]`; re-raise.
- `runner()`: a `finally` around the gather pops every `(job.job_id, tid)` key; the cancelled `TaskResult` uses that list.
- `__init__`: `self._cancelled_attempts: Dict[Tuple[str, str], List[AttemptRecord]] = {}`.

**NOT in scope**: `_run_attempt`, its settlement and the `attempts_log` registration (TASK-6598); `JobTable._run`
(issue:224eae1fc68d); the `recovery_held` diagnostic (TASK-6594); `no_retry_code` and routing docstrings (TASK-6602).
`run_chunk`'s public signature does not change.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `_cancelled_attempts`, `_log_attempt`, list threading, `runner()` cancel branch |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | one sink helper, three tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (code identical to `fa8b022ce9`). Use these exact names.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
import asyncio  # engine.py (already imported)
from typing import TYPE_CHECKING, Any, AsyncIterator, Callable, Dict, List, Literal, Optional, Set, Tuple  # engine.py:29
from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord, TaskResult  # engine.py:87-104 (already imported)
```

### Existing Signatures to Use
```python
# engine.py
_CANCELLED_ATTEMPT_ERROR = "CancelledError: attempt cancelled during dispatch"  # :198
self._latest_attempt: Dict[str, AttemptRecord] = {}  # :638 (__init__)
async def _repair_on_same_seat(self, ctx, task, seat, *, red, attempt, job_id, execution_id, pool)  # :5433
    -> Tuple[AttemptRecord, Optional[DevelopmentOutput], str, SubWorktreeManager, str, str, Optional[TaskResult]]  # :5444
async def _run_task(self, ctx, task, seat, *, job_id, execution_id=None, pool=None) -> TaskResult  # :5476
    # body: try (:5492) / return _run_task_attempts(...) (:5493) / finally (:5494) / _forget_task_state (:5495)
async def _run_task_attempts(self, ctx, task, seat, *, job_id, execution_id=None, pool=None) -> TaskResult  # :5497
async def run_chunk(self, feature, worktree, task_ids, execution_id=None) -> CoderJob  # :5839 (unchanged)
    async def runner() -> List[TaskResult]  # :5928 ; self._run_task(..., job_id=job.job_id, ...) :5931-5938
# added by TASK-6598 (absent on dev):
async def _run_attempt(..., escalated_from: str = "", attempts_log: Optional[List[AttemptRecord]] = None)  # :4592
# models.py
class AttemptRecord(BaseModel):  # :451 ; attempt :454, seat_label :455, error :462, attempt_uid :469, error_class :485
class TaskResult(BaseModel):  # :604 ; outcome :608, attempts :611, diagnostics :614
# jobs.py
self._tasks: Dict[str, "asyncio.Task[List[TaskResult]]"] = {}  # :24 (a test cancels a whole job through it)
```

### Does NOT Exist
- ~~`SddCoderEngine._cancelled_attempts`~~ — added by this task
- ~~`SddCoderEngine._log_attempt`~~ — added by this task
- ~~`attempts_log` on `_run_task_attempts` / `_repair_on_same_seat`~~ — added by this task
- `_run_attempt(attempts_log=...)` — not on dev; TASK-6598 adds it. Do not start before TASK-6598 is done.
- a `"cancelled"` `TaskOutcome` (models.py:34) — a cancelled task stays `outcome="failed"`
- `self._latest_attempt` as the source of the cancelled `TaskResult` — `runner()` stops reading it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.__init__",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._repair_on_same_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk"
  ]
}
```

---

## Implementation Notes

- The list in `_run_task_attempts` (dev lines). Appends: :5533 (attempt 1), :5558 (same-seat repair), :5770 (retry).
  Re-stamps `attempts[-1] = rec`: :5539, :5553, :5713, :5723, :5738, :5773. Reads: `len(attempts) + 1` :5674, :5764;
  `attempts=attempts` / `{"attempts": attempts}` :5571, :5608, :5620, :5649, :5688, :5814, :5824; diagnostics joins
  :5621, :5815; `attempts[-1]` :5826. Only the three appends change.
- `runner()` today (:5947-5963) reads `self._latest_attempt.get(tid)`. It uses it only when `error_class == "CancelledError"`
  and `job_id == job.job_id` (`attempts=[cancelled]`, `diagnostics=_CANCELLED_ATTEMPT_ERROR`); else `attempts=[]` and
  `diagnostics="CancelledError"`. The normal path of `_run_attempt` never sets `_latest_attempt`.
- Keys: `job_id` is `job.job_id` (passed at :5935); the task key is `task.task_id`, equal to `tid` (`first[tid]`).
- `_run_attempt` returns early, before admission and so before TASK-6598's registration, when the seat has no model key
  (`if key is None:` :4639) and when `pool.admit` raises `ValueError` (:4666). `_log_attempt` appends those records.
- Whole-job cancel: `asyncio.gather` waits for its children before it raises, so every `_run_task` has stored its list when
  `runner()`'s `finally` runs. Never swallow `CancelledError` (spec §7).

---

## Implementation Blueprint

### Steps (in order)
1. Add `_cancelled_attempts` and `_log_attempt` — *why*: the store and the one re-stamp rule.
2. Thread the list through `_run_task_attempts`, both `_run_attempt` calls and `_repair_on_same_seat` — *why*: one list.
3. Store the list on `CancelledError` in `_run_task` — *why*: the list outlives the cancelled coroutine.
4. Pop the keys in `runner()` and build the cancelled `TaskResult` from them — *why*: AC-2, AC-3, AC-4.
5. Add the tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'self._latest_attempt: Dict[str, AttemptRecord] = {}' engine.py) — :638
# AFTER it (TASK-6598 may add _settlements nearby; order does not matter):
        # FEAT-1050 M6: (job_id, task_id) -> every attempt of a task whose _run_task was cancelled.
        # Written by _run_task, popped by run_chunk's runner() once the job's gather settles.
        self._cancelled_attempts: Dict[Tuple[str, str], List[AttemptRecord]] = {}

# occurrences: 1 (verified: grep -cF 'return rec, out, err, manager, branch, path, result' engine.py) — :5474
# AFTER it (end of _repair_on_same_seat), BEFORE "async def _run_task(" (1 occurrence, :5476):
    @staticmethod
    def _log_attempt(attempts: Optional[List[AttemptRecord]], rec: AttemptRecord) -> None:
        """Make *rec* the newest entry of *attempts*: replace a re-stamped attempt, append one never registered."""
        if attempts is None:
            return
        if attempts and attempts[-1].attempt_uid == rec.attempt_uid:
            attempts[-1] = rec
        else:
            attempts.append(rec)

# _repair_on_same_seat — occurrences: 1 (verified: grep -cF ') -> Tuple[AttemptRecord, Optional[DevelopmentOutput],
#   str, SubWorktreeManager, str, str, Optional[TaskResult]]:' engine.py, one line in the file) — :5444 ; BEFORE it:
        attempts_log: Optional[List[AttemptRecord]] = None,
# occurrences: 1 (verified: grep -cF 'verdict=rendered,' engine.py) — :5462 ; AFTER it:
            attempts_log=attempts_log,
# occurrences: 2 (verified: grep -cF 'rec, err = await self._check_delivery(ctx, task, seat, rec, branch=branch, path=path)'
#   engine.py) — :5465 and :5538 ; use :5465 (inside _repair_on_same_seat, under "if not err:" :5464). AFTER it:
            self._log_attempt(attempts_log, rec)

# _run_task_attempts signature — the ") -> TaskResult:" at :5506 (5 occurrences: :3482, :3709, :3912, :5485, :5506),
# directly above the docstring (verified: grep -cF '"""Run up to two attempts, retrying DISPATCH failures on another MCP seat.'
# engine.py -> 1, :5507). BEFORE :5506:
        attempts_log: Optional[List[AttemptRecord]] = None,
# occurrences: 1 (verified: grep -cF 'attempts: List[AttemptRecord] = []' engine.py) — :5524 ; REPLACES it (do this
# before the _run_task edit below, which adds a second line with that text):
        # FEAT-1050 M6: the caller's list; _run_attempt registers each admitted attempt in it.
        attempts: List[AttemptRecord] = attempts_log if attempts_log is not None else []
# occurrences: 3 (verified: grep -cF 'attempts.append(rec)' engine.py) — :5533, :5558, :5770 ; REPLACES each (same indent):
        self._log_attempt(attempts, rec)
# their calls gain the keyword:
#   :5531 (1 occurrence: 'ctx, task, seat, attempt=1, job_id=job_id, execution_id=execution_id, pool=pool')
#         -> add ", attempts_log=attempts"
#   :5556 (1 occurrence: 'ctx, task, seat, red=result, attempt=2, job_id=job_id, execution_id=execution_id, pool=pool')
#         -> add "attempts_log=attempts" (split the arguments over lines; 120 columns)
#   :5768 (1 occurrence: 'escalated_from=seat.label if escalating else "",') -> AFTER it: "attempts_log=attempts,"

# _run_task — occurrences: 1 (verified: grep -cF 'return await self._run_task_attempts(ctx, task, seat, job_id=job_id,
#   execution_id=execution_id, pool=pool)' engine.py, one line in the file) — :5493 ; REPLACES the try/finally :5492-5495:
        attempts: List[AttemptRecord] = []  # FEAT-1050 M6: owned here, so a cancel cannot lose an attempt
        try:
            return await self._run_task_attempts(
                ctx, task, seat, job_id=job_id, execution_id=execution_id, pool=pool, attempts_log=attempts
            )
        except asyncio.CancelledError:
            self._cancelled_attempts[(job_id, task.task_id)] = list(attempts)
            raise
        finally:
            self._forget_task_state(task.task_id, execution_id)

# runner() — occurrences: 1 (verified: grep -cF 'raw_results = await asyncio.gather(' engine.py) — :5929 ; REPLACES
# :5929-5942 (through 'return_exceptions=True,' :5941, 1 occurrence, and its closing ")" :5942):
            try:
                raw_results = await asyncio.gather(
                    # FILL IN: the existing *(self._run_task(...) for tid in task_ids) block, unchanged, one level deeper
                    return_exceptions=True,
                )
            finally:
                # FEAT-1050 M6: every key of this job leaves the dict, also on a whole-job cancel.
                attempt_logs = {tid: self._cancelled_attempts.pop((job.job_id, tid), None) for tid in task_ids}

# occurrences: 1 (verified: grep -cF 'elif isinstance(raw, asyncio.CancelledError):' engine.py) — :5947 ; REPLACES :5947-5963
# (through 'results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=type(raw).__name__))', 1 occurrence, :5963):
                elif isinstance(raw, asyncio.CancelledError):
                    logged = list(attempt_logs.get(tid) or [])
                    if not logged:
                        diagnostics = type(raw).__name__
                    elif logged[-1].error_class == "CancelledError":
                        diagnostics = logged[-1].error or _CANCELLED_ATTEMPT_ERROR
                    else:
                        diagnostics = f"task cancelled after attempt {logged[-1].attempt}"
                    results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=diagnostics, attempts=logged))
```
**Why**: one list per task, owned by the frame that outlives the cancel; `runner()` is the only reader and the only remover.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)
```python
# Append at the end of the file (after TASK-6598's M5 tests). Reuse fake_builder_factory, _roster, noop_probe,
# git_sandbox_feature; add no FakeDispatcher behaviour and change no existing test.
class _CancellingSink:
    """A telemetry sink whose attempt-row write raises CancelledError (a cancel after the dispatch finished)."""

    async def write_attempt(self, row: object) -> None:
        """Raise the cancellation the settlement sees."""
        raise asyncio.CancelledError()

# FILL IN: the three tests of the Test Specification. Roster _roster(("a", "nova"), ("b", "codex")); drive them with
# engine.run_chunk("demo", str(worktree), ["TASK-0001"]) and engine.wait(job.job_id, 5); the whole-job test copies the
# gate/"block" set-up of test_job_cancel_mid_dispatch_releases_pool_reservation without an execution.
```

### FILL IN checklist
- [ ] `runner()` gather body moved one level deeper, unchanged — bounded by AC-5
- [ ] `test_cancelled_retry_keeps_earlier_attempt` — bounded by AC-2, AC-3, AC-4
- [ ] `test_cancel_after_dispatch_keeps_attempt_record` — bounded by AC-2, AC-3, AC-4
- [ ] `test_whole_job_cancel_leaves_no_cancelled_attempts` — bounded by AC-4

---

## Acceptance Criteria

- [ ] AC-1 `_run_task` owns the list; `_run_task_attempts`, both `_run_attempt` calls and `_repair_on_same_seat` use it;
  `grep -cF 'attempts.append(rec)' engine.py` is 0; a re-stamp replaces the last entry.
- [ ] AC-2 A cancelled task's `TaskResult.attempts` holds every attempt made for it, in order (spec AC18).
- [ ] AC-3 The cancelled `TaskResult` is `outcome="failed"` with the last record's `error` when its `error_class` is
  `"CancelledError"`, else `"task cancelled after attempt N"` (N = the last record's `attempt`); with no record it stays
  `"CancelledError"` (today's text).
- [ ] AC-4 `self._cancelled_attempts` is empty after every job, for a task cancel and a whole-job cancel (spec AC19).
- [ ] AC-5 `run_chunk`'s signature and every non-cancelled `TaskResult` are unchanged; Validation Commands pass;
  `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
async def test_cancelled_retry_keeps_earlier_attempt(git_sandbox_feature, noop_probe):
    """{"nova": "fail", "codex": "cancelled"} -> seat labels ["a", "b"]. Fails on dev (["b"])."""
async def test_cancel_after_dispatch_keeps_attempt_record(git_sandbox_feature, noop_probe):
    """A sink whose write_attempt raises CancelledError -> attempts[0].seat_label == "a". Fails on dev (attempts == [])."""
    # Spec §4 lists it under module 5; owned here: it reads TaskResult.attempts, which needs this task's threading.
    # Also asserts len(attempts) == 1, "codex" not in builder.dispatchers, diagnostics "task cancelled after attempt 1".
async def test_whole_job_cancel_leaves_no_cancelled_attempts(git_sandbox_feature, noop_probe):
    """Cancelling the job task mid-dispatch leaves engine._cancelled_attempts empty (AC19; not in spec §4)."""
# The first two tests also assert engine._cancelled_attempts == {}.
# Unchanged and green: test_engine_dispatch.py::test_run_attempt_cancelled_mid_dispatch_is_recorded (exact diagnostics);
# test_engine_validation_gate.py::test_red_gate_repairs_on_same_seat_from_failed_branch,
# ::test_second_red_requires_review_before_retry and ::test_red_after_same_seat_repair_escalates assert the attempts list
# through the same-seat repair (re-stamps included) — that is why the spec lists that file; it needs no change.
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-tech-debt-2 --feature-id FEAT-1050`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/sdd-coder-engine-tech-debt-2.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close <TASK-ID> sdd-coder-engine-tech-debt-2 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6599
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: 57366b5062a443d939e61215325e5a8ba30919d6
- Closed at (UTC): 2026-12-19T02:21:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 544s · Tokens: 2644895 in / 25148 out |
