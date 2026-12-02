# TASK-5854: PandasAgent — request-local `dataframes`, `df_metadata` and Prophet frames

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5853
**Assigned-to**: unassigned
**Discovered-from**: `issue:9f6387f6dd77`

---

## Context

Follow-up to TASK-5852 (`issue:edfc35a915bf`). The session DatasetManager and REPL are request-local, but three
pieces of agent-level state are still written per turn on the **shared** agent:

- `AgentTalk._sync_session_pandas` (handlers/agent.py) sets `agent.dataframes` / `agent.df_metadata` to the session's
  frames, calls `agent._sync_prophet_tool()` and `agent._define_prompt()`;
- `PandasAgent._sync_dataframes_from_dm()`, when a session DatasetManager is bound, writes the same mirrors, pushes
  the session's frames into the one shared `ProphetForecastTool` (`update_context`) and, with no session REPL bound,
  into the shared `PythonPandasTool`;
- `session_dataset_manager_scope`'s exit re-derives everything from the agent's own DatasetManager on every request.

With two overlapping AgentTalk requests from different users, a forecast in request A can run over request B's
PBAC-filtered frames (whichever session synced last), and `_validate_declared_variables` checks A's declared
variables against B's frame names. The prompt catalog is already request-local (TASK-5852).

---

## Scope

- `ProphetForecastTool` (ai-parrot-tools) gains an optional `context_provider: Callable[[], (dataframes, alias_map)]`.
  When set it wins over the stored `dataframes` / `alias_map`; `_execute` resolves it in the caller's context, before
  the executor thread (which does not inherit ContextVars), and passes the frames to `_run_forecast` /
  `_resolve_dataframe`. `update_context()` and the no-provider behaviour are unchanged.
- `PandasAgent.dataframes` and `PandasAgent.df_metadata` become properties: inside
  `session_dataset_manager_scope` they read the bound session DatasetManager's active frames (metadata built per
  read); elsewhere the agent's own mirror. The setters (used by `__init__`, `BasicAgent.__init__` and the unbound
  sync) store the agent's own mirror only.
- `PandasAgent._prophet_context()` returns `(self.dataframes, self._get_dataframe_alias_map())`; the agent builds its
  Prophet tool with it, and `_sync_prophet_tool()` wires it into a Prophet tool that has no provider.
- `_sync_dataframes_from_dm()` while a session DatasetManager is bound only registers the frames into the bound
  session REPL (`_session_pandas_tool_var`); no mirror, Prophet, prompt or shared-REPL write. Unbound: unchanged.
- `attach_dm()` inside a session scope replaces the agent's own DatasetManager and defers its sync to the scope's
  exit; `session_dataset_manager_scope` re-syncs on exit only when the agent's own DatasetManager was replaced
  during the scope.
- `_request_dataframes()` is removed; `_build_dataframe_info()` reads `self.dataframes` (now request-local).
- `AgentTalk._sync_session_pandas(session_tool, dm)` only registers the session's frames into the request's REPL
  clone (the unused `agent` parameter is dropped); comments at its call sites updated.
- Wiki section "AgentTalk session REPL scoping" (`wiki/bots/pandas-agent-capabilities.md`) updated.

**NOT in scope**: the router-disabled `tool_manager._tools` clone swap in AgentTalk; `_define_prompt()`'s one-time
template substitution; per-instance tool stamping in `ToolManager` (`issue:f3dd7d88c9b3` / TASK-5855); remote
execution of Prophet (the provider is not part of `_init_kwargs`, as `dataframes` never was).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py` | MODIFY | `context_provider`, per-call frame resolution |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Mirror properties, `_prophet_context`, bound-scope sync, conditional exit re-sync |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_sync_session_pandas` writes only the REPL clone |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | Concurrent mirrors/Prophet + no-shared-write tests |
| `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py` | MODIFY | Mirror/Prophet assertions in the concurrent-session test |
| `wiki/bots/pandas-agent-capabilities.md` | MODIFY | Document request-local mirrors and Prophet frames |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot_tools.prophetforecast import ProphetForecastTool   # data.py:67
from typing import ... Tuple ...                                # data.py:7 (already imported)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/data.py (feature HEAD 47695a6ad6)
def _bound_session_dataset_manager(self) -> Optional[DatasetManager]: ...       # reads _session_dataset_manager_var
_dataset_manager  # property: bound session DM, else __dict__["_agent_dataset_manager"]
def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]: ...
self._session_pandas_tool_var: ContextVar[Optional[PythonPandasTool]]
def _sync_dataframes_from_dm(self) -> None: ...
def _get_prophet_tool(self) -> Optional[ProphetForecastTool]: ...
def _get_dataframe_alias_map(self) -> Dict[str, str]: ...
def _sync_prophet_tool(self) -> None: ...
def _build_metadata_entry(self, name, df, metadata=None) -> Dict[str, Any]: ...

# packages/ai-parrot/src/parrot/bots/agent.py
self.dataframes = dataframes or {}      # BasicAgent.__init__:102 — must keep working through the setter

# packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py
def update_context(self, dataframes=None, alias_map=None) -> None: ...
async def _execute(self, **kwargs) -> ToolResult: ...                           # run_in_executor(None, self._run_forecast, args)
def _resolve_dataframe(self, name: str) -> pd.DataFrame: ...

# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _sync_session_pandas(agent, session_tool, dm): ...                          # staticmethod
```

### Does NOT Exist
- ~~`ProphetForecastTool.create_session_clone()`~~ — only `PythonPandasTool` has one.
- ~~a PandasAgent subclass declaring class-level `dataframes` / `df_metadata`~~ — none in the workspace.

---

## Acceptance Criteria

- [ ] Two overlapping requests on one agent each see their own frames in `agent.dataframes`, `agent.df_metadata`
      and the Prophet tool's resolution (including `_execute`'s executor-thread path), after the other request
      synced and after it finished.
- [ ] A context without a bound session DatasetManager sees the agent's own frames throughout.
- [ ] A bound-scope sync never writes the agent-level mirrors, the Prophet tool's stored frames or the shared REPL.
- [ ] `attach_dm()` inside a scope still takes effect for the agent after the scope exits.
- [ ] `ruff check` reports nothing new on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`

---

## Test Specification

- `test_session_scope_mirrors_and_prophet_are_request_local` — two interleaved scopes plus an unscoped observer;
  `dataframes`, `df_metadata`, `_prophet_context()` and Prophet `_execute` (missing-name error lists the
  request's frames) stay per request. Fails on the pre-fix `data.py`.
- `test_session_scope_sync_never_writes_shared_state` — bound sync leaves the agent mirror, Prophet's stored frames
  and the shared REPL untouched; a plain exit does not re-sync.
- `test_agenttalk_concurrent_sessions_keep_their_dataset_managers[True|False]` — extended with mirror and Prophet
  assertions; fails on the pre-fix handler/data.py.
- Existing `test_session_dataset_manager_scope_restores_agent_state` keeps passing.

---

## Agent Instructions

1. Work in the feature worktree (or a baseline tree at its HEAD); never on `dev`.
2. Run the Validation Command with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`
   (absolute paths), plus `pytest tests/auth/test_pbac.py -q`.
3. Commit only this task's files; close with `scripts/sdd/close_task.sh TASK-5854 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note

Implemented by `/sdd-fix issue:9f6387f6dd77` (Claude Opus 5.5, actor `agent:sdd-fix:072bd41a`) in a baseline tree
at feature HEAD 47695a6ad6; implementation commit 56634ccc06.

- `ProphetForecastTool(context_provider=...)`: `_execute` resolves `(dataframes, alias_map)` in the caller's context
  and hands them to `_run_forecast` / `_resolve_dataframe` in the executor thread; with no provider the stored
  frames are used as before. Class-level `context_provider = None` for subclasses that skip `__init__`.
- `PandasAgent.dataframes` / `df_metadata` are properties over `__dict__["_agent_dataframes"]` /
  `["_agent_df_metadata"]`; inside `session_dataset_manager_scope` they read the bound DatasetManager.
  `_request_dataframes()` is gone (`_build_dataframe_info()` reads `self.dataframes`); `_validate_declared_variables`
  now checks the request's own frame names too.
- `_prophet_context()` feeds the agent's Prophet tool; `_sync_prophet_tool()` wires it into a provider-less one.
- Bound `_sync_dataframes_from_dm()` registers only into `_session_pandas_tool_var`'s REPL; `attach_dm()` inside a
  scope defers its sync; the scope re-syncs on exit only when the agent's own DatasetManager was replaced.
- `AgentTalk._sync_session_pandas(session_tool, dm)` writes only the clone; the no-REPL branch's explicit
  `_sync_dataframes_from_dm()` call (a no-op once bound) is dropped. Wiki section updated.
- Validation: `pytest packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py
  packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py tests/auth/test_pbac.py -q` → 72 passed,
  9 skipped (all skips in `test_pbac.py`).
- Mutation check (behavioural failures only): pre-fix `data.py` + handler → both new tests and both router modes of
  the concurrent AgentTalk test fail; new `data.py` + pre-fix handler → the AgentTalk test fails in both modes
  (session frames left in Prophet's stored frames and the agent mirror).
- `ruff check`: only the pre-existing F821 (`Prophet` annotation, prophetforecast.py, also at HEAD). `black`:
  `prophetforecast.py` has the same 4 pre-existing hunks as at HEAD, none in changed lines; other files clean.

**Completed by**: Claude Opus 5.5 (`/sdd-fix`)
**Date**: 2026-12-02
**Notes**: The handler's `_define_prompt()` call was dropped rather than scoped: the system prompt template is
substituted once, and the per-call catalog comes from `create_system_prompt()` → `_build_dataframe_info()`; the
toolless builder removes `dataframe_context`, so the shared `_dataframe_schemas` is never rendered for PandasAgent.

**Deviations from spec**: the AgentTalk and router tests assert Prophet isolation through `_execute` (the
missing-name error lists the frames a call resolved) instead of calling `_prophet_context()` directly, so the
mutation check fails on behaviour, not on a missing attribute.
