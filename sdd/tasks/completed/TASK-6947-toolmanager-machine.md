# TASK-6947: Model ToolManager registration and removal

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6946
**Assigned-to**: unassigned

---

## Context

§3 M2 — Duplicate registration keeps the original object. An explicit add overwrites it. Comparing identity after each step distinguishes these behaviors.

---

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:408`. No machine exists: Does NOT Exist `RuleBasedStateMachine` usage (query: `grep -rnE "RuleBasedStateMachine\|hypothesis\.stateful" packages tests scripts`) · est. ~110 LOC

- Build a six-rule machine and check category behavior on each step.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/tools/test_toolmanager_stateful.py` | CREATE | Build a six-rule machine and check category behavior on each step |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from __future__ import annotations
from types import ModuleType
from typing import Final
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.tools.manager import ToolManager, ToolDefinition
```

### Existing Signatures to Use

ToolDefinition takes name, description, input_schema and function. Use a simple callable and `{"type": "object"}` for both construction paths. The manager initializes _categories at line 456 and reads it at 1643. Hypothesis stateful.py:287,338 exposes the runner and base class.

- `packages/ai-parrot/src/parrot/tools/manager.py:48` — `ToolDefinition`
- `packages/ai-parrot/src/parrot/tools/manager.py:408` — `ToolManager`
- `packages/ai-parrot/src/parrot/tools/manager.py:1269` — `ToolManager.register(self, tool: Union[dict, ToolDefinition, AbstractTool]=None, name: str=None, description: str=None, input_schema: Dict[str, Any]=None, function: Callable=None, capability_registry=None) -> None`
- `packages/ai-parrot/src/parrot/tools/manager.py:1080` — `ToolManager.register_tool(self, tool: Union[dict, ToolDefinition, AbstractTool]=None, name: str=None, description: str=None, input_schema: Dict[str, Any]=None, function: Callable=None) -> None`
- `packages/ai-parrot/src/parrot/tools/manager.py:1053` — `ToolManager.add_tool(self, tool: Union[ToolDefinition, AbstractTool], name: Optional[str]=None) -> None`
- `packages/ai-parrot/src/parrot/tools/manager.py:1671` — `ToolManager.unregister_tool(self, tool_name: str) -> bool`
- `packages/ai-parrot/src/parrot/tools/manager.py:1684` — `ToolManager.remove_tool(self, tool_name: str) -> None`
- `packages/ai-parrot/src/parrot/tools/manager.py:1678` — `ToolManager.clear_tools(self) -> None`
- `packages/ai-parrot/src/parrot/tools/manager.py:1019` — `ToolManager.sync(self, other_manager: 'ToolManager') -> None`
- `packages/ai-parrot/src/parrot/tools/manager.py:1629` — `ToolManager.get_tool(self, tool_name: str) -> Optional[Any]`
- `packages/ai-parrot/src/parrot/tools/manager.py:1641` — `ToolManager.list_categories(self) -> List[str]`
- `packages/ai-parrot/src/parrot/tools/manager.py:1649` — `ToolManager.list_tools(self) -> List[str]`
- `packages/ai-parrot/src/parrot/tools/manager.py:1701` — `ToolManager.__len__(self) -> int`

### Does NOT Exist

No ToolManager.unregister or unregister_tools exists. No lifecycle operation populates _categories. Keep clone out of scope.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/tools/test_toolmanager_stateful.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolDefinition",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.add_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.unregister_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.remove_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clear_tools",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.sync",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.get_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.list_categories",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.list_tools",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.__len__"
  ]
}
```

---

## Implementation Notes

Uses the stateful_support fixture and machine_settings from TASK-6946 in a new core tool test.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. Check the ledger for the production category gap and file it if absent so the invariant has a real issue ID. Initialization, clear and clone do not populate categories.
2. Seed the model from public observations and use a nonempty schema because incomplete register parameters log an error and add nothing.
3. Draw names from a small pool to force repeats and collisions. Check the original object on duplicates to detect accidental overwrites.

