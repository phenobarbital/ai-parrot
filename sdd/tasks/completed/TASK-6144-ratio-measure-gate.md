# TASK-6144: Ratio measure behind the `ratio-subtotals` gate (M2)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6143
**Assigned-to**: unassigned

Paths: `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`, `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## Context

Spec D3 and M2. the legacy margin % and "% Worked" subtotals are Σnumerator / Σdenominator (Flex total 73.71%; an
unweighted mean gives 75.3%). The catalog only offers sum/count/avg/min/max. The gate stays **closed**: a renderer that
does not know `ratio` would print a wrong number that looks right. Opening it is a later one-line follow-up once
navigator-svelte computes Σn/Σd.

## Scope

- Full contract in `DATATABLE_SCHEMA` measures items: `aggregate` enum gains `"ratio"`; items gain optional
  `numerator` and `denominator` (strings). Keep `additionalProperties: False`.
- `_interactions.py`: `RATIO_SUBTOTALS: Final[str] = "ratio-subtotals"` next to `FILTERBAR_V2`. `ENABLED_FEATURES`
  is **not** changed. In `offered_schema`, when the gate is closed and the component is DataTable, remove `"ratio"` from
  the measures `aggregate` enum and drop `numerator`/`denominator` from the measure item properties.
- `_conformance.py`: a `_check_measures(comp, findings)` called from `_check_props` for DataTable. It drops a measure
  (soft `INVALID_PROP_VALUE`, action `"dropped"`, prop `measures.<i>`) when:
  - `aggregate == "ratio"` and the gate is closed;
  - `aggregate == "ratio"` and `variant != "grouped"`;
  - `aggregate == "ratio"` and `numerator`/`denominator` is missing or names neither a `columns[].name` nor another
    measure's `field`;
  - `numerator`/`denominator` is set on a non-ratio measure.
- DataTable INSTRUCTIONS: a gated segment `⟦ratio-subtotals| … ⟧` describing `{field, aggregate: "ratio",
  numerator, denominator}`: the cell shows the row's own `field`; subtotals and the total compute Σnumerator /
  Σdenominator.
- `T/conftest.py`: `enable_all_features` adds `"ratio-subtotals"`.
- `guide_examples.py`: a fixture-only example `ratio_subtotals` (`requires: {"ratio-subtotals"}`, `"guide": False`)
  with known numbers, e.g. two groups whose margin subtotal differs from the mean of the rows.
- Re-run `export --write` (the artifact now carries the full contract).
- Tests in a new `T/catalog/test_ratio_measure.py`.

**NOT in scope**: opening the gate; renderer work; pivot `aggregate` (stays as it is).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | ratio in measures, gated instructions |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `RATIO_SUBTOTALS`, offered_schema narrowing |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | `_check_measures` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | `ratio_subtotals` fixture |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | `export --write` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | `export --write` |
| `packages/ai-parrot/tests/outputs/a2ui/conftest.py` | MODIFY | `enable_all_features` adds the gate |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py` | CREATE | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix            # verified: CAT/_conformance.py:53
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix             # tests, verified: T/catalog/test_interactions.py
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE                # verified: CAT/base.py:110
```

### Existing Signatures to Use
```python
# CAT/parrot/datatable.py:67-80 measures schema; line 75:
#                     "aggregate": {"enum": ["sum", "count", "avg", "min", "max"]},
# CAT/parrot/datatable.py:141-145 INSTRUCTIONS gated segments (⟦cross-filter|…⟧, ⟦filterbar-v2|…⟧)
# CAT/parrot/_interactions.py:37  ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2"})
# CAT/parrot/_interactions.py:57  FILTERBAR_V2: Final[str] = "filterbar-v2"
# CAT/parrot/_interactions.py:351 def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]  (deep-copies, never mutates)
# CAT/parrot/_interactions.py:380 `if component == "DataTable" and FILTERBAR_V2 not in ENABLED_FEATURES:` (pattern to copy)
# CAT/_conformance.py:201 def _finding(code, message, comp, prop, action, path=None) -> _Finding
# CAT/_conformance.py:269 def _check_column_date_format(comp, findings) -> None   (gate-closed/open drop pattern)
# CAT/_conformance.py:305 def _check_props(comp, name, resolved, findings) -> None
# CAT/_conformance.py:386-387  elif name == "DataTable": _check_column_date_format(comp, findings)
# T/conftest.py:76  frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping", "filterbar-v2"},
# CAT/parrot/guide_examples.py:52 def _territory(group_by, rows) -> dict ; :161 EXAMPLES ; :32 def _doc(components, data_model)
```

### Does NOT Exist
- ~~`RATIO_SUBTOTALS`~~, ~~`_check_measures`~~ — created here.
- ~~a `RATIO_*` finding code~~ — spec 0.3: reuse `INVALID_PROP_VALUE` (soft).
- ~~`weighted` aggregate~~, ~~`weightField`~~ — not the chosen design.
- ~~`ratio` in `pivot.aggregate`~~ — out of scope.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conftest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_check_props",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_finding"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Widen the measures schema (full contract) — *why*: `SCHEMA` is the full contract; narrowing happens lazily (D16).
2. Add `RATIO_SUBTOTALS` and the closed-gate narrowing in `offered_schema` — *why*: the agent must not be offered a
   prop the renderer cannot honour.
3. Add `_check_measures` and call it — *why*: the validator drops what the offered schema does not allow (closed gate),
   and dangling names when open.
4. Gate the INSTRUCTIONS sentence; add the gate to `enable_all_features`; add the fixture; `export --write`.
5. Tests; mutation-check each.

### `CAT/parrot/datatable.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"aggregate": {"enum": ["sum", "count", "avg", "min", "max"]},' CAT/parrot/datatable.py → 1, line 75)
# NOTE: line 89 (pivot) is `"aggregate": {"enum": [...]}` WITHOUT the trailing indentation of line 75; edit line 75 only.
                    "aggregate": {"enum": ["sum", "count", "avg", "min", "max", "ratio"]},
                    "label": {"type": "string"},
                    "numerator": {"type": "string", "description": "ratio only: column or measure field summed above the line."},
                    "denominator": {"type": "string", "description": "ratio only: column or measure field summed below the line."},
