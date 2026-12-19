# TASK-6581: PandasAgent direct-call turn owner

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6580
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 1**, Integration Points row **PandasAgent (Direct owner)**, AC1. A direct (sessionless) PandasAgent
call builds a private mirror manager and a REPL clone inside `_catalog_snapshot_operation()` but never closes the clone,
so its private pool and maintenance task outlive the call. This task makes the agent the owner of that clone through
`ReplTurn` (TASK-6580), and makes `PandasAgent.cleanup()` close the ROOT tool's pool and executor once.

---

## Scope

**Ladder**: M1 · R7 · reuses `AsyncExitStack` and `ReplTurn` (TASK-6580) · est. ~25 of M1's 115 LOC

- In `_catalog_snapshot_operation()` replace the synchronous `contextlib.ExitStack()` (:950) with
  `contextlib.AsyncExitStack()`. For the direct-mirror branch only: enter `ReplTurn(shared_tool, manager)` with
  `enter_async_context` BEFORE `session_data_tool_scope` / `redirect_to`, then install the change callback through
  `ReplTurn._install_hooks(self._sync_dataframes_from_dm)` instead of calling `manager.set_on_change` /
  `set_repl_locals_getter` directly. LIFO unwinding then restores ContextVars first and closes the clone last, after the
  final result read. A bound session manager (an outer HTTP binding) is borrowed: never create or close a clone there.
- Keep `ask_stream()`'s existing contract: it pins and separately closes its inner iterator, and
  `_ask_stream_with_refresh()` resets step-local ContextVars in the task that set them. Only change it if a test
  proves the clone outlives an early-closed stream (spec "Close stream iterators explicitly on early exit").
- In `cleanup()`: before `super().cleanup()`, `await aclose()` every ROOT `PythonPandasTool` the agent owns (registered
  in `tool_manager` or held in `_deferred_data_tools` for router agents) — never a session override from
  `_session_pandas_tool_var`. Preserve the catalog-snapshot drain and the `try/finally` chaining.
- Tests in the router suite: direct call with router on and off closes its clone (no live pool after the call),
  a no-REPL call creates no worker, an error or cancellation inside the call still closes the clone, `cleanup()` closes
  the root tool once.

**NOT in scope**: the HTTP owner (TASK-6582); per-agent settings (TASK-6586); the `end_repl_session` tool (TASK-6591).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Async stack + `ReplTurn` in the direct mirror; root-tool close in `cleanup()` |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | Direct-owner lifecycle tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from ..tools.pythonpandas import PythonPandasTool   # verified: data.py:33 — extend to: PythonPandasTool, ReplTurn
import contextlib                                   # verified: data.py:16 (AsyncExitStack via contextlib.AsyncExitStack)
from parrot.tools.pythonpandas import ReplTurn      # created by TASK-6580 (pythonpandas.py, module end)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):                     # :522
    self._session_pandas_tool_var: ContextVar[Optional[PythonPandasTool]]  # :646
    self._deferred_data_tools: List[AbstractTool]                     # :645 region (router agents)
    def _bound_session_dataset_manager(self) -> Optional[DatasetManager]:  # :703
    async def _close_catalog_snapshots(self) -> None:                 # :855
    async def cleanup(self) -> None:                                  # :870  (try: _close_catalog_snapshots / finally: super().cleanup())
    @contextlib.asynccontextmanager
    async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:   # :938
        with contextlib.ExitStack() as scope:                         # :950
            shared_tool = self._get_python_pandas_tool()              # :959
            clone = shared_tool.create_session_clone(dataset_manager=manager)  # :961
            manager.set_on_change(self._sync_dataframes_from_dm)      # :965
            manager.set_repl_locals_getter(clone.snapshot)            # :966
    def _sync_dataframes_from_dm(self) -> None:                       # :1068
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:  # :2183
    _refresh_stack.enter_async_context(self._catalog_snapshot_operation())        # :2667 (only caller)
    def session_data_tool_scope(self, pandas_tool) -> Iterator[None]:  # :3739
    def _get_python_pandas_tool(self) -> Optional[PythonPandasTool]:  # :3747 (session override first!)