### `packages/ai-parrot/tests/tools/test_toolmanager_stateful.py` (CREATE)

```python
"""ToolManager lifecycle properties."""
from __future__ import annotations
from types import ModuleType
from typing import Final
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.tools.manager import ToolManager, ToolDefinition

TOOL_NAMES: Final = ("a", "b", "c", "d")
SYNC_ONLY_NAME: Final = "z"

def make_toolmanager_machine() -> type[RuleBasedStateMachine]:
    """Build the lifecycle machine."""
    class Machine(RuleBasedStateMachine):
        """Compare public observations with an identity map."""
        def __init__(self) -> None:
            """Snapshot the fresh manager."""
            super().__init__()
            self.tm = ToolManager()
            self.model: dict[str, object] = {n: self.tm.get_tool(n) for n in self.tm.list_tools()}

        @rule(name=st.sampled_from(TOOL_NAMES))
        def register(self, name: str) -> None:
            """Register a complete definition by parts."""
            # FILL IN: AC5 insert only absent names. Assert the new tool exists before recording it.

        @rule(name=st.sampled_from(TOOL_NAMES))
        def add_tool(self, name: str) -> None:
            """Upsert a fresh ToolDefinition."""
            # FILL IN: AC5 replace the expected identity with the supplied object.

        @rule(name=st.sampled_from(TOOL_NAMES))
        def unregister_tool(self, name: str) -> None:
            """Check membership before deletion."""
            # FILL IN: AC5 compare the bool then remove if present.

        @rule(name=st.sampled_from(TOOL_NAMES))
        def remove_tool(self, name: str) -> None:
            """Remove even an absent name."""
            # FILL IN: AC5 require None and discard from the model.

        @rule()
        def clear_tools(self) -> None:
            """Clear both collections."""
            # FILL IN: AC5 empty manager and model.

        @rule(name=st.sampled_from(TOOL_NAMES))
        def sync(self, name: str) -> None:
            """Copy absent entries from a second manager."""
            # FILL IN: AC5 give the peer z and name, retain existing identities.

        @invariant()
        def check_model(self) -> None:
            """Check size, names, identities and categories."""
            # FILL IN: AC5 check all known names including z and any initial names.
            # FILL IN: AC6 cite the production category issue beside the empty-list assertion.
    return Machine

def test_toolmanager_machine(stateful_support: ModuleType) -> None:
    """Run the manager model with explicit settings."""
    run_state_machine_as_test(make_toolmanager_machine(), settings=stateful_support.machine_settings())
```

**Why**: The extra sync name covers insertion while the shared pool tests collisions. The independent model retains references across updates.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/tools/test_toolmanager_stateful.py` — Build a six-rule machine and check category behavior on each step. Check the constraints above against AC1, AC5, AC6, AC14.

---

## Acceptance Criteria

Covers: AC1, AC5, AC6, AC14

- [ ] All six rules run without network or tool execution, including repeated removal and collision paths.
- [ ] Each step checks length, name set, lookup identity including absent names, and list_categories() == [] with the production issue cited.
- [ ] The package-only gate passes with isolated storage. Record its timing for the combined §4 check.

## Validation Commands

- `pytest -q --hypothesis-show-statistics packages/ai-parrot/tests/tools/test_toolmanager_stateful.py`

---

## Test Specification

Review generated coverage for duplicate register, add after register, missing removal and clear followed by sync. Preserve shrunk counterexamples as directed tests in this file. Do not repair the manager here.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6947
- Feature: stateful-test-hypothesis
- Implementation SHA: d23a5247a7597fac0bce4f9278e80203940695c0
- Closed at (UTC): 2026-12-31T20:04:49+00:00
- Fix commits: 4e7de713acbb1d762bd8ec319ee911bf5688dc9d

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 82s · Tokens: n/a |
