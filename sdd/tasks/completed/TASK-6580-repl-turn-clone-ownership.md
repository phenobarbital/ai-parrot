# TASK-6580: Clone ownership primitives — ReplTurn, PythonREPLTool.aclose and conditional hook clearing

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6579
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 1 (A — clone ownership)**, §2 **A**, Integration Points (PythonPandasTool, DatasetManager), AC1.
A turn creates a `PythonPandasTool` session clone whose private `WorkerPool` is never shut down, and the
DatasetManager keeps strong references to the clone's callbacks. This task builds the shared primitives both owners
use: `ReplTurn` (the async context that owns exactly one clone and its exact hook objects), `PythonREPLTool.aclose()`
(close the owned pool once; never acquire) and `DatasetManager._clear_repl_hooks()` (clear only identical slot values).
TASK-6581 (PandasAgent direct mirror) and TASK-6582 (AgentTalk) wire them in.

---

## Scope

**Ladder**: M1 · R7 · reuses `shutdown` at `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:617`, `contextlib.AsyncExitStack` · est. ~70 of M1's 115 LOC

- `PythonREPLTool.aclose()`: close an existing owned pool once (`await pool.shutdown()` from TASK-6579) and mark the
  tool closed; a second call is a no-op. Never acquire (an unused tool creates nothing). In-process mode drops its
  `InProcessHandle` only. Only the root tool (built by `__init__`) shuts down its own `_repl_executor`; a clone
  borrows the executor and never shuts it down. After close, `_acquire_worker_pool()` rejects with `RuntimeError`.
- `create_session_clone()`: copy the EFFECTIVE worker config with `prewarm_pool_size=0` (private turn pools hold no
  spares — spec §2 B "Clamp … private turn spares to zero"), using `default_worker_config()` when the source has none;
  never mutate the source's config. Mark the clone as not owning the executor.
- `ReplTurn(tool, manager)`: `__aenter__` creates the clone (no worker acquisition) and returns it; on a failure
  inside `__aenter__` clean up partial setup and re-raise. A private `_install_hooks(callback)` installs `callback` and
  the clone's bound `snapshot` getter on the manager and records the exact objects. `__aexit__` clears only those exact
  objects via `_clear_repl_hooks`, awaits the clone's `aclose()` through a shielded, retained task, discards clone-only
  locals/frames/results by rebinding (never `.clear()` a container shared with the manager such as `dataframes`), and
  never masks the original exception or a cancellation; a close failure is raised only when the body succeeded.
- `DatasetManager._clear_repl_hooks(callback, getter)`: compare each slot with `is` and clear it independently; a newer
  binding installed by a later turn is preserved. Not exposed as an LLM tool (underscore prefix keeps it out of
  `get_tools()`).
