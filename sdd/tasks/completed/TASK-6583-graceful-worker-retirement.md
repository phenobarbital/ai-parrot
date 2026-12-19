# TASK-6583: Graceful worker retirement in stage A (EOF, timed escalation, retire_session, end_session)

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6578, TASK-6579, TASK-6580
**Assigned-to**: unassigned

---

## Context

Spec §2 **Graceful retirement (A and B)**, §2 **New Public Interfaces**, §3 **Module 5a (A)**, AC8 and the A half of AC9.
Healthy workers are currently always SIGKILLed. The worker already exits cleanly on control-pipe EOF
(`worker.py:378-383`), so a healthy child can be retired cooperatively: fence new work, drain, close only the parent's
command writer, escalate to SIGTERM at 80% of the budget and to the existing forced kill at the absolute deadline.
This task adds `WorkerHandle.retire()`, `WorkerPool.retire_session()` and `PythonREPLTool.end_session()`, and routes
private close, idle eviction and pool shutdown through graceful retirement. Release A includes this task (spec §3
Worktree Strategy: "Release A including M5a before B").

---

## Scope

**Ladder**: M5 · R7 · reuses EOF at `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py:381` and the existing kill path (`_kill_process` :842) · est. ~80 of M5's 120 LOC

- `WorkerHandle.retire(*, deadline: float)` (absolute `time.monotonic()` deadline owned by the caller):
  1. Fence new operations on this generation atomically (`_send` raises once retirement began); coalesce concurrent
     retire calls into ONE retained supervised task (`self._retire_task`). Drain admitted work and IPC, including a
     pending reply (`_drain_pending_reply`). Never wait for a caller's own in-flight operation inside that operation.
  2. Once idle, close only `self._to_worker` (EOF). Keep the reply and stdio readers alive until exit. On POSIX send
     `SIGTERM` (`proc.terminate()` elsewhere) if the child has not exited by 80% of the ORIGINAL budget; at the
     absolute deadline call the existing `_kill_process()`. If work is still active at escalation, skip EOF and
     terminate without racing the writer. One monotonic budget across drain, EOF and signals.
  3. Bounded process waits on `_lifecycle_executor`; the kill path stays available during waits; reap even after
     cancellation, then run the existing `kill()` teardown once (it returns early from `_kill_process` when the process
     has exited, then joins tasks and closes pipes/executors). Never report success on a signal alone.
  4. Record the outcome in private `self._retirement_outcome` (`"graceful" | "terminated" | "killed" | "overdue"`) and the
     elapsed seconds in `self._retirement_elapsed` — TASK-6589 exports them as telemetry. Intentional exit is not a crash
     (do not route it through `_classify_death` as a loss). A concurrent `kill()` always preempts a graceful retire.
- `WorkerPool.retire_session(session_id) -> Literal["retired", "scheduled", "no_worker"]`: idle target → retire now
  (`"retired"`); target with an active borrow → mark its generation for retirement on release and return
  `"scheduled"`, rejecting new borrowers of that generation; unknown → `"no_worker"`. At release, detach the mapping
  under the lock, retire outside it, remove stale bookkeeping, and never detach a replacement generation. This needs a
  per-session borrow count (private `_borrows`, incremented in `acquire`, decremented in `release`).
- Route healthy-worker stops through `retire()` with the pool's `drain_timeout_seconds`: idle-TTL eviction, idle-spare
  eviction and `_shutdown_once()` (one budget shared by every child drained at once). Memory-pressure eviction,
  bootstrap failure, lethal deadlines and dead/uncertain children keep the immediate `kill()`.
- `PythonREPLTool.end_session()`: in-process or unused (no pool) → `"no_worker"` without acquisition. For a turn-owned
  clone (`_repl_turn_owned`, set by ReplTurn) → set private `_retire_requested` and return `"scheduled"`: the worker
  stays available for host result reads and is retired gracefully by `aclose()` at turn exit. Otherwise delegate to
  `pool.retire_session(self._session_id)`. Once `_retire_requested` is set, `_execute()` refuses new model execution
  with an explicit error result (spec "Block new model execution on that clone after scheduling, but allow host result reads").
