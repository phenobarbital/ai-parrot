# TASK-6103: Record a cancelled sdd-coder attempt (AttemptRecord, pool release, telemetry row) and re-raise

**Feature**: FEAT-974 — sdd-coder engine fixes 6 (cancelled attempts are recorded; a runner error is not a silent test failure)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-6.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:41f79fb1ad56`

---

## Context

Spec §1 Problem A and §2 Module 1. `SddCoderEngine._run_attempt` guards the dispatch with `except Exception` only.
`asyncio.CancelledError` is a `BaseException`, so a cancelled attempt:
- builds no `AttemptRecord`,
- writes no telemetry row,
- never releases its pool reservation (the seat key stays busy and every later `admit` on it waits forever).

`run_chunk`'s `runner()` then reports the task as `TaskResult(outcome="failed", diagnostics="")` with no attempts.
FEAT-966 AC-9 requires cost telemetry to survive cancellation. Ledger issue `issue:41f79fb1ad56` (major).

---

## Scope

- Add an `except asyncio.CancelledError:` clause to `_run_attempt`'s dispatch `try`, next to the existing
  `except Exception`. It sets `collector.error` / `collector.error_class` and runs the new
  `_settle_cancelled_attempt` under `asyncio.shield`. It always re-raises the original `CancelledError`.
- Add the private coroutine `SddCoderEngine._settle_cancelled_attempt(...)`. It releases the pool reservation, builds
  the `AttemptRecord`, stores it in `self._latest_attempt[task.task_id]` and writes the telemetry row. It never raises.
- Add the module-level private constant `_CANCELLED_ATTEMPT_ERROR = "CancelledError: attempt cancelled during dispatch"`.
- In `run_chunk`'s `runner()`, a `CancelledError` result for a task whose latest attempt is this job's cancelled record
  becomes a `TaskResult` that carries that record and `_CANCELLED_ATTEMPT_ERROR` as diagnostics. Any other exception
  falls back to `type(raw).__name__` when `str(raw)` is empty.
- Add the `"cancelled"` behaviour to the test `FakeDispatcher` and the three tests of spec §4 Module 1.

**NOT in scope**:
- `AttemptTelemetryCollector.record()` (FEAT-966 changes it).
- `JobTable._run` / job state on a whole-runner cancel (spec Non-Goal).
- The retry ladder: a cancelled task is not retried.
- The task-tier gate diagnostics (TASK-6105).
- Anything under `test_scope/` (TASK-6104).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `CancelledError` clause, `_settle_cancelled_attempt`, constant, runner branch |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | `"cancelled"` FakeDispatcher behaviour + three tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `d7770aaab5`. Use these exact names.

### Verified Imports
```python
# engine.py already imports everything this task needs:
import asyncio      # engine.py:15
import contextlib   # engine.py:16
from parrot.flows.dev_loop.sdd_coder.telemetry import build_attempt_row  # inside the import block at engine.py:138
# test_engine_dispatch.py already imports: asyncio (:5), time (:7), pytest (:10), DevelopmentOutput (:12),
# CoderFailure, SddCoderEngine (:13), RosterConfig, RosterSeat (:14), DispatchCompleted (:16)
# Inside existing tests the file also uses `uuid` (e.g. :739); check the module imports before you use it and add
# `import uuid` at the top only if it is missing.
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
class AttemptTelemetryCollector:  # :299 — attributes .error, .error_class, .declared_files; method record() -> AttemptRecord (:363)
self._latest_attempt: Dict[str, AttemptRecord] = {}  # :522
self._sink  # always set in __init__ (None or a CoderTelemetrySink); write_attempt(row) is async
async def SddCoderEngine._spec_rows_for(self, feature_id) -> ...  # used at :4086 as spec_rows=await self._spec_rows_for(ctx.feature_id)
async def SddCoderEngine._run_attempt(self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, attempt: int, job_id: str,
    execution_id: Optional[str] = None, pool: Optional["ExecutionPool"] = None, repair_from: Optional[str] = None,
    verdict: Optional[str] = None) -> Tuple[AttemptRecord, Optional[DevelopmentOutput], str, SubWorktreeManager, str, str]  # :3773
