# TASK-6166: Pivot `sort` / `mutedRows` behind `micro-charts` (M2 + M3 DataTable branch)

**Feature**: FEAT-984 — A2UI catalog — micro-chart variants, YoY pivot and the FEAT-977 gate openings
**Spec**: `sdd/specs/a2ui-catalog-micro-charts.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6165
**Assigned-to**: unassigned

---

## Context

Spec D2 (YoY is a pivot) and the DataTable half of D3. Today the renderer sorts pivot rows by total, so "2026 then
2025" cannot be authored. Two optional props fix that: `pivot.sort` and `pivot.mutedRows`. Column order stays
lexicographic (Q3 decided: ISO months, no `columnOrder`). Like TASK-6165, the schema change and its `offered_schema`
strip ship in the same task so the committed artifact stays fresh.

---

## Scope

- Add to `pivot.properties` in `parrot/datatable.py`:
  `"sort": {"enum": ["total", "key-desc", "key-asc", "source"], "description": …}` (default behaviour = `total`) and
  `"mutedRows": {"type": "array", "items": {"type": "string"}, "maxItems": 12, "description": …}`.
  `additionalProperties: False` stays.
- In `offered_schema()`, when `component == "DataTable"` and `MICRO_CHARTS` is closed, pop `sort` and `mutedRows`
  from `pivot.properties`.
- In `_conformance.py`, when the gate is closed, strip `pivot.sort` / `pivot.mutedRows` from an incoming DataTable
  with one `INVALID_PROP_VALUE` "dropped" finding each (path `pivot.sort` / `pivot.mutedRows`), same treatment as the
  closed `indicator` format (`_conformance.py:451-466`).
- Add one gated sentence to `DATATABLE_INSTRUCTIONS` (`⟦micro-charts|…⟧`): pivot `sort` (`key-desc` for "2026 then
  2025") and `mutedRows` (prior-year row), and "send months as ISO dates (2026-01-01) so columns sort Jan..Dec".
- Append the pivot tests to `test_micro_charts.py`.

**NOT in scope**: Chart variants and the gate constant (TASK-6165, already done); a `columnOrder` prop (rejected,
Q3); opening the gate (TASK-6169); export (TASK-6170); renderer work (navigator-svelte FEAT-1093 TASK-6118).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | `pivot.sort`, `pivot.mutedRows`; gated INSTRUCTIONS sentence |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | DataTable branch in `offered_schema` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | soft strip of the closed pivot props |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py` | MODIFY | pivot tests (append) |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `origin/dev` `92f9717643` (2026-12-06). `MICRO_CHARTS` comes from TASK-6165.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS, DATATABLE_SCHEMA  # test_ratio_measure.py:11
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props                          # test_conformance_filterbar.py:5
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component
```
Inside `_conformance.py` the module already imports `_interactions as _ix` (used at :274, :312, :456) and defines
`INVALID_PROP_VALUE` and `_finding(code, message, comp, prop, action, path=None)` (:201).

### Existing Signatures to Use
```python
# .../catalog/parrot/datatable.py:89-99
        "pivot": {                                                             # line 89
            "type": "object",
            "required": ["rows", "column", "measure"],
            "additionalProperties": False,
            "properties": {
                "rows": {"type": "string", "description": "Column providing the row labels."},
                "column": {"type": "string", "description": "Column providing the pivot headers."},
                "measure": {"type": "string", "description": "Column aggregated in each cell."},
                "aggregate": {"enum": ["sum", "count", "avg", "min", "max"]},  # line 97
            },
            "description": "Pivot variant definition.",
        },

# .../catalog/parrot/_interactions.py
    if component == "DataTable" and RATIO_SUBTOTALS not in ENABLED_FEATURES:   # line 403 (insert the new branch above)
MICRO_CHARTS: Final[str] = "micro-charts"                                     # added by TASK-6165

# .../catalog/_conformance.py
def _check_props(comp: dict[str, Any], name: str, resolved: str, findings: list[_Finding]) -> None:  # line 387
    elif name == "DataTable":                                                  # line 483
        _check_column_date_format(comp, findings)                             # line 484
        _check_measures(comp, findings)                                       # line 485
