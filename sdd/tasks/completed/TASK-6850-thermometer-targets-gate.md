# TASK-6850: Gate thermometer-targets: targetField, categoryHeader, targetStrip

**Feature**: FEAT-1091 — A2UI catalog — thermometer targets and category tiles for the Epson Executive Summary
**Spec**: `sdd/specs/a2ui-catalog-epson-executive-summary.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 'Thermometer targets', Module 1, AC1–AC3.

---

## Scope

**Ladder**: R7 on R2 mechanics · reuses StructuredChartConfig (outputs.py:372), gate pattern (_interactions.py:88, :536) · est. 60 LOC

- Fields on `StructuredChartConfig` after `legend_values` (aliases `targetField`, `categoryHeader`, `targetStrip`).
- `THERMOMETER_TARGETS = "thermometer-targets"`, `THERMOMETER_TARGET_PROPS`, stripped in `offered_schema` while closed.
- Conformance: drop the props (soft finding) when the gate is closed, when `variant != "thermometer"`, and `targetStrip` without `targetField`.
- `test_thermometer_targets.py`.

**NOT in scope**: tiles (TASK-6851); prose (TASK-6852); opening the gate (TASK-6853).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | 3 fields |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate constants + strip |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | placement checks |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_thermometer_targets.py` | CREATE | tests |

---

## Codebase Contract (Anti-Hallucination)

Verified on `integ/epson-a2ui-parrot` @ `ff7068e4e7`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components   # test_micro_charts.py:7
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix                                # test_micro_charts.py:10
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS, CHART_SCHEMA            # test_micro_charts.py:11
from parrot.outputs.a2ui.catalog._model import clear_model_cache                                 # test_micro_charts.py:8
```

### Existing Signatures to Use
```python
# models/outputs.py:372  class StructuredChartConfig(BaseModel)
# models/outputs.py:544  variant: Optional[Literal["half", "split", "ranked", "minibars", "dots", "thermometer"]] = Field(
# models/outputs.py:592  legend_values: Optional[Literal["value", "pct", "value-pct"]] = Field(..., alias="legendValues")
# _interactions.py:42    ENABLED_FEATURES: frozenset[str]
# _interactions.py:88    MICRO_CHART_VARIANTS = ("minibars", "dots", "thermometer")
# _interactions.py:137   _GATE_REQUIRES: dict[str, tuple[str, ...]]
# _interactions.py:143   def _gate_open(feature: str) -> bool
# _interactions.py:517   def offered_schema(component: str, schema: dict) -> dict  (strip at :536 for micro-charts)
# _conformance.py:376    def _drop_nested(...)
# _conformance.py:493    def _check_dashboard_props(comp, name, findings) — pattern for placement checks
# _conformance.py:784    def _analyze(...) — calls the per-gate checks (:806-:811)
```

### Does NOT Exist
- ~~`target_field`/`targetField`~~, ~~`THERMOMETER_TARGETS`~~ — not in the repo.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/models/outputs.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_thermometer_targets.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py#_analyze"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Gate mechanics exactly as FEAT-984 (`micro-charts`) and FEAT-985 (`dashboard-parity`).
- Never edit `spec/parrot_catalog.json` by hand; only `export.py --write` (TASK-6853).
- No colour values in the new props (DECISION-COLORES); icon names only.
- Run only this task's own test files (no full suite).

---

## Implementation Blueprint

### Steps (in order)
1. Model fields.
2. Gate constants, requirement, offered_schema strip.
3. Conformance check + call.
4. Tests (gate closed by default; monkeypatch ENABLED_FEATURES to open as test_micro_charts.py does).

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# AFTER the `legend_values` field (verified: models/outputs.py:592, occurrences: 1)
    target_field: Optional[str] = Field(default=None, alias="targetField",
        description="variant 'thermometer': column with each category's target, same unit as y (ratio when percent).")
    category_header: Optional[bool] = Field(default=None, alias="categoryHeader",
        description="variant 'thermometer': draw the x labels as a descriptive bar above the tubes.")
    target_strip: Optional[bool] = Field(default=None, alias="targetStrip",
        description="variant 'thermometer': Target / Delta strip under the tubes; needs targetField.")
```
### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
# AFTER `MICRO_CHART_VARIANTS: Final[tuple[str, ...]] = ("minibars", "dots", "thermometer")` (verified: :88, occurrences: 1)
#: FEAT-1091: thermometer targets (closed until navigator-svelte FEAT-1171 renders them).
THERMOMETER_TARGETS: Final[str] = "thermometer-targets"
THERMOMETER_TARGET_PROPS: Final[tuple[str, ...]] = ("targetField", "categoryHeader", "targetStrip")
# in offered_schema, next to `if component == "Chart" and MICRO_CHARTS not in ENABLED_FEATURES:` (verified: :536)
    if component == "Chart" and not _gate_open(THERMOMETER_TARGETS):
        for name in THERMOMETER_TARGET_PROPS:
            props.pop(name, None)
# FILL IN: _GATE_REQUIRES[THERMOMETER_TARGETS] = (MICRO_CHARTS,) — the thermometer variant itself is behind micro-charts
```
### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` (MODIFY)
```python
def _check_thermometer_targets(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-1091: thermometer-target props only with the gate open, on variant 'thermometer'; targetStrip needs targetField."""
    # FILL IN: use _drop_nested(...) with INVALID_PROP_VALUE / UNKNOWN_PROP as _check_dashboard_props does — bounded by AC2, AC3
# FILL IN: call it from _analyze for Chart components on DEFAULT_CATALOG_ID (next to :806-:811)
```

### FILL IN checklist
- [ ] closed gate: props absent from offered schema
- [ ] findings are soft (no hard failure)

---

## Acceptance Criteria

- [ ] AC1: fields validate with aliases.
- [ ] AC2: closed gate → none of the 3 props in `offered_schema('Chart', CHART_SCHEMA)`.
- [ ] AC3: off-variant and `targetStrip` without `targetField` soft-stripped with findings.
- [ ] `test_micro_charts.py` still passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_thermometer_targets.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py -q`

---

## Test Specification

```python
def test_gate_closed_strips_props(): ...
def test_off_variant_soft_strip(monkeypatch): ...
def test_target_strip_needs_target_field(monkeypatch): ...
```

---

## Agent Instructions

1. Work in the feature worktree, never on `integ/epson-a2ui-parrot`.
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-epson-executive-summary.json`.
3. Verify the Codebase Contract before writing code.
4. Implement from the blueprint; complete every `FILL IN`; never change a fixed signature or path.
5. Run the Validation Commands; commit only the listed files.
6. Close with `parrot sdd task close TASK-6850 a2ui-catalog-epson-executive-summary verified` and fill in the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder preflight was unreachable:timeout:90s)
**Date**: 2026-12-28
**Notes**: Added 3 StructuredChartConfig fields, THERMOMETER_TARGETS gate (requires micro-charts) with offered_schema strip, and `_check_thermometer_targets` called from the Chart branch of `_check_props` (the path `_analyze` reaches). Closed gate: props dropped as UNKNOWN_PROP. Open gate: off-variant and targetStrip-without-targetField soft-dropped (INVALID_PROP_VALUE). Tests: test_thermometer_targets.py + test_micro_charts.py (25 passed). Lint pass ran (black); residual B905/B007 are pre-existing.

**Deviations from spec**: check is invoked from `_check_props` Chart branch (next to `_check_dashboard_props`) rather than directly in `_analyze`; same effect.