#   attempt_uid = uuid.uuid4().hex  :3810 (overwritten by pool.admit at :3840 when a pool is used)
#   collector = AttemptTelemetryCollector(attempt=..., seat=..., attempt_uid=..., job_id=..., execution_id=...)  :3867
#   assessment: Optional[ComplexityAssessment] = None  :3886 (set inside the try)
#   except Exception as exc:  # noqa: BLE001 — DispatchExecutionError/...  :4020
#   record = collector.record().model_copy(update={"development_output": output})  :4028
#   assessment_id = assessment.assessment_id if assessment is not None else ""  :4051
#   if pool is not None: try: await pool.release(attempt_uid) except Exception: self.logger.warning(...)  :4061-4066
#   if self._sink is not None: try: await self._sink.write_attempt(build_attempt_row(record, feature_id=ctx.feature_id,
#       job_id=job_id, task_id=task.task_id, declared_files=record.declared_files,
#       spec_rows=await self._spec_rows_for(ctx.feature_id))) except Exception: self.logger.warning(...)  :4077-4095
#   return record, output, error, manager, branch, path  :4098
async def SddCoderEngine._experience_briefing_for(self, ctx: _FeatureCtx, task: PlannedTask) -> str  # :4100 (first method after _run_attempt)
async def SddCoderEngine.run_chunk(self, feature, worktree, task_ids, execution_id=None) -> CoderJob  # :4789
#   async def runner() -> List[TaskResult]:  :4869; gather(..., return_exceptions=True) :4870-4882
#   elif isinstance(raw, BaseException): results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=str(raw)))  :4888-4889
async def SddCoderEngine.begin_execution(self, feature: str, worktree: str, execution_id: str) -> "ExecutionPoolView"  # :686
self._executions[execution_id] = pool  # :931 — dict of ExecutionPool
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class TaskResult  # attempts: List[AttemptRecord] (:496), diagnostics: str (:499)
class AttemptRecord  # fields used here: error, error_class, job_id, attempt_uid, seat_label, usage, assessment_id, development_output
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py
def ExecutionPool.resolve_admission(self, attempt_uid: str) -> Optional[Tuple[str, ModelKey]]  # :241
async def ExecutionPool.release(self, attempt_uid: str) -> None  # :384 — unknown uid is a logged no-op
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/jobs.py
class JobTable  # self._tasks[job.job_id] = asyncio.create_task(self._run(...)) :51; _run catches Exception only :54-71
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
class FakeDispatcher  # :19; behaviours documented :22-29; `if self.behaviour == "fail":` :50
def fake_builder_factory(behaviour_by_backend: dict, *, gate: asyncio.Event | None = None)  # :83; builder.dispatchers[backend]
def _roster(*labels_backends: tuple[str, str]) -> RosterConfig  # :100
noop_probe  # fixture :113; git_sandbox_feature fixture from conftest -> (worktree, feature_branch, base_path, index_path)
# begin_execution + run_chunk(execution_id=...) pattern: test_engine_dispatch.py:740-755
```

### Does NOT Exist
- No `except asyncio.CancelledError` / `except BaseException` in `_run_attempt`.
- No `_settle_cancelled_attempt`, no `_CANCELLED_ATTEMPT_ERROR`.
- No `"cancelled"` behaviour in `FakeDispatcher`; no engine-level cancellation test.
- `JobTable` has no `cancel()` method: tests cancel `engine._jobs._tasks[job.job_id]` directly.
- `ExecutionPool` has no "list reservations" API: use `resolve_admission(attempt_uid)`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#AttemptTelemetryCollector",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.release",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.resolve_admission"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The original `CancelledError` must ALWAYS propagate out of `_run_attempt`. Never return it as an attempt error,
  because the caller's cancellation must complete.
- Release the pool reservation FIRST inside the settlement. A leaked reservation wedges the seat for the whole
  execution, while a lost telemetry row only loses a sample.
- `_settle_cancelled_attempt` never raises. Wrap the pool release and the sink write in `try/except Exception` with a
  `self.logger.warning(..., exc_info=True)`, exactly like the success path at :4061-4095.
- `asyncio.shield`: if a second cancel interrupts the await, the shielded coroutine still finishes, so suppress that
  second `CancelledError` and re-raise the original.
- Ruff here selects `E4,E7,E9,F,TID251,B,ASYNC,PIE,C4,LOG` (`ruff.toml:113`). Do not add a bare `pass` after other
  statements (PIE790).

### References in Codebase
- `engine.py:4028-4095`: the success-path record / pool release / sink write that the settlement mirrors.
- `test_engine_dispatch.py:415`: `test_run_attempt_turns_banned_import_into_attempt_error`, the pattern for a
  run_chunk-level attempt test.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_CANCELLED_ATTEMPT_ERROR` near the other module-level constants of `engine.py`, because both
   `_run_attempt` and `runner()` need the identical string.