# and in DATATABLE_INSTRUCTIONS, after the ⟦filterbar-v2|…⟧ segment (CAT/parrot/datatable.py:144):
    "⟦ratio-subtotals| A grouped measure may be {field, aggregate: 'ratio', numerator, denominator}: rows show "
    "their own `field`; subtotals and the total are Σnumerator / Σdenominator (margin %, % worked).⟧"
```

### `CAT/parrot/_interactions.py` (MODIFY)
```python
# AFTER line 57 `FILTERBAR_V2: Final[str] = "filterbar-v2"` (occurrences: 1)
#: FEAT-977 D3: ratio measures (closed until navigator-svelte computes Σn/Σd).
RATIO_SUBTOTALS: Final[str] = "ratio-subtotals"
# INSIDE offered_schema, before `return out` (CAT/parrot/_interactions.py:384):
    if component == "DataTable" and RATIO_SUBTOTALS not in ENABLED_FEATURES:
        # FILL IN: navigate props["measures"]["items"]; remove "ratio" from properties.aggregate.enum and pop
        # numerator/denominator — bounded by: never mutate `schema` (operate on `out`), tolerate a missing key.
        pass
```

### `CAT/_conformance.py` (MODIFY)
```python
# REPLACE lines 386-387 (occurrences: 1 of `        _check_column_date_format(comp, findings)`):
    elif name == "DataTable":
        _check_column_date_format(comp, findings)
        _check_measures(comp, findings)

def _check_measures(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """Drop ratio measures the gate, the variant or a dangling name makes unrenderable (FEAT-977 D3)."""
    measures = comp.get("measures")
    if not isinstance(measures, list):
        return
    # FILL IN: names = {c["name"] for c in columns if dict with str name} | {m["field"] for m in measures if dict};
    # iterate in reverse so pops keep indices; for each reason in Scope, pop and append
    # _finding(INVALID_PROP_VALUE, "<clear message naming the measure and the reason>", comp, f"measures.{i}", "dropped")
    # — bounded by: complexity <= 10 (split a `_ratio_problem(measure, names, variant) -> str | None` helper).
```

### `T/conftest.py` (MODIFY)
```python
# REPLACE line 76 (occurrences: 1):
        frozenset(_interactions.FEATURE_REACTIONS) | {"nested-grouping", "filterbar-v2", "ratio-subtotals"},
```

### `CAT/parrot/guide_examples.py` (MODIFY)
```python
# Add to EXAMPLES (before the closing brace):
    # FEAT-977 D3 - ratio subtotal (fixture-only; deferred: ratio-subtotals).
    "ratio_subtotals": {
        "requires": frozenset({"ratio-subtotals"}),
        "guide": False,
        "surface": _doc(
            # FILL IN: one grouped ledger DataTable (id "root") with columns region/division/revenue/ebitda/margin,
            # groupBy ["region"], measures revenue sum, ebitda sum, margin {aggregate: "ratio", numerator: "ebitda",
            # denominator: "revenue", label: "Margin %"}; rows chosen so Σebitda/Σrevenue != mean(margin).
            [], {},
        ),
    },
```

### FILL IN checklist
- [ ] `offered_schema` closed narrowing (tests: closed offers no "ratio"; open offers it; schema not mutated).
- [ ] `_check_measures` + helper: one test per drop reason; a valid ratio under the gate is kept with no finding.
- [ ] Fixture validates with every flag and fails while the gate is closed (pattern: `test_deferred_examples_fail_while_gate_closed`).
- [ ] Instructions: the ratio sentence appears only when the gate is open (`render_instructions`).
- [ ] Mutation: drop the gate check → the closed-gate test goes red; drop the dangling check → its test goes red.

## Acceptance Criteria
- [ ] The artifact's DataTable measures carry `ratio`, `numerator`, `denominator`; `offered_schema` hides them while
      `ratio-subtotals` is closed. `ENABLED_FEATURES` unchanged.
- [ ] Each invalid ratio measure is dropped with a soft `INVALID_PROP_VALUE`.
- [ ] `export --check` clean; every existing valid fixture still valid.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

## Agent Instructions
Never hand-edit the artifact or lock. Close with `parrot sdd task close TASK-6144 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. Anchors matched the contract. Gate stays closed (ENABLED_FEATURES unchanged). Note: the exported artifact/lock did not change — export renders the offered (closed-gate) schema, so ratio is hidden there; `export --check` is clean. Tests: test_ratio_measure (new) + test_guide + test_export_artifact + test_conformance_props + test_catalog_parity pass. Mutations (gate check, dangling-operand check, offered_schema narrowing) each turned tests red; restored.
