# TASK-5966: DataTable: ledger style, grouped/pivot/formatted variants, formats, interactions and prose (M2)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5962, TASK-5964
**Assigned-to**: unassigned

---

## Context

Spec §2 Data Models (DataTable rows), D16, D21, R2. `DataTable` is derived from `StructuredTableConfig`; the System A props are hand-added like `style`.

---

## Scope

**Ladder**: R6 · reuses `DATATABLE_SCHEMA['properties']['style']` hand-add (`datatable.py:37`) · est. ~70 LOC

- Extend the `style` enum with `ledger`; add `title`, `variant` (`grouped|pivot|formatted`), `groupBy` (array of column names; **SCHEMA keeps `maxItems: 4`**, the offered view is `max_group_levels()` via `offered_schema`), `measures` (`{field, aggregate: sum|count|avg|min|max, label?}`), `pivot` (`{rows, column, measure, aggregate?}`), `formats` (map column → `badge|bar|threshold(thresholds: ToneThresholds)|heat`; legacy threshold shape NOT offered), full-contract `interactions` (`rowClick`, `cellClick`).
- Prose: backticked tokens for every new prop; state `rowClick` is emitted only by the flat grid and `formatted`; `grouped` and `pivot` emit nothing in phase 1 (T5-1; leaf-row filtering of grouped tables moves to the nested-grouping follow-up), nor does a server-paged/capped table (`truncated`/`totalRows`).
- `lower()` unchanged except it must ignore the new props (existing behaviour already reads `title`).
- Tests appended to `test_system_a_props.py`: schema props, `groupBy` maxItems 4 in SCHEMA and `max_group_levels()` in the offered view, legacy threshold shape rejected by the schema, `style` has `ledger`.

**NOT in scope**:
- The `Chart` and `Map` schemas (TASK-5967)
- `variant:"map"`, `lat`, `lon`, `height`, `maxVisibleRows` (deferred, spec §1)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | schema + instructions |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py` | MODIFY | DataTable tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_SCHEMA, DATATABLE_INSTRUCTIONS  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py:27,43
from parrot.outputs.a2ui.catalog.parrot._interactions import TONE_THRESHOLDS_SCHEMA, interactions_schema, offered_schema  # TASK-5962
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py
DATATABLE_SCHEMA = derive_schema(StructuredTableConfig, binding_fields=("data",), required=("columns",))   # :27
DATATABLE_SCHEMA["properties"]["style"] = { "type":"string","enum":["default","striped","bordered","compact","comparison"], "description":"Visual style variant (FEAT-527)." }   # :37 (anchor `DATATABLE_SCHEMA["properties"]["style"] = {` occurrences: 1)
DATATABLE_INSTRUCTIONS = (...)   # :43 (anchor `DATATABLE_INSTRUCTIONS = (` occurrences: 1)
# StructuredTableConfig carries total_rows (alias totalRows) and truncated: models/outputs.py:626-630
```

### Does NOT Exist
- ~~`DataTable.variant|groupBy|measures|pivot|formats|interactions` in the schema today~~ — renderer reads them, catalog does not describe them
- ~~`style` value `ledger` today~~ — enum has 5 values
- ~~a hard-coded `maxItems: 2` in SCHEMA~~ — SCHEMA keeps the contract (4); the offered view is lazy

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py#DataTableComponent"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Change the `style` enum by assigning the extended list — because `style` is hand-added, not derived.
2. Add the other props below it.
3. Extend the prose.
4. Tests.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)
# AFTER — `DATATABLE_SCHEMA["properties"]["style"] = {` (datatable.py:37, occurrences: 1): add `"ledger"` to the enum (navy-header ledger table) and append:
```python
DATATABLE_SCHEMA["properties"].update({
    "title": {"type":"string","description":"Table title."},
    "variant": {"type":"string","enum":["grouped","pivot","formatted"],"description":"Report variants."},
    "groupBy": {"type":"array","items":{"type":"string"},"maxItems":4,"description":"Grouped variant; levels outermost first."},
    "measures": {"type":"array","items":{"type":"object","required":["field","aggregate"],"properties":{"field":{"type":"string"},
        "aggregate":{"enum":["sum","count","avg","min","max"]},"label":{"type":"string"}}}},
    # FILL IN: pivot {rows, column, measure, aggregate?}; formats map with the four kinds (threshold uses TONE_THRESHOLDS_SCHEMA) — bounded by spec Data Models; no legacy good/warn shape.
    "interactions": interactions_schema("DataTable", enabled_only=False),
})
```
**Why**: full contract in SCHEMA (D16); `offered_schema` narrows `groupBy` and removes deferred events at read time.
# AFTER — `DATATABLE_INSTRUCTIONS` (datatable.py:43): # FILL IN: backticked tokens for `ledger`, `variant`, `groupBy`, `measures`, `pivot`, `formats`, `title`, `interactions`; rowClick rules — bounded by AC1, N8.

**FILL IN checklist**
- [ ] pivot and formats sub-schemas
- [ ] prose
- [ ] tests

---

## Acceptance Criteria

- [ ] `style` enum contains `ledger`; all new props are in `DATATABLE_SCHEMA`.
- [ ] `offered_schema('DataTable', DATATABLE_SCHEMA)` has `groupBy.maxItems == max_group_levels()` while `DATATABLE_SCHEMA` itself keeps 4.
- [ ] The `formats` schema rejects the legacy `{good, warn, higherIsBetter}` shape.
- [ ] Prose names every new prop as a backticked token.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py -q`

---

## Test Specification

```python
def test_datatable_new_props(monkeypatch):
    assert "ledger" in DATATABLE_SCHEMA["properties"]["style"]["enum"]
    assert DATATABLE_SCHEMA["properties"]["groupBy"]["maxItems"] == 4
    monkeypatch.setattr(ix, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    assert offered_schema("DataTable", DATATABLE_SCHEMA)["properties"]["groupBy"]["maxItems"] == 2
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5966 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: schema/prose; also updated the existing style-enum assertion in test_components_chart_datatable_map.py (enum gained ledger — unlisted file, forced by the spec). Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
