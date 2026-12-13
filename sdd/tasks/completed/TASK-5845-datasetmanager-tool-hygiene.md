# TASK-5845: DatasetManager default tool hygiene

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec G2 and Module 2; decision `dataset-manager-hide-admin-tools-by-default`. `DatasetManager` exposes 34
`dataset_*` tools to the LLM, 13 of them programmatic, storage-creating, deprecated or Python-only. This task
hides those 13 by default and adds an opt-in to bring them back.

---

## Scope

- Expand `DatasetManager.exclude_tools` with the 13 names listed in the blueprint.
- Add `expose_admin_tools: bool = False` to `DatasetManager.__init__()`; `True` restores the 13 tools.
- Add tests to the existing `test_dataset_manager.py`.

**NOT in scope**: removing or renaming any Python method (all stay callable from code); `DatasetManagerConfig`
changes; `PandasAgent` changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Excluded-tool tuples + `expose_admin_tools` |
| `packages/ai-parrot/tests/test_dataset_manager.py` | MODIFY | Two tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:668
# tool.py:19 already imports Tuple: from typing import Awaitable, Callable, Dict, List, Literal, Optional, Any, Sequence, Set, Tuple, Union, TYPE_CHECKING
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):  # line 668
    tool_prefix: str = "dataset"  # line 688
    exclude_tools = ("setup", "add_dataset", "list_available", "replay_datasources")  # line 692
    def __init__(self, df_prefix: str = "df", generate_guide: bool = True, include_summary_stats: bool = False,
                 auto_detect_types: bool = True, policy_guard=None, dataplane_guard=None,
                 usage_rules: Optional[str] = None, **kwargs):  # line 723
        super().__init__(**kwargs)  # line 734
    # all 13 methods exist as `async def`/`def` on the class (verified by grep): add_airtable_source,
    # add_deltatable_source, add_iceberg_source, add_mongo_source, add_smartsheet_source, add_table_source,
    # create_deltatable_from_parquet, create_iceberg_from_dataframe, get_active_dataframes_lazy,
    # get_datasets_summary, load_data, materialize, set_filters

# packages/ai-parrot/src/parrot/tools/toolkit.py
class AbstractToolkit:
    exclude_tools: tuple[str, ...] = ()  # line 262
    def get_tools(self, permission_context=None, resolver=None) -> list[AbstractTool]: ...  # line 522 — lazy
    def _generate_tools(self) -> None: ...  # line 575 — reads `*self.exclude_tools` (line 598) at generation time
