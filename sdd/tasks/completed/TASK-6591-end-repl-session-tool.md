# TASK-6591: Opt-in end_repl_session model tool for PandasAgent

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6586, TASK-6588, TASK-6590
**Assigned-to**: unassigned

---

## Context

Spec §2 **New Public Interfaces** (the optional model tool), §3 **Module 5** (`EndReplSessionTool` skeleton), AC9. With
`PandasAgent.enable_repl_retirement_tool` (TASK-6586) the model may end its own REPL session once it has read its pending
results. The tool takes no arguments, can only reach the request-bound clone, and schedules retirement through
`PythonREPLTool.end_session()` (TASK-6583 for A, TASK-6590 for leased clones).

---

## Scope

**Ladder**: M5 · R7 · reuses `PythonREPLTool.end_session` (TASK-6583/6590) and the core data bundle at `packages/ai-parrot/src/parrot/bots/data.py:1337` · est. ~40 of M5's 120 LOC

- Module-level `EndReplSessionTool(AbstractTool)` in `bots/data.py`, exactly the spec skeleton: `name = "end_repl_session"`,
  `description = "End this REPL session after pending results are read. Temporary variables will be lost."`.
  - `args_schema`: a private empty Pydantic model with `model_config = ConfigDict(extra="forbid")` — unknown input
    (pid, agent, session, signal, …) fails validation.
  - Constructor takes the agent's request-local ContextVar (`self._session_pandas_tool_var`) — never the active clone,
    never the shared base tool.
  - `_execute(**kwargs)`: reject any leftover kwargs (defence in depth — the framework already pops its own private
    context keys in `AbstractTool.execute` :1154-1167 before calling `_execute`); resolve the clone from the ContextVar
    at invocation; reject when there is none (unbound), when it is closed (`_repl_closed`, stale) or not in worker mode
    — the rejection message never discloses worker state. Otherwise `status = await clone.end_session()` and return
    `{"status": "scheduled"}` for `"retired"`/`"scheduled"` and `{"status": "no_worker"}` for `"no_worker"`. Idempotent.
