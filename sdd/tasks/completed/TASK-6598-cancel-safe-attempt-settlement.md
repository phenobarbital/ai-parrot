# TASK-6598: Cancel-safe attempt settlement: one release, bounded sink write, record registered before any await

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6596
**Assigned-to**: unassigned
**Discovered-from**: `issue:61dfc273a2c6`
**Discovered-from**: `issue:b202be190a8b`
**Discovered-from**: `issue:18cc0239f9a7`

---

## Context

Spec §1 E, §2 M5. FEAT-974 guarded only the dispatch `try` of `_run_attempt`. A cancel during the declared-files reads (after
`pool.admit`) leaks the seat reservation, and every later `admit` on that model key waits forever. `_settle_cancelled_attempt`
awaits `pool.release` before it stores the record (a second cancel finds none), keeps no reference to the shielded task, and
awaits the sink with no timeout (a hung sink holds the `CancelledError` forever). The cancelled record drops `escalated_from`.

---

## Scope

**Ladder**: R6 · reuses FEAT-974 `_settle_cancelled_attempt` (engine.py:4981), `ExecutionPool.release` (pool.py:387) · est. 100 LOC

- Add `_SETTLE_SINK_TIMEOUT_S = 10.0` next to `_CANCELLED_ATTEMPT_ERROR`, `self._settlements` in `__init__`, `_shielded(coro)`
  and `_settle_attempt(...) -> None`, which replaces the normal-path release/sink block and `_settle_cancelled_attempt` (deleted).
- `_run_attempt`: one outer `try` right after admission (the declared-files block moves inside it). The record is
  registered in `self._latest_attempt` (and `attempts_log`) before any await. The normal path sets `settling = True`
  and settles under `_shielded`. One outer `except asyncio.CancelledError` replaces the dispatch-level one.
- Add `attempts_log: Optional[List[AttemptRecord]] = None` (keyword) to `_run_attempt`. When given, each admitted attempt's
  record is appended at registration. No caller passes it yet. Tests in `test_engine_dispatch.py`.

