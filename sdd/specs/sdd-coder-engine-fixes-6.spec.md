---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, telemetry, task-tier-gate, test-scope, ledger-fix]
docs:
  policy: none
---

# Feature Specification: sdd-coder engine fixes 6 (cancelled attempts are recorded; a runner error is not a silent test failure)

**Feature ID**: FEAT-974
**Date**: 2026-12-05
**Author**: /sdd-fix (agent:sdd-fix:a74d0810)
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:41f79fb1ad56`, `issue:df61dfc19c1e`

> Ledger-driven fix. Drains the `/sdd-fix` group `fixgroup:a7effc7b1ce3` (`wikitoolkit ledger plan-fix`, planner v2,
> lane `sdd` because `max_severity` is `major`). No brainstorm or proposal: the two issue bodies are the requirement,
> checked against `origin/dev` @ `789b14d6a9`.

---

## 1. Motivation & Business Requirements

### Problem Statement

**A. A cancelled attempt leaves no trace (`issue:41f79fb1ad56`, major).**
`SddCoderEngine._run_attempt` wraps worktree creation, dispatcher construction and `dispatcher.dispatch(...)` in one
`try` whose only handler is `except Exception` (`engine.py:4020`). `asyncio.CancelledError` is a `BaseException`, so a
cancellation during dispatch skips everything after that block:

- `record = collector.record()` (`engine.py:4028`) never runs, so no `AttemptRecord` exists for the attempt, although
  the collector already holds the usage the dispatcher reported before the cancel;
- the telemetry row (`self._sink.write_attempt(build_attempt_row(...))`, `engine.py:4077`) is never written;
- the pool reservation is never released (`await pool.release(attempt_uid)`, `engine.py:4064`), so the seat's model key
  stays in the pool's busy set and every later `pool.admit` on that key waits forever;
- `run_chunk`'s `runner()` turns a task that raised `CancelledError` into
  `TaskResult(task_id=tid, outcome="failed", diagnostics=str(raw))` (`engine.py:4889`): `str(CancelledError())` is
  `""` and `attempts` is empty, so the job snapshot, the journal and the seat usage summary built from it lose the
  attempt.

FEAT-966 AC-9 requires cost telemetry to survive cancellation. Its TASK-6058 review found that only the collector-level
test (`test_collector_copies_terminal_cost`) covers cancellation; the engine never builds the record. The review left
the issue open in the ledger rather than fixing it inside FEAT-966.

**B. "validation_failed" with zero failing tests and no explanation (`issue:df61dfc19c1e`, minor).**
On FEAT-917 / TASK-5792, `coder_merge` returned `validation_failed` twice with `failures=[]`: suite `ai-parrot` ran 19
tests, all passed, but pytest exited 1; suite `ai-parrot[contract]` exited 3 and wrote no report (`no_report`). The
task's validation commands pass in the same worktree, and the merge tier passed 45/45 after a hand merge. The cause
could not be diagnosed, because nothing the engine returns carries the runner's output:

- `PytestAdapter.parse_report` (`runners/pytest.py:68`) receives `stdout` and `stderr` and drops both;
- `build_verdict` (`verdict.py:51`) marks such a report as an unclassified failure (`verdict.py:119-124`) but adds no
  note, so the verdict is `failed` with `failures=()` and `notes=()`;
- the engine then reports `task-tier validation failed: 0 failure(s)` (`engine.py:3326`);
- `select_tests.py` writes stdout and stderr to a log file inside the attempt's worktree. The verdict lists that file
  in `evidence`, but the sub-worktree is removed after the attempt, so the log goes with it.

FEAT-782 (`issue:8c423c5612c2`) fixed the exit-5 ("no tests collected") variant of the same symptom. It did not cover
a non-zero exit with no failing node, or a missing report.

### Goals
- A cancellation during an attempt produces an `AttemptRecord` with `error_class == "CancelledError"` that keeps the
  usage collected before the cancel. The record is stored, its telemetry row written and its pool reservation
  released, all shielded from the cancellation in progress. The `CancelledError` is then re-raised, so cancellation
  semantics do not change.
- When one task is cancelled while its job keeps running, that task's `TaskResult` carries the cancelled attempt
  record and a non-empty diagnostic, so the journal and the seat summary see it.
- A pytest run that exits non-zero without a failing node, or writes no report, keeps a bounded excerpt of the
  runner's output on its `RunReport`.
- `build_verdict` adds one note per such report. The note calls it a runner error, not a test failure, and gives the
  suite, runner, exit code, status, passed count and output excerpt. The verdict status is unchanged (fail closed).
- When the engine's `validation_failed` verdict has neither failures nor notes, its diagnostics show one summary per
  runner instead of `0 failure(s)`.

### Non-Goals (explicitly out of scope)
- Changing the retry ladder: a cancelled task is still not retried on another seat. Whether a runner error should stop
  burning attempts is a separate decision.
- `JobTable._run` (`jobs.py:54`) catches only `Exception`. When the whole job runner is cancelled, the job's state
  stays `running` and no snapshot is journaled. This spec makes the cancelled attempt's record, row and pool release
  survive in that case; it does not change job state or journaling. That is a separate ledger issue.
- Changing the verdict status precedence or adding a verdict status (a runner error stays `failed`).
- Runner adapters other than pytest (vitest, cargo, techwiki, parrot_e2e) and `select_tests.py`'s `--run` path
  (`parse_junit` / `suite_from_run_report`).
- Moving or keeping the `select_tests.py` log file after the worktree is removed.
- FEAT-966's cost-provenance fields: this spec does not touch `AttemptTelemetryCollector.record()`, which FEAT-966
  changes.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:263c74c3074e46e0ef8c4d5202e49f62e836da40cabb5369bdbb927260c2d177 evaluation_digest=sha256:8b487d1e61c700bf59a8c11723f87d74a1bbaebaa7df4627651baedc0c637fc1 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1: cancelled attempt settlement (`engine.py`, `issue:41f79fb1ad56`).** In `_run_attempt`, add an
`except asyncio.CancelledError:` clause to the existing dispatch `try`, next to `except Exception`. It:

1. sets `collector.error = "CancelledError: attempt cancelled during dispatch"` and
   `collector.error_class = "CancelledError"`;
2. awaits `asyncio.shield(self._settle_cancelled_attempt(...))`, a new private coroutine that builds
   `collector.record()` (with `development_output=None` and the attempt's `assessment_id`), stores it in
   `self._latest_attempt[task.task_id]`, releases the pool reservation when `pool is not None`, and writes the
   telemetry row when `self._sink is not None`. A failure of any step is logged and never raised, like the existing
   success path;
3. re-raises the `CancelledError`, also when the shielded settlement was itself interrupted by a second cancel.

Settlement uses the same calls as the normal path below the `try`: `collector.record()`, `pool.release(attempt_uid)`,
`self._sink.write_attempt(build_attempt_row(...))`. The cancelled path writes no lessons and does no model-mismatch
check.

In `run_chunk`'s `runner()`, the `isinstance(raw, BaseException)` branch becomes: when `raw` is an
`asyncio.CancelledError` and `self._latest_attempt.get(tid)` is a record with `error_class == "CancelledError"` and
`job_id == job.job_id`, the `TaskResult` carries `attempts=[that record]` and
`diagnostics="CancelledError: attempt cancelled during dispatch"`. Every other exception keeps the current
`TaskResult(task_id=tid, outcome="failed", diagnostics=str(raw))`, but an empty `str(raw)` falls back to
`type(raw).__name__`.

**M2: runner diagnostics in the test-scope kernel (`issue:df61dfc19c1e`).**
- `datatypes.py`: `RunReport` gains `diagnostic: str = ""` as its LAST field, so every positional
  `RunReport(...)` construction keeps working.
- `runners/pytest.py`: `PytestAdapter.parse_report` fills `diagnostic` with `runner_output_excerpt(stdout, stderr)` when
  the run did not time out, `exit_code != 0`, the result is not `no_tests`, and the report has no `failed`/`error`
  node: an exit 2–4, an exit 1 with nothing failing, or `no_report`. `runner_output_excerpt` is a new module-level
  function in `runners/pytest.py`. It returns the last `EXCERPT_MAX_LINES` lines of stderr, then the last 5 lines of
  stdout (where pytest prints `INTERNALERROR>` and its final summary line), skipping empty streams and capping the
  result at 4000 characters. A run with a failing node keeps `diagnostic == ""`, because its failure text already
  explains it.
- `verdict.py`: in `build_verdict`, when a report sets `has_unclassified_failure` through one of the three exit-code /
  status checks (`verdict.py:119-124`) and records no failing test at all (no failed node, `failed + errors == 0`,
  `unmapped == 0`), add exactly one note per report:
  `"{suite}: runner error, not a test failure -- {runner} exited {exit_code} (status {status}) with {passed} passed and no failing test"`,
  followed by `"; output:\n{diagnostic}"` when `report.diagnostic` is non-empty. Status precedence, failure
  classification and the `unmapped` note are unchanged.

**M3: engine diagnostics fallback (`engine.py`, `issue:df61dfc19c1e`).** In the task-tier gate's `validation_failed`
`TaskResult` (`engine.py:3318-3327`), the diagnostics become a three-way choice, built by a new private static method
`SddCoderEngine._gate_diagnostics(verdict) -> str`:
1. no failures and some notes: `task-tier validation {status}: ` + `"; ".join(notes)` (unchanged);
2. no failures, no notes, some runners: `task-tier validation {status}: ` +
   `"; ".join(f"{r.suite}: {r.status}, exit {r.exit_code}, {r.passed} passed" for r in runners)`;
3. otherwise: `task-tier validation {status}: {len(failures)} failure(s)` (unchanged for verdicts with failures).

### Integration Points
| Existing component | Interaction |
|---|---|
| `SddCoderEngine._run_attempt` (`engine.py:3773`) | new `except asyncio.CancelledError` clause, shielded settlement, re-raise |
| `SddCoderEngine.run_chunk` → `runner()` (`engine.py:4869`) | cancelled-task branch attaches the recorded attempt |
| `ExecutionPool.release` (`pool.py:384`) | called from settlement; unknown uid is already a logged no-op |
| `CoderTelemetrySink.write_attempt` / `build_attempt_row` (`sdd_coder/telemetry.py`) | unchanged; called from settlement |
| `RunReport` (`test_scope/datatypes.py:152`) | new defaulted `diagnostic` field |
| `PytestAdapter.parse_report` (`runners/pytest.py:68`) | fills `diagnostic` |
| `build_verdict` (`test_scope/verdict.py:51`) | runner-error note |
| `select_tests.py` (`parrot/sdd/scripts/select_tests.py:358`, `:398`, `:678`) | unchanged caller; already passes stdout/stderr |
| `SddCoderEngine._task_tier_gate` consumer (`engine.py:3305-3327`) | diagnostics via `_gate_diagnostics` |

## 3. Module Breakdown

### Module 1: cancelled attempt settlement
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: Overview M1.
- **Interface Skeleton**:
```python
        except asyncio.CancelledError:
            collector.error = "CancelledError: attempt cancelled during dispatch"
            collector.error_class = "CancelledError"
            self.logger.warning("attempt %d of %s on %s cancelled", attempt, task.task_id, seat.label)
            try:
                await asyncio.shield(
                    self._settle_cancelled_attempt(
                        ctx, task, collector, assessment=assessment, attempt=attempt, attempt_uid=attempt_uid,
                        job_id=job_id, pool=pool,
                    )
                )
            finally:
                raise  # always re-raise the original cancellation
        except Exception as exc:  # existing handler, unchanged
            ...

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
        """Record a cancelled attempt: AttemptRecord, pool release, telemetry row. Never raises."""