def _check_measures(comp: dict[str, Any], findings: list[_Finding]) -> None:  # line 323 (pattern for a helper)
```

### Does NOT Exist
- ~~`mutedRows`~~, ~~`pivot.sort`~~ — 0 hits under `outputs/a2ui/`; this task creates them.
- ~~`pivot.columnOrder`~~ — rejected by Q3; do not add it.
- ~~`_check_pivot`~~ — no such helper yet; this task adds `_check_pivot_gate`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_measures",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#strip_unknown_props"
  ]
}
```

---

## Implementation Notes

- AC1: popping the two keys restores the exact pre-task dict (they are appended last), so `export --check` must still
  exit 0 without a re-export. Never run `--write` here.
- `DATATABLE_INSTRUCTIONS` is exported to the artifact; a `⟦micro-charts|…⟧` segment is resolved by
  `render_instructions` at export time, so a closed segment adds no bytes. Verify with `export --check`.
- Parallel features tonight (`a2ui-catalog-drill-navigation`, `a2ui-page-finish-catalog`, …) may edit
  `datatable.py`/`_conformance.py`/`_interactions.py`; keep the change minimal and localized.

---

## Implementation Blueprint

### Steps (in order)
1. Add the `offered_schema` DataTable branch — *why*: the strip must exist before the schema widens (AC1).
2. Add the two props to `pivot.properties` — *why*: D2.
3. Add `_check_pivot_gate` and call it from `_check_props` — *why*: the soft validator must not let a closed prop
   through to the renderer.
4. Add the gated INSTRUCTIONS sentence; run `export --check` — *why*: AC1.
5. Append the tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'if component == "DataTable" and RATIO_SUBTOTALS not in ENABLED_FEATURES:' _interactions.py)
# BEFORE — insert above that line (verified: _interactions.py:403)
    if component == "DataTable" and MICRO_CHARTS not in ENABLED_FEATURES:
        pivot = props.get("pivot")
        pivot_props = pivot.get("properties") if isinstance(pivot, dict) else None
        if isinstance(pivot_props, dict):
            for name in MICRO_PIVOT_PROPS:
                pivot_props.pop(name, None)
```
```python
# AFTER — insert below `MICRO_CHART_VARIANTS` (added by TASK-6165, next to MICRO_CHARTS)
#: FEAT-984 D2: pivot props offered only while ``micro-charts`` is open.
MICRO_PIVOT_PROPS: Final[tuple[str, ...]] = ("sort", "mutedRows")
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"aggregate": {"enum": ["sum", "count", "avg", "min", "max"]},' datatable.py)
# AFTER — insert below line 97 (inside pivot.properties)
                "sort": {
                    "enum": ["total", "key-desc", "key-asc", "source"],
                    "description": "Row order: total (default, largest first), key-desc/key-asc, or source order.",
                },
                "mutedRows": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 12,
                    "description": "Row keys drawn muted, e.g. the prior year ['2025'].",
                },
