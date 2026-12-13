# TASK-6196: DataTable pivot v2 + `variant: "compare"` — schema, conformance, closed-schema restoration (M8)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6195
**Assigned-to**: unassigned

---

## Context

Spec D14, D18, §3 Module 8 and the closed-artifact rule for M7-M10. The P6 tables need metrics-as-rows pivots
(`pivot.measures`), a delta column, pivot totals (D8's top-level `totalRow`/`totalLabel` reused, plus `totalColumn`),
pivot `rowClick`, and a period-comparison variant. The schema change is **not** additive only: `pivot.required` becomes
`["column"]` (with `measures`, `rows` is not required). While `dashboard-parity` is closed the offered **and exported**
DataTable schema must be exactly today's — this task ships that restoration with a closed-artifact equality test.

---

## Scope

**Ladder**: R2 · reuses `pivot` dict (`datatable.py:105-126`), `variant` enum (`:74`), D8 totals (TASK-6191), `_variant_problem` (`_conformance.py:614`) · est. 120 LOC

- `datatable.py`: `variant` enum + `"compare"`; `pivot.required` → `["column"]`; `pivot.measures` (1-6 items `{field,
  label, format?, decimals?}`), `pivot.delta` (`{label ≤ 40, higherIsBetter?}`); top-level `totalColumn` (bool) and
  `compare` (`{key, column, measures (1-6) [{field, label ≤ 40, higherIsBetter?}], defaultA?, defaultB?, sort?:
  "absDelta"|"key"}`).
- `_interactions.py` (`offered_schema`, DataTable, `dashboard-parity` closed): drop `"compare"` from the `variant` enum,
  pop `pivot.measures`/`pivot.delta`, restore `pivot.required = ["rows", "column", "measure"]` (`totalColumn`/`compare`
  are already popped by TASK-6195's `DASHBOARD_PARITY_PROPS` loop).
- `_conformance.py`: `_check_pivot_v2(comp, findings)` (D14 drops), relax TASK-6194's "totals only on grouped" rule
  for pivots when the gate is open, and `_variant_problem`: pivot `rowClick` emitted when the gate is open and the pivot
  has no `measures`; `compare` emits no `rowClick`.
- Append tests to `test_dashboard_parity_gate.py` and `test_dashboard_parity_conformance.py`.

**NOT in scope**: renderer behaviour (svelte FEAT-1098 SV6/SV7), DataTable guide prose (TASK-6199), opening the gate.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | pivot v2 / compare schema |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | closed-schema restoration |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `_check_pivot_v2`, pivot `rowClick` |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` | MODIFY | closed DataTable == artifact |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py` | MODIFY | D14 tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07); *(TASK-NNNN)* marks anchors created by earlier FEAT-985 tasks — re-grep.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # :1302, :1203
from parrot.outputs.a2ui.catalog.base import EVENT_NOT_EMITTED_BY_VARIANT  # verified: base.py:126
from parrot.outputs.a2ui.models import Component  # verified: test_chart_styling_props.py:17
```

### Existing Signatures to Use
```python
# datatable.py
"variant": {"type": "string", "enum": ["grouped", "pivot", "formatted"], ...}     # :72-76 (enum line :74, 1 occurrence)
"pivot": {"type": "object", "required": ["rows", "column", "measure"], ...,       # :105-126 (required :107, 1 occurrence)
    "properties": {"rows", "column", "measure", "aggregate", "sort", "mutedRows"}}  # mutedRows description :121 (1 occurrence)
"totalRow", "totalLabel", "groupSort", measure "decimals"                         # (TASK-6191)

# _interactions.py
def _drop_enum_values(prop, values) -> None                                       # :431
MICRO_CHARTS strip pops pivot sort/mutedRows while closed                          # :488-493
DASHBOARD_PARITY, DASHBOARD_PARITY_PROPS["DataTable"] == ("totalColumn", "compare"), the generic pop loop   # (TASK-6195)

# _conformance.py
def _variant_problem(comp: dict[str, Any], event: str) -> str | None:             # :614; DataTable rowClick :625-631
    # `        grouped_ok = variant == "grouped" and _ix.GROUPED_INTERACTIONS in _ix.ENABLED_FEATURES` :627 (1 occurrence)
    # `        if variant in ("grouped", "pivot") and not grouped_ok:` :628 (1 occurrence)
def _check_report_table(comp, findings) -> None                                   # (TASK-6194) totals: grouped-only rule
def _drop_nested(comp, holder, key, code, why, path, findings) -> None            # (TASK-6194)
# _check_props DataTable branch ends with `        _check_report_table(comp, findings)` (TASK-6194)
```

### Does NOT Exist
- ~~`pivot.measures`, `pivot.delta`, `totalColumn`, `compare`, `variant: "compare"`~~ — 0 hits under the catalog.
- ~~`_check_pivot_v2`~~ — added here.
- ~~a soft drop of an interaction event~~ — un-emitted events are HARD `EVENT_NOT_EMITTED_BY_VARIANT` issues
  (`_check_interactions`, `_conformance.py:897-900`); pivot `rowClick` on a `pivot.measures` table follows that existing
  mechanism (the spec's "dropped" is read as "not emitted").

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py#DATATABLE_SCHEMA",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#_drop_enum_values",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_variant_problem",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props"
  ]
}
```

---

## Implementation Notes

### Conformance rules (gate open; one `INVALID_PROP_VALUE`, `action: "dropped"`, each)
| Prop | Dropped when |
|---|---|
| `pivot.measures` | `pivot.measure` also set; not a list of 1-6 objects; an item without a column `field`, without a string `label`, `format` outside `integer|number|percent|currency`, `decimals` not int 0-4 (whole prop, G5) |
| `pivot.sort` / `pivot.mutedRows` | `pivot.measures` is set (D14) |
| `pivot.delta` | not `{label: str ≤ 40, higherIsBetter?: bool}` |
| `totalColumn` | not a bool; `variant` is not `"pivot"` |
| `compare` | `variant` is not `"compare"`; `key`/`column`/`measures[].field` not columns; measures not 1-6; a label > 40; `sort` not `absDelta|key`; `defaultA`/`defaultB` not strings |
| `variant: "compare"` | no `compare` object (drop `variant`) |
| pivot without `measure` and `measures`, or `measure` without `rows` | one finding, `action: "kept"` (nothing droppable makes it renderable) |
Closed gate: `pivot.measures`/`pivot.delta` → `UNKNOWN_PROP` each (nested; explicit); `totalColumn`/`compare` →
`UNKNOWN_PROP` (automatic, top level); `variant: "compare"` → `INVALID_PROP_VALUE` (automatic enum drop); pivot
`totalRow`/`totalLabel` → dropped by TASK-6194's rule (unchanged while closed).
With `pivot.measures`, `totalRow` is ignored by the renderer (D14) — **not** dropped.

### Gotchas
- `pivot.required` is a list: the restored value must be exactly `["rows", "column", "measure"]` (order matters in JSON).
- The artifact is dumped with `sort_keys=True`, so new dict keys do not reorder anything; enum lists keep their order.
- `_conformance.py` is grandfathered (≈1,400 lines by now): keep `_check_pivot_v2` compact (~60 lines).

---

## Implementation Blueprint

### Steps (in order)
1. Schema edits in `datatable.py` — *why*: D14 vocabulary.
2. Closed restoration in `offered_schema` — *why*: closed-artifact rule (M8 text).
3. Conformance (`_check_pivot_v2`, totals relaxation, `_variant_problem`) — *why*: G5, pivot `rowClick`.
4. Tests; `test_filterbar_gate.py` (owns DataTable's baseline) and `test_export_artifact.py` must stay green.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"enum": ["grouped", "pivot", "formatted"],' datatable.py)
# REPLACE (verified: datatable.py:74)
            "enum": ["grouped", "pivot", "formatted", "compare"],
```
```python
# occurrences: 1 (verified: grep -cF '"required": ["rows", "column", "measure"],' datatable.py)
# REPLACE (verified: datatable.py:107)
            "required": ["column"],
```
```python
# occurrences: 1 (verified: grep -cF "\"description\": \"Row keys drawn muted, e.g. the prior year ['2025'].\"," datatable.py)
# AFTER — insert below the closing `                },` of "mutedRows" (verified: datatable.py:118-122)
                "measures": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "required": ["field", "label"],
                        "additionalProperties": False,
                        "properties": {
                            "field": {"type": "string"},
                            "label": {"type": "string"},
                            "format": {"enum": ["integer", "number", "percent", "currency"]},
                            "decimals": {"type": "integer", "minimum": 0, "maximum": 4},
                        },
                    },
                    "description": "Metrics as rows: one row per measure, columns from `column` (excludes `measure`).",
                },
                "delta": {
                    "type": "object",
                    "required": ["label"],
                    "additionalProperties": False,
                    "properties": {
                        "label": {"type": "string", "maxLength": 40},
                        "higherIsBetter": {"type": "boolean", "default": True},
                    },
                    "description": "Last column = last - first column, signed, coloured positive/negative.",
                },