- In `PythonPandasTool._get_worker_handle()` compare `handle.generation` instead of `id(handle)` (both
  `WorkerHandle.generation` and `InProcessHandle.generation` exist): an id can be recycled after a retired handle is
  freed, which would skip re-seeding a fresh worker ("After retirement, clear worker-local seed and namespace tracking").

**NOT in scope**: lease-aware retirement and registry drains (TASK-6590); the model tool (TASK-6591); telemetry
counters (TASK-6589); slot accounting (TASK-6584).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | MODIFY | `retire()`, operation fence, outcome recording |
| `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | MODIFY | `retire_session()`, borrow count, graceful eviction/shutdown |
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | `end_session()`, execution refusal after scheduling, graceful private close |
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | MODIFY | Generation-based seeding check |
| `packages/ai-parrot/tests/repl_worker/test_handle.py` | MODIFY | EOF, SIGTERM, deadline kill, coalescing, preemption with real children |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | `retire_session` outcomes, replacement safety, shutdown budget, `end_session` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import signal  # already imported in handle.py (verified: handle.py:1-64 import block)
from typing import Literal  # NEW in pool.py and pythonrepl.py (both import typing names today: pool.py Any/Optional; pythonrepl.py:5)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/worker.py
def serve(config, in_stream, out_stream, output_dir=None, repl_kwargs=None, started_at=None) -> None  # :335; returns on EOF at :378-383
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py
class WorkerHandle:                                                   # :175
    self._to_worker: Optional[BinaryIO]  (fdopen at :352)  self._lock (request serialization)  self._kill_lock
    async def _send(self, request: Any, timeout_s: float, *, lethal: bool = False) -> Any:   # :636
    async def _drain_pending_reply(self, timeout_s: float) -> None:   # :740
    async def _kill_process(self) -> None:                            # :842
    def generation(self) -> str:   (property)                         # :1048
    async def kill(self) -> None:                                     # :1212
# packages/ai-parrot/src/parrot/tools/repl_worker/inprocess.py
InProcessHandle.generation  (property)                                # :223
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py
class WorkerPool:
    async def _evict_idle(self) -> None:                              # :364  (kills sessions + idle spares)
    async def _evict_under_pressure(self) -> None:                    # :397  (keeps kill)
    async def acquire(self, session_id: str) -> WorkerHandle:         # :527
    async def release(self, session_id: str) -> None:                 # :607
    async def _shutdown_once(self) -> None                            # created by TASK-6579
    self._config.drain_timeout_seconds                                # created by TASK-6579
# packages/ai-parrot/src/parrot/tools/pythonrepl.py
class PythonREPLTool(AbstractTool):                                   # :139
    async def aclose(self) -> None                                    # created by TASK-6580
    self._repl_turn_owned / self._repl_closed                         # created by TASK-6580
    async def _worker_session(self):                                  # :1042
    async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:   # :1067
# packages/ai-parrot/src/parrot/tools/pythonpandas.py
    async def _get_worker_handle(self):                               # :156 — id() check at :189, assignment at :191
    async def _execute(...)  → redirects at :998-1001, then super()._execute at :1032
```

### Does NOT Exist
- ~~`WorkerHandle.retire`~~, ~~`WorkerPool.retire_session`~~, ~~`PythonREPLTool.end_session`~~ — D5 query empty; created here
- ~~a new protocol frame / `ShutdownRequest`~~ — EOF is the cooperative exit request (spec: "No new protocol frame")
- ~~`PythonREPLTool.reset_environment` as a retirement path~~ — it only schedules replacement on next use (spec §6)
- ~~any API taking a PID, agent name or signal from a caller~~ — forbidden (spec M5)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/handle.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/pythonrepl.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/pythonpandas.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_handle.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_pool.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle._send",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.kill",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._evict_idle",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.acquire",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.release",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._execute",
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool._get_worker_handle"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Decision `graceful-worker-retirement` (spec Decisions): bounded cooperative retirement, emergency termination stays immediate.
- Hold the pool slot until confirmed exit (TASK-6584 builds accounting on this: never "free" a retiring worker early).
- `retire()` must not take `self._lock` while a caller's own operation holds it (that operation is "existing work").
- Use `loop.create_task(..., context=contextvars.Context())` for the retained retire task (spec §2 A).