- Tests: real clone + synthetic manager in `test_pool.py` (spec §4 "direct mirror … real clone and synthetic
  manager"), in-process close in `test_inprocess.py`.

**NOT in scope**: wiring `ReplTurn` into `PandasAgent` (TASK-6581) or `AgentTalk` (TASK-6582); lease return in `aclose`
(TASK-6585); graceful retirement / `end_session` (TASK-6583).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | `aclose()`, closed-owner rejection, root-executor ownership flag |
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | MODIFY | `ReplTurn`; clone config with zero spares; clone ownership flags |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `_clear_repl_hooks()` |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | ReplTurn with a real worker clone and a synthetic manager |
| `packages/ai-parrot/tests/repl_worker/test_inprocess.py` | MODIFY | In-process `aclose` / double close / unused clone |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.pythonrepl import PythonREPLTool, default_worker_config  # verified: pythonrepl.py:112,139
from parrot.tools.pythonpandas import PythonPandasTool                    # verified: pythonpandas.py:43
from parrot.tools.dataset_manager.tool import DatasetManager              # verified: dataset_manager/tool.py:802
# pythonpandas.py imports today (verified: :1-9): contextlib, ContextVar, typing Optional/Dict/Any/Iterator/List/
#   Mapping/TYPE_CHECKING, pandas, lazy_import, AbstractTool, PythonREPLTool/PythonREPLArgs, NamespaceTimeoutError/
#   WorkerBootstrapError — NEW in pythonpandas.py: import asyncio, import contextvars, from types import TracebackType
# pythonrepl.py imports WorkerConfig/WorkerPool lazily inside functions (verified: :126, :323, :945) — keep it lazy
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/pythonrepl.py
def default_worker_config() -> "WorkerConfig":                         # :112
class PythonREPLTool(AbstractTool):                                    # :139
    self._repl_executor = ThreadPoolExecutor(...)                      # :328 (root tool only)
    self._session_id = f"pythonrepl-{uuid.uuid4().hex}"                # :345
    self._worker_config = worker_config                                # :346
    self._worker_pool = None                                           # :347
    self._inprocess_handle = None                                      # :356
    async def _acquire_worker_pool(self):                              # :928
    async def _get_worker_handle(self):                                # :962
    def _get_inprocess_handle(self):                                   # :992
    async def snapshot(self) -> Dict[str, Any]:                        # :1160
# packages/ai-parrot/src/parrot/tools/pythonpandas.py
class PythonPandasTool(PythonREPLTool):                                # :43
    def redirect_to(self, session_tool) -> Iterator["PythonPandasTool"]:   # :231
    def create_session_clone(self, dataset_manager: Optional["DatasetManager"] = None) -> "PythonPandasTool":  # :250
        clone._repl_executor = self._repl_executor                     # :324
        clone._worker_config = getattr(self, "_worker_config", None)   # :337
        clone._seeded_worker_handle_id = None                          # :348
        clone.dataframes = {} / clone.df_locals = dict(self.df_locals) # :370 / :381  (dm branch rebinds dataframes to the DM's dict)
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):                                 # :802
    self._on_change_callback: Optional[Callable[[], None]] = None       # :952
    self._repl_locals_getter: Optional[Callable[[], Awaitable[Dict[str, Any]]]] = None  # :957
    def set_on_change(self, callback: Callable[[], None]) -> None:      # :1337
    def set_repl_locals_getter(self, getter: Callable[[], Awaitable[Dict[str, Any]]]) -> None:  # :1341
# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py
async def WorkerPool.shutdown(self) -> None                            # :617 (bounded + coalesced after TASK-6579)
# test anchors: test_pool.py:28 def report_dir(...); test_inprocess.py:171 async def test_killed_handle_is_replaced(inprocess_tool):
```

### Does NOT Exist
- ~~`ReplTurn`~~, ~~`DatasetManager._clear_repl_hooks`~~, ~~`PythonREPLTool.aclose`~~ — D1 query empty; created here
  (the default `AbstractTool._close` at `abstract.py:714` only resets an open flag — do not reuse it as the pool close)
- ~~`PythonREPLTool.end_session`~~ — TASK-6583;  ~~`_repl_lease_provider`~~ — TASK-6585
- ~~`DatasetManager.clear_hooks`~~ / any public hook-clearing tool — must stay private

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/pythonrepl.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/pythonpandas.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_pool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_inprocess.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool._acquire_worker_pool",
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.create_session_clone",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep `create_session_clone`'s signature (spec §3 M1 "Keep the existing clone factory signature").
- Bound methods are new objects per attribute access: store the exact `clone.snapshot` object you install, or the
  identity check in `_clear_repl_hooks` can never match.
- Clones bypass `__init__`: every new private attribute must be set in BOTH `PythonREPLTool.__init__` and
  `create_session_clone`, or read with `getattr(self, name, default)`.
- No `print`; use `self.logger` / module `logging.getLogger(__name__)`.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_repl_closed` / `_owns_repl_executor` / `_repl_turn_owned` in `__init__` and `aclose()` — *why*: one close, no acquisition.
2. Reject closed owners in `_acquire_worker_pool()` — *why*: a closed clone must never spawn again (AC1 "double close is safe").
3. Zero-spare config copy + ownership flags in `create_session_clone` — *why*: private turn pools hold no spares.
4. Add `ReplTurn` — *why*: one owner object shared by both turn owners.
5. Add `_clear_repl_hooks` — *why*: a borrower must not erase a newer turn's binding.
6. Tests.