```
```python
# FILL IN: add the gated sentence inside DATATABLE_INSTRUCTIONS next to its existing pivot wording
#          (locate with: grep -n "pivot" datatable.py) — text: "⟦micro-charts|pivot `sort` ('key-desc' puts 2026
#          above 2025) and `mutedRows` (prior-year row muted); send months as ISO dates (2026-01-01) so columns
#          run Jan..Dec. ⟧" — bounded by AC1 (closed segment adds no artifact bytes)
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# AFTER — insert below the end of `_check_measures` (verified: _conformance.py:323-346), above `def _map_field_problem`
def _check_pivot_gate(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """Drop pivot ``sort``/``mutedRows`` while the ``micro-charts`` gate is closed (FEAT-984 D3)."""
    pivot = comp.get("pivot")
    if _ix.MICRO_CHARTS in _ix.ENABLED_FEATURES or not isinstance(pivot, dict):
        return
    for key in _ix.MICRO_PIVOT_PROPS:
        if key in pivot:
            pivot.pop(key)
            # FILL IN: findings.append(_finding(INVALID_PROP_VALUE, f"DataTable.pivot.{key} is not offered yet.",
            #          comp, f"pivot.{key}", "dropped")) — bounded by the indicator finding shape at :459-465
```
```python
# occurrences: 1 (verified: grep -cF '_check_measures(comp, findings)' _conformance.py)
# AFTER — insert below `        _check_measures(comp, findings)` (verified: _conformance.py:485)
        _check_pivot_gate(comp, findings)
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py` (MODIFY — append at end of file)
```python
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_SCHEMA  # move to the import block


def _pivot_props(schema: dict) -> dict:
    return schema["properties"]["pivot"]["properties"]


def _pivot_table(**pivot) -> Component:
    return Component.model_validate({
        "id": "t", "component": "DataTable", "variant": "pivot", "columns": [{"name": "y"}, {"name": "m"}, {"name": "v"}],
        "pivot": {"rows": "y", "column": "m", "measure": "v", **pivot},
    })


def test_full_schema_carries_the_pivot_props():
    assert {"sort", "mutedRows"} <= set(_pivot_props(DATATABLE_SCHEMA))
    assert _pivot_props(DATATABLE_SCHEMA)["mutedRows"]["maxItems"] == 12


def test_closed_gate_hides_the_pivot_props():
    # FILL IN: neither key in _pivot_props(ix.offered_schema("DataTable", DATATABLE_SCHEMA))
    ...


def test_open_gate_offers_the_pivot_props(gate_open):
    # FILL IN: both keys offered; sort enum == ["total", "key-desc", "key-asc", "source"]
    ...


def test_closed_gate_strips_the_pivot_props_with_findings():
    # FILL IN: strip_unknown_props([_pivot_table(sort="key-desc", mutedRows=["2025"])], ...) drops both keys,
    #          keeps rows/column/measure, and reports two INVALID_PROP_VALUE "dropped" warnings (pivot.sort, pivot.mutedRows)
    ...


def test_open_gate_keeps_the_pivot_props(gate_open):
    # FILL IN: same table, gate open -> no warnings, props kept
    ...
```

### FILL IN checklist
- [ ] the gated INSTRUCTIONS sentence — bounded by AC1
- [ ] the `_finding` call in `_check_pivot_gate` — bounded by the indicator finding shape
- [ ] four test bodies — bounded by their comments

---

## Acceptance Criteria

- [ ] `export --check` on the committed artifact exits 0 with no re-export (spec AC1).
- [ ] With `micro-charts` open, `pivot.sort` and `pivot.mutedRows` are offered and validate (spec AC2, pivot half).
- [ ] With it closed, an LLM table using them loses them with one finding each.
- [ ] `ruff check` clean; `_check_props` complexity does not grow (the new logic lives in `_check_pivot_gate`).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py -q`

---

## Test Specification

See the appended block above. Mutation check: remove the `_check_pivot_gate` call and
`test_closed_gate_strips_the_pivot_props_with_findings` must go red.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-catalog-micro-charts --feature-id FEAT-984`).
2. TASK-6165 must be `done`; verify `MICRO_CHARTS`/`MICRO_CHART_VARIANTS` exist before editing.
3. Implement from the blueprint, run the Validation Commands, commit only the listed files, then
   `parrot sdd task close TASK-6166 a2ui-catalog-micro-charts verified`.

---

## Completion Note

Implemented via the sequential fallback loop (parrot-sdd-coder MCP not available).
- `MICRO_PIVOT_PROPS` + DataTable branch in `offered_schema`; `pivot.sort`/`pivot.mutedRows` in `datatable.py` with a
  gated INSTRUCTIONS sentence; `_check_pivot_gate` (INVALID_PROP_VALUE, "dropped", path `pivot.<key>`) wired into `_check_props`;
  pivot tests appended to `test_micro_charts.py`.
- Verification: fresh export to scratch is `cmp`-identical to the committed parrot_catalog.json + version.lock (gate closed);
  `tests/outputs/a2ui/catalog` 483 passed, 3 xfailed. No golden/baseline changed. No `--write` run.
- ruff: two pre-existing findings (`_conformance.py:1087`, `guide_examples.py:339`) are outside this task's changes.
