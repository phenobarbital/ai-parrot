# TASK-6291: Remove legacy user KBs, tools and ArangoDB hierarchy

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6288, TASK-6289, TASK-6290
**Assigned-to**: unassigned

## Context

Implement spec §3 Module 7 for FEAT-999.


## Scope

**Ladder**: R6 · reuses deletions at existing sites (`stores/kb/user.py:11,88,175`, `stores/kb/hierarchy.py`, `tools/userinfo.py`, `parrot_tools/employees.py`, `parrot_tools/__init__.py:37`, `interfaces/hierarchy.py`, `examples/kb/hierarchy.py`) · est. ~0 (net negative) LOC

Binding spec row:

| M7: Hard cut | R6 | deletions at existing sites (`stores/kb/user.py:11,88,175`, `stores/kb/hierarchy.py`, `tools/userinfo.py`, `parrot_tools/employees.py`, `parrot_tools/__init__.py:37`, `interfaces/hierarchy.py`, `examples/kb/hierarchy.py`) | G6, AC17-AC19, AC21 | deletions + example/test/docstring updates | ~0 (net negative) |

Delete the six declared files, remove UserInfo/UserProfileKB/SessionStateKB and the employees registry entry, migrate the two AskBuddy examples and update the comm_center docstring and PBAC regression. The table uses MODIFY for existing-file deletions because the complexity schema supports CREATE/MODIFY; the DELETE operation is explicit in every affected row/blueprint. No compatibility shims; UserPreferences stays.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. Examples consume userdata constructor wiring from TASK-6288 and UserToolkit from TASK-6289; the replacement smoke regression imports EmployeeToolkit from TASK-6290. EmployeeHierarchyService from TASK-6286 is already a transitive prerequisite.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/stores/kb/hierarchy.py` | MODIFY | DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract). |
| `packages/ai-parrot/src/parrot/tools/userinfo.py` | MODIFY | DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract). |
| `packages/ai-parrot/src/parrot/interfaces/hierarchy.py` | MODIFY | DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract). |
| `packages/ai-parrot-tools/src/parrot_tools/employees.py` | MODIFY | DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract). |
| `examples/kb/hierarchy.py` | MODIFY | DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract). |
| `packages/ai-parrot/tests/tools/test_userinfo_tool.py` | MODIFY | DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract). |
| `packages/ai-parrot/src/parrot/stores/kb/user.py` | MODIFY | Remove three legacy KB classes while preserving UserPreferences. |
| `packages/ai-parrot-tools/src/parrot_tools/__init__.py` | MODIFY | Remove the registry entry for the deleted concrete legacy tool. |
| `packages/ai-parrot-server/src/parrot/handlers/comm_center.py` | MODIFY | Keep the connection-pattern reference valid after hierarchy removal. |
| `examples/askbuddy/test_agent.py` | MODIFY | Migrate the AskBuddy agent to userdata and the self-scoped toolkit. |
| `examples/askbuddy/test_bot.py` | MODIFY | Migrate the AskBuddy bot to the same core APIs. |
| `packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py` | MODIFY | Retain PBAC behavior tests while replacing the invalid legacy-import regression. |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
from __future__ import annotations
from typing import List, Dict, Any, Optional
from .redis import RedisKnowledgeBase  # relative to stores/kb/user.py
from importlib import import_module
import pytest
from parrot.stores.kb.user import UserPreferences
from parrot.auth.hierarchy import EmployeeHierarchyService  # TASK-6286
from parrot.tools.user_toolkit import UserToolkit  # TASK-6289
from parrot.tools.employee_toolkit import EmployeeToolkit  # TASK-6290
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`stores/kb/user.py:11,88,175,204`: three removed KB classes followed by preserved UserPreferences. `tools/userinfo.py:18`, `stores/kb/hierarchy.py:9`, `interfaces/hierarchy.py:40`, `parrot_tools/employees.py:70`: removed classes. `parrot_tools/__init__.py:37`: employees registry string. `AbstractBot.__init__:383,520`: tools parameter; `AbstractToolkit.get_tools:544` returns tool instances. `tests/integration/test_pbac_guardrails_e2e.py:257-267`: TestRegressions legacy regression. `tests/test_rediskb.py:7`: UserPreferences import; collect only, no live Redis needed.

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/stores/kb/user.py#UserInfo`
- `sym:packages/ai-parrot/src/parrot/stores/kb/user.py#UserProfileKB`
- `sym:packages/ai-parrot/src/parrot/stores/kb/user.py#SessionStateKB`
- `sym:packages/ai-parrot/src/parrot/stores/kb/user.py#UserPreferences`
- `sym:packages/ai-parrot/src/parrot/tools/userinfo.py#UserinfoTool`
- `sym:packages/ai-parrot/src/parrot/stores/kb/hierarchy.py#EmployeeHierarchyKB`
- `sym:packages/ai-parrot/src/parrot/interfaces/hierarchy.py#EmployeeHierarchyManager`
- `sym:packages/ai-parrot-tools/src/parrot_tools/employees.py#EmployeesTool`
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools`
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__init__`

