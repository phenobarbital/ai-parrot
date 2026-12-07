# TASK-6194: DataTable/Chart conformance D8-D9 + D2 list placement on Chart (`report-parity`, M4)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6191, TASK-6193
**Assigned-to**: unassigned

---

## Context

Spec D2 (conformance paragraph), D8, D9, G5, §3 Module 4 (DataTable/Chart half: "one helper each"). `Chart` and
`DataTable` are in `STRIP_COMPONENTS`, so with `report-parity` closed their new **top-level** props are already dropped as
`UNKNOWN_PROP` by `_check_props` (the offered schema from TASK-6192 lacks them) and an out-of-enum `pointLabels` /
`legendPosition` is dropped as `INVALID_PROP_VALUE` by the existing enum check. What is not automatic, and is added here:

- closed: `measures[i].decimals` (nested, not seen by the top-level loop) → `UNKNOWN_PROP`;
- open: the D8 value/placement rules and the D2 list rules on Chart (shape, caps, category-coloured marks only).

---

## Scope

**Ladder**: R2 · reuses `_check_props` dispatch (`_conformance.py:398-498`), `_check_measures`/`_check_pivot_gate` patterns (`:328-369`), `_list_problem` from TASK-6193 · est. 70 LOC

- Add `_check_report_table(comp, findings)` (DataTable) and `_check_chart_parity(comp, findings)` (Chart); call them from
  `_check_props`.
- Import `_list_problem` and `_LIST_CAPS` from `_conformance_map` (TASK-6193) — one list rule for MapLayer and Chart.
- Append the DataTable/Chart tests of spec §4 to `test_coverage_parity_conformance.py`.

**NOT in scope**: pivot totals / `totalColumn` / `pivot.measures` / compare (TASK-6196 relaxes the "pivot" drop below
when `dashboard-parity` is open), Chart `tone`/`legendValues` (TASK-6195), Map rules (TASK-6193).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | two helpers + dispatch |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py` | MODIFY | DataTable/Chart tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07).

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components  # verified: _conformance.py:1203,1302
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin  # verified: test_chart_styling_props.py:14
from parrot.outputs.a2ui.models import Component  # verified: test_chart_styling_props.py:17
from parrot.outputs.a2ui.catalog._model import clear_model_cache  # verified: tests/outputs/a2ui/conftest.py:42
# in _conformance.py, extend the existing line 55:
from parrot.outputs.a2ui.catalog._conformance_map import _check_map_layers  # FEAT-982 D5 (re-exported for tests)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery"})  # :99-101
def _finding(code, message, comp, prop, action, path=None) -> _Finding:            # :206
def _check_measures(comp: dict[str, Any], findings: list[_Finding]) -> None:     # :328 (measure field names pattern)
def _check_pivot_gate(comp: dict[str, Any], findings: list[_Finding]) -> None:   # :353 (nested drop pattern)
def _check_props(comp: dict[str, Any], name: str, resolved: str, findings: list[_Finding]) -> None:  # :398
    # top-level unknown props -> UNKNOWN_PROP (:404-418); enum literals -> INVALID_PROP_VALUE (:420-441)
    # dispatch :492-498:
    #   if name == "FilterBar": _check_filter_items(...)
    #   elif name == "DataTable": _check_column_date_format(...); _check_measures(...); _check_pivot_gate(...)
    #   _check_caps(name, comp, findings)
def validate_components(components, *, origin, surface_catalog_id, ...) -> list[dict[str, Any]]:   # :1203
def strip_unknown_props(components, *, origin, surface_catalog_id) -> tuple[list, list[dict]]:     # :1302 (warnings: code/component/path/prop/action)

# _conformance_map.py (TASK-6193): _list_problem(key, value, cap) -> str | None; _LIST_CAPS = {"categoryOrder": 64, "neutralValues": 8}
# _interactions.py (TASK-6192): REPORT_PARITY, _gate_open
```

