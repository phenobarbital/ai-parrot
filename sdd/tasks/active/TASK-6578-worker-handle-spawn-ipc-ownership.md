# TASK-6578: WorkerHandle spawn and IPC resource ownership

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 2 (A — process and IPC cleanup)**, AC6. This is the handle-side half of M2; TASK-6579 does the
pool side. A failed or cancelled `WorkerHandle.start()` can leak raw pipe descriptors or orphan a child that
finished spawning after its caller gave up, and `inject_dataframe()` can leak a shared-memory segment when the
encode is abandoned or the request cannot be built. Spec §8 leaves these as *suspected*: reproduce each one under a
test before changing its path. Stage A, no dependencies.

---

## Scope

**Ladder**: M2 · R7 · reuses `kill` at `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py:1212`, `asyncio.shield` · est. ~60 of M2's 110 LOC

- Write the reproducing tests first (failed `os.pipe` on the second call, failed `Popen`, cancellation before and
  after the spawn result, cancellation during encode, `InjectDfRequest` construction failure). Change only the paths
  a test proves leaky — spec §3 M2 "Exercise both suspected gaps before changing their paths".
- In `start()`: own all four raw pipe ends until each is handed off; on any failure (partial pipe creation,
  `Popen` error, cancellation) close every still-owned descriptor and re-raise the original error.
- Retain the spawn result until it is adopted or killed: when the awaiting coroutine is cancelled while the executor
  job runs, keep the executor future and kill + reap the child it returns (private `_late_spawn_task`, joined by
  `kill()`). Track the executor submission through completion even if its waiter is cancelled.
- Give the stdio, observer, readiness and stall tasks created in `start()` a separate empty
  `contextvars.Context()` (spec §2 **A**: no request capture in background tasks).
- In `inject_dataframe()`: shield the encode, claim the encoded result exactly once and unlink its segment from the
  host on abandoned encode, request-construction failure, send failure or acknowledgment. Keep the strict transport
  checks; `encode_dataframe` already unlinks on fill errors (`transport.py:153–167`) — do not duplicate that.
- Tests: balanced descriptors (`/proc/self/fd` count before/after), no leftover segment, original error propagated.

**NOT in scope**: pool shutdown / supervisor and `drain_timeout_seconds` (TASK-6579); graceful EOF retirement
`WorkerHandle.retire()` (TASK-6583); any new protocol frame (spec: no wire changes).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | MODIFY | Pipe ownership, late-spawn reaping, empty task contexts, unlink-once in `inject_dataframe` |
| `packages/ai-parrot/tests/repl_worker/test_handle.py` | MODIFY | Failed-handoff and cancellation tests |
| `packages/ai-parrot/tests/repl_worker/test_transport.py` | MODIFY | Abandoned-encode and request-failure shared-memory tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# handle.py already imports: asyncio, concurrent.futures, contextlib, functools, json, os, signal, subprocess, sys,
# threading, time, uuid; from typing import Any, BinaryIO, Optional   (verified: handle.py:1-64)
import contextvars  # stdlib — NEW import, handle.py does not import it today
from .transport import encode_dataframe, unlink_shm  # local import inside inject_dataframe (verified: handle.py:1102)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py
class WorkerHandle:                                                      # :175
    def __init__(self, config: Optional[WorkerConfig] = None, output_dir: Optional[str] = None,
                 repl_kwargs: Optional[dict[str, Any]] = None,
                 executor: Optional[concurrent.futures.Executor] = None): # :178
    self._proc: Optional[subprocess.Popen]          # set in start(); None before spawn
    self._executor / self._stdio_executor / self._lifecycle_executor  # :228 / :248 / :262 (lifecycle = kill path only)
    async def start(self) -> None:                                       # :321  os.pipe() x2 at :324-325
        def _spawn() -> subprocess.Popen: ...                            # :340
        self._proc = await loop.run_in_executor(self._executor, _spawn)  # :348
        self._stdio_task = loop.create_task(self._drain_stdio())         # :364
        self._observer_task = loop.create_task(self.observer.run())      # :371
        self._ready_task = loop.create_task(self._await_ready())         # :379
        self._bootstrap_stall_task = loop.create_task(self._watch_bootstrap_stall())  # :384
    async def _kill_process(self) -> None:                               # :842  (kill + wait on _lifecycle_executor)
    async def inject_dataframe(self, name: str, df: Any, *, strict: bool = False,
                               envelope: Optional[TransportEnvelope] = None,
                               max_bytes: Optional[int] = None) -> None:  # :1062
        encoded = await loop.run_in_executor(...)                       # :1108  request built :1112, send :1122, unlink in finally, known_vars :1132
    async def kill(self) -> None:                                        # :1212  joins tasks, closes pipes, shuts executors