### Does NOT Exist

- After this task, parrot.interfaces.hierarchy, parrot.tools.userinfo and the deleted KB/tool modules must not import.
- No compatibility aliases are planned for removed classes.
- Core UserToolkit/EmployeeToolkit name-based discovery is deferred; do not replace the registry string with a new one.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/stores/kb/hierarchy.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/userinfo.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/interfaces/hierarchy.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/employees.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/kb/hierarchy.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/tools/test_userinfo_tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/stores/kb/user.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/comm_center.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/askbuddy/test_agent.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/askbuddy/test_bot.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/stores/kb/user.py#UserInfo",
    "sym:packages/ai-parrot/src/parrot/stores/kb/user.py#UserProfileKB",
    "sym:packages/ai-parrot/src/parrot/stores/kb/user.py#SessionStateKB",
    "sym:packages/ai-parrot/src/parrot/stores/kb/user.py#UserPreferences",
    "sym:packages/ai-parrot/src/parrot/tools/userinfo.py#UserinfoTool",
    "sym:packages/ai-parrot/src/parrot/stores/kb/hierarchy.py#EmployeeHierarchyKB",
    "sym:packages/ai-parrot/src/parrot/interfaces/hierarchy.py#EmployeeHierarchyManager",
    "sym:packages/ai-parrot-tools/src/parrot_tools/employees.py#EmployeesTool",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__init__"
  ]
}
```

## Implementation Notes

Use the shared virtualenv from the main checkout. In the implementation worktree set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-server/src`
so tests import the worktree. Keep logs under `artifacts/logs/FEAT-999/`.
Use black (120 columns), ruff on changed Python files, strict type hints, Google docstrings,
and async I/O. Blueprint gaps are planning markers: remove all unfinished placeholders
from completed implementation files. Do not copy ellipses or FILL IN markers into a final commit.
No Delegation Contract is signed: the remaining test bodies and behavior checks need implementation judgment.

## Implementation Blueprint

### Steps (in order)

1. Migrate examples and regression imports to replacements — because removed modules must not leave tracked runtime consumers broken.
2. Delete the declared legacy files/classes and registry entry — because this is the approved major-version hard cut.
3. Run PBAC tests and Redis-KB collection — because authorization and UserPreferences must survive the removal.

### `packages/ai-parrot/src/parrot/stores/kb/hierarchy.py` (MODIFY)

Anchor `class EmployeeHierarchyKB(AbstractKnowledgeBase):` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/stores/kb/hierarchy.py:9` (literal line search; re-check before editing).

```python
# DELETE this entire tracked file, including its legacy imports and definitions.
# No compatibility shim or replacement file at this old path.
# Validate absence through test_pbac_guardrails_e2e.py and collection checks.
```

**Why**: DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract).

### `packages/ai-parrot/src/parrot/tools/userinfo.py` (MODIFY)

Anchor `class UserinfoTool(AbstractTool):` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/tools/userinfo.py:18` (literal line search; re-check before editing).

```python
# DELETE this entire tracked file, including its legacy imports and definitions.
# No compatibility shim or replacement file at this old path.
# Validate absence through test_pbac_guardrails_e2e.py and collection checks.
```

**Why**: DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract).

### `packages/ai-parrot/src/parrot/interfaces/hierarchy.py` (MODIFY)