```
```python
# (TASK-6191) re-verify: grep -cF '"totalLabel": {"type": "string", "maxLength": 40,' datatable.py == 1
# AFTER — insert below the totalLabel line
        "totalColumn": {"type": "boolean", "description": "Pivot: draw the Total column (default true)."},
        "compare": {
            "type": "object",
            "required": ["key", "column", "measures"],
            "additionalProperties": False,
            "properties": {
                "key": {"type": "string", "description": "Row identity column."},
                "column": {"type": "string", "description": "Period column; its distinct values feed the two selects."},
                "measures": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "required": ["field", "label"],
                        "additionalProperties": False,
                        "properties": {
                            "field": {"type": "string"},
                            "label": {"type": "string", "maxLength": 40},
                            "higherIsBetter": {"type": "boolean"},
                        },
                    },
                },
                "defaultA": {"type": "string"},
                "defaultB": {"type": "string"},
                "sort": {"enum": ["absDelta", "key"], "default": "absDelta"},
            },
            "description": "variant 'compare': periods A and B side by side with delta B - A per measure.",
        },
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# (TASK-6195) re-verify: grep -cF '        for name in DASHBOARD_PARITY_PROPS.get(component, ()):' _interactions.py == 1
# AFTER the TASK-6195 block (`            props.pop(name, None)` under it), still inside offered_schema
    if component == "DataTable" and not _gate_open(DASHBOARD_PARITY):
        _drop_enum_values(props.get("variant"), ("compare",))
        pivot = props.get("pivot")
        if isinstance(pivot, dict):
            if isinstance(pivot.get("properties"), dict):
                pivot["properties"].pop("measures", None)
                pivot["properties"].pop("delta", None)
            pivot["required"] = ["rows", "column", "measure"]
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        grouped_ok = variant == "grouped" and _ix.GROUPED_INTERACTIONS in _ix.ENABLED_FEATURES' _conformance.py)
# REPLACE lines :627-629 (grouped_ok, the `if variant in ("grouped", "pivot") and not grouped_ok:` and its return) WITH
        grouped_ok = variant == "grouped" and _ix.GROUPED_INTERACTIONS in _ix.ENABLED_FEATURES
        pivot = comp.get("pivot") if isinstance(comp.get("pivot"), dict) else {}
        pivot_ok = variant == "pivot" and _ix._gate_open(_ix.DASHBOARD_PARITY) and "measures" not in pivot
        if variant in ("grouped", "pivot", "compare") and not (grouped_ok or pivot_ok):
            return f"a {variant!r} table emits no rowClick in this version"