```
  The `raise` inside `finally` is illustrative. Implement it so the original `CancelledError` always propagates, and
  keep `ruff` clean (for example `except BaseException: raise` plus a bare `raise` after the `try`, or catch,
  settle, then `raise`).
- **Tests**: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py`.

### Module 2: runner diagnostics in the test-scope kernel
- **Paths**: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py`
- **Responsibility**: Overview M2.
- **Interface Skeleton**:
```python
# datatypes.py — RunReport, after `unmapped_outside_rootdir: int = 0`
    # Bounded runner output kept when the run failed without a failing node (issue:df61dfc19c1e).
    diagnostic: str = ""

# runners/pytest.py
RUNNER_OUTPUT_MAX_CHARS: int = 4000
RUNNER_OUTPUT_STDOUT_LINES: int = 5

def runner_output_excerpt(stdout: str, stderr: str) -> str:
    """Return a bounded excerpt of a runner's output: stderr tail, then stdout tail."""
```
- **Tests**: `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_pytest.py`,
  `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py`.

### Module 3: engine diagnostics fallback
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: Overview M3.
- **Interface Skeleton**:
```python
    @staticmethod
    def _gate_diagnostics(verdict: ValidationVerdict) -> str:
        """Explain a non-passed task-tier verdict: notes, else runner summaries, else the failure count."""
