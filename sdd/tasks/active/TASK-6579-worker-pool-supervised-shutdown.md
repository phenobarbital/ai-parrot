# TASK-6579: WorkerPool supervised shutdown and drain budget

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 2 (A — process and IPC cleanup)**, §2 **A** (bounded teardown), AC1/AC6. The pool side of M2: one
supervised, retained, shielded shutdown with a single monotonic budget, admission fenced once it starts, and pool
background tasks that never capture request ContextVars. Adds the host-only `WorkerConfig.drain_timeout_seconds`
(spec §2 Data Models) that TASK-6583 later spends on graceful EOF retirement. TASK-6580 (`PythonREPLTool.aclose`)
builds on this bounded shutdown.

---

## Scope

**Ladder**: M2 · R7 · reuses `shutdown` at `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:617`, existing `WorkerHandle.kill` · est. ~50 of M2's 110 LOC

- Add `drain_timeout_seconds: float = Field(default=10.0, gt=0, description="Total budget through final kill escalation.")`
  to `WorkerConfig`. Host-side only: no protocol frame changes (the worker merely parses the config JSON in argv).
- Make `shutdown()` fence admission atomically (`acquire()` on a shut-down pool raises `RuntimeError` and spawns nothing —
  today it silently restarts the pool via `_ensure_started()`) and coalesce concurrent/repeated calls into ONE retained
  cleanup task that the caller awaits through `asyncio.shield`. A cancelled caller never interrupts the cleanup.
- Inside that cleanup: stop maintenance, cancel and join tracked refills, snapshot and clear the maps under the lock, then
  reap every handle concurrently within `drain_timeout_seconds` (monotonic). Past the deadline log an "overdue cleanup"
  WARNING (even if OS exit is pending), still await every reap, and raise the first cleanup failure only after all handles
  are processed. Pool close never acquires resources.
- Run the maintenance loop and every tracked background task in an empty `contextvars.Context()` (spec §2 **A**).
- Healthy workers are still stopped with `handle.kill()` here — TASK-6583 swaps in graceful retirement.

**NOT in scope**: graceful EOF / SIGTERM retirement (TASK-6583); slot accounting and the injected clock (TASK-6584);
handle-level fd/shm fixes (TASK-6578).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py` | MODIFY | Add `WorkerConfig.drain_timeout_seconds` |
| `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` | MODIFY | Fenced, coalesced, bounded shutdown; empty task contexts; closed-pool rejection in `acquire` |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | Shutdown race, double close, cancelled close, closed admission, context isolation |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# pool.py imports today (verified: pool.py:32-46): asyncio, concurrent.futures, contextlib, logging, os, time,
#   pathlib.Path, typing.Any/Optional, psutil, from .handle import WorkerBootstrapError, WorkerHandle,
#   from .protocol import WorkerConfig
import contextvars  # stdlib — NEW import in pool.py
# protocol.py already imports pydantic Field (verified: protocol.py:872-873 use Field(default=30_000, gt=0))
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py
class WorkerConfig(BaseModel):                                        # :837
    namespace_timeout_ms: int = Field(default=30_000, gt=0)           # :873  (insert below)
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py
class WorkerPool:                                                     # :110
    def __init__(self, config=None, output_dir=None, repl_kwargs=None, executor=None):  # :113
        self._restarts: dict[str, list[float]] = {}                   # :171 (last attribute set)
    async def _ensure_started(self) -> None:                          # :219  maintenance create_task at :230
    def _track_background(self, coro) -> asyncio.Task:                # :233
    async def acquire(self, session_id: str) -> WorkerHandle:         # :527  first stmt: await self._ensure_started()
    async def shutdown(self) -> None:                                 # :617
# test anchor: test_pool.py:28  def report_dir(tmp_path, monkeypatch):   fixture worker_config at :43
```

### Does NOT Exist
- ~~`WorkerConfig.drain_timeout_seconds`~~ — created here
- ~~`WorkerPool._closed`~~, ~~`WorkerPool._shutdown_task`~~ — private attributes created here
- ~~`WorkerPool.retire_session`~~, ~~`WorkerHandle.retire`~~ — TASK-6583
- ~~`WorkerPool(clock=...)`~~ — TASK-6584

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_pool.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py#WorkerConfig",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._ensure_started",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool._track_background",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.acquire",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/pool.py#WorkerPool.shutdown"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `shutdown()` keeps its signature `async def shutdown(self) -> None` (spec §3 M2 skeleton).
- The existing `_started = False` guard against in-flight top-ups (docstring at :618-634) must stay.
- `WorkerPoolExhaustedError` stays the capacity signal; a closed pool is a `RuntimeError` (spec §3 M3 `acquire` docstring).
- Existing idle-eviction and booting-spare tests (`test_pool.py:297,335`) must still pass.

---

## Implementation Blueprint

### Steps (in order)
1. Add the config field — *why*: one budget shared by every reap of one shutdown.
2. Add `_closed` / `_shutdown_task` and the `acquire()` fence — *why*: a shut-down pool must not resurrect.
3. Move the shutdown body into `_shutdown_once()` and shield it — *why*: cancelled callers must not leak children.
4. Pass `context=contextvars.Context()` to the two `create_task` sites — *why*: AC1 request weakrefs must expire.
5. Write the tests below.