```
```python
# (TASK-6194) re-verify: grep -cF '        _check_report_table(comp, findings)' _conformance.py == 1
# AFTER it (DataTable branch)
        _check_pivot_v2(comp, findings)
# and add the helper above `def _strip_back_widget(...)`:
def _check_pivot_v2(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D14: pivot measures/delta, totalColumn, compare (closed gate: nested keys are UNKNOWN_PROP)."""
    # FILL IN: closed -> pivot.measures / pivot.delta present -> _drop_nested(..., UNKNOWN_PROP, ...) each, return;
    #   open -> the Conformance rules table — bounded by test_pivot_measures_exclusive, test_compare_variant_shape
```
```python
# FILL IN in _check_report_table (TASK-6194): the "totalRow/totalLabel only on grouped" rule accepts variant "pivot"
#   when _ix._gate_open(_ix.DASHBOARD_PARITY) — bounded by test_pivot_totals_gated_by_variant
```

### Tests (MODIFY both dashboard test files — append)
```python
# test_dashboard_parity_gate.py
def test_closed_datatable_schema_is_todays(gates):
    gates()
    # FILL IN: _offered("DataTable") == _committed()["components"]["DataTable"]; and with gates(MAP_PARITY,
    #   REPORT_PARITY): pivot.required == ["rows", "column", "measure"], "compare" not in variant enum, no
    #   pivot.measures/delta, no totalColumn/compare — spec M8 "exactly today's"
    ...

# test_dashboard_parity_conformance.py — FILL IN:
#   test_pivot_measures_exclusive (measure + measures -> measures dropped; measures without rows valid; 7 measures
#     dropped; with measures, sort/mutedRows dropped)
#   test_pivot_totals_gated_by_variant (totalRow on grouped with report-parity only: kept; on pivot: dropped until
#     dashboard-parity, kept with it)
#   test_pivot_rowclick_payload (validate_components: rowClick on a pivot with rows -> no issue when open, hard
#     EVENT_NOT_EMITTED_BY_VARIANT when closed or with pivot.measures)
#   test_compare_variant_shape (compare without the variant and the reverse dropped; unknown key/column dropped)
```

### FILL IN checklist
- [ ] `_check_pivot_v2` (closed + open rules)
- [ ] totals relaxation in `_check_report_table`
- [ ] the gate and conformance tests

---

## Acceptance Criteria

- [ ] Closed: the offered/exported DataTable schema equals the committed 1.8.0 entry; artifact and lock byte-identical.
- [ ] Open: D14 props offered; every Rules-table drop is one finding; pivot `rowClick` emitted on a keyed pivot only.
- [ ] `totalRow`/`totalLabel` are one top-level pair for grouped and pivot (no second name or shape).
- [ ] `test_filterbar_gate.py`, `test_micro_charts.py`, `test_grouped_interactions.py`, `test_conformance_interactions.py`
      pass unchanged; `ruff check` clean on the three source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py -q`

---

## Test Specification

See the test blocks: closed schema == today's; the four §4 M8 tests.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6195 is `done`; re-grep every anchor (several come from TASK-6191/6194/6195).
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6196 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as blueprint. Note: a malformed pivot.measures drop cascades into the spec's 'kept' finding (pivot with neither measure nor measures); tests assert both. Closed DataTable schema equals the 1.8.0 entry; artifact byte-identical; mutation-checked.