- Wiring in `_get_default_tools()`: after `core_tools` is built (:1337), append the tool only when
  `self._enable_repl_retirement_tool` is true AND `pandas_tool.execution_mode == "worker"` (spec "only alongside an
  authorized worker-mode REPL"). Router-enabled agents then defer it with the other core tools
  (`_collect_deferred_data_tools` bundles it per request); others register it normally. PBAC tool filtering
  (`AgentTalk._filter_tools_for_user`) applies to it by name like any tool — that is the "denied call" path.
- Default off: with the setting false the tool is absent and behaviour is unchanged; automatic cleanup stays mandatory.

**NOT in scope**: retirement mechanics (TASK-6583/6590); the setting itself (TASK-6586); any tool or command that accepts
a process, agent or session identifier (spec: "This feature adds no worker management command accepting arbitrary process
identifiers").

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `EndReplSessionTool` and its opt-in wiring |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | Tool tests in both routing modes |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | Handler-profile test: tool call before final DataFrame extraction |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from contextvars import Context, ContextVar                              # data.py:20
from pydantic import BaseModel, Field, ConfigDict, field_validator       # data.py:23
from ..tools import AbstractTool                                         # data.py:28
from ..tools.pythonpandas import PythonPandasTool                        # data.py:33
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/abstract.py
class AbstractToolArgsSchema(BaseModel):                                 # :379
class AbstractTool(EventEmitterMixin, ABC):                              # :423
    args_schema: Type[BaseModel] = AbstractToolArgsSchema                # :440
    async def _execute(self, **kwargs) -> Any:                           # :782
    async def execute(self, *args, **kwargs) -> ToolResult:              # :1131 (pops _permission_context, _resolver, _broker, … at :1154-1167)
# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):                        # :522
    self._session_pandas_tool_var: ContextVar[Optional[PythonPandasTool]] = ContextVar(...)   # :646 (set in __init__ before super().__init__)
    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:   # :1301
        core_tools: List[AbstractTool] = [pandas_tool, prophet_tool, ToJsonTool()]            # :1337
    def _collect_deferred_data_tools(self) -> List[AbstractTool]:       # :3725
# packages/ai-parrot/src/parrot/tools/pythonrepl.py
def execution_mode(self) -> str:                                         # :988
# after TASK-6580/6583/6586/6590: PythonREPLTool._repl_closed, end_session(); PandasAgent._enable_repl_retirement_tool
```

### Does NOT Exist
- ~~`EndReplSessionTool`~~, ~~`end_repl_session`~~ — D5 query empty; created here
- ~~`PandasAgent.end_repl_session()`~~ (agent method) — the model reaches retirement only through the tool
- ~~any input field on the tool~~ — the schema is empty with `extra="forbid"`
- ~~`PythonREPLTool.worker_state`~~ / a status-introspection API — never disclose worker state

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_default_tools",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._collect_deferred_data_tools",
    "sym:packages/ai-parrot/src/parrot/tools/pythonrepl.py#PythonREPLTool.execution_mode"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- "Never fall back to the shared base tool": with no bound clone the call is rejected, even if the agent's own
  `PythonPandasTool` has a worker.
- Result integrity: the tool only schedules; the turn's final DataFrame extraction still reads the clone (TASK-6583 keeps
  host result reads working after `_retire_requested`).
- The ContextVar exists before `super().__init__()` runs `_get_default_tools()` (:646 < :690) — keep it that way.

---

## Implementation Blueprint

### Steps (in order)
1. Add the private args model and `EndReplSessionTool` above `class PandasAgent` — *why*: spec §3 M5 skeleton.
2. Wire it into `core_tools` behind the setting and worker mode — *why*: opt-in, "only alongside an authorized worker-mode REPL".
3. Tests in both routing modes and one handler profile.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'class PandasAgent(IntentRouterMixin, BasicAgent):' data.py) — :522 ; BEFORE — insert
class _EndReplSessionArgs(BaseModel):
    """No arguments: the tool acts only on this request's REPL session."""

    model_config = ConfigDict(extra="forbid")


class EndReplSessionTool(AbstractTool):
    """End this REPL session after pending results are read. Temporary variables will be lost."""

    name: str = "end_repl_session"
    description: str = "End this REPL session after pending results are read. Temporary variables will be lost."
    args_schema = _EndReplSessionArgs

    def __init__(self, clone_var: ContextVar[Optional[PythonPandasTool]], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._clone_var = clone_var

    async def _execute(self, **kwargs: Any) -> dict[str, str]:
        """Reject caller arguments and unauthorized contexts. Schedule only the live clone's worker."""
        if kwargs:
            # FILL IN: return/raise the same generic rejection as below — bounded by spec "Reject unknown input"
            ...
        clone = self._clone_var.get()
        # FILL IN: None, getattr(clone, "_repl_closed", False) or clone.execution_mode != "worker" → generic rejection
        #          without worker state; else status = await clone.end_session();
        #          return {"status": "no_worker"} if status == "no_worker" else {"status": "scheduled"}
        #          — bounded by AC9 "can only schedule the current authorized worker"
        return {"status": "no_worker"}
```
**Why**: the ContextVar indirection is what keeps concurrent requests apart — the tool instance is shared by the agent,
the clone is per request.
```python
# occurrences: 1 (verified: grep -Fc '        core_tools: List[AbstractTool] = [pandas_tool, prophet_tool, ToJsonTool()]' data.py) — :1337
# AFTER — insert
        if getattr(self, "_enable_repl_retirement_tool", False) and pandas_tool.execution_mode == "worker":
            core_tools.append(EndReplSessionTool(clone_var=self._session_pandas_tool_var))
```

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def test_router_enabled_defers_data_tools(sample_sales_df) -> None:' test_pandasagent_dataset_router.py) — :200
# AFTER — add tests at module end
def test_retirement_tool_absent_by_default_and_in_inprocess_mode(sample_sales_df) -> None: ...   # FILL IN
def test_retirement_tool_in_both_routing_modes(sample_sales_df) -> None: ...                     # FILL IN: deferred vs registered
async def test_retirement_tool_rejects_any_argument() -> None: ...                               # FILL IN: pid/agent/session/signal
async def test_retirement_tool_unbound_or_stale_call_is_rejected() -> None: ...                  # FILL IN: no ContextVar, closed clone
async def test_retirement_tool_unused_clone_returns_no_worker() -> None: ...                     # FILL IN
async def test_retirement_tool_is_idempotent_and_blocks_new_execution() -> None: ...             # FILL IN
```

### `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'async def test_session_repl_is_invisible_to_other_callers() -> None:' test_dataset_context_profiles.py) — :808
# AFTER — add at module end
async def test_model_retirement_before_final_dataframe_extraction_keeps_result() -> None: ...    # FILL IN: result intact,
                                                                                                 #   other sessions unchanged, fresh namespace next turn
```

### FILL IN checklist
- [ ] `_execute` rejections and status mapping
- [ ] six router-suite tests, one handler-profile test

---

## Acceptance Criteria

- [ ] With the setting off (default) the tool is absent; with it on it appears only for worker-mode REPLs, in both routing modes.
- [ ] Any argument is rejected; unbound, stale or unauthorized calls are rejected without disclosing worker state.
- [ ] A bound worker returns `{"status": "scheduled"}`; an unused clone returns `{"status": "no_worker"}` and creates nothing; duplicates are idempotent.
- [ ] A call before final DataFrame extraction keeps the result intact; other sessions are unchanged; the next turn starts fresh.
- [ ] Existing router and handler-profile tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`

---

## Test Specification

Spec §4 Unit "Retirement" ("Test disabled, denied, stale and unused tool calls") and §4 Integration "Optional tool"
("Exercise both routing modes in the dataset router suite and handler profiles. Simulate a model call before final
DataFrame extraction").

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6586`, `TASK-6588`, `TASK-6590` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6591 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6591
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 8ef6cf8938fc3437e6a8d483db1d35a1a5e022eb
- Closed at (UTC): 2026-12-19T12:16:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 501.5s · Tokens: n/a |