2. Insert the `except asyncio.CancelledError:` clause before `except Exception as exc:` (:4020). Placing it first
   makes the cancellation path obvious, although the two clauses do not overlap.
3. Add `_settle_cancelled_attempt` directly after `_run_attempt` (before `_experience_briefing_for`, :4100), so it
   sits next to the code it mirrors.
4. Replace the runner's `BaseException` branch (:4888-4889) with the cancelled-aware branches.
5. Add the `"cancelled"` behaviour to `FakeDispatcher`, then the three tests.
6. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` and `ruff check` on both files.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY): constant
```python
# occurrences: 1 (verified: grep -c "^_GATE_WAIT_MARGIN_S = 5" engine.py)
# AFTER — insert below `_GATE_WAIT_MARGIN_S = 5` (verified: engine.py:184)
# Error text of an attempt cancelled during dispatch (issue:41f79fb1ad56); also the TaskResult diagnostic.
_CANCELLED_ATTEMPT_ERROR = "CancelledError: attempt cancelled during dispatch"
```
**Why**: `_classify_failure_reason` already treats an error starting with `"CancelledError"` as non-suspendable
(:4298), so the prefix must stay `CancelledError`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY): `_run_attempt` clause
```python
# occurrences: 1 (verified: grep -cF '        except Exception as exc:  # noqa: BLE001 — DispatchExecutionError/DispatchOutputValidationError/' engine.py)
# BEFORE — insert above `        except Exception as exc:  # noqa: BLE001 — DispatchExecutionError/DispatchOutputValidationError/` (verified: engine.py:4020)
        except asyncio.CancelledError:
            # issue:41f79fb1ad56: CancelledError is a BaseException, so `except Exception` below never sees it.
            # Record the attempt (usage collected so far included), release its pool reservation and write its
            # telemetry row -- shielded from the cancellation in progress -- then let the cancellation propagate.
            collector.error = _CANCELLED_ATTEMPT_ERROR
            collector.error_class = "CancelledError"
            self.logger.warning("attempt %d of %s on %s cancelled during dispatch", attempt, task.task_id, seat.label)
            try:
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(
                        self._settle_cancelled_attempt(
                            ctx,
                            task,
                            collector,
                            assessment=assessment,
                            attempt=attempt,
                            attempt_uid=attempt_uid,
                            job_id=job_id,
                            pool=pool,
                        )
                    )
            except Exception:  # noqa: BLE001 -- settlement must never replace the cancellation
                self.logger.warning("settling cancelled attempt %d of %s failed", attempt, task.task_id, exc_info=True)
            raise