# packages/ai-parrot/src/parrot/tools/repl_worker/transport.py
def encode_dataframe(df, name, *, strict=False, max_bytes=None) -> EncodedDataFrame  # :83 (unlinks on fill failure :153-167)
def unlink_shm(shm_name: str) -> None                                    # :300
# existing test anchors
#   test_handle.py:481     async def test_kill_leaves_no_ready_task_or_pending_reply(self, real_worker_config, report_dir):
#   test_transport.py:107  async def test_no_shm_leaks_after_inject(self, real_worker_config, sample_df, repl_output_dir):
```

### Does NOT Exist
- ~~`WorkerHandle._reap_late_spawn`~~ / ~~`_late_spawn_task`~~ — D2 query returns nothing; this task creates the private task attribute
- ~~`WorkerHandle.retire`~~ — created by TASK-6583
- ~~`WorkerConfig.drain_timeout_seconds`~~ — created by TASK-6579
- ~~a host fallback / replay of user code on spawn failure~~ — forbidden (spec AC6)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/handle.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_handle.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_transport.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.start",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.inject_dataframe",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.kill"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Never run the reap of a late child on `self._executor` — use `self._lifecycle_executor` (deadlock note at handle.py:250-262).
- `loop.create_task(coro, context=contextvars.Context())` is available on the 3.12 venv.
- A cancelled caller must still see `CancelledError`; a failed spawn must still raise its original exception.
- Keep the fd handoff order: close the child's ends only after `Popen` returned, then `os.fdopen` the parent's ends.

---

## Implementation Blueprint

### Steps (in order)
1. Add the reproducing tests and run them red — *why*: spec §8 forbids speculative fixes.
2. Rewrite the pipe/spawn section of `start()` with an ownership list — *why*: partial pipe creation leaks today.
3. Shield the spawn future and retain it on cancellation — *why*: AC6 "no orphan processes".
4. Pass an empty context to the four `create_task` calls — *why*: AC1 weakrefs to request frames must expire.
5. Make `kill()` await `_late_spawn_task` — *why*: owner shutdown must leave zero children.
6. Restructure `inject_dataframe()` so request construction sits inside the unlink `try` — *why*: AC6 shared segments.

### `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    async def start(self) -> None:' packages/ai-parrot/src/parrot/tools/repl_worker/handle.py)
# REPLACE the body from `to_worker_r, to_worker_w = os.pipe()` (:324) through the two os.fdopen() calls (:353)
        owned: list[int] = []
        try:
            to_worker_r, to_worker_w = os.pipe()
            owned += [to_worker_r, to_worker_w]
            from_worker_r, from_worker_w = os.pipe()
            owned += [from_worker_r, from_worker_w]
            # argv + _spawn() exactly as today (:327-346; argv starts :327)
            spawn_future = loop.run_in_executor(self._executor, _spawn)
            try:
                self._proc = await asyncio.shield(spawn_future)
            except asyncio.CancelledError:
                self._late_spawn_task = loop.create_task(
                    self._reap_late_spawn(spawn_future), context=contextvars.Context()
                )
                raise
            # FILL IN: close the child's ends, fdopen the parent's ends, removing each fd from `owned`
            #          as soon as it is closed or adopted — bounded by AC6 (balanced descriptors, no double close)
        except BaseException:
            for fd in owned:
                with contextlib.suppress(OSError):
                    os.close(fd)
            raise

    async def _reap_late_spawn(self, spawn_future: asyncio.Future) -> None:
        """Kill and reap a child whose spawn completed after its caller was cancelled."""
        # FILL IN: await spawn_future (suppress its exception); if it returned a Popen, kill() and wait()
        #          it on self._lifecycle_executor — bounded by "never on self._executor"
```
**Why this shape**: the ownership list makes every failure path close exactly the descriptors still owned, and the
shielded future keeps the executor job's result reachable after cancellation. Keep the signature of `start()`.

```python
# occurrences: 1 each (verified: grep -Fc on each line in handle.py) — :364, :371, :379, :384
# REPLACE each loop.create_task(<coro>) in start() with:
        self._stdio_task = loop.create_task(self._drain_stdio(), context=contextvars.Context())
        # same for self.observer.run(), self._await_ready(), self._watch_bootstrap_stall()
```

```python
# occurrences: 1 (verified: grep -Fc '    async def kill(self) -> None:' handle.py) — :1212
# AFTER — insert as the first statement after kill()'s docstring
        late = getattr(self, "_late_spawn_task", None)
        if late is not None:
            # FILL IN: await it (shielded, exceptions suppressed) and clear the attribute — bounded by AC6
            pass