### `packages/ai-parrot/src/parrot/tools/pythonrepl.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        self._inprocess_handle = None' pythonrepl.py) — :356
# AFTER — insert below that line
        #: FEAT-1046: lifecycle of this tool's worker resources. Only the instance built here owns its executor;
        #: session clones (create_session_clone) borrow it. ReplTurn sets _repl_turn_owned on its clone.
        self._repl_closed = False
        self._owns_repl_executor = True
        self._repl_turn_owned = False
```
```python
# occurrences: 1 (verified: grep -Fc '    async def _acquire_worker_pool(self):' pythonrepl.py) — :928
# BEFORE — insert above that line
    async def aclose(self) -> None:
        """Close an existing owned pool once or return a lease. Preserve borrowed executors and in-process behavior."""
        if getattr(self, "_repl_closed", False):
            return
        self._repl_closed = True
        pool, self._worker_pool = self._worker_pool, None
        self._inprocess_handle = None
        if pool is not None:
            await pool.shutdown()
        # FILL IN: when getattr(self, "_owns_repl_executor", False) shut down self._repl_executor (wait=False);
        #          never for a clone — bounded by spec §2 A "Only the root tool shuts down its own executor"

# and as the first statement of _acquire_worker_pool() (after its docstring):
        if getattr(self, "_repl_closed", False):
            raise RuntimeError("PythonREPLTool is closed; its worker pool cannot be reacquired")
```
**Why**: `aclose` never touches a worker when `_worker_pool is None` (spec: "Closing an unused tool must never trigger
acquisition"). TASK-6585 extends `aclose` with the lease return; keep this signature.

### `packages/ai-parrot/src/parrot/tools/pythonpandas.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        clone._worker_config = getattr(self, "_worker_config", None)' pythonpandas.py) — :337
# REPLACE that line with:
        from .pythonrepl import default_worker_config  # noqa: PLC0415 - mirrors the lazy pattern in pythonrepl.py

        effective = getattr(self, "_worker_config", None) or default_worker_config()
        # Private turn pools hold no spares (spec §2 B); never mutate the source's config.
        clone._worker_config = effective.model_copy(update={"prewarm_pool_size": 0})
        clone._repl_closed = False
        clone._owns_repl_executor = False
        clone._repl_turn_owned = False
```
```python
# occurrences: 1 (verified: grep -Fc '    def create_session_clone(' pythonpandas.py) — :250 ; add ReplTurn at module END
class ReplTurn:
    """Own only the clone created here and its exact hook references."""

    def __init__(self, tool: PythonPandasTool, manager: Optional["DatasetManager"]) -> None:
        """Capture the source and authorized manager without acquiring a worker."""
        self._tool = tool
        self._manager = manager
        self._clone: Optional[PythonPandasTool] = None
        self._hooks: Optional[tuple[Any, Any]] = None
        self._close_task: Optional[asyncio.Task] = None

    async def __aenter__(self) -> PythonPandasTool:
        """Create an isolated clone and clean up partial setup on failure."""
        clone = self._tool.create_session_clone(dataset_manager=self._manager)
        clone._repl_turn_owned = True
        self._clone = clone
        return clone

    def _install_hooks(self, callback: Any) -> None:
        """Install the change callback and the clone's snapshot getter on the manager, recording both objects."""
        # FILL IN: getter = self._clone.snapshot (store THIS object); manager.set_on_change(callback);
        #          manager.set_repl_locals_getter(getter); self._hooks = (callback, getter) — no-op without manager

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                        tb: TracebackType | None) -> None:
        """Detach owned hooks, await close and preserve cancellation and errors."""
        # FILL IN: (1) manager._clear_repl_hooks(*self._hooks) when hooks were installed;
        #          (2) self._close_task = loop.create_task(clone.aclose(), context=contextvars.Context());
        #              await asyncio.shield(it); on CancelledError keep the task referenced and re-raise;
        #          (3) rebind clone-only containers (locals, globals, df_locals, dataframes) to new empty ones;
        #          (4) a close error propagates only when exc is None, else log it — bounded by AC1
        return None