```
**Why**: a bare `raise` after the nested `try` re-raises the `CancelledError` this clause is handling, because
Python restores the outer exception when a nested handler exits. `contextlib.suppress` absorbs a second cancel
that interrupts the shield wait; the shielded settlement still runs to completion.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY): `_settle_cancelled_attempt`
```python
# occurrences: 1 (verified: grep -cF '    async def _experience_briefing_for(self, ctx: _FeatureCtx, task: PlannedTask) -> str:' engine.py)
# BEFORE — insert above `    async def _experience_briefing_for(self, ctx: _FeatureCtx, task: PlannedTask) -> str:` (verified: engine.py:4100)
    async def _settle_cancelled_attempt(
        self,
        ctx: _FeatureCtx,
        task: PlannedTask,
        collector: AttemptTelemetryCollector,
        *,
        assessment: Optional[ComplexityAssessment],
        attempt: int,
        attempt_uid: str,
        job_id: str,
        pool: Optional["ExecutionPool"],
    ) -> AttemptRecord:
        """Record a cancelled attempt: pool release, ``AttemptRecord``, telemetry row (issue:41f79fb1ad56).

        Mirrors the success path of `_run_attempt` (record, pool release, sink row) without lessons or the
        model-mismatch check. Runs under ``asyncio.shield``; a failing step is logged, never raised.

        Args:
            ctx: The feature context of the attempt.
            task: The task the attempt dispatched.
            collector: The attempt's collector, its ``error``/``error_class`` already set.
            assessment: The complexity assessment the attempt ran under, if any.
            attempt: The attempt number (for logs).
            attempt_uid: The attempt's reservation / telemetry id.
            job_id: The job that owns the attempt.
            pool: The execution pool holding the attempt's reservation, if any.

        Returns:
            The cancelled attempt's record, also stored in ``self._latest_attempt[task.task_id]``.
        """
        if pool is not None:
            # FILL IN: await pool.release(attempt_uid) inside try/except Exception + self.logger.warning(..., exc_info=True)
            #          — bounded by the success path at engine.py:4061-4066; release FIRST (Key Constraints)
            ...
        record = collector.record().model_copy(
            update={
                "development_output": None,
                "assessment_id": assessment.assessment_id if assessment is not None else "",
            }
        )
        self._latest_attempt[task.task_id] = record
        if self._sink is not None:
            # FILL IN: write build_attempt_row(record, ...) exactly as engine.py:4077-4095 does, inside try/except
            #          Exception + self.logger.warning(..., exc_info=True) — never raise (AC-1)
            ...
        return record
```
**Why**: the record carries `error_class == "CancelledError"`, and the runner uses that, together with `job_id`, to
recognise this job's cancelled attempt. Storing it in `_latest_attempt` is how the record survives the re-raise.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY): `runner()` branch
```python
# occurrences: 1 (verified: grep -cF '                    results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=str(raw)))' engine.py)
# REPLACE the two lines at engine.py:4888-4889:
#                elif isinstance(raw, BaseException):
#                    results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=str(raw)))
                elif isinstance(raw, asyncio.CancelledError):
                    cancelled = self._latest_attempt.get(tid)
                    if (
                        cancelled is not None
                        and cancelled.error_class == "CancelledError"
                        and cancelled.job_id == job.job_id
                    ):
                        results.append(
                            TaskResult(
                                task_id=tid,
                                outcome="failed",
                                diagnostics=_CANCELLED_ATTEMPT_ERROR,
                                attempts=[cancelled],
                            )
                        )
                    else:
                        results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=type(raw).__name__))
                elif isinstance(raw, BaseException):
                    results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=str(raw) or type(raw).__name__))
