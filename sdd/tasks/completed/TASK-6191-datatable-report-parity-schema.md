# TASK-6191: DataTable schema D8 — measure `decimals`, `groupSort`, `totalRow`, `totalLabel` (M2)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6190, TASK-6192
**Assigned-to**: unassigned

---

## Context

Spec D8 (and D14's "one totals shape"), §3 Module 2. The DataTable schema is a hand-maintained dict on top of the
derived `StructuredTableConfig` schema (`catalog/parrot/datatable.py:66-177`). The four D8 props go into it here; TASK-6192
already strips them (and measure `decimals`) while `report-parity` is closed, so the artifact stays byte-identical.
`totalRow`/`totalLabel` are **top-level** and are reused unchanged for `variant: "pivot"` by TASK-6196 (D14) — write
their descriptions variant-neutral so that task does not edit them.

---

## Scope

**Ladder**: R2 · reuses the measure item dict (`datatable.py:83-104`) and the `.update({...})` block (`:66-177`) · est. 30 LOC

- Add `"decimals": {"type": "integer", "minimum": 0, "maximum": 4, ...}` to the `measures` item properties.
- Add top-level `groupSort`, `totalRow`, `totalLabel` (spec M2 skeleton) inside the existing `.update({...})` dict.
- Extend `test_coverage_parity_gate.py` with the DataTable closed/open real-schema tests.

**NOT in scope**: conformance (`groupSort.by` must name a measure, `decimals` range, grouped-only placement — TASK-6194),
pivot totals / `totalColumn` / compare (TASK-6196), the DataTable guide sentence (TASK-6199).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | D8 schema keys |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` | MODIFY | DataTable gate tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07).

### Verified Imports
```python
from parrot.outputs.a2ui.catalog import get_component  # verified: test_map_regions_model_gate.py
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: test_map_regions_conformance.py:9
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_SCHEMA  # verified: datatable.py:31
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py
DATATABLE_SCHEMA: dict[str, Any] = derive_schema(StructuredTableConfig, ...)   # :31
DATATABLE_SCHEMA["properties"].update({                                         # :66
    "measures": {"type": "array", "items": {..., "properties": {
        "field": {"type": "string"},
        "aggregate": {"enum": ["sum", "count", "avg", "min", "max", "ratio"]},   # :91
        "label": ..., "numerator": ..., "denominator": ...}}, ...},
    "pivot": {...},                                                             # :105-126
    "formats": {...},
    "interactions": interactions_schema("DataTable", enabled_only=False),      # :176 (last key)
})

# _interactions.py (TASK-6192): REPORT_PARITY, _REPORT_PARITY_TABLE_PROPS, the DataTable strip in offered_schema
# test_coverage_parity_gate.py (TASK-6192/6190): GATES_1_8_0, `gates` fixture, `_committed()`, `_offered(name)`
```

### Does NOT Exist
- ~~`groupSort`, `totalRow`, `totalLabel`, measure `decimals`~~ — 0 hits in `datatable.py`.
- ~~`totalRow` is `totalRows`~~ — `totalRows` (derived, server row count) is unrelated and must not change.
- ~~`totalColumn`, `pivot.measures`, `variant: "compare"`~~ — TASK-6196.
- ~~a `percent` value for `decimals`~~ — D8 is an integer 0-4 only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py#DATATABLE_SCHEMA",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema"
  ]
}
```

---

## Implementation Notes

- `test_filterbar_gate.test_offered_off_is_byte_identical` owns DataTable: with the baseline gate set the offered
  DataTable must equal its baseline except for `REVIEWED_OWNED_MIGRATIONS` — the TASK-6192 strip makes that hold. If it
  goes red, the strip is incomplete; never add a migration entry for these props.
- Descriptions are variant-neutral (D14 reuses `totalRow`/`totalLabel` for pivots).

---

## Implementation Blueprint

### Steps (in order)
1. Add `decimals` to the measure item — *why*: D8 display decimals.
2. Add the three top-level props — *why*: D8 grouped ordering and totals.
3. Run `test_filterbar_gate.py` and `test_export_artifact.py` — *why*: closed artifact byte-identical.
4. Extend the gate test file; mutation-check.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"aggregate": {"enum": ["sum", "count", "avg", "min", "max", "ratio"]},' datatable.py)
# AFTER — insert below `"aggregate": {"enum": ["sum", "count", "avg", "min", "max", "ratio"]},` (verified: datatable.py:91)
                    "decimals": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 4,
                        "description": "Display decimals of a ratio/avg measure (a ratio shown as a percentage).",
                    },
```
```python
# occurrences: 1 (verified: grep -cF '"interactions": interactions_schema("DataTable", enabled_only=False),' datatable.py)
# BEFORE — insert above `        "interactions": interactions_schema("DataTable", enabled_only=False),` (verified: datatable.py:176)
        "groupSort": {
            "type": "object",
            "additionalProperties": False,
            "required": ["by"],
            "properties": {
                "by": {"type": "string", "description": "A measure `field`, or 'label' (default)."},
                "dir": {"enum": ["asc", "desc"], "description": "Default asc."},
            },
            "description": "Order of the top-level groups (default by label, asc); a header sort overrides it.",
        },
        "totalRow": {"type": "boolean", "description": "Draw the grand-total row (default true)."},
        "totalLabel": {"type": "string", "maxLength": 40, "description": "Label of the grand-total row."},
```
**Why**: spec M2 skeleton, inserted in the existing `.update` dict (key order does not reach the artifact: it is
dumped with `sort_keys=True`).

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` (MODIFY)
```python
# APPEND
def test_report_parity_datatable_real_schema(gates):
    gates()
    # FILL IN: _offered("DataTable") has no groupSort/totalRow/totalLabel and its measures item has no decimals;
    #   it equals _committed()["components"]["DataTable"] (allowedParents/allowedChildren aside); "totalRows" kept.
    gates(ix.REPORT_PARITY)
    # FILL IN: all four present; groupSort.dir enum == ["asc", "desc"]; totalLabel maxLength 40; decimals 0..4
    ...
```

### FILL IN checklist
- [ ] `test_report_parity_datatable_real_schema` — closed equals the committed entry; open offers all four

---

## Acceptance Criteria

- [ ] Open `report-parity`: `decimals`, `groupSort`, `totalRow`, `totalLabel` offered with the D8 shapes.
- [ ] Closed: the offered DataTable equals the committed artifact entry; artifact and lock unchanged.
- [ ] `test_filterbar_gate.py`, `test_ratio_measure.py`, `test_grouped_interactions.py` pass unchanged.
- [ ] `ruff check` clean on `datatable.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py -q`

---

## Test Specification

One test: closed DataTable schema equals the committed artifact entry; open offers the four D8 props with their shapes.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6192 and TASK-6190 are `done`; re-run the `grep -cF` anchors.
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6191 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as blueprint; closed DataTable equals committed entry; validation commands green.
