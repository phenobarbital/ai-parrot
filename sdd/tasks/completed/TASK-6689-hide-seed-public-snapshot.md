# TASK-6689: Hide seed_public_snapshot from the LLM tool list

**Feature**: FEAT-1063 — DatasetManager tool fixes: hide seed_public_snapshot, record FEAT-1049 by-design choices
**Spec**: `sdd/specs/dataset-manager-tool-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0f6e2bc2936c`

---

## Context

This task implements spec module M1 ("Hide seed_public_snapshot from the LLM").

`DatasetManager.seed_public_snapshot(cache: CatalogSnapshotCache)` (FEAT-1034) is a public async method on the toolkit.
It appears in neither `_BASE_EXCLUDED_TOOLS` nor `_ADMIN_AND_INTERNAL_TOOLS`, so `get_tools()` registers it as the
LLM tool `dataset_seed_public_snapshot`. This was verified on the main checkout at `2cb43f41d1`: the tool appears for
`DatasetManager()` and for `DatasetManager(expose_admin_tools=True)`, and building it logs a pydantic
`schema-for-unknown-type` error for `CatalogSnapshotCache`. The method is internal plumbing that the server calls from
Python (`packages/ai-parrot/src/parrot/bots/data.py:1085`), so the model must never be offered it (issue:0f6e2bc2936c).

---

## Scope

**Ladder**: R6 · reuses `DatasetManager._BASE_EXCLUDED_TOOLS` (`tool.py:863`) · est. 2 LOC

- Add `"seed_public_snapshot"` to `DatasetManager._BASE_EXCLUDED_TOOLS`, right after `"set_semantic_toolkit"`, with a
  two-line comment. It goes in `_BASE_EXCLUDED_TOOLS` (not `_ADMIN_AND_INTERNAL_TOOLS`), so that
  `expose_admin_tools=True` cannot restore it.
- Add `import inspect` and the test `test_seed_public_snapshot_is_never_an_llm_tool` to
  `packages/ai-parrot/tests/test_dataset_manager.py`.

**NOT in scope**:
- Any change to `seed_public_snapshot` itself or its callers (`parrot/bots/data.py`, server session code).
- `_ADMIN_AND_INTERNAL_TOOLS`, `expose_admin_tools` handling, or other exclusions.
- The by-design notes (TASK-6690).
- Editing the existing tests `test_dataset_manager_default_exclude_tools` / `test_dataset_manager_expose_admin_tools_opt_in`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Add `"seed_public_snapshot"` to `_BASE_EXCLUDED_TOOLS` |
| `packages/ai-parrot/tests/test_dataset_manager.py` | MODIFY | `import inspect`; add `test_seed_public_snapshot_is_never_an_llm_tool` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.

Verified on origin/dev `2cb43f41d1`.

### Verified Imports
```python
import inspect  # stdlib
from parrot.tools.dataset_manager import DatasetManager, DatasetEntry, DatasetInfo  # test_dataset_manager.py:5 (existing)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):
    _BASE_EXCLUDED_TOOLS: Tuple[str, ...] = (  # line 863; last entries "add_semantic" (:872), "set_semantic_toolkit" (:873), ")" (:874)
    _ADMIN_AND_INTERNAL_TOOLS: Tuple[str, ...] = (  # line 877
    exclude_tools = _BASE_EXCLUDED_TOOLS + _ADMIN_AND_INTERNAL_TOOLS  # line 892
    # __init__: expose_admin_tools=True → self.exclude_tools = self._BASE_EXCLUDED_TOOLS (lines 972-973)
    async def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]:  # line 3839

# packages/ai-parrot/tests/test_dataset_manager.py
# :1 docstring, :2 "import pytest", :3 "import pandas as pd", :4 "import numpy as np"
_ADMIN_TOOL_NAMES = {  # line 723 — tool names carry the "dataset_" prefix
def test_dataset_manager_default_exclude_tools():  # line 740 — asserts len(names) <= 23
def test_dataset_manager_expose_admin_tools_opt_in():  # line 754; its body ends with "    )" at line 760
```

### Does NOT Exist
- ~~`"seed_public_snapshot"` in `_BASE_EXCLUDED_TOOLS` or `_ADMIN_AND_INTERNAL_TOOLS`~~: absent today (the bug)
- ~~`import inspect` in `test_dataset_manager.py`~~: not imported yet
- ~~`test_seed_public_snapshot_is_never_an_llm_tool`~~: this task creates it
- ~~Any test asserting the tool name `dataset_seed_public_snapshot` is present~~: none under `packages/*/tests`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/test_dataset_manager.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.seed_public_snapshot"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep the tuple's existing order; append the new entry after `"set_semantic_toolkit"`.
- `test_dataset_manager_expose_admin_tools_opt_in` asserts `DatasetManager.exclude_tools == _BASE + _ADMIN`. Adding the
  name to `_BASE_EXCLUDED_TOOLS` keeps that equality, because `exclude_tools` is computed from the tuple.