---

## Implementation Blueprint

### Steps (in order)
1. `WorkerHandle.retire()` + fence in `_send()` + outcome attrs — *why*: AC8 EOF-first, bounded escalation.
2. Borrow counting + `retire_session()` + release-time retirement — *why*: AC9 "retire idle, schedule active".
3. Swap `kill()` → `retire()` in idle eviction and shutdown — *why*: spec list of graceful paths.
4. `end_session()` + execution refusal — *why*: AC9 "fresh state at next use", results preserved.
5. Generation-based seeding — *why*: no stale seed tracking after retirement.
6. Tests with real children (exit on EOF / stall / ignore SIGTERM).

### `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    async def kill(self) -> None:' handle.py) — :1212 ; BEFORE — insert above kill()
    async def retire(self, *, deadline: float) -> None:
        """Request EOF when idle, escalate within the owner's monotonic deadline and confirm exit."""
        task = getattr(self, "_retire_task", None)
        if task is None:
            self._retiring = True  # fences _send() for this generation
            task = self._retire_task = asyncio.get_event_loop().create_task(
                self._retire_once(time.monotonic(), deadline), context=contextvars.Context()
            )
        await asyncio.shield(task)

    async def _retire_once(self, started: float, deadline: float) -> None:
        """Drain, close the command writer, SIGTERM at 80% of the budget, kill at the deadline, then tear down once."""
        # FILL IN: (1) wait for admitted work + pending reply, bounded by the deadline;
        #          (2) if idle: close only self._to_worker (EOF); else skip EOF;
        #          (3) bounded waits on _lifecycle_executor; at started + 0.8 * (deadline - started) terminate();
        #              at deadline await self._kill_process();
        #          (4) await self.kill() (teardown; returns early from _kill_process once exited);
        #          (5) set _retirement_outcome / _retirement_elapsed — bounded by AC8
```
```python
# _send() fence — occurrences: 1 (verified: grep -Fc '    async def _send(self, request: Any, timeout_s: float, *, lethal: bool = False) -> Any:' handle.py) — :636
# AFTER the docstring of _send(), first statement:
        if getattr(self, "_retiring", False):
            raise RuntimeError("REPL worker is retiring; start a new operation on a fresh worker")
```

### `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    async def release(self, session_id: str) -> None:' pool.py) — :607 ; BEFORE release()
    async def retire_session(self, session_id: str) -> Literal["retired", "scheduled", "no_worker"]:
        """Retire only the matching generation or defer until release. Propagate teardown errors."""
        async with self._lock:
            handle = self._sessions.get(session_id)
            if handle is None:
                return "no_worker"
            if self._borrows.get(session_id, 0) > 0:
                self._retire_on_release[session_id] = handle.generation
                return "scheduled"
            self._sessions.pop(session_id, None)
            self._last_active.pop(session_id, None)
        await handle.retire(deadline=time.monotonic() + self._config.drain_timeout_seconds)
        return "retired"
# FILL IN: init self._borrows: dict[str, int] = {} and self._retire_on_release: dict[str, str] = {} in __init__;
#          acquire(): +1 borrow on return, refuse to hand out a generation marked in _retire_on_release (resolve a fresh one);
#          release(): -1 borrow; at 0 with a matching marked generation detach under the lock (identity check against
#          the CURRENT mapping), retire outside the lock — bounded by spec §2 New Public Interfaces
```
**Why**: the Literal outcomes and the "never detach a replacement" rule are the spec's `retire_session` contract.

### `packages/ai-parrot/src/parrot/tools/pythonrepl.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    async def _worker_session(self):' pythonrepl.py) — :1042 ; BEFORE — insert above
    async def end_session(self) -> Literal["retired", "scheduled", "no_worker"]:
        """Retire the bound worker without allocation. In-process and unused tools return no_worker."""
        if self._execution_mode == "inprocess" or self._worker_pool is None:
            return "no_worker"
        if getattr(self, "_repl_turn_owned", False):
            self._retire_requested = True
            return "scheduled"
        return await self._worker_pool.retire_session(self._session_id)
