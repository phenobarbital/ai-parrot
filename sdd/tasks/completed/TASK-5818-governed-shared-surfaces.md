# TASK-5818: Exclude governed frames from shared REPL and guide surfaces

**Feature**: FEAT-924 — Keep governed frames out of shared REPL state
**Spec**: `sdd/specs/dataset-manager-tool-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:52dc58e55376`

## Context

Per-subject DatasetEntry slots do not protect the shared PythonPandasTool namespaces or df_guide
after a subject switch. Implement the spec's shared-surface exclusion boundary.

## Scope

Filter governed frames from both bulk exports, render static governed guide instructions,
and remove misleading REPL variable promises from governed fetch results. Add regression
coverage for subject switches and ordinary datasets. Authorization and direct fetch remain unchanged.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Safe shared exports and truthful fetch hints |
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | MODIFY | Preserve manager aliases during initial binding |
| `packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py` | MODIFY | Subject-switch and ordinary-dataset regressions |

## Codebase Contract

### Verified Imports

```python
import pandas as pd
import pytest
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.pythonpandas import PythonPandasTool
```

All imports already occur in the test file. DatasetEntry._governed() returns the source's
self_governed boolean (tool.py:298). get_active_dataframes is consumed by every manager-based
PythonPandasTool binding path (pythonpandas.py:106,334,385,421). The existing _OwnerColumnSource
and _SemanticSource test doubles provide secret column names and semantic metadata.

### Existing Signatures

```python
# tool.py:2596,2600,4202,4429
def get_active_dataframes(self) -> Dict[str, pd.DataFrame]: ...
async def get_active_dataframes_lazy(self) -> Dict[str, pd.DataFrame]: ...
def _generate_dataframe_guide(self) -> str: ...
def get_guide(self) -> str: ...
```

### Does NOT Exist

The cached guide and REPL dictionaries have no subject key. No subject-scoped guide API
or REPL export permission flag exists; do not assume one.

## Complexity Contract

```json
{"schema_version":1,"targets":[{"path":"packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py","action":"MODIFY"},{"path":"packages/ai-parrot/src/parrot/tools/pythonpandas.py","action":"MODIFY"},{"path":"packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py","action":"MODIFY"}],"contract_symbols":["sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes","sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._generate_dataframe_guide","sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool._process_dataframes"]}
```

## Implementation Blueprint

### Steps (in order)

1. Exclude entry._governed() from both bulk exports because their consumers persist frames globally.
2. Render static governed instructions before entry.to_info because that method reads the caller's slot.
3. Exclude governed entries from guide usage examples and remove REPL hints from their fetch response.
4. Update tests and add mixed-source/subject-switch coverage because explicit re-sync alone hides the leak.

### tool.py (MODIFY)

```python
# Anchor: def get_active_dataframes(self) -> Dict[str, pd.DataFrame]:
# occurrences: 1 (verified with rg -c -F); tool.py:2596
# Keep the signature and filter the existing export comprehension:
return {
    name: entry.df
    for name, entry in self._datasets.items()
    if not entry._governed() and entry.is_active and entry.loaded
}
```

Also skip governed entries in get_active_dataframes_lazy. At the unique
`def _generate_dataframe_guide(self) -> str:` anchor (one occurrence, tool.py:4202),
insert the governed branch before `info = entry.to_info(alias=alias)`. Render only dataset name
and a static fetch_dataset instruction, then continue. Do not call to_info or read a governed
frame for guide generation. Exclude governed entries from active_loaded. In fetch_dataset,
override python_variable/python_alias to None and usage_hint; for large governed results,
override note to recommend query conditions rather than REPL access.

### test_dataset_self_governed_source.py (MODIFY)

```python
# Anchor: async def test_manager_accessors_hide_other_subjects_frames() -> None:
# occurrences: 1 (verified with rg -c -F)
# Update expectations: neither subject's frame may be exported into shared state.
```

Add assertions for both bulk methods, cached guide after switching subjects without regeneration,
pandas locals/globals/df_locals without re-sync, ordinary-frame preservation and truthful large-result hints.
Use the existing test doubles and no new dependencies.

### pythonpandas.py (MODIFY; independent-review correction)

Verified constructor anchor at line 113 (one occurrence):

```python
# Process DataFrames before initializing parent
self._process_dataframes()
```

Pass `alias_map=dataset_manager._get_alias_map() if dataset_manager is not None else None`.
The existing `_process_dataframes(self, alias_map: Optional[Dict[str, str]] = None)` at line 493
already accepts this argument, as used in sync_from_manager. This preserves the same alias
identities before the first sync. Assert ordinary names and aliases immediately after construction.

### FILL IN checklist

- [ ] Exact static guide and response wording: no REPL availability claim for governed sources.
- [ ] Test inputs and assertions cover all acceptance criteria and both subject identities.

## Acceptance Criteria

- [ ] Bulk exports and pandas namespaces contain no governed frame under either subject.
- [ ] Cached/fresh guides contain no governed frame-derived data.
- [ ] Direct fetch returns authorized rows and metadata, with no REPL variable promise.
- [ ] Ordinary exports/aliases/guide behavior passes regression checks.
- [ ] Scoped tests and lint pass; independent review is complete.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py -q`
- `pytest packages/ai-parrot/tests/test_pythonpandas_integration.py -q`

## Test Specification

Use _OwnerColumnSource to identify leaks as secret_a/secret_b. Bind a real PythonPandasTool,
materialize and fetch as A, then switch to B without a synchronization call and inspect all
shared dictionaries and get_guide. Repeat with an ordinary dataframe present. Test large semantic
responses and retain existing semantic completeness/denial/cache/slot-isolation checks.

## Agent Instructions

Implement in the FEAT-924 worktree, set PYTHONPATH to that worktree's core source, record test
logs under artifacts/logs, commit only scoped code and SDD state, and finalize with real evidence.

## Completion Note

- Task: TASK-5818
- Feature: dataset-manager-tool-tech-debt
- Implementation SHA: 087bdb2be14b4efc226c8e1a29f4f1f7e7a3fe29
- Closed at (UTC): 2026-12-01T02:56:13+00:00
- Fix commits: 5af9aa91978587b8cb30b2e30f50535739a30444, 087bdb2be14b4efc226c8e1a29f4f1f7e7a3fe29

| Metric | Value |
|---|---|
| validation_refs | 4 |
| fix_commits | 2 |
| compaction | unsupported_host; fresh independent reviewer used |
| e2e | optional, missing plan; allowed by closeout gate |
| implementation | Governed frames excluded from shared bulk exports and cached guide; truthful fetch response hints; ordinary constructor aliases preserved. |
| integration_tests | 99 passed; 2 pre-existing failures reproduced on unchanged main checkout |
| lint | Ruff passed; Black formatted scoped files |
| review | Independent fresh reviewer approved final HEAD, R1 resolved |
| targeted_tests | 52 passed |