- `seed_public_snapshot` must stay a public coroutine method: the server and the FEAT-1034 tests call it from Python.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the new tuple entry in `tool.py`. *Why*: `get_tools()` skips every name in `exclude_tools`, and
   `_BASE_EXCLUDED_TOOLS` is the one tuple kept even with `expose_admin_tools=True`.
2. Add `import inspect` to the test module's imports. *Why*: the test checks the method is still a coroutine function.
3. Append the new test after `test_dataset_manager_expose_admin_tools_opt_in`. *Why*: it sits beside the other exclusion tests.
4. Run the Validation Commands. *Why*: the existing exclusion tests and the FEAT-1034 seed tests must stay green.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        "set_semantic_toolkit",' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# AFTER — insert below `        "set_semantic_toolkit",` (verified: tool.py:873)
        # FEAT-1034: host-only public-snapshot adoption, called from Python by the server
        # (parrot/bots/data.py). Never an LLM tool, even with expose_admin_tools=True.
        "seed_public_snapshot",
```
**Why**: The entry must be in `_BASE_EXCLUDED_TOOLS`, because `expose_admin_tools=True` replaces `exclude_tools` with
that tuple alone (`tool.py:972-973`).

### `packages/ai-parrot/tests/test_dataset_manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^import pytest$' packages/ai-parrot/tests/test_dataset_manager.py)
# BEFORE — insert above `import pytest` (verified: test_dataset_manager.py:2)
import inspect
```
```python
# occurrences: 1 (verified: grep -c 'def test_dataset_manager_expose_admin_tools_opt_in():' packages/ai-parrot/tests/test_dataset_manager.py)
# AFTER — insert below the end of `test_dataset_manager_expose_admin_tools_opt_in` (its last line "    )", test_dataset_manager.py:760),
# separated by two blank lines


def test_seed_public_snapshot_is_never_an_llm_tool():
    """FEAT-1034 snapshot seeding is host-only: never an LLM tool, still callable from Python (FEAT-1063)."""
    assert "seed_public_snapshot" in DatasetManager._BASE_EXCLUDED_TOOLS
    for manager in (DatasetManager(), DatasetManager(expose_admin_tools=True)):
        names = {tool.name for tool in manager.get_tools()}
        assert "dataset_seed_public_snapshot" not in names
    assert inspect.iscoroutinefunction(DatasetManager.seed_public_snapshot)
```
**Why**: The test covers both constructor modes, because the bug is visible in both, and it keeps the Python entry point.

### FILL IN checklist
- [ ] None. Both blocks are complete; only re-verify each anchor's `grep -c` before inserting.

---

## Acceptance Criteria

- [ ] `"seed_public_snapshot"` is in `DatasetManager._BASE_EXCLUDED_TOOLS` (spec AC 1).
- [ ] `dataset_seed_public_snapshot` is absent from `get_tools()` for `DatasetManager()` and `DatasetManager(expose_admin_tools=True)` (spec AC 2).
- [ ] `seed_public_snapshot` is still a coroutine method; the FEAT-1034 seed tests pass (spec AC 3).
- [ ] `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_dataset_manager.py -q`
- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py -q`

---

## Test Specification

`test_seed_public_snapshot_is_never_an_llm_tool` (blueprint above) is the only new test.
`test_dataset_manager_default_exclude_tools` and `test_dataset_manager_expose_admin_tools_opt_in` must pass unchanged.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `dev`
   (`parrot sdd worktree ensure --slug dataset-manager-tool-fixes --feature-id FEAT-1063`)
2. **Read the spec** at the path listed above
3. **Check dependencies**: every `Depends-on` task must be `"done"` in `sdd/tasks/index/dataset-manager-tool-fixes.json`
4. **Verify the Codebase Contract** before writing code (re-run the `grep -c` of every anchor)
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; never change a path or anchor it fixes
7. **Verify** every acceptance criterion with the Validation Commands (`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-semantic/src`)
8. **Commit the code**, staging only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6689 dataset-manager-tool-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6689
- Feature: dataset-manager-tool-fixes
- Implementation SHA: efbd2af3a502039401f2fb84c19da173ddf92ea6
- Closed at (UTC): 2026-12-20T01:47:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 184s · Tokens: 244338 in / 4055 out |