# FILL IN: in _execute() (:1067) refuse new execution when getattr(self, "_retire_requested", False) with the same
#          explicit-error result shape _execute already returns for a worker that cannot start — bounded by spec M5
```

### `packages/ai-parrot/src/parrot/tools/pythonpandas.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        if id(handle) != self._seeded_worker_handle_id:' pythonpandas.py) — :189
        if handle.generation != self._seeded_worker_handle_id:
# occurrences: 1 (verified: grep -Fc '            self._seeded_worker_handle_id = id(handle)' pythonpandas.py) — :191
            self._seeded_worker_handle_id = handle.generation
```

### Tests
```python
# test_handle.py — occurrences: 1 (anchor :481 test_kill_leaves_no_ready_task_or_pending_reply); add class at module end
class TestGracefulRetirement:
    async def test_idle_child_exits_on_eof_without_signal(self, real_worker_config, report_dir): ...   # FILL IN: outcome "graceful", rc 0
    async def test_stalled_child_escalates_within_deadline(self, real_worker_config, report_dir): ...  # FILL IN
    async def test_sigterm_ignoring_child_is_killed_at_deadline(self, real_worker_config, report_dir): ...  # FILL IN (POSIX skip elsewhere)
    async def test_concurrent_retire_reaps_once(self, real_worker_config, report_dir): ...  # FILL IN
    async def test_kill_preempts_retire(self, real_worker_config, report_dir): ...          # FILL IN
# test_pool.py — anchor :28 report_dir; add class at module end
class TestRetireSession:
    async def test_idle_retired_active_scheduled_unknown_no_worker(self, worker_config, report_dir): ...  # FILL IN
    async def test_delayed_cleanup_never_detaches_replacement(self, worker_config, report_dir): ...       # FILL IN
    async def test_shutdown_shares_one_drain_budget(self, worker_config, report_dir): ...                 # FILL IN
    async def test_end_session_unused_tool_creates_nothing(self, report_dir): ...                         # FILL IN
```

### FILL IN checklist
- [ ] `_retire_once` drain → EOF → SIGTERM@80% → kill@deadline → teardown → outcome — AC8
- [ ] borrow count, marked generations, release-time retirement — AC9
- [ ] `_evict_idle` / `_shutdown_once` use `retire()` with one shared deadline; pressure eviction keeps `kill()`
- [ ] `_execute` refusal after `_retire_requested`
- [ ] nine tests

---

## Acceptance Criteria

- [ ] AC8: a healthy idle child exits on EOF without a signal; a stalled child escalates within the original deadline;
      emergency kill preempts drain; repeated/racing retirements reap once and the slot is freed only after exit.
- [ ] AC9 (A): `retire_session` retires idle workers and schedules active ones; an unused tool returns `no_worker` and creates nothing.
- [ ] A turn-owned clone keeps its worker for host reads after `end_session()` and refuses new model execution.
- [ ] Re-seeding after a retirement is driven by generation, not object id.
- [ ] Existing handle/pool tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_handle.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

Real children that exit on EOF, stall, or ignore SIGTERM on POSIX (spec §4 Integration "Retirement"); verify exit
status, descriptors and task counts before fixture teardown.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6578`, `TASK-6579`, `TASK-6580` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6583 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6583
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 79d55428e36a32d82cb0dc04d579ace19e0a4f16
- Closed at (UTC): 2026-12-19T10:06:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 1363s · Tokens: 215995 total |