```
**Why**: the `job_id` check stops a stale record from an earlier job being attached. `runner` is a closure, and
`job` is bound in `run_chunk` before the runner executes; it is already read at the `self._jobs.snapshot(job.job_id)`
line.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        if self.behaviour == "fail":' test_engine_dispatch.py)
# BEFORE — insert above `        if self.behaviour == "fail":` (verified: test_engine_dispatch.py:50)
        if self.behaviour == "cancelled":
            # issue:41f79fb1ad56: cancelled mid-dispatch, after usage was already reported.
            raise asyncio.CancelledError()
# Also add to the class docstring's behaviour list (after :29):
#      - "cancelled": reports usage, then raises asyncio.CancelledError (mid-dispatch cancellation).

# END OF FILE — append:
async def test_run_attempt_cancelled_mid_dispatch_is_recorded(git_sandbox_feature, noop_probe):
    """issue:41f79fb1ad56: a cancelled attempt yields a record, keeps its usage and is not retried."""
    # FILL IN: roster (a, nova), (b, codex); builder = fake_builder_factory({"nova": "cancelled"});
    #          run_chunk("demo", ...) + wait(job_id, 5); assert outcome "failed", one attempt with
    #          error_class "CancelledError", error startswith "CancelledError", seat_label "a",
    #          usage["input_tokens"] == 10 and usage["output_tokens"] == 20, diagnostics non-empty,
    #          "codex" not in builder.dispatchers — bounded by spec §4 row 1


async def test_cancelled_attempt_writes_telemetry_row(git_sandbox_feature, noop_probe):
    """issue:41f79fb1ad56: the cancelled attempt's telemetry row is written."""
    # FILL IN: same setup; engine._sink = a small recording sink (async write_attempt(row) appends);
    #          exactly one row, row.error_class == "CancelledError", row.attempt_uid == the record's attempt_uid


async def test_job_cancel_mid_dispatch_releases_pool_reservation(git_sandbox_feature, noop_probe):
    """issue:41f79fb1ad56: cancelling the whole job frees the seat and still records the attempt."""
    # FILL IN: begin_execution with a uuid4 execution id; gate = asyncio.Event() never set;
    #          builder = fake_builder_factory({"nova": "block"}, gate=gate); recording sink on engine._sink;
    #          job = run_chunk(..., execution_id=...); poll (bounded, e.g. 50 x asyncio.sleep(0.05)) until
    #          builder.dispatchers["nova"].calls; engine._jobs._tasks[job.job_id].cancel();
    #          with pytest.raises(asyncio.CancelledError): await that task;
    #          rec = engine._latest_attempt["TASK-0001"]; rec.error_class == "CancelledError";
    #          engine._executions[execution_id].resolve_admission(rec.attempt_uid) is None; sink holds rec's row.
    #          Do NOT assert the job state (stays "running", spec Non-Goal) — bounded by spec §4 row 3
```
**Why**: the first two tests take the per-task path (gather captures the child's `CancelledError`). The third takes
the whole-runner path, the one that leaked the pool reservation.

### FILL IN checklist
- [ ] Constant placed and anchor occurrence verified.
- [ ] Pool release inside the settlement, wrapped and logged.
- [ ] Sink write inside the settlement, wrapped and logged, same `build_attempt_row` arguments as the success path.
- [ ] Three test bodies, plus the recording sink helper (local to the test module).

---

## Acceptance Criteria

- [ ] A cancellation during dispatch leaves an `AttemptRecord` with `error_class == "CancelledError"` in
      `engine._latest_attempt[task_id]`, carrying the usage reported before the cancel. The `CancelledError`
      propagates out of `_run_attempt`.
- [ ] The settlement releases the pool reservation and writes the telemetry row when a sink is set, under
      `asyncio.shield`. A failing step is logged, never raised.
- [ ] A task cancelled inside a running job yields `TaskResult(outcome="failed")` with the cancelled record in
      `attempts`, `diagnostics == "CancelledError: attempt cancelled during dispatch"`, and no retry on another seat.
- [ ] The three new tests fail on `dev` and pass with the fix. Existing `test_engine_dispatch.py` tests still pass.
- [ ] `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

---

## Test Specification

See the END OF FILE block in the blueprint above and spec §4 (rows for Module 1).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-fixes-6 --feature-id FEAT-974`).
2. **Read the spec** at the path listed above.
3. **Check dependencies**: none.
4. **Verify the Codebase Contract** before writing code; update it first if anything moved.
5. **Update status** in `sdd/tasks/index/sdd-coder-engine-fixes-6.json` to `"in-progress"` (set `started_at`).
6. **Implement** from the blueprint; complete every `FILL IN`.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the two files above.
9. **Close the task**: `parrot sdd task close TASK-6103 sdd-coder-engine-fixes-6 verified`.
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6103
- Feature: sdd-coder-engine-fixes-6
- Implementation SHA: f4c60836c24c38a1fc0836e3d66ccf2335fd8629
- Closed at (UTC): 2026-12-05T02:20:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 346s · Tokens: n/a |
