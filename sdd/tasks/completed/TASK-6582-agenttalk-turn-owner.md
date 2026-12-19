# TASK-6582: AgentTalk HTTP turn owner

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6580
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 1**, Integration Points row **AgentTalk (Turn owner)**, §8 resolved questions on SSE and background
continuations, AC1. `AgentTalk._bind_session_datasets()` creates a REPL clone per HTTP turn and wires DatasetManager
callbacks to it, but the turn stack is a synchronous `ExitStack` that never closes the clone's pool. This task switches
the turn stack to `AsyncExitStack` and makes the turn own its clone through `ReplTurn` (TASK-6580), on normal entry and on
HITL resume, so the private pool is closed when the turn's `finally` runs — inside the agent's HTTP request lock.

---

## Scope

**Ladder**: M1 · R7 · reuses `AsyncExitStack` and `ReplTurn` (TASK-6580) · est. ~20 of M1's 115 LOC

- Change `_bind_session_datasets(..., turn_scope: contextlib.ExitStack, ...)` (:1587) to `contextlib.AsyncExitStack`
  (spec §3 M1 skeleton: "M1 replaces only the stack type in the existing binder").
- In the binder: create the clone with `await turn_scope.enter_async_context(ReplTurn(original_pandas_tool, dm))`
  (replacing the direct `create_session_clone` call at :1642), then enter `session_data_tool_scope` and `redirect_to`,
  then install the change callback via `turn._install_hooks(lambda: self._sync_session_pandas(session_pandas_tool, dm))`
  instead of `dm.set_on_change(...)` / `dm.set_repl_locals_getter(...)`. Keep the PBAC filtering and table eviction order.
- In the request method: `turn_scope = contextlib.ExitStack()` (:2754) → `contextlib.AsyncExitStack()` and
  `turn_scope.close()` (:3046) → `await turn_scope.aclose()`, still inside the existing `finally` that resets the web
  session ContextVar (the reset stays in the task that set it).
- Verify (tests) the three ownership edges from spec §2: SSE — the stream completes or is abandoned before the
  `finally` runs (`_handle_stream_response` is awaited inline at :2832); background acknowledgment — the continuation task
  created at :2385 owns the lock and the turn, so the clone closes when the continuation ends, not when `post` returns;
  HITL resume (:2792) binds a fresh turn. Change code only where a test shows the clone escaping.

**NOT in scope**: identity-bound leases and access revision (TASK-6588); registry wiring (TASK-6587); the model tool (TASK-6591).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Async turn stack; `ReplTurn` in `_bind_session_datasets` |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | JSON, HITL, SSE disconnect, early generator close, background ack |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import contextlib                                      # verified: agent.py:9
from ..bots.data import PandasAgent                    # local import inside the binder (verified: agent.py:1603)
from parrot.tools.pythonpandas import ReplTurn         # created by TASK-6580 — import locally next to the PandasAgent import
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _ignore_dataset_change() -> None:                                  # :378
class AgentTalk(SafeUploadMixin, BaseView):                            # :384
    def _sync_session_pandas(session_tool, dm):                        # :1103 (staticmethod)
    async def _bind_session_datasets(self, agent: AbstractBot, request_session: Any,
                                     dataset_context: Optional[str], turn_scope: contextlib.ExitStack,
                                     *, evict_tables: bool = True) -> None:   # :1582 (turn_scope param :1587)
        await self._filter_datasets_for_user(user_dataset_manager)    # :1616
        session_pandas_tool = original_pandas_tool.create_session_clone(dataset_manager=dm)  # :1642
        turn_scope.enter_context(agent.session_data_tool_scope(session_pandas_tool))  # :1646
        turn_scope.enter_context(original_pandas_tool.redirect_to(session_pandas_tool))  # :1650
        dm.set_on_change(lambda: self._sync_session_pandas(session_pandas_tool, dm))     # :1653
        dm.set_repl_locals_getter(session_pandas_tool.snapshot)       # :1654
    async def post(self):                                              # :2276 (background continuation task :2385)
    async def _run_locked(self, agent, *, runner=None, **kwargs) -> web.Response:   # :2539 — holds agent._http_request_lock
    async def _post_with_agent(self, agent, ...):                      # :2581 — runs inside _run_locked
        turn_scope = contextlib.ExitStack()                            # :2754
        await self._bind_session_datasets(agent, request_session, dataset_context, turn_scope, evict_tables=False)  # :2792 (HITL resume)
        await self._bind_session_datasets(agent, request_session, dataset_context, turn_scope)  # :2803
        return await self._handle_stream_response(...)                 # :2832 (SSE, awaited inline)
                turn_scope.close()                                     # :3046 (inside finally)
    async def _handle_stream_response(...)                             # :3714