# packages/ai-parrot/src/parrot/bots/abstract.py
async def AbstractBot.cleanup(self) -> None                           # :7235
# created by TASK-6580
class ReplTurn:  __init__(tool, manager); async __aenter__() -> PythonPandasTool; _install_hooks(callback); async __aexit__(...)
async def PythonREPLTool.aclose(self) -> None
# test anchor: test_pandasagent_dataset_router.py:200 def test_router_enabled_defers_data_tools(sample_sales_df) -> None:
```

### Does NOT Exist
- ~~`PandasAgent.close_repl`~~ / ~~`PandasAgent.aclose`~~ — not part of this feature; cleanup goes through `cleanup()`
- ~~a public `ReplTurn.install_hooks`~~ — the hook installer is the private `_install_hooks`
- ~~`repl_pool_scope`~~ on PandasAgent — TASK-6586

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._catalog_snapshot_operation",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.cleanup"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_get_python_pandas_tool()` returns the SESSION override first — never use it in `cleanup()` to find the root tool.
- `AsyncExitStack.enter_context` still accepts the synchronous scopes, so only the stack type and the clone entry change.
- The pin/release of snapshots (`_pin_snapshots` / `_release_snapshots`) keeps its position inside the stack body.

---

## Implementation Blueprint

### Steps (in order)
1. Swap the stack type and enter `ReplTurn` first — *why*: spec "Enter the clone's async context before installing redirects and callbacks".
2. Install the callback through the turn — *why*: the turn must know the exact objects to clear.
3. Close root tools in `cleanup()` — *why*: spec §2 A "Only the root tool shuts down its own executor at bot cleanup".
4. Tests.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        with contextlib.ExitStack() as scope:' data.py) — :950
# REPLACE :950-972 (the stack and its body) with:
        async with contextlib.AsyncExitStack() as scope:
            if session_dm is not None:
                manager = session_dm  # borrowed outer binding: no clone created or closed here
            else:
                if not isinstance(own, DatasetManager) or self._own_data_catalog() is None:
                    yield
                    return
                manager = await self._build_direct_mirror(own)
                scope.enter_context(self.session_dataset_manager_scope(manager))
                shared_tool = self._get_python_pandas_tool()
                if shared_tool is not None:
                    turn = ReplTurn(shared_tool, manager)
                    clone = await scope.enter_async_context(turn)
                    scope.enter_context(self.session_data_tool_scope(clone))
                    if not self._dataset_router_enabled:
                        scope.enter_context(shared_tool.redirect_to(clone))
                    turn._install_hooks(self._sync_dataframes_from_dm)
            self._pin_snapshots(manager)
            try:
                await self._adopt_catalog_snapshots(manager)
                yield
            finally:
                self._release_snapshots(manager)
```
**Why**: identical behaviour except the clone is owned and closed by the stack (AC1).

```python
# occurrences: 1 (verified: grep -Fc '    async def cleanup(self) -> None:' data.py) — :870
# REPLACE cleanup() body with:
        try:
            await self._close_catalog_snapshots()
        finally:
            try:
                # FILL IN: collect ROOT PythonPandasTool instances from self.tool_manager.get_tools() and
                #          self._deferred_data_tools (dedupe by identity) and await tool.aclose() on each,
                #          logging (not raising) a failure so super().cleanup() still runs — bounded by spec §2 A
                pass
            finally:
                await super().cleanup()
```

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def test_router_enabled_defers_data_tools(sample_sales_df) -> None:' test_pandasagent_dataset_router.py) — :200
# AFTER — add tests at module end (reuse the module's _agent helper and sample_sales_df fixture)
async def test_direct_call_closes_its_clone(sample_sales_df) -> None: ...            # FILL IN: router on and off
async def test_direct_call_without_repl_creates_no_worker(sample_sales_df) -> None: ...  # FILL IN
async def test_failed_direct_call_still_closes_clone(sample_sales_df) -> None: ...   # FILL IN: error + cancellation
async def test_cleanup_closes_root_tool_once(sample_sales_df) -> None: ...           # FILL IN: aclose spy called once
```

### FILL IN checklist
- [ ] `cleanup()` root-tool collection and close — spec §2 A
- [ ] four tests — AC1

---

## Acceptance Criteria

- [ ] A direct call (router on and off) closes its clone on success, error and cancellation; no clone pool survives.
- [ ] A call that never runs REPL creates no worker.
- [ ] A bound session manager is borrowed: no clone is created or closed by `_catalog_snapshot_operation`.
- [ ] `cleanup()` awaits `aclose()` once per root tool and still runs the inherited cleanup on failure.
- [ ] Existing router-suite tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`

---

## Test Specification

See the blueprint. Prefer `python_repl_execution_mode="inprocess"` or an `aclose` spy so the suite needs no worker processes.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6580` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6581 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6581
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 771144fb6b3bcb4745e8fb707b1d7ecf72f13440
- Closed at (UTC): 2026-12-19T03:59:55+00:00
- Fix commits: 771144fb6b3bcb4745e8fb707b1d7ecf72f13440

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 499.5s · Tokens: 1884189 in / 7566 out |
| validation_caveat | Engine run at this commit was fully cached (issue:4653ba25864e). Direct pytest of the router file: 36 passed. |