### `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    namespace_timeout_ms: int = Field(default=30_000, gt=0)' protocol.py) — :873
# AFTER — insert below that line
    #: FEAT-1046: one monotonic budget through drain, control-pipe EOF, SIGTERM and the final forced kill of a
    #: retiring worker; a pool shutdown shares it across every child it drains at once. Host-side only.
    drain_timeout_seconds: float = Field(default=10.0, gt=0, description="Total budget through final kill escalation.")
```

### `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        self._restarts: dict[str, list[float]] = {}' pool.py) — :171
# AFTER — insert below that line
        #: FEAT-1046: set once by shutdown(); acquire() then rejects, and later shutdown() calls join the same task.
        self._closed = False
        self._shutdown_task: Optional[asyncio.Task] = None
```
```python
# occurrences: 1 (verified: grep -Fc '        await self._ensure_started()' pool.py) — first statement of acquire()
# BEFORE — insert above that line
        if self._closed:
            raise RuntimeError("WorkerPool is shut down; it accepts no new sessions")
```
```python
# occurrences: 1 (verified: grep -Fc '        self._maintenance_task = loop.create_task(self._maintenance_loop())' pool.py) — :230
        self._maintenance_task = loop.create_task(self._maintenance_loop(), context=contextvars.Context())
# and in _track_background (:233-238):
        task = asyncio.get_event_loop().create_task(coro, context=contextvars.Context())
```
```python
# occurrences: 1 (verified: grep -Fc '    async def shutdown(self) -> None:' pool.py) — :617
# REPLACE shutdown() (:617-656) with:
    async def shutdown(self) -> None:
        """Fence admission, retire healthy workers via EOF, escalate on deadline and join cleanup once."""
        self._closed = True
        self._started = False
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.get_event_loop().create_task(
                self._shutdown_once(), context=contextvars.Context()
            )
        await asyncio.shield(self._shutdown_task)

    async def _shutdown_once(self) -> None:
        """Stop maintenance and refills, then reap every worker within the drain budget."""
        deadline = time.monotonic() + self._config.drain_timeout_seconds
        # existing body, unchanged: cancel + await the maintenance task; cancel + gather tracked tasks;
        # under self._lock snapshot sessions + prewarmed into a local list and clear every map.
        # FILL IN: reap all handles concurrently (handle.kill()) bounded by the remaining budget;
        #          on expiry log WARNING "overdue cleanup" and keep awaiting; collect failures and raise the first
        #          after every handle was processed — bounded by AC6 (zero owned workers, no masked errors)
```
**Why this shape**: the docstring is the spec's M2 skeleton (TASK-6583 makes it true by swapping `kill()` for
`retire()`). The retained task makes double close and cancelled close safe without a second sweep.

### `packages/ai-parrot/tests/repl_worker/test_pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def report_dir(tmp_path, monkeypatch):' test_pool.py) — :28
# AFTER — add a new test class at module end (reuse report_dir / worker_config)
class TestSupervisedShutdown:
    async def test_concurrent_shutdown_runs_one_cleanup(self, worker_config, report_dir): ...   # FILL IN
    async def test_cancelled_shutdown_caller_still_reaps(self, worker_config, report_dir): ...  # FILL IN
    async def test_acquire_after_shutdown_raises_and_spawns_nothing(self, worker_config, report_dir): ...  # FILL IN
    async def test_maintenance_task_has_empty_context(self, worker_config, report_dir): ...     # FILL IN: request ContextVar sentinel absent
    def test_drain_timeout_must_be_positive(self): ...                                          # FILL IN: ValidationError for 0
```

### FILL IN checklist
- [ ] `_shutdown_once` concurrent bounded reap, overdue warning, first-failure raise — bounded by AC6
- [ ] five tests — bounded by spec §4 "Failed handoff … cancel close twice"

---

## Acceptance Criteria

- [ ] `WorkerConfig().drain_timeout_seconds == 10.0`; `0` or a negative value is rejected.
- [ ] Two concurrent `shutdown()` calls run one cleanup; a cancelled caller still leaves zero live workers.
- [ ] `acquire()` on a shut-down pool raises `RuntimeError` and spawns nothing.
- [ ] Pool background tasks run in an empty context; a request ContextVar set by the caller is not visible there.
- [ ] Existing pool tests still pass; `ruff check` clean on touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

See the blueprint test class. Use bounded event barriers and a request ContextVar sentinel (spec §4 Test Data).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — none in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6579 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any

**Blocked 2026-12-19 (execution 85f2ce71-7a56-4d0b-8744-819a1b8730f9), NOT closed.**
Engine validation fails because `tests/repl_worker/conftest.py` writes under the primary checkout's
`static/`, read-only in the sandbox (issue:43b5b164f696). No review has been recorded.
Code is already merged on the feature branch (ergo, us.amazon.ergo-1.0): do not re-implement. `test_transport.py` passes (7) with a writable `STATIC_DIR`.