# test anchor: test_dataset_context_profiles.py:808 async def test_session_repl_is_invisible_to_other_callers() -> None:
```

### Does NOT Exist
- ~~`AgentTalk._close_turn`~~ / any new public handler method — none is declared by the spec
- ~~`ReplSessionKey` use in the handler~~ — TASK-6588
- ~~a second turn stack for streaming~~ — the single request stack is closed in the existing `finally`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._bind_session_datasets",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The instance lock (`_run_locked`) must be held through materialization, stream completion/abandonment and cleanup:
  never close the turn stack outside the locked call.
- `AsyncExitStack.enter_context` keeps accepting the existing synchronous scopes (catalog, tool scope, redirect,
  `collect_auth_requirements`, `track_turn`).
- A failed binder after the clone was entered must still close it: entering through the stack guarantees that.

---

## Implementation Blueprint

### Steps (in order)
1. Change the parameter type and the clone creation in the binder — *why*: the turn owns the clone (AC1).
2. Change the request stack and its close — *why*: `aclose` is async.
3. Write the four profile tests; only patch further if one shows an escaping clone.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        turn_scope: contextlib.ExitStack,' agent.py) — :1587
        turn_scope: contextlib.AsyncExitStack,
```
```python
# occurrences: 1 (verified: grep -Fc '            session_pandas_tool = original_pandas_tool.create_session_clone(' agent.py) — :1642
# REPLACE :1642-1654 (clone creation through the two dm.set_* calls) with:
            from parrot.tools.pythonpandas import ReplTurn  # noqa: PLC0415 - same lazy pattern as PandasAgent above

            turn = ReplTurn(original_pandas_tool, dm)
            session_pandas_tool = await turn_scope.enter_async_context(turn)
            # Bound to this request only; turn_scope unbinds it. The shared registry is never written.
            turn_scope.enter_context(agent.session_data_tool_scope(session_pandas_tool))
            if not getattr(agent, "_dataset_router_enabled", False):
                turn_scope.enter_context(original_pandas_tool.redirect_to(session_pandas_tool))
            if dm:
                turn._install_hooks(lambda: self._sync_session_pandas(session_pandas_tool, dm))
```
```python
# occurrences: 1 (verified: grep -Fc '        turn_scope = contextlib.ExitStack()' agent.py) — :2754
        turn_scope = contextlib.AsyncExitStack()
# occurrences: 1 (verified: grep -Fc '                turn_scope.close()' agent.py) — :3046
                await turn_scope.aclose()
```
**Why**: these are the only three edits the spec's "replaces only the stack type" allows; the docstring of the binder
stays accurate.

### `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'async def test_session_repl_is_invisible_to_other_callers() -> None:' test_dataset_context_profiles.py) — :808
# AFTER — add tests at module end (same PandasAgent(python_repl_execution_mode="inprocess") pattern)
@pytest.mark.asyncio
async def test_json_turn_closes_its_clone() -> None: ...              # FILL IN: aclose spy on the clone
@pytest.mark.asyncio
async def test_hitl_resume_binds_and_closes_a_fresh_clone() -> None: ...  # FILL IN
@pytest.mark.asyncio
async def test_sse_disconnect_and_early_close_close_the_clone() -> None: ...  # FILL IN: both finish policies
@pytest.mark.asyncio
async def test_background_ack_leaves_ownership_with_continuation() -> None: ...  # FILL IN
```

### FILL IN checklist
- [ ] four profile tests — AC1 (zero clone children/hooks/tasks before owner teardown)

---

## Acceptance Criteria

- [ ] Every HTTP turn (JSON, HITL resume, SSE complete/abandoned, early generator close, background) closes its clone exactly once.
- [ ] The clone closes while the agent's HTTP request lock is still held.
- [ ] A newer turn's DatasetManager callbacks are never cleared by an older turn's exit.
- [ ] Existing profile tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`

---

## Test Specification

See the blueprint. Spy on `PythonREPLTool.aclose` (or assert the clone's `_repl_closed`) rather than spawning workers.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6580` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6582 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6582
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: b23968cd09156df5a67c5b1eddf0803650f30270
- Closed at (UTC): 2026-12-19T09:14:59+00:00
- Fix commits: b23968cd09156df5a67c5b1eddf0803650f30270

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