### Does NOT Exist
- ~~`_check_report_table`, `_check_chart_parity`~~ — added here.
- ~~a nested-prop UNKNOWN_PROP walk~~ — `_check_props` checks top-level keys only; nested drops are explicit helpers.
- ~~`Chart.categoryColors`~~ — in no schema; the existing top-level loop drops it as `UNKNOWN_PROP` (test only).
- ~~`totalRow` = `totalRows`~~ — never touch `totalRows` (server row count, `_variant_problem` :630).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_finding",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#validate_components",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#strip_unknown_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py#_list_problem"
  ]
}
```

---

## Implementation Notes

### Rules (gate open; one `INVALID_PROP_VALUE`, `action: "dropped"`, per drop; bindings never judged)
| Prop | Dropped when |
|---|---|
| `measures[i].decimals` | not an int (bool excluded) in 0..4. (Closed gate: `UNKNOWN_PROP`.) |
| `groupSort` | not an object; extra keys; `by` not a measure `field` and not `"label"`; `dir` not `asc`/`desc`; `variant` is not `"grouped"` |
| `totalRow` | not a bool; `variant` not `"grouped"` (on `"pivot"`: "pivot totals need dashboard-parity" — TASK-6196 relaxes it) |
| `totalLabel` | not a string or > 40 chars; same variant rule as `totalRow` |
| Chart `categoryOrder` / `neutralValues` | `_list_problem` (≤ 64 / ≤ 8); or the chart has no category-coloured marks or series: keep only when `type` is `pie`/`donut`, `colorBy == "category"`, `variant == "split"`, or `y` lists ≥ 2 series (D2) |
| Chart `seriesDomain` | not a non-empty string; `y` has fewer than 2 series (it names the series' colour domain, D2) |

`decimals` is display-only and meaningful on `ratio`/`avg` measures (D8); it is **not** dropped on other aggregates
(the renderer ignores it there) — the spec only makes type/range invalid.

`_conformance.py` is 1,331 lines (grandfathered): add the two helpers as compactly as the rules allow (≤ ~70 lines).

---

## Implementation Blueprint

### Steps (in order)
1. Extend the `_conformance_map` import — *why*: reuse TASK-6193's list rule.
2. Add the two helpers above `_strip_back_widget` — *why*: D8/D9/D2 drops.
3. Wire them into `_check_props` — *why*: they must run after the top-level unknown/enum drops.
4. Append the tests; mutation-check each rule.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.outputs.a2ui.catalog._conformance_map import _check_map_layers  # FEAT-982 D5 (re-exported for tests)' _conformance.py)
# REPLACE (verified: _conformance.py:55) WITH
from parrot.outputs.a2ui.catalog._conformance_map import (  # FEAT-982 D5 (re-exported for tests); FEAT-985 D2 list rule
    _LIST_CAPS,
    _check_map_layers,
    _list_problem,
)
```
```python
# occurrences: 1 (verified: grep -cF 'def _strip_back_widget(comp: dict[str, Any], findings: list[_Finding]) -> None:' _conformance.py)
# BEFORE — insert above `def _strip_back_widget(...)` (verified: _conformance.py:372)
def _drop_nested(comp: dict[str, Any], holder: dict[str, Any], key: str, code: str, why: str, path: str,
                 findings: list[_Finding]) -> None:
    """Pop ``holder[key]`` and record one ``dropped`` finding at ``path``."""
    holder.pop(key, None)
    findings.append(_finding(code, f"{comp.get('component')} (id={comp.get('id')!r}) {path} dropped: {why}.", comp, path, "dropped"))


def _check_report_table(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D8: measure ``decimals`` (closed: UNKNOWN_PROP), ``groupSort``, ``totalRow``, ``totalLabel``."""
    measures = comp.get("measures") if isinstance(comp.get("measures"), list) else []
    if not _ix._gate_open(_ix.REPORT_PARITY):
        for index, measure in enumerate(measures):
            if isinstance(measure, dict) and "decimals" in measure:
                _drop_nested(comp, measure, "decimals", UNKNOWN_PROP, "unknown key 'decimals'",
                             f"measures.{index}.decimals", findings)
        return
    # FILL IN: the DataTable rows of the Rules table (decimals range; groupSort shape/by/dir/variant; totalRow and
    #   totalLabel type and variant) — skip bindings (_is_binding) — bounded by spec §4
    #   test_group_sort_by_unknown_dropped and AC "exactly one INVALID_PROP_VALUE per drop"


def _check_chart_parity(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D2/D9: Chart ``categoryOrder``/``neutralValues`` shape, caps and placement; ``seriesDomain``."""
    if not _ix._gate_open(_ix.REPORT_PARITY):
        return  # closed: the offered schema has none of them, _check_props already dropped them as UNKNOWN_PROP
    # FILL IN: the Chart rows of the Rules table using _list_problem(key, value, _LIST_CAPS[key]); one finding per
    #   dropped prop; a value in both lists is legal (D2) — bounded by test_category_order_needs_color_field (Chart
    #   half), test_category_order_shape_and_cap and test_series_domain_and_split_lists (Chart half)
```
```python
# occurrences: 1 (verified: grep -cF '        _check_pivot_gate(comp, findings)' _conformance.py)
# AFTER — insert below `        _check_pivot_gate(comp, findings)` (verified: _conformance.py:497), before `    _check_caps(name, comp, findings)`
        _check_report_table(comp, findings)
    elif name == "Chart":
        _check_chart_parity(comp, findings)
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py` (MODIFY)
```python
# APPEND (imports go to the top block)
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin


@pytest.fixture
def report_parity(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", GATES_1_8_0 | {ix.REPORT_PARITY})
    yield
    monkeypatch.undo()
    clear_model_cache()


def _strip(component: str, **props):
    cleaned, warnings = strip_unknown_props(
        [{"id": "c", "component": component, **props}], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )
    return cleaned[0], warnings


DONUT = {"type": "donut", "x": "status", "y": ["stores"], "data": {"path": "/d"}}
GROUPED = {"columns": [{"name": "region", "title": "Region"}, {"name": "stores", "title": "Stores"}],
           "data": {"path": "/t"}, "variant": "grouped", "groupBy": ["region"],
           "measures": [{"field": "stores", "aggregate": "sum"}]}

# FILL IN — tests (one finding per drop, survivors asserted):
#   closed (GATES_1_8_0): DataTable groupSort/totalRow/totalLabel and measures[0].decimals -> UNKNOWN_PROP each;
#     Chart categoryOrder/neutralValues/legendPosition/seriesDomain -> UNKNOWN_PROP; pointLabels "value-pct" ->
#     INVALID_PROP_VALUE; Chart "categoryColors" -> UNKNOWN_PROP (also with report_parity)
#   test_group_sort_by_unknown_dropped (by "nope" dropped; by "stores"/"label" kept; dir "up" dropped)
#   decimals 5 / "2" / True dropped, 0 and 4 kept; totalLabel 41 chars dropped; totalRow on a flat table dropped
#   test_category_order_needs_color_field (Chart half): bar with one y and no colorBy -> dropped; DONUT kept;
#     colorBy "category", variant "split", two y series -> kept
#   test_category_order_shape_and_cap (Chart half); test_series_domain_and_split_lists (Chart half)
#   P3 donut {categoryOrder: ["Covered"], neutralValues: ["Uncovered"], pointLabels: "value-pct",
#     legendPosition: "right"} -> no finding (D9)
```

### FILL IN checklist
- [ ] `_check_report_table` open-gate rules
- [ ] `_check_chart_parity` rules
- [ ] the tests listed above

---

## Acceptance Criteria

- [ ] Closed: every D8/D9 prop (incl. nested `decimals`) is one `UNKNOWN_PROP`; `"value-pct"` one `INVALID_PROP_VALUE`.
- [ ] Open: each Rules-table drop is exactly one `INVALID_PROP_VALUE` with `action: "dropped"`; the P3 donut passes clean.
- [ ] `test_conformance_props.py`, `test_ratio_measure.py`, `test_grouped_interactions.py`, `test_chart_styling_props.py`
      pass unchanged.
- [ ] Each rule mutation-checked; `ruff check` clean on `_conformance.py` (pre-existing findings left alone).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_styling_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py -q`

---

## Test Specification

See the blueprint test block: closed drops, the D8 rules, the D2 Chart placement/shape rules, the clean P3 donut.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6191 and TASK-6193 are `done`; re-run the `grep -cF` anchors.
3. Implement, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6194 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as spec; validation commands green; mutation-checked seriesDomain and decimals rules. Pre-existing ruff B007 (line ~1272) untouched.
