# TASK-5852: AgentTalk — request-local session DatasetManager for PandasAgent

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5850
**Assigned-to**: unassigned
**Discovered-from**: `issue:edfc35a915bf`

---

## Context

Spec §7 "Session-isolated REPL" and the FEAT-931 review finding `issue:edfc35a915bf`. AgentTalk calls
`agent.attach_dm(user_dataset_manager)` on the **shared** agent and, in `finally`, `agent.attach_dm(original)`.
Two overlapping AgentTalk requests on one PandasAgent therefore cross DatasetManagers:

- request B's `attach_dm(dm_b)` replaces request A's DatasetManager mid-turn (the FEAT-931 router's classifier
  `await` widens the window; the bundle snapshot in `_prepare_routed_request` only narrows it);
- request B's `finally` re-attaches the agent's own DatasetManager while A is still running;
- `UserObjectsHandler.configure_dataset_manager()` seeds a new session DM from `agent._dataset_manager`, which can be
  another user's PBAC-filtered DM;
- `attach_dm()` syncs the session's frames into the shared `PythonPandasTool` before the session clone exists.

The REPL is already request-local (`session_data_tool_scope`, TASK-5847/5850). This task does the same for the
DatasetManager, as the issue suggests: a ContextVar next to `_session_pandas_tool_var`.

---

## Scope

- `PandasAgent._dataset_manager` becomes a ContextVar-backed property: inside
  `session_dataset_manager_scope(dm)` it returns `dm`, elsewhere the agent's own DatasetManager. The setter (used by
  `__init__`, `attach_dm()`, tests and `interfaces/tools.py`) replaces the agent's own DatasetManager only.
- New `PandasAgent.session_dataset_manager_scope(dm)` context manager: binds `dm` for the current context; on exit
  unbinds it and re-derives the agent-level mirrors from the agent's own DatasetManager (what
  `attach_dm(original)` did), never masking the request's own exception.
- `_build_dataframe_info()` lists the request's frames (`_request_dataframes()`: the bound session DM's active
  frames, else `self.dataframes`), so the per-request prompt catalog matches the request's DatasetManager.
- AgentTalk (`_post_with_agent`): bind the session DM with `turn_scope.enter_context(
  agent.session_dataset_manager_scope(user_dataset_manager))` after PBAC filtering; silence the DM's stale
  previous-turn `on_change` callback during `evict_table_sources()`; after the session clone exists, sync the
  mirrors through `_sync_session_pandas` (REPL side reaches the clone only); drop the `finally` re-attach and the
  `original_dataset_manager` local.
- Update the source-text PBAC test that pinned `agent.attach_dm(user_dataset_manager)`, and the wiki section
  "AgentTalk session REPL scoping".

**NOT in scope**: making `dataframes` / `df_metadata` / the Prophet tool's frames request-local (still shared
mirrors — filed as a follow-up ledger issue); the router-disabled `tool_manager._tools` clone swap; the
`configure_dataset_manager() -> None` path; `attach_dm()` semantics for non-request callers.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `_dataset_manager` property, `session_dataset_manager_scope`, `_request_dataframes`, catalog |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Bind the session DM per request; no shared re-attach |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | Scope isolation + restore tests |
| `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py` | MODIFY | Concurrent-session and shared-REPL tests |
| `tests/auth/test_pbac.py` | MODIFY | Filter-before-bind source assertion |
| `wiki/bots/pandas-agent-capabilities.md` | MODIFY | Document the request-local DatasetManager |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.dataset_manager import DatasetManager  # data.py:26 (`from ..tools.dataset_manager import DatasetManager`)
from contextvars import ContextVar                       # data.py:18
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/data.py (feature HEAD 8e43f79039)
self._session_pandas_tool_var: ContextVar[Optional[PythonPandasTool]]          # __init__
def attach_dm(self, dm: DatasetManager) -> None: ...                           # sets self._dataset_manager + callbacks + sync
def _sync_dataframes_from_dm(self) -> None: ...
def session_data_tool_scope(self, pandas_tool) -> Iterator[None]: ...          # contextmanager
def _collect_deferred_data_tools(self) -> List[AbstractTool]: ...
def _build_dataframe_info(self) -> str: ...

# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _sync_session_pandas(agent, session_tool, dm): ...                         # staticmethod
turn_scope = contextlib.ExitStack()                                            # closed last in finally

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
def set_on_change(self, callback: Callable[[], None]) -> None: ...
def evict_table_sources(self) -> int: ...                                      # calls _notify_change() when it evicts
```

### Does NOT Exist
- ~~`PandasAgent.detach_dm()`~~ / ~~`DatasetManager.clone()`~~ — no such API.
- ~~a public `agent.dataset_manager`~~ — the attribute is `_dataset_manager`.

---

## Acceptance Criteria

- [ ] Two overlapping AgentTalk requests on one agent each read their own session DatasetManager throughout their
      turn, including after the other request finishes (router enabled and disabled).
- [ ] `configure_dataset_manager()` during another request's turn sees the agent's own DatasetManager.
- [ ] The session catalog never reaches the shared `PythonPandasTool`; eviction never calls the previous turn's
      callback.
- [ ] After the request (success or error) `agent._dataset_manager` is the agent's own and the mirrors are rebuilt
      from it.
- [ ] `ruff check` reports nothing new on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`

---

## Test Specification

- `test_session_dataset_manager_scope_is_request_local` — bound DM visible only in its context (catalog, bundle,
  catalog summary); a concurrent context sees the agent's own.
- `test_session_dataset_manager_scope_restores_agent_state` — `attach_dm()` inside a scope changes only the agent's
  own DM; exit re-derives `dataframes`; exceptions restore too.
- `test_agenttalk_concurrent_sessions_keep_their_dataset_managers[True|False]` — fails on the pre-fix handler.
- `test_agenttalk_session_dataset_manager_never_reaches_shared_repl` — fails on the pre-fix handler.

---

## Agent Instructions

1. Work in the feature worktree (or a baseline tree at its HEAD); never on `dev`.
2. Run the Validation Command with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`
   (absolute paths), plus `pytest tests/auth/test_pbac.py -q`.
3. Commit only this task's files; close with `scripts/sdd/close_task.sh TASK-5852 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note

Implemented by `/sdd-fix issue:edfc35a915bf` (Claude Opus 5.5, actor `agent:sdd-fix:9baee69f`) in a baseline tree
at feature HEAD 8e43f79039; implementation commit b3b00f61d2.

- `PandasAgent._dataset_manager` is a ContextVar-backed property (`_session_dataset_manager_var`); the setter stores
  the agent's own DatasetManager. `session_dataset_manager_scope(dm)` binds `dm` for the current context and on exit
  re-derives the mirrors from the agent's own DatasetManager (logged, never raised). `_build_dataframe_info()` reads
  `_request_dataframes()`.
- AgentTalk binds the session DM after PBAC filtering, replaces its stale `on_change` with a no-op for
  `evict_table_sources()`, syncs mirrors through `_sync_session_pandas` once the clone exists, and no longer
  re-attaches in `finally`.
- Validation: `pytest packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py
  packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py tests/auth/test_pbac.py -q` → 69 passed,
  9 skipped (all skips in `test_pbac.py`). Mutation check: with the pre-fix `handlers/agent.py` restored, all three
  new handler tests fail (the concurrent test in both router modes and the shared-REPL test).
- `ruff check` on the changed files: only the pre-existing F541 at `tests/auth/test_pbac.py:41`; `black --check` clean.

**Completed by**: Claude Opus 5.5 (`/sdd-fix`)
**Date**: 2026-12-02
**Notes**: Still shared across concurrent requests (pre-existing, out of scope): the agent-level mirrors
`dataframes`, `df_metadata` and the Prophet tool's frames, which `_sync_session_pandas` and the scope exit still
write. Filed as follow-up `issue:9f6387f6dd77`.

**Deviations from spec**: `tests/auth/test_pbac.py` is not in the feature's cached `test_contract`; it was run in
addition to the Validation Command because its source-text assertion pinned the removed `attach_dm` call.