Anchor `class EmployeeHierarchyManager(CacheMixin):` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/interfaces/hierarchy.py:40` (literal line search; re-check before editing).

```python
# DELETE this entire tracked file, including its legacy imports and definitions.
# No compatibility shim or replacement file at this old path.
# Validate absence through test_pbac_guardrails_e2e.py and collection checks.
```

**Why**: DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract).

### `packages/ai-parrot-tools/src/parrot_tools/employees.py` (MODIFY)

Anchor `class EmployeesTool(AbstractTool):` — occurrences: 1; verified at `packages/ai-parrot-tools/src/parrot_tools/employees.py:70` (literal line search; re-check before editing).

```python
# DELETE this entire tracked file, including its legacy imports and definitions.
# No compatibility shim or replacement file at this old path.
# Validate absence through test_pbac_guardrails_e2e.py and collection checks.
```

**Why**: DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract).

### `examples/kb/hierarchy.py` (MODIFY)

Anchor `from parrot.interfaces.hierarchy import EmployeeHierarchyManager` — occurrences: 1; verified at `examples/kb/hierarchy.py:3` (literal line search; re-check before editing).

```python
# DELETE this entire tracked file, including its legacy imports and definitions.
# No compatibility shim or replacement file at this old path.
# Validate absence through test_pbac_guardrails_e2e.py and collection checks.
```

**Why**: DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract).

### `packages/ai-parrot/tests/tools/test_userinfo_tool.py` (MODIFY)

Anchor `from parrot.tools.userinfo import UserinfoTool` — occurrences: 1; verified at `packages/ai-parrot/tests/tools/test_userinfo_tool.py:14` (literal line search; re-check before editing).

```python
# DELETE this entire tracked file, including its legacy imports and definitions.
# No compatibility shim or replacement file at this old path.
# Validate absence through test_pbac_guardrails_e2e.py and collection checks.
```

**Why**: DELETE existing legacy file (MODIFY encodes an existing-file removal in Complexity Contract).

### `packages/ai-parrot/src/parrot/stores/kb/user.py` (MODIFY)

Anchor `class UserInfo(AbstractKnowledgeBase):` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/stores/kb/user.py:11` (literal line search; re-check before editing).

Anchor `class UserPreferences(RedisKnowledgeBase):` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/stores/kb/user.py:204` (literal line search; re-check before editing).

```python
# DELETE the complete region starting at class UserInfo(AbstractKnowledgeBase):
# and ending immediately BEFORE class UserPreferences(RedisKnowledgeBase):.
# Preserve UserPreferences and its methods unchanged.
# Replace imports with only the imports still used by UserPreferences:
from __future__ import annotations
from typing import List, Dict, Any, Optional
from .redis import RedisKnowledgeBase
```

**Why**: Remove three legacy KB classes while preserving UserPreferences.

### `packages/ai-parrot-tools/src/parrot_tools/__init__.py` (MODIFY)

Anchor `    "employees": "parrot_tools.employees.EmployeesTool",` — occurrences: 1; verified at `packages/ai-parrot-tools/src/parrot_tools/__init__.py:37` (literal line search; re-check before editing).

```python
# DELETE exactly this TOOL_REGISTRY entry:
# "employees": "parrot_tools.employees.EmployeesTool",
# Do not introduce user/employee core-toolkit discovery entries.
```

**Why**: Remove the registry entry for the deleted concrete legacy tool.

### `packages/ai-parrot-server/src/parrot/handlers/comm_center.py` (MODIFY)

Anchor `    convention (see ``parrot.interfaces.hierarchy``).` — occurrences: 1; verified at `packages/ai-parrot-server/src/parrot/handlers/comm_center.py:79` (literal line search; re-check before editing).

```text
# REPLACE the one docstring line referencing parrot.interfaces.hierarchy with:
    convention (see ``parrot.auth.userinfo``).
