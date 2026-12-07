# TASK-6178: M3: select.context, TAB_INDEX_OUT_OF_RANGE

**Feature**: FEAT-983 — A2UI catalog — drill, tabs and selection phases
**Spec**: `sdd/specs/a2ui-catalog-drill-navigation.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6177
**Assigned-to**: unassigned

---

## Context

Spec §2 D5, D7, Q3, §3 Module 3. `select` gains an optional `context` (same shape as `openOverlay.context`, read at `/$selection/<scope>/<key>`), its description loses "has no reader…"; a literal `selectTab.index` must be < the target's tab count (`TAB_INDEX_OUT_OF_RANGE`, hard). `clear.scope` phase values were added by TASK-6176.

---

## Scope

- `_interactions.py`: `select.properties.context = {"type":"object","additionalProperties": _DYNAMIC_STRING}`; new description (selection readable at /$selection/<scope>/key and /<contextKey>; re-selecting the same key clears).
- `base.py`: `TAB_INDEX_OUT_OF_RANGE` (hard). `_conformance.py`: literal `index >= len(tabs.tabs)` → hard.
- Tests in `test_conformance_interactions.py`.

**NOT in scope**: opening `tabs`/`selection` (TASK-6182/6183); guide text (TASK-6179).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | select.context + description |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | TAB_INDEX_OUT_OF_RANGE code |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | selectTab index check |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py` | MODIFY | select_context_shape, clear_scope_enum_by_phase, selectTab_index_out_of_range |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the `dev` clone at `712a2ba002`, 2026-12-06. Use these exact names; grep anything not listed.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.base import DRILL_INVALID   # added by TASK-6177 (same import block)
```

### Existing Signatures to Use
```python
# parrot/_interactions.py
"description": "Records the selected entity for a named scope; has no reader until master/detail ships.",   # :222 (occ 1)
"context": {"type": "object", "additionalProperties": _DYNAMIC_STRING},   # :250 openOverlay.context — the shape to copy
"description": "Activates a tab of a Tabs component.",   # :264 (occ 1) selectTab {tabs, index >= 0}

# _conformance.py
("selectTab", "tabs"): frozenset({"Tabs"}),   # :564 target type already enforced
def _check_targets(...)   # :614 — by_id gives the Tabs component; its `tabs` list length bounds index
```

### Does NOT Exist
- ~~`TAB_INDEX_OUT_OF_RANGE`~~ — does not exist yet.
- ~~a `DetailPane` component~~ — not in this spec (Q3).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#reaction_args_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_targets",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_reaction_args"
  ]
}
```

---

## Implementation Notes

- `select`/`selectTab` are not shipped with the production gate, so the artifact is unchanged. **Artifact invariant (tonight's version policy):** with the production gate (`ENABLED_FEATURES` unchanged) the exported catalog must stay byte-identical, so `test_export_artifact.py::test_committed_artifact_is_fresh` stays green without regenerating the artifact or bumping the version. If your change alters the export, stop and report.
- A bound (non-literal) `index` is not checked.
- Parallel features tonight (ai-parrot FEAT-980 page-finish-catalog, FEAT-981 photo-gallery, FEAT-982 map-regions, FEAT-984 micro-charts) also edit `_interactions.py`, `_conformance.py`, `chart.py`, `guide.py`/`guide_examples.py` and share the GUIDE_MAX_CHARS budget; keep the change minimal and localized — merge conflicts are resolved tomorrow.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the `select` args — *why*: D5.
2. Add the code and the index check — *why*: D7.
3. Tests (flags flipped in the test).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 — :222 REPLACE the select description with:
        "description": (
            "Records the selected entity for a named scope, read at /$selection/<scope>/key and "
            "/$selection/<scope>/<contextKey>; re-selecting the same key clears it."
        ),
# and add to select.properties (after "key": _DYNAMIC_STRING, :225):
            "context": {"type": "object", "additionalProperties": _DYNAMIC_STRING},
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
# AFTER DRILL_INVALID (added by TASK-6177)
#: [hard] A literal ``selectTab.index`` is not below the target ``Tabs``' tab count.
TAB_INDEX_OUT_OF_RANGE = "TAB_INDEX_OUT_OF_RANGE"
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# FILL IN: in _check_targets (or right after it is called for selectTab), when args["index"] is an int and the target
# Tabs has a `tabs` list: index >= len(tabs) -> _hard(TAB_INDEX_OUT_OF_RANGE, ..., owner) — bounded by D7
```

### FILL IN checklist
- [ ] index check placement — D7
- [ ] tests for context shape / clear enum / index

---

## Acceptance Criteria

- [ ] `select.context` object of dynamic strings validates; a list or number → hard `INVALID_REACTION_ARGS`.
- [ ] `clear.scope` offers `selection`/`drill` only with their feature.
- [ ] Literal `selectTab.index >= len(tabs)` → hard `TAB_INDEX_OUT_OF_RANGE`.
- [ ] Artifact unchanged; every new assertion mutation-checked.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py (extend; flags flipped with monkeypatch on ix.ENABLED_FEATURES)
def test_select_context_shape(): ...           # FILL IN
def test_clear_scope_enum_by_phase(): ...      # FILL IN (uses offered_reaction_args from TASK-6176)
def test_selectTab_index_out_of_range(): ...   # FILL IN
```

---

## Agent Instructions

1. Work in the FEAT-983 worktree (`parrot sdd worktree ensure --slug a2ui-catalog-drill-navigation --feature-id FEAT-983`), never on `dev`.
2. Check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-drill-navigation.json`; mark this task `in-progress`.
3. Re-verify the Codebase Contract (grep each anchor; a count of 0 is drift: stop and report).
4. Start from the Implementation Blueprint, complete every `FILL IN`, never change a fixed signature or path.
5. Run the Validation Commands; mutation-check every new assertion (revert the line, see red, restore by
   re-applying the edit, never `git checkout`).
6. Commit only the files listed above; close with `parrot sdd task close TASK-6178 a2ui-catalog-drill-navigation verified`; fill in the
   Completion Note.
7. Activate the project venv first; run only the listed test files (never a full-suite pytest). `ruff check` the touched files.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback, no coder MCP)
**Date**: 2026-12-06
**Notes**: `select.context` + new description in `_ARGS`; `TAB_INDEX_OUT_OF_RANGE` (hard) via `_check_tab_index`, called from `_check_action` for `selectTab`. A bound `index` is rejected by the unchanged args schema (`index` is an integer), so the range check only sees literals. Artifact unchanged (select/selectTab not shipped); test_export_artifact green. Mutation-checked. No golden changed.

**Deviations from spec**: none