**NOT in scope**: threading `attempts_log` through `_run_task` / `_run_task_attempts` / `_repair_on_same_seat`, removing the
callers' `attempts.append(rec)`, `self._cancelled_attempts` and the `runner()` change (all TASK-6599, M6). The §4 test
`test_cancel_after_dispatch_keeps_attempt_record` asserts `TaskResult.attempts`, which needs that threading: TASK-6599 owns
it. The two pre-admission early returns hold no reservation and are not registered (TASK-6599's `_log_attempt` appends them).
Recovery capture on cancellation (spec Non-Goal). Whole-job cancel (issue:224eae1fc68d).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | constant, `_settlements`, `_run_attempt` guard + `attempts_log`, `_settle_attempt`, `_shielded`; delete `_settle_cancelled_attempt` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | three test sinks, six tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (code identical to `fa8b022ce9`). Use these exact names.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
import asyncio, contextlib, typing  # engine.py:15, :16, :24 (already imported)
from typing import Any, Dict, List, Optional, Set, Tuple  # engine.py:29 (already imported)
from parrot.flows.dev_loop.sdd_coder.telemetry import build_attempt_row  # engine.py:149-154; ExecutionPool :147 (already imported)
```

### Existing Signatures to Use
```python
# engine.py
_CANCELLED_ATTEMPT_ERROR = "CancelledError: attempt cancelled during dispatch"  # :198
class AttemptTelemetryCollector:  # :397  .error/.error_class (:423-424); record() -> AttemptRecord (:461, prefers telemetry)
class SddCoderEngine:
    self._latest_attempt: Dict[str, AttemptRecord] = {}  # :638 ; self._executions: Dict[str, ExecutionPool]  # :674
    self._sink: Optional[CoderTelemetrySink] = None  # :685 (tests assign engine._sink = sink)
    async def _spec_rows_for(self, feature_id: str) -> Optional[list]  # :4555
    async def _run_attempt(self, ctx, task, seat, *, attempt, job_id, execution_id=None, pool=None, repair_from=None,
                           verdict=None, escalated_from: str = "") -> Tuple[AttemptRecord, Optional[DevelopmentOutput], str, SubWorktreeManager, str, str]  # :4592-4606
    async def _settle_cancelled_attempt(self, ctx, task, collector, *, assessment, attempt, attempt_uid, job_id, pool)
        -> AttemptRecord  # :4981-5044 (deleted here; no other caller or test: verified grep)
# pool.py — class ExecutionPool
    self._condition = Condition()  # :142 (asyncio.Condition; a test holds it to stall release); self._admitted  # :148, set :382
    def resolve_admission(self, attempt_uid: str) -> Optional[Tuple[str, ModelKey]]  # :241
    async def release(self, attempt_uid: str) -> None  # :387 (unknown uid: logged no-op)
# jobs.py: JobTable._tasks: Dict[str, asyncio.Task]  # :24 (tests cancel engine._jobs._tasks[job.job_id])
# test_engine_dispatch.py: FakeDispatcher :20 ("block" :50, "cancelled" :53, "cancelled_late" :56, "fail" :59);
#   fake_builder_factory :92; _roster :109; _RecordingSink :2093 (.rows);
#   TestComplexityDispatchAdmission._escalation_roster(*, with_strong=True)  # staticmethod :1068-1069 (plain-a, plain-b, strong)
```

### Does NOT Exist
- ~~`_settle_attempt`, `_shielded`, `self._settlements`, `_SETTLE_SINK_TIMEOUT_S`~~ — added by this task
- ~~`_run_attempt(..., attempts_log=...)`~~ — added here; no caller passes it until TASK-6599 (which also adds ~~`self._cancelled_attempts`~~)
- ~~`asyncio.timeout(...)` for the sink bound~~ — the spec fixes `asyncio.wait_for`
- ~~an idempotent release in `ExecutionPool`~~ — none; the `settling` flag in `_run_attempt` prevents a second release
- ~~a new `FakeDispatcher` behaviour~~ — none needed; never change the existing ones
- ~~`_CancellingSink`~~ in this task — TASK-6599 adds a sink with that name (raise only); this task's is `_RecordThenCancelSink`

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._settle_cancelled_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.__init__"
  ]
}
```

---

## Implementation Notes

- **Map of `_run_attempt`** (clone lines; TASK-6594..6596 edit engine.py above and below it, so locate by anchor):
  `_free_attempt` :4621; early returns :4641-4661, :4669-4690; `pool.admit` :4665; `_branch_attempts` + collector
  :4692-4695 (sync); declared-files block :4696-4709 (awaits :4701, :4702, :4704); dispatch `try` :4713 (awaits :4715,
  :4734, :4768/:4770, :4771, :4773, :4775, :4799, :4804-4805, :4831 dispatch, :4866-4867); `except
  asyncio.CancelledError` :4872-4895 (shield :4881); handlers :4896-4907; record built :4909, `escalated_from` stamped
  :4933, `_feedback_sources` :4935-4940 (no await in :4909-4941); release :4942-4947; sink :4949-4976; lessons
  :4977-4978; return :4979. `_latest_attempt` is set by the callers (:5572, :5614, :5641, :5682, :5805, :5827; they keep
  doing so) and by `_settle_cancelled_attempt` at :5027, after the release (the double-cancel bug).
- Record build, `_latest_attempt`, `attempts_log` and `settling = True` run with no await between them (AC-2). The
  normal path also settles under `_shielded`: a cancel inside an unshielded `pool.release` would abort the release
  after `settling` was set and leak the seat (AC-1).
- `_settle_attempt` reads the module global `_SETTLE_SINK_TIMEOUT_S` at call time (no default argument) and catches
  `Exception` only (`TimeoutError` is one on Python ≥ 3.11). A sink that raises `CancelledError` ends the settlement
  task cancelled; the shield then cancels `_run_attempt` and the outer handler re-raises with no second settlement. A cancel
  after the record exists keeps the real record (owner default, spec §8). ruff.toml selects E7 but not E501.

---

## Implementation Blueprint

### Steps (in order)
1. Add the constant and `self._settlements` — *why*: state the helpers need.
2. Replace `_settle_cancelled_attempt` with `_shielded` + `_settle_attempt` — *why*: one bounded, referenced settlement.
3. Restructure `_run_attempt` — *why*: every await after admission is guarded; the record exists before any await.
4. Write the tests (Test Specification), run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_CANCELLED_ATTEMPT_ERROR = "CancelledError: attempt cancelled during dispatch"' engine.py) — :198 ; AFTER it:
#: Bound (seconds) on an attempt settlement's telemetry-row build + write (FEAT-1050 M5); read at call time.
_SETTLE_SINK_TIMEOUT_S = 10.0
# occurrences: 1 (verified: grep -cF 'self._latest_attempt: Dict[str, AttemptRecord] = {}' engine.py) — :638 ; AFTER it:
        self._settlements: Set[asyncio.Task[None]] = set()  # FEAT-1050 M5: strong refs to shielded settlements
# occurrences: 1 (verified: grep -c 'escalated_from: str = "",' engine.py) — :4604 (_run_attempt signature) ; AFTER it:
        attempts_log: Optional[List[AttemptRecord]] = None,

# occurrences: 1 (verified: grep -cF '# Read `task.task_file` and count `parse_task_files(...)` NOW,' engine.py) — :4696
# REPLACES :4696-4713, up to and including the "try:" BEFORE '# FEAT-1039: ownership hold first' (occurrences: 1, :4714):
        output: Optional[DevelopmentOutput] = None
        error = ""
        assessment: Optional[ComplexityAssessment] = None
        record: Optional[AttemptRecord] = None
        settling = False  # FEAT-1050 M5: True once a settlement owns the release and the telemetry row
        try:  # FEAT-1050 M5 (issue:61dfc273a2c6): every await after admission is cancel-guarded
            # <declared-files comment + try/except of :4696-4709, unchanged, one level deeper>
            try:
                # FILL IN: :4714-4871 and the CoderFailure / Exception handlers :4896-4907, one level deeper

# occurrences: 1 (verified: grep -c 'except asyncio.CancelledError:' engine.py) — :4872 ; DELETE :4872-4895. :4909-4940 one level deeper.

# occurrences: 1 (verified: grep -c '# FEAT-559: Release the pool reservation after attempt settles' engine.py) — :4942
# REPLACES :4942-4979 (through 'return record, output, error, manager, branch, path', occurrences: 1, :4979) with:
            # FEAT-1050 M5 (issue:b202be190a8b): register BEFORE any await; a cancel from here on keeps this record.
            self._latest_attempt[task.task_id] = record
            if attempts_log is not None:
                attempts_log.append(record)
            settling = True
            await self._shielded(
                self._settle_attempt(ctx, task, record, attempt=attempt, attempt_uid=attempt_uid, job_id=job_id, pool=pool)
            )
            if output is not None and not error:
                await self._record_lessons(ctx, task, output, session=attempt_uid, seat=seat.label)
            return record, output, error, manager, branch, path
        except asyncio.CancelledError:
            # A BaseException: no handler above sees it. No record yet -> build the cancelled one; else keep the real one.
            if record is None:
                collector.error, collector.error_class = _CANCELLED_ATTEMPT_ERROR, "CancelledError"
                self.logger.warning("attempt %d of %s on %s cancelled during dispatch", attempt, task.task_id, seat.label)
                # "completed" telemetry may have arrived before the cancel and record() prefers it: force the outcome.
                record = collector.record().model_copy(
                    update={"error_class": "CancelledError", "terminal": "failed", "development_output": None,
                            "assessment_id": assessment.assessment_id if assessment is not None else "",
                            "escalated_from": escalated_from}
                )
                self._latest_attempt[task.task_id] = record
                if attempts_log is not None:
                    attempts_log.append(record)
            if not settling:
                try:
                    with contextlib.suppress(asyncio.CancelledError):
                        await self._shielded(self._settle_attempt(
                            ctx, task, record, attempt=attempt, attempt_uid=attempt_uid, job_id=job_id, pool=pool
                        ))
                except Exception:  # noqa: BLE001 -- settlement must never replace the cancellation
                    self.logger.warning("settling cancelled attempt %d of %s failed", attempt, task.task_id, exc_info=True)
            raise

# occurrences: 1 (verified: grep -c 'async def _settle_cancelled_attempt(' engine.py) — :4981
# REPLACES :4981-5044 (up to the blank line BEFORE 'async def _experience_briefing_for(', occurrences: 1, :5046) with:
    async def _shielded(self, coro: "typing.Coroutine[Any, Any, None]") -> None:
        """Run *coro* as a task kept in self._settlements and await it under asyncio.shield (FEAT-1050 M5)."""
        settlement = asyncio.ensure_future(coro)
        self._settlements.add(settlement)
        settlement.add_done_callback(self._settlements.discard)
        await asyncio.shield(settlement)

    async def _settle_attempt(self, ctx: _FeatureCtx, task: PlannedTask, record: AttemptRecord, *, attempt: int,
                              attempt_uid: str, job_id: str, pool: Optional["ExecutionPool"]) -> None:
        """Release the attempt's reservation, then write its telemetry row; never raises an Exception (FEAT-1050 M5)."""
        # FILL IN: Google-style Args in the docstring, as on the deleted _settle_cancelled_attempt
        if pool is not None:
            try:
                await pool.release(attempt_uid)
            except Exception:  # noqa: BLE001 -- settlement must never raise
                self.logger.warning("failed to release pool reservation for attempt_uid=%s", attempt_uid, exc_info=True)
        sink = self._sink  # "is None", never hasattr: __init__ always sets it
        if sink is None:
            return
        async def _write_row() -> None:
            spec_rows = await self._spec_rows_for(ctx.feature_id)
            await sink.write_attempt(build_attempt_row(record, feature_id=ctx.feature_id, job_id=job_id,
                                                       task_id=task.task_id, declared_files=record.declared_files,
                                                       spec_rows=spec_rows))
        try:
            await asyncio.wait_for(_write_row(), _SETTLE_SINK_TIMEOUT_S)
        except Exception:  # noqa: BLE001 -- TimeoutError included; a sink failure never changes the outcome
            self.logger.warning("telemetry attempt-row write failed for %s attempt %d", task.task_id, attempt, exc_info=True)
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_cancel_after_completed_telemetry_still_records_cancellation(' — :2191)
# APPEND AFTER that test, at the end of the file (:2213). Reuse the begin_execution / engine._jobs._tasks pattern of :2153-2188.
# Add three sinks (normal multi-line bodies: ruff selects E7, so no one-line "def ...: stmt"), then the six tests:
#   _HungSink.write_attempt awaits asyncio.Event().wait() (never returns); _RaisingSink.write_attempt raises
#   RuntimeError("sink down"); _RecordThenCancelSink(_RecordingSink).write_attempt appends the row, then raises asyncio.CancelledError().
```

### FILL IN checklist
- [ ] Re-indent :4714-4871, :4896-4907 and :4909-4940 one level, no logic change — bounded by AC-5
- [ ] `_run_attempt` docstring (`attempts_log`, registration rule) and `_settle_attempt` Args — bounded by AC-2, AC-3
- [ ] The six test bodies — bounded by the Test Specification and AC-1..AC-4

---

## Acceptance Criteria

- [ ] AC-1 A cancel anywhere between `pool.admit` and the end of `_run_attempt` (declared-files reads included) releases
      the reservation exactly once and writes at most one telemetry row; the `CancelledError` always propagates.
- [ ] AC-2 The record is stored in `self._latest_attempt[task_id]` (and `attempts_log`) before any await after its construction;
      a double cancel never finds a missing record. The pre-admission early returns stay unregistered.
- [ ] AC-3 The settlement's row build + write is bounded by `_SETTLE_SINK_TIMEOUT_S` (10.0); a raising or hung sink never
      replaces or delays the `CancelledError` beyond that bound; each settlement task stays in `self._settlements` until done.
- [ ] AC-4 The cancelled record carries `escalated_from` and `assessment_id` like the normal path; a later cancel keeps the real record.
- [ ] AC-5 `_settle_cancelled_attempt` no longer exists; the four existing cancellation tests (:2104, :2131, :2153,
      :2191) stay green; Validation Commands pass; `ruff check` clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py — tests 1-5 use begin_execution; pool = engine._executions[execution_id];
# job_task = engine._jobs._tasks[job.job_id].
# Test 1 blocks the read by wrapping asyncio.to_thread: the first call whose func.__qualname__ starts with
# "SddCoderEngine._run_attempt." sets an Event and waits forever; every other call goes to the real one.
async def test_cancel_in_declared_files_window_releases_seat(git_sandbox_feature, noop_probe, monkeypatch):
    """Cancel during the declared-files read -> reservation released, cancelled record in _latest_attempt. Fails on dev."""
async def test_hung_sink_does_not_block_cancellation(git_sandbox_feature, noop_probe, monkeypatch):
    """_HungSink, "block", _SETTLE_SINK_TIMEOUT_S patched to 0.1 -> job_task done and cancelled within 2 s, seat freed. Fails on dev."""
async def test_raising_sink_still_settles_cancelled_attempt(git_sandbox_feature, noop_probe):
    """_RaisingSink, "cancelled" -> cancelled record in _latest_attempt, seat released, _settlements empty."""
async def test_double_cancel_stores_record_before_release(git_sandbox_feature, noop_probe):
    """FakeDispatcher "block"; holding pool._condition, cancel twice -> record stored, seat still held, one settlement; then freed. Fails on dev."""
# Added by this task (not in spec §4):
async def test_cancel_in_normal_settlement_keeps_real_record_and_settles_once(git_sandbox_feature, noop_probe):
    """FakeDispatcher "ok", _RecordThenCancelSink -> real record (seat "a", not CancelledError) in _latest_attempt, one row, seat freed. Fails on dev."""
async def test_cancelled_escalated_attempt_keeps_escalated_from(git_sandbox_feature, noop_probe):
    """_escalation_roster(), plain seats "fail", codex "cancelled", plan first -> cancelled "strong" record keeps escalated_from. Fails on dev."""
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


- Task: TASK-6598
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: 2764eaeeec93712b53e36bbaee42e670d3fb58e2
- Closed at (UTC): 2026-12-19T02:04:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
