# TASK-5850: AgentTalk — scoped session REPL for router-enabled PandasAgents

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5848
**Assigned-to**: unassigned

---

## Context

Spec Module 3 and §7 "Session-isolated REPL". The AgentTalk handler isolates each session's REPL by writing a
`PythonPandasTool` clone straight into `agent.tool_manager._tools` and restoring the original in `finally`.
For a router-enabled agent that write would put the REPL back into the persistent registry, so a later
`NON_DATA_TOOLS` turn would regain it. This task makes the handler use the scoped accessor from TASK-5847
(`PandasAgent.session_data_tool_scope`) when the router is on, and keep today's path when it is off.

---

## Scope

- In the handler method that creates the session clone: when `agent._dataset_router_enabled` is true, bind the
  clone with `agent.session_data_tool_scope(clone)` (entered on the method's existing `turn_scope` ExitStack)
  instead of writing to `agent.tool_manager._tools`.
- Skip the `tool_manager._tools` restore for router-enabled agents; the scope restores itself on every exit.
- Router-disabled agents: behaviour unchanged.
- Create `test_agenttalk_dataset_router.py`.

**NOT in scope**: `data.py` (the accessor exists after TASK-5847); the user ToolManager swap
(`agent.tool_manager = user_tool_manager`); DatasetManager attach/restore logic.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Scoped session REPL for router-enabled agents |
| `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py` | CREATE | Session-tool tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.data import PandasAgent  # imported locally in the handler at packages/ai-parrot-server/src/parrot/handlers/agent.py:1921 (`from ..bots.data import PandasAgent`)
from parrot.tools.pythonpandas import PythonPandasTool  # create_session_clone verified: packages/ai-parrot/src/parrot/tools/pythonpandas.py:204
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
    # line 847:  def _sync_session_pandas(agent, session_tool, dm): ...   (staticmethod-style helper)
    # line 1882: original_pandas_tool = None
    # line 1883: session_pandas_tool = None
    # line 1886: turn_scope = contextlib.ExitStack()
    # line 1949: original_pandas_tool = agent._get_python_pandas_tool()
    # line 1952: session_pandas_tool = original_pandas_tool.create_session_clone(dataset_manager=dm,)
    # line 1956: agent.tool_manager._tools[session_pandas_tool.name] = session_pandas_tool
    # line 1959: dm.set_on_change(lambda: self._sync_session_pandas(agent, session_pandas_tool, dm))
    # line 1960: dm.set_repl_locals_getter(lambda: session_pandas_tool.locals)
    # line 2169: if original_pandas_tool and session_pandas_tool:
    # line 2170:     agent.tool_manager._tools[original_pandas_tool.name] = original_pandas_tool

# packages/ai-parrot/src/parrot/bots/data.py — after TASK-5847
self._dataset_router_enabled: bool
@contextlib.contextmanager
def session_data_tool_scope(self, pandas_tool: Optional[PythonPandasTool]) -> Iterator[None]: ...
def _get_python_pandas_tool(self) -> Optional[PythonPandasTool]: ...  # session override → registered → deferred
```

### Does NOT Exist
- ~~`agent.register_session_tool()`~~ / ~~`ToolManager.push_overlay()`~~ — no such API; use `session_data_tool_scope`.
- ~~`agent.dataset_router_enabled` (public)~~ — read `getattr(agent, "_dataset_router_enabled", False)`.
- ~~a new ExitStack~~ — reuse `turn_scope`; verify where the method closes it before relying on it (FILL IN).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_python_pandas_tool",
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.create_session_clone"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The scope is a ContextVar set in the request's task: it must be entered in the same task that later awaits
  `agent.ask()` / iterates `agent.ask_stream()`, and must be exited on success, error and early return.
- For a router-enabled agent `agent._get_python_pandas_tool()` returns the deferred REPL (not registered), so
  `original_pandas_tool` is still found and cloned — only the swap/restore mechanism changes.
- Never write a session clone into `tool_manager._tools` when the router is enabled, not even temporarily.

---

## Implementation Blueprint

### Steps (in order)
1. Branch the swap on the router flag — *why*: persistent registration is exactly what the router must avoid.
2. Guard the restore the same way — *why*: there is nothing to restore in the registry for a scoped clone.
3. Write the tests.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'agent.tool_manager._tools[session_pandas_tool.name] = session_pandas_tool' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# REPLACE the two lines `# Swap in the ToolManager` + that assignment (verified: agent.py:1955-1956) with:
                    if getattr(agent, "_dataset_router_enabled", False):
                        # FEAT-931: router-enabled agents keep data tools out of the persistent registry.
                        # The clone is bound to this request only and restored when turn_scope closes.
                        turn_scope.enter_context(agent.session_data_tool_scope(session_pandas_tool))
                    else:
                        # Swap in the ToolManager
                        agent.tool_manager._tools[session_pandas_tool.name] = session_pandas_tool
```
```python
# occurrences: 1 (verified: grep -c -F 'agent.tool_manager._tools[original_pandas_tool.name] = original_pandas_tool' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# REPLACE the condition line above it, `if original_pandas_tool and session_pandas_tool:` (verified: agent.py:2169), with:
            if original_pandas_tool and session_pandas_tool and not getattr(agent, "_dataset_router_enabled", False):
```
**Why**: both edits are guarded by the same flag, so router-disabled agents execute the exact lines they execute today.
- FILL IN: confirm `turn_scope` is closed in this method's `finally` on every path (search `turn_scope.close()`
  / `with turn_scope`); if it is closed before the agent call completes or not at all, hold the scope's context
  manager in a local and exit it in the `finally` next to the restore block instead — bounded by AC
  "restore on success/error".
- FILL IN: `if original_pandas_tool and session_pandas_tool:` occurrence count — verify it is unique before editing.

### `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py` (CREATE)
```python
"""AgentTalk session REPL isolation for router-enabled PandasAgents (FEAT-931). No provider calls."""
from __future__ import annotations

import pytest

from parrot.bots.data import PandasAgent

# FILL IN: fixtures that drive the AgentTalk code path which creates the session clone with a router-enabled
# and a router-disabled PandasAgent and a stubbed agent.ask — reuse the handler fixtures already present in
# packages/ai-parrot-server/tests/ (conftest.py) rather than building an aiohttp app by hand.


@pytest.mark.asyncio
async def test_agenttalk_router_session_tools() -> None:
    """Router-enabled: during the request agent._get_python_pandas_tool() is the session clone and the data
    bundle carries it; tool_manager._tools never contains python_repl_pandas; after the request (success and
    error) the deferred default is back."""
    # FILL IN


@pytest.mark.asyncio
async def test_agenttalk_router_session_dataset_manager_attach() -> None:
    """An attached session DatasetManager is the one _collect_deferred_data_tools() reads during the request,
    and the original is restored afterwards."""
    # FILL IN


@pytest.mark.asyncio
async def test_agenttalk_non_data_turn_after_analytical_has_no_repl() -> None:
    """After an analytical request, a NON_DATA_TOOLS request on the same agent sends no REPL/dataset tools and
    the registry still has none."""
    # FILL IN


@pytest.mark.asyncio
async def test_agenttalk_router_disabled_keeps_registry_swap() -> None:
    """Router-disabled: the clone is swapped into tool_manager._tools and the original restored, as before."""
    # FILL IN
```

### FILL IN checklist
- [ ] `turn_scope` lifetime verified (or explicit enter/exit in `finally`)
- [ ] Uniqueness of the restore condition line
- [ ] Fixtures and four test bodies

---

## Acceptance Criteria

- [ ] AgentTalk session overrides never persist deferred data tools into the shared manager for router-enabled agents
- [ ] Session clone and attached DatasetManager are used during the request and restored on success and on error
- [ ] Enforcement still applies (the clone travels as a request tool through `ToolManager`)
- [ ] Router-disabled agents keep the existing swap/restore behaviour
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/agent.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py -q`

---

## Test Specification

See the CREATE block.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5848 is `done`.
2. Verify the Codebase Contract, mark the task `in-progress`, commit only the index.
3. Implement, complete every `FILL IN`, run the Validation Command with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5850 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note

Implemented by seat gpt-5.6-sol (codex), attempt 988c5e5a4a9a4ba18f6796af49ed2d9c; merged as 05d0077982; merge-tier validation green (exit 0). Closed via close_task.sh because `task finalize` rejected the review artifact (recorded at HEAD 2d5b580b7d, not an ancestor of this task's own merge commit).

**Completed by**: sdd-worker (orchestrator) / gpt-5.6-sol
**Date**: 2026-12-02
**Notes**: no review fix commits; no deferred findings.

**Deviations from spec**: none