```
**Why this shape**: signatures are the spec §3 M1 skeleton. `_install_hooks` is private because the spec declares no
public hook API; owners call it after entering redirects ("Enter the clone's async context before installing
redirects and callbacks").

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    def set_repl_locals_getter(self, getter: Callable[[], Awaitable[Dict[str, Any]]]) -> None:' dataset_manager/tool.py) — :1341
# AFTER — insert below set_repl_locals_getter()'s body, before def drain_artifacts (:1351)
    def _clear_repl_hooks(self, callback: Callable[[], None], getter: Callable[[], Awaitable[dict[str, Any]]]) -> None:
        """Clear only identical slot values. Never expose this helper as a tool."""
        if self._on_change_callback is callback:
            self._on_change_callback = None
        if self._repl_locals_getter is getter:
            self._repl_locals_getter = None
```

### `packages/ai-parrot/tests/repl_worker/test_pool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def report_dir(tmp_path, monkeypatch):' test_pool.py) — :28 ; add class at module end
class TestReplTurnOwnership:
    async def test_turn_closes_private_pool_and_children(self, report_dir): ...   # FILL IN: real PythonPandasTool, synthetic DatasetManager; PID gone after exit
    async def test_unused_clone_spawns_nothing(self, report_dir): ...             # FILL IN
    async def test_newer_hooks_are_preserved(self, report_dir): ...               # FILL IN
    async def test_partial_setup_failure_installs_nothing(self, report_dir): ...  # FILL IN
    async def test_clone_config_has_zero_spares_and_source_untouched(self, report_dir): ...  # FILL IN: implicit + explicit config
    async def test_manager_and_frames_weakrefs_expire_after_gc(self, report_dir): ...        # FILL IN
```
### `packages/ai-parrot/tests/repl_worker/test_inprocess.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'async def test_killed_handle_is_replaced(inprocess_tool):' test_inprocess.py) — :171 ; add below
async def test_aclose_inprocess_is_idempotent_and_never_acquires(inprocess_tool): ...  # FILL IN
```

### FILL IN checklist
- [ ] `aclose` root-only executor shutdown — spec §2 A
- [ ] `ReplTurn._install_hooks` / `__aexit__` — AC1 (zero clone children, hooks, tasks; weakrefs expire)
- [ ] seven tests

---

## Acceptance Criteria

- [ ] After `ReplTurn` exits, the clone's private pool is shut down (zero children), its hooks are cleared, a newer binding survives.
- [ ] A clone that never ran REPL creates no pool and no worker; double `aclose()` is safe; a closed tool never reacquires.
- [ ] A clone's config has `prewarm_pool_size == 0` for implicit and explicit sources; the source config is unchanged.
- [ ] The root tool's executor is shut down by its own `aclose()`; a clone's `aclose()` leaves the shared executor running.
- [ ] Original exceptions and cancellations propagate through `ReplTurn`; `ruff check` clean on touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_inprocess.py -q`

---

## Test Specification

See the blueprint test blocks. Fixtures: synthetic frames, weak references + explicit `gc.collect()`, a request
ContextVar sentinel (spec §4 Test Data).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6579` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6580 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6580
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 72b1e8fb3731d392d633ee5a19dd6c7dc3fd6a2a
- Closed at (UTC): 2026-12-19T03:36:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 777.7s · Tokens: 6073916 in / 148091 out |