```
- **Tests**: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py`.

### Delegation-eligible modules
| Module | Eligible | Decided patterns / contracts |
|---|---|---|
| 1 | yes | settlement mirrors the success path's record / pool release / sink calls; shield + re-raise |
| 2 | yes | defaulted last dataclass field; excerpt helper; note text fixed above |
| 3 | yes | static helper; three-way choice fixed above |

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_run_attempt_cancelled_mid_dispatch_is_recorded` | 1 | New `FakeDispatcher` behaviour `"cancelled"`: apply the `DispatchCompleted` usage, then `raise asyncio.CancelledError()`. Roster `(a, nova)`, `(b, codex)`, nova `"cancelled"`; `run_chunk` + `wait`. The job finishes; `tasks[0].outcome == "failed"`; `len(tasks[0].attempts) == 1`; that record has `error_class == "CancelledError"`, `error` starting with `"CancelledError"`, `seat_label == "a"`, and usage carrying the dispatcher's 10 input / 20 output tokens; `tasks[0].diagnostics` is non-empty; `"codex" not in builder.dispatchers` (no retry). Fails on `dev`: `attempts == []`, `diagnostics == ""`. |
| `test_cancelled_attempt_writes_telemetry_row` | 1 | Same setup, with a recording sink (`write_attempt(row)` appends) assigned to `engine._sink`. Exactly one row, `error_class == "CancelledError"`, `attempt_uid` equal to the record's. Fails on `dev` (no row). |
| `test_job_cancel_mid_dispatch_releases_pool_reservation` | 1 | `begin_execution`, then `run_chunk(..., execution_id=...)` with nova `"block"` (gate never set). Once the dispatcher has one call, cancel the job runner (`engine._jobs._tasks[job.job_id].cancel()`) and await it, expecting `CancelledError`. `engine._latest_attempt["TASK-0001"].error_class == "CancelledError"`; `engine._executions[execution_id].resolve_admission(<that record's attempt_uid>) is None`; the recording sink holds that attempt's row. Fails on `dev` (reservation still admitted, no record). |
| `test_parse_report_exit_1_without_failures_keeps_runner_output` | 2 | A junit file with 19 passing testcases, `exit_code=1`, `stderr="boom on teardown\n"` → `report.status != "no_tests"`, `"boom on teardown" in report.diagnostic`. |
| `test_parse_report_no_report_keeps_runner_output` | 2 | `report_path=None`, `exit_code=3`, `stdout` ending `"INTERNALERROR> KeyError: 'x'"` → `status == "no_report"`, `"INTERNALERROR> KeyError: 'x'" in report.diagnostic`. |
| `test_parse_report_failed_node_or_clean_run_has_no_diagnostic` | 2 | Exit 0 with passing junit → `diagnostic == ""`. Exit 1 with a failing testcase → `diagnostic == ""`. Exit 5 with 0 tests → `no_tests`, `diagnostic == ""`. |
| `test_runner_output_excerpt_is_bounded` | 2 | 200 stderr lines and 50 stdout lines → at most `EXCERPT_MAX_LINES + 5` lines and at most 4000 characters, containing the LAST stderr line and the LAST stdout line. Both streams empty → `""`. |
| `test_runner_error_note_names_exit_and_output` | 2 | `RunReport` with suite `ai-parrot`, exit 1, status `failed`, 19 passed, no failed nodes, `diagnostic="INTERNALERROR> x"` → verdict `status == "failed"`, `failures == ()`, exactly one note containing `"ai-parrot: runner error, not a test failure"`, `"exited 1"`, `"19 passed"` and `"INTERNALERROR> x"`. |
| `test_no_report_runner_error_note` | 2 | `status="no_report"`, exit 3, no diagnostic → one runner-error note with `"exited 3 (status no_report)"` and no `"; output:"`. |
| `test_failing_node_adds_no_runner_error_note` | 2 | A report with a failed node and exit 1 → no note containing `"runner error"` (existing behaviour). |
| `test_noteless_failure_less_verdict_diagnostics_show_runner_summaries` | 3 | Supervisor verdict `status="failed"`, `failures=()`, `notes=()`, runners `ai-parrot` (failed, exit 1, 19 passed) and `ai-parrot[contract]` (no_report, exit 3, 0 passed) → `task.diagnostics == "task-tier validation failed: ai-parrot: failed, exit 1, 19 passed; ai-parrot[contract]: no_report, exit 3, 0 passed"`. Fails on `dev` (`0 failure(s)`). |
| `test_failure_less_verdict_diagnostics_show_notes` | 3 | existing; unchanged |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_pytest.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py
markers: none

### Validation Notes
> Run from the feature worktree with `PYTHONPATH=packages/ai-parrot/src` (the shared venv is editable-installed
> against the main checkout).

## 5. Acceptance Criteria
- [ ] `_run_attempt` handles `asyncio.CancelledError` from the dispatch `try`. It records an `AttemptRecord` with
      `error_class == "CancelledError"` in `_latest_attempt`, keeps the usage collected before the cancel, releases
      the pool reservation, writes the telemetry row when a sink is configured, and then re-raises the cancellation.
      The settlement runs under `asyncio.shield`, and a settlement failure is logged, never raised.
- [ ] A task cancelled inside a running job yields a `TaskResult` with `outcome == "failed"`, the cancelled record in
      `attempts` and a non-empty `diagnostics`. The task is not retried on another seat.
- [ ] Cancelling the whole job runner during dispatch leaves the attempt's record in `_latest_attempt` and its
      telemetry row written, and no admitted reservation in the execution pool.
- [ ] `RunReport` has `diagnostic: str = ""` as its last field. Every existing positional construction still works.
- [ ] `PytestAdapter.parse_report` sets `diagnostic` (bounded by `runner_output_excerpt`) only for a non-timed-out,
      non-`no_tests` run with `exit_code != 0` and no failed/error node.
- [ ] `build_verdict` adds exactly one runner-error note per such report, in the format given in §2, and changes no
      status, failure or existing note.
- [ ] The engine's task-tier `validation_failed` diagnostics show runner summaries when the verdict has neither
      failures nor notes. The other two cases are unchanged.
- [ ] Every test in §4 exists. The ones marked "fails on `dev`" fail without the fix and pass with it.
- [ ] All Validation Contract files pass. `ruff check` is clean on the changed files.

## 6. Codebase Contract

Verified against `origin/dev` @ `789b14d6a9` (re-checked @ `dcc7ce65e0`).

### Verified Imports
```python
import asyncio  # engine.py:15 (already imported)
from parrot.flows.dev_loop.test_scope.datatypes import AttemptContext, ValidationVerdict  # engine.py:77
from parrot.flows.dev_loop.sdd_coder.pool import effective_key, ExecutionPool, roster_fingerprint, SeatBusyError  # engine.py:136
from parrot.flows.dev_loop.sdd_coder.telemetry import build_attempt_row  # engine.py:138 block (already imported)
from .runners.base import EXCERPT_MAX_LINES  # verdict.py:8; EXCERPT_MAX_LINES = 30 at runners/base.py:13
from ..report import parse_junit_report  # runners/pytest.py:13
from parrot.flows.dev_loop.test_scope.datatypes import Failure, RunnerSummary, ValidationVerdict  # tests
```

### Existing Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
class AttemptTelemetryCollector:  # :299; attributes error, error_class (set by _run_attempt's except)
    def record(self) -> AttemptRecord  # :363
async def SddCoderEngine._run_attempt(self, ctx, task, seat, *, attempt, job_id, execution_id=None, pool=None, repair_from=None, verdict=None) -> Tuple[AttemptRecord, Optional[DevelopmentOutput], str, SubWorktreeManager, str, str]  # :3773
#   collector = AttemptTelemetryCollector(...)  :3867
#   try: (admission, manager.create, dispatcher build, dispatch)  :3887
#   except Exception as exc:  # noqa: BLE001 — DispatchExecutionError/...  :4020
#   record = collector.record().model_copy(update={"development_output": output})  :4028
#   if pool is not None: ... await pool.release(attempt_uid)  :4061-4066
#   if self._sink is not None: await self._sink.write_attempt(build_attempt_row(record, feature_id=..., job_id=..., task_id=..., declared_files=record.declared_files, spec_rows=await self._spec_rows_for(ctx.feature_id)))  :4077-4095
#   self._latest_attempt: Dict[str, AttemptRecord]  :522
#   self._executions[execution_id] = pool  :931
async def SddCoderEngine.run_chunk(...)  # runner() :4869; gather(return_exceptions=True) :4870-4882; BaseException branch :4888-4889
async def SddCoderEngine._task_tier_gate(self, ctx, task, *, path, branch, diff_base, attempt_uid, execution_id) -> ValidationVerdict  # :1514
#   validation_failed TaskResult diagnostics  :3318-3327
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class TaskResult  # attempts: List[AttemptRecord] :496; diagnostics: str :499; validation :504
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py
def ExecutionPool.resolve_admission(self, attempt_uid: str) -> Optional[Tuple[str, ModelKey]]  # :241
async def ExecutionPool.release(self, attempt_uid: str) -> None  # :384; unknown uid -> logged no-op
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/jobs.py
class JobTable  # _tasks: job_id -> asyncio.Task (:51); _run catches Exception only (:54-71)
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
@dataclass(frozen=True) class RunReport  # :152; last field unmapped_outside_rootdir: int = 0 :170
@dataclass(frozen=True) class RunnerSummary  # suite, status, exit_code, passed, ...
@dataclass(frozen=True) class ValidationVerdict  # schema, status, tier, runners, failures, cached=(), notes=(), evidence
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py
PYTEST_NO_TESTS_EXIT: int = 5  # :16
def PytestAdapter.parse_report(self, *, report_path, exit_code, stdout, stderr, duration_s, timed_out, suite) -> RunReport  # :68; no_tests replace :98
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py
def excerpt_of(text: str, *, max_lines: int = EXCERPT_MAX_LINES) -> str  # :13
def build_verdict(*, tier, reports, baseline=(), cached=(), notes=(), evidence=()) -> ValidationVerdict  # :51; unclassified checks :119, :121, :123
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
class FakeDispatcher  # :19; behaviours ok/fail/block/extra/banned/empty/blocked
def fake_builder_factory(behaviour_by_backend: dict, *, gate=None)  # :83
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
class FakeSupervisor  # :24; class _NotesOnlySupervisor(FakeSupervisor)  :137
def _engine(base_path, builder, supervisor, *, repair=True, roster=None)  # :44
async def _run_one(engine, worktree)  # :80
```

### Does NOT Exist
- No `except asyncio.CancelledError` (or `BaseException`) handler in `_run_attempt`.
- No engine-level test that cancels an attempt mid-dispatch. Cancellation is covered only at collector level, and in
  FEAT-966's branch.
- No `diagnostic` field on `RunReport`, no `runner_output_excerpt`, no `_settle_cancelled_attempt`, no
  `_gate_diagnostics`.
- `build_verdict` adds no note for an unclassified failure without failing nodes.

### Edit Sites (Blueprint Anchors)
| File | Anchor | Line | Count | Action |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | `        except Exception as exc:  # noqa: BLE001 — DispatchExecutionError/DispatchOutputValidationError/` | 4020 | 1 | INSERT the `CancelledError` clause before it |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | `                    results.append(TaskResult(task_id=tid, outcome="failed", diagnostics=str(raw)))` | 4889 | 1 | MODIFY |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | `                    else f"task-tier validation {verdict.status}: {len(verdict.failures)} failure(s)"` | 3326 | 1 | MODIFY (replace the diagnostics expression with `self._gate_diagnostics(verdict)`) |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py` | `    unmapped_outside_rootdir: int = 0` | 170 | 1 | INSERT after |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py` | `        if not timed_out and exit_code == PYTEST_NO_TESTS_EXIT and report.tests == 0:` | 98 | 1 | MODIFY around |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` | `        if report.exit_code != 0 and not failed_nodes and report.status != "timed_out":` | 123 | 1 | MODIFY (the three checks at :119-124) |

## 7. Implementation Notes & Constraints
- `asyncio.CancelledError` must always propagate out of `_run_attempt`. Never swallow it, and never turn it into a
  returned attempt error: the caller's cancellation has to complete.
- Use `asyncio.shield` for the settlement. A second cancellation while it is awaited still lets the shielded
  coroutine finish in the background, and the clause still re-raises.
- `_settle_cancelled_attempt` must not raise. Wrap each step (pool release, sink write) the way the success path does,
  so a broken sink cannot replace the `CancelledError` with another exception.
- Keep `run_chunk`'s handling of non-cancellation exceptions unchanged, except for the empty-`str(raw)` fallback.
- Do not touch `AttemptTelemetryCollector.record()`: FEAT-966 changes it on an unmerged branch, and this fix needs no
  change there.
- Python 3.12: a child task that raises `CancelledError` while its `gather(..., return_exceptions=True)` parent is
  not cancelled yields a `CancelledError` instance in the results. That is the per-task path M1 attaches the record
  to.
- Ledger linkage: `issue:41f79fb1ad56` (Module 1), `issue:df61dfc19c1e` (Modules 2 and 3).

### Known Risks / Gotchas
- `test_engine_dispatch.py`'s `FakeDispatcher` is shared by many tests. Add the `"cancelled"` behaviour without
  changing the others.
- The whole-job cancel test must await the cancelled job task and expect `CancelledError` (`JobTable._run` does not
  catch it). Do not assert on the job's state, which stays `running` (Non-Goal).
- The runner-error note must not duplicate the `unmapped` note. A report with unmapped testcases keeps its existing
  note and never gets the runner-error note, because an unmapped testcase may be a failed test.
- The FEAT-966 branch changes `engine.py`, in `AttemptTelemetryCollector.record()` and `_usage_attribution_for`.
  Neither region overlaps this spec's edit sites. Whichever feature merges second rebases trivially.

## Worktree Strategy
One feature worktree. Modules 1 and 3 both edit `engine.py`, so their tasks run sequentially. Module 2 touches only
`test_scope/` and its tests. No exclusive resources; no dependency on another feature.

## Decisions

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:263c74c3074e46e0ef8c4d5202e49f62e836da40cabb5369bdbb927260c2d177 evaluation_digest=sha256:8b487d1e61c700bf59a8c11723f87d74a1bbaebaa7df4627651baedc0c637fc1 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/607748713586/scratchpad/dev-clone/sdd/specs/sdd-coder-engine-fixes-6.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: ledger-fix, sdd-coder, task-tier-gate, telemetry, test-scope
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "ledger-fix",
      "sdd-coder",
      "task-tier-gate",
      "telemetry",
      "test-scope"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/607748713586/scratchpad/dev-clone/sdd/specs/sdd-coder-engine-fixes-6.spec.md"
    }
  ],
  "evaluation_digest": "sha256:8b487d1e61c700bf59a8c11723f87d74a1bbaebaa7df4627651baedc0c637fc1",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:263c74c3074e46e0ef8c4d5202e49f62e836da40cabb5369bdbb927260c2d177",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions
- None blocking. A follow-up decision, outside this spec: should a verdict made only of runner errors skip the retry
  ladder or same-seat repair, since the coder cannot fix the runner?

## 9. Design Research Cross-Check
Not applicable (ledger fix; the requirement is the two issue bodies).

## 10. Documentation
`docs.policy: none`. Internal behaviour fix: no public API, CLI or MCP tool schema changes.

## Revision History
| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-05 | /sdd-fix (agent:sdd-fix:a74d0810) | Initial spec from `fixgroup:a7effc7b1ce3` |
| 0.2 | 2026-12-05 | /sdd-fix (agent:sdd-fix:a74d0810) | Runner-error note only when no test failed (junit counts, unmapped) |