```

### Does NOT Exist
- ~~`DatasetManager.expose_admin_tools`~~ / ~~`_ADMIN_AND_INTERNAL_TOOLS`~~ / ~~`_BASE_EXCLUDED_TOOLS`~~ — created by this task.
- ~~`AbstractToolkit.include_tools`~~ — there is no allow-list; only `exclude_tools`.
- No test in the repository references the 13 tool names (verified: `grep -rl` over `packages/*/tests` returns nothing), and `DEFAULT_USAGE_RULES` mentions none of them.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_dataset_manager.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._generate_tools"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Set the instance-level `exclude_tools` BEFORE `super().__init__(**kwargs)` — tools are generated lazily from
  `self.exclude_tools`, and setting it first is safe whatever the base constructor does.
- `expose_admin_tools` is a named parameter, so it is never forwarded in `**kwargs`.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the `exclude_tools` line with the three tuples — *why*: the opt-in needs the base list on its own.
2. Add the parameter and the instance override — *why*: per-instance opt-in without touching the class.
3. Add the two tests.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'exclude_tools = ("setup", "add_dataset", "list_available", "replay_datasources")' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# REPLACE that line (verified: tool.py:692) with:
    _BASE_EXCLUDED_TOOLS: Tuple[str, ...] = ("setup", "add_dataset", "list_available", "replay_datasources")
    #: FEAT-931 — programmatic source registration, storage creation, deprecated and Python-only helpers.
    #: Hidden from the LLM by default (still callable from Python); ``expose_admin_tools=True`` restores them.
    _ADMIN_AND_INTERNAL_TOOLS: Tuple[str, ...] = (
        "add_airtable_source",
        "add_deltatable_source",
        "add_iceberg_source",
        "add_mongo_source",
        "add_smartsheet_source",
        "add_table_source",
        "create_deltatable_from_parquet",
        "create_iceberg_from_dataframe",
        "get_active_dataframes_lazy",
        "get_datasets_summary",
        "load_data",
        "materialize",
        "set_filters",
    )
    exclude_tools = _BASE_EXCLUDED_TOOLS + _ADMIN_AND_INTERNAL_TOOLS
```
```python
# occurrences: 1 (verified: grep -c -F 'usage_rules: Optional[str] = None,' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# AFTER — insert below `usage_rules: Optional[str] = None,` in DatasetManager.__init__ (verified: tool.py:731)
        expose_admin_tools: bool = False,
# and insert immediately ABOVE the constructor's `super().__init__(**kwargs)` (verified: tool.py:734 — the first
# `super().__init__(**kwargs)` after `class DatasetManager`):
        # FEAT-931: opt back in to LLM-driven source registration. Instance-level override; the class
        # default stays trimmed. Must be set before tools are generated.
        self.expose_admin_tools: bool = expose_admin_tools
        if expose_admin_tools:
            self.exclude_tools = self._BASE_EXCLUDED_TOOLS
```
**Why**: tuple names and contents are fixed by the spec skeleton; `_BASE_EXCLUDED_TOOLS` is the only addition,
needed so the opt-in does not re-type the four original names. Add an `Args:` line for the new parameter if the
constructor has a docstring (FILL IN).

### `packages/ai-parrot/tests/test_dataset_manager.py` (MODIFY)
```python
# AFTER — append at end of file
_ADMIN_TOOL_NAMES = {
    "dataset_add_airtable_source",
    "dataset_add_deltatable_source",
    "dataset_add_iceberg_source",
    "dataset_add_mongo_source",
    "dataset_add_smartsheet_source",
    "dataset_add_table_source",
    "dataset_create_deltatable_from_parquet",
    "dataset_create_iceberg_from_dataframe",
    "dataset_get_active_dataframes_lazy",
    "dataset_get_datasets_summary",
    "dataset_load_data",
    "dataset_materialize",
    "dataset_set_filters",
}


def test_dataset_manager_default_exclude_tools():
    """Admin/internal tools are hidden by default; core analysis tools stay; at most 21 tools are exposed."""
    names = {tool.name for tool in DatasetManager().get_tools()}
    assert not (names & _ADMIN_TOOL_NAMES)
    assert {"dataset_list_datasets", "dataset_fetch_dataset", "dataset_get_metadata"} <= names
    assert len(names) <= 21
    # FILL IN: also assert the other core tools the spec names (dataset_get_dataframe, dataset_store_dataframe)
    # after confirming their exact generated names with `sorted(names)` — bounded by spec §4 M2 row 1.


def test_dataset_manager_expose_admin_tools_opt_in():
    """expose_admin_tools=True restores the admin source-registration tools on that instance only."""
    names = {tool.name for tool in DatasetManager(expose_admin_tools=True).get_tools()}
    assert _ADMIN_TOOL_NAMES <= names
    assert DatasetManager.exclude_tools == DatasetManager._BASE_EXCLUDED_TOOLS + DatasetManager._ADMIN_AND_INTERNAL_TOOLS
```
**Why**: `DatasetManager` is already imported by this test module — confirm at the top of the file, add the
import if it is missing (FILL IN).

### FILL IN checklist
- [ ] `__init__` docstring `Args:` entry for `expose_admin_tools` (if a docstring exists)
- [ ] `test_dataset_manager_default_exclude_tools` — remaining core-tool assertions with verified names
- [ ] Confirm `DatasetManager` import in the test module

---

## Acceptance Criteria

- [ ] `DatasetManager().get_tools()` exposes <= 21 tools and none of the 13 admin/internal names
- [ ] `DatasetManager(expose_admin_tools=True).get_tools()` includes all 13
- [ ] All 13 methods remain callable from Python
- [ ] `pytest packages/ai-parrot/tests/test_dataset_manager.py -q` passes (existing tests included)
- [ ] `ruff check packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_dataset_manager.py -q`

---

## Test Specification

See the MODIFY block above.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`.
2. Verify the Codebase Contract, mark the task `in-progress`, commit only the index.
3. Implement, complete every `FILL IN`, run the Validation Command with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5845 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5845
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 889a1f141a37da8b6743f7df991aaf23cfea599c
- Closed at (UTC): 2026-12-01T21:48:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: n/a · Tokens: n/a |
