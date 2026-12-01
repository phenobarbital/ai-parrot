---
type: feature
base_branch: dev
feature_id: FEAT-924
status: approved
projects: [ai-parrot]
tags: [dataset-manager, isolation, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Keep governed frames out of shared REPL state

**Feature ID**: FEAT-924
**Status**: approved
**Date**: 2026-12-01
**Discovered-from**: `issue:52dc58e55376`

## 1. Motivation

DatasetEntry stores self-governed frames per subject, but DatasetManager exports the current
subject's frame through get_active_dataframes and caches its columns/statistics in df_guide.
A shared PythonPandasTool retains those bindings after the subject changes. The current
test only clears them by explicitly synchronizing again, leaving a window of exposure.

## 2. Design

Treat bulk dataframe export and the cached guide as shared surfaces. Exclude self-governed
frames from both synchronous and lazy bulk exports. In the guide, render a static governed
dataset description and fetch instruction before calling to_info or inspecting loaded state.
Exclude governed entries from the guide's loaded-data usage examples. Keep subject-scoped
materialize, entry slots, metadata and fetch result data unchanged.

The fetch result must not promise a REPL binding for a governed source. Set python_variable
and python_alias to null, and instruct the caller to use conditions/aggregation in fetch_dataset.
Large governed results must not suggest accessing the omitted rows through a REPL variable.
Ordinary datasets retain their aliases, callback synchronization and usage text.

## 3. Module Breakdown and Interface Skeletons

One atomic task modifies these existing files:

- packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
- packages/ai-parrot/src/parrot/tools/pythonpandas.py
- packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py

Review correction: PythonPandasTool.__init__ must pass the manager's stable alias map
to _process_dataframes. Filtering the export must not renumber ordinary dataset aliases.

Signatures remain unchanged:

```python
def get_active_dataframes(self) -> Dict[str, pd.DataFrame]:
    # Export active, loaded, non-governed entries only.
    ...

async def get_active_dataframes_lazy(self) -> Dict[str, pd.DataFrame]:
    # Skip governed entries before loading or inspecting their frame.
    ...

def _generate_dataframe_guide(self) -> str:
    # Static governed instructions before entry.to_info; no frame-derived data.
    ...
```

## 4. Test Specification

Update prior assumptions that governed frames enter the REPL. Exercise materialize and fetch,
subject A/B switches without explicit re-sync, mixed ordinary/governed sources, cached and fresh
guides, and large governed result guidance. Assert ordinary exports and aliases still work.

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/test_dataset_self_governed_source.py
- packages/ai-parrot/tests/test_pythonpandas_integration.py
markers: none

## 5. Acceptance Criteria

- Governed frames never appear in synchronous/lazy bulk exports or pandas REPL namespaces.
- Cached/fresh guides contain no subject-specific columns, row counts, statistics or samples.
- Governed fetches still return authorized data and semantic metadata to the caller.
- Governed fetch responses advertise no REPL variable; incomplete results direct callers to fetch conditions.
- Ordinary dataframe exports, aliases and guide details remain functional.
- Targeted tests and configured lint pass; independent review findings are resolved.

## 6. Codebase Contract

Verified on 2026-12-01:

- `DatasetEntry._governed()` at tool.py:298 reads source.self_governed.
- `DatasetManager.get_active_dataframes()` at tool.py:2596 supplies PythonPandasTool.__init__,
  clone, sync_from_manager and drift recovery; no consumer change is required.
- `get_active_dataframes_lazy()` at tool.py:2600 currently exports any loaded active entry.
- `_generate_dataframe_guide()` at tool.py:4202 calls entry.to_info and reads frames.
- `get_guide()` at tool.py:4429 returns the shared cached string.
- `_OwnerColumnSource` in the scoped test module produces subject-specific column names.
- `PythonPandasTool` is imported from `parrot.tools.pythonpandas`; its satellite module is a shim.
- pandas and pytest are existing dependencies; no dependency changes.

### Does NOT Exist

There is no subject key on DatasetManager.df_guide or PythonPandasTool.locals/globals.
No new allow-governed-REPL flag or implicit per-session guarantee is introduced.

### Edit Sites

| File | Anchor | Occurrences |
|---|---|---|
| tool.py | `    def get_active_dataframes(self) -> Dict[str, pd.DataFrame]:` | 1 |
| tool.py | `    def _generate_dataframe_guide(self) -> str:` | 1 |
| test_dataset_self_governed_source.py | `async def test_manager_accessors_hide_other_subjects_frames() -> None:` | 1 |

## 7. Constraints and Risks

Do not broaden into dataset registration, authorization policy or arbitrary user-written REPL code.
This changes automatic export for governed sources even in isolated sessions; direct authorized
fetches remain available. No provider, database or external service is needed for validation.

## 8. Open Questions

None: use the issue's proposed exclusion from shared REPL/guide surfaces.

## Worktree Strategy

One feature worktree `feat-FEAT-924-dataset-manager-tool-tech-debt` from origin/dev.
Main checkout receives SDD artifacts only; code changes happen in the feature worktree.