```

**Why**: Keep the connection-pattern reference valid after hierarchy removal.

### `examples/askbuddy/test_agent.py` (MODIFY)

Anchor `from parrot.stores.kb.user import UserInfo` — occurrences: 1; verified at `examples/askbuddy/test_agent.py:4` (literal line search; re-check before editing).

Anchor `    pse = EmployeeHierarchyManager(` — occurrences: 1; verified at `examples/askbuddy/test_agent.py:52` (literal line search; re-check before editing).

Anchor `    agent = Agent(` — occurrences: 1; verified at `examples/askbuddy/test_agent.py:60` (literal line search; re-check before editing).

```python
# REPLACE the UserInfo/EmployeeHierarchyKB/EmployeeHierarchyManager imports with:
from parrot.tools.user_toolkit import UserToolkit
# DELETE pse = EmployeeHierarchyManager(...) and both legacy register_kb calls.
# Add to the existing Agent(...) kwargs:
userdata={"hierarchy": True},
tools=UserToolkit().get_tools(),
# FILL IN: keep the rest of the example intact; trusted PermissionContext or
# authenticated request is required for profile data, not ask(user_id=); AC18.
```

**Why**: Migrate the AskBuddy agent to userdata and the self-scoped toolkit.

### `examples/askbuddy/test_bot.py` (MODIFY)

Anchor `from parrot.stores.kb.user import UserInfo, UserProfileKB` — occurrences: 1; verified at `examples/askbuddy/test_bot.py:3` (literal line search; re-check before editing).

Anchor `    agent = BasicBot(` — occurrences: 1; verified at `examples/askbuddy/test_bot.py:39` (literal line search; re-check before editing).

```python
# REPLACE the legacy KB import with:
from parrot.tools.user_toolkit import UserToolkit
# DELETE the UserInfo and UserProfileKB register_kb calls.
# Add to the existing BasicBot(...) kwargs:
userdata=True,
tools=UserToolkit().get_tools(),
# FILL IN: preserve unrelated example behavior and describe trusted identity; AC18.
```

**Why**: Migrate the AskBuddy bot to the same core APIs.

### `packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py` (MODIFY)

Anchor `from parrot.stores.kb.user import UserInfo, UserProfileKB` — occurrences: 1; verified at `packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py:36` (literal line search; re-check before editing).

Anchor `    def test_kb_regression(self):` — occurrences: 1; verified at `packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py:258` (literal line search; re-check before editing).

```python
# DELETE the UserInfo/UserProfileKB import and obsolete coexistence docstring claim.
# Add imports for the replacement regression:
from importlib import import_module
from parrot.auth.hierarchy import EmployeeHierarchyService
from parrot.stores.kb.user import UserPreferences
from parrot.tools.user_toolkit import UserToolkit
from parrot.tools.employee_toolkit import EmployeeToolkit
# REPLACE TestRegressions.test_kb_regression with:
def test_userdata_hard_cut(self) -> None:
    """Keep replacements importable and prove removed entry points are gone."""
    # FILL IN: check removed attributes/modules and TOOL_REGISTRY employees absence;
    # verify UserPreferences and all three replacement APIs remain importable; AC17/21.
    raise NotImplementedError
```

**Why**: Retain PBAC behavior tests while replacing the invalid legacy-import regression.

### FILL IN checklist

- [ ] Finish replacement smoke assertions and update the existing integration-test module summary.
- [ ] Migrate example constructor kwargs/removal regions while preserving unrelated behavior.

## Acceptance Criteria

- [ ] AC17: all seven legacy classes and TOOL_REGISTRY["employees"] are gone; UserPreferences imports.
- [ ] AC18: both AskBuddy examples use userdata/UserToolkit and no removed symbols.
- [ ] AC21: parrot.interfaces.hierarchy and examples/kb/hierarchy.py are deleted; user/employee paths import no arangoasync.
- [ ] PBAC behavior tests remain intact; test_rediskb.py still collects.
- [ ] No removed legacy runtime imports remain in tracked package sources or migrated examples.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py -q`

## Test Specification

Required collection check: `pytest packages/ai-parrot/tests/test_rediskb.py --collect-only -q`. This checks AC17 importability only; it is deliberately outside the runtime Validation Contract so feature tests do not require live Redis.

Replace only the obsolete KB regression with import/registry removal checks and replacement smoke assertions. Leave policy evaluator, denial, telemetry and defense-in-depth tests intact. Collect Redis KB tests without running against a live Redis. Scope source scans to tracked package/example files; local ignored examples are not feature targets. Syntax-check the migrated examples without making network/LLM calls.

## Agent Instructions

1. Use `$sdd-start TASK-6291` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6291
- Feature: session-userdata-layer
- Implementation SHA: 7fc03f67c7960df5ff8532073b5453a7a385b866
- Closed at (UTC): 2026-12-09T17:54:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 497.3s · Tokens: n/a |