```

```python
# occurrences: 1 (verified: grep -Fc '        encoded = await loop.run_in_executor(' handle.py) — :1108
# REPLACE :1108-1132 (encode → request → send → unlink → known_vars) with:
        encode_future = loop.run_in_executor(
            self._executor,
            functools.partial(encode_dataframe, df, name, strict=strict, max_bytes=max_bytes),
        )
        try:
            encoded = await asyncio.shield(encode_future)
        except asyncio.CancelledError:
            # FILL IN: add a done-callback on encode_future that unlinks a late block exactly once and never
            #          raises (an executor may already be shut down) — bounded by AC6 (no shared segment survives)
            raise
        try:
            request = InjectDfRequest(
                name=name, format=encoded.format, shm_name=encoded.shm_name, size=encoded.size,
                payload=encoded.payload, strict=strict, envelope=envelope,
            )
            await self._send(request, timeout_s=self._namespace_timeout_s)
        finally:
            if encoded.shm_name is not None:
                await asyncio.shield(loop.run_in_executor(self._executor, unlink_shm, encoded.shm_name))
        self.known_vars = sorted(set(self.known_vars) | {name})
```
**Why**: today the request is built outside the `try`, so a construction error leaks the segment; a cancelled
encode leaks the block created after the caller left. A strict refusal still raises from the encode, before any block.

### `packages/ai-parrot/tests/repl_worker/test_handle.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    async def test_kill_leaves_no_ready_task_or_pending_reply(self, real_worker_config, report_dir):' test_handle.py) — :481
# AFTER — add a new test class at module end (reuse real_worker_config / report_dir fixtures)
class TestStartResourceOwnership:
    async def test_popen_failure_closes_all_pipe_fds(self, real_worker_config, report_dir, monkeypatch):
        """A failing Popen leaves the descriptor count unchanged and re-raises the OSError."""
        # FILL IN: count os.listdir("/proc/self/fd") before/after; monkeypatch subprocess.Popen to raise OSError

    async def test_second_pipe_failure_closes_first_pair(self, real_worker_config, report_dir, monkeypatch):
        """os.pipe() failing on its second call closes the first pair."""
        # FILL IN

    async def test_cancelled_start_reaps_late_child(self, real_worker_config, report_dir):
        """Cancelling start() mid-spawn never leaves a live child after kill()."""
        # FILL IN: gate _spawn with a threading.Event, cancel, release, await handle.kill(), assert pid gone
```

### `packages/ai-parrot/tests/repl_worker/test_transport.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    async def test_no_shm_leaks_after_inject(self, real_worker_config, sample_df, repl_output_dir):' test_transport.py) — :107
# AFTER — add below that test (same class, same shm-baseline technique)
    async def test_cancelled_encode_unlinks_late_segment(self, real_worker_config, sample_df, repl_output_dir):
        """A caller cancelled during encode leaves no shared-memory block behind."""
        # FILL IN

    async def test_request_construction_failure_unlinks_segment(self, real_worker_config, sample_df, repl_output_dir, monkeypatch):
        """An InjectDfRequest error unlinks the segment and propagates the original error."""
        # FILL IN
```

### FILL IN checklist
- [ ] `start()` fd handoff — remove each fd from `owned` when closed/adopted; bounded by AC6
- [ ] `_reap_late_spawn` — kill + wait on `_lifecycle_executor`; bounded by AC6 and the deadlock note
- [ ] `kill()` joins `_late_spawn_task`; bounded by AC6 "zero owned tasks"
- [ ] `inject_dataframe` late-block callback — unlink once, never raise; bounded by AC6
- [ ] five tests above — red before the fix, green after

---

## Acceptance Criteria

- [ ] Every reproducing test fails on the base commit or is recorded in the Completion Note as "gap not reproduced, path unchanged".
- [ ] Failed pipe/Popen and cancelled start leave balanced descriptors and no live child; the original error propagates.
- [ ] Abandoned encode, request-construction failure, send failure and ACK each unlink the segment exactly once.
- [ ] Background tasks of a handle run in an empty `contextvars.Context()`.
- [ ] Existing `test_handle.py` / `test_transport.py` tests still pass; `ruff check` is clean on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_handle.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_transport.py -q`

---

## Test Specification

See the test blocks in the Implementation Blueprint. Fixtures: per-test descriptor and shared-memory baselines,
bounded event barriers (spec §4 Test Data).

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
9. **Close the task** with `parrot sdd task close TASK-6578 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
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
Code is NOT merged. It is held for recovery review (kimi-k3; attempts 1af4b93bde5249708586c2d113d68c09 and e8e0d8bb50bc49bdb8ee0ddc3d38d629); do not discard. `test_transport.py` passes (9) on attempt 2 with a writable `STATIC_DIR`.
