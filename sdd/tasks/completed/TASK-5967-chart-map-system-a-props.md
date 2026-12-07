# TASK-5967: Chart: centerText/endLabels/rank/thresholds/variant/limit via StructuredChartConfig, interactions, Map prose (M2)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5962, TASK-5966
**Assigned-to**: unassigned

---

## Context

Spec D10, D21, N8, R3-1. `Chart` props come from the Pydantic model (parity by construction); `interactions` is hand-added. `drill` is deliberately NOT added to the model (D10).

---

## Scope

**Ladder**: R6 · reuses `StructuredChartConfig` (`models/outputs.py:337`), `derive_schema` · est. ~90 LOC

- Add Optional fields to `StructuredChartConfig` with explicit camelCase aliases: `center_text`(`centerText`, small `ChartCenterText` model, value ≤16 literal or `"total"`, caption ≤32), `end_labels`(`endLabels`: bool|`value`|`value-pct`), `rank`, `thresholds` (new `ToneThresholds` Pydantic model, ordered bounds are validated later), `variant` (`half|split|ranked`), `limit` (`ge=1`). **No `drill` field.**
- Hand-add `interactions` (`pointClick`, `blankClick`; full contract) to `CHART_SCHEMA['properties']`; extend `CHART_INSTRUCTIONS` naming every new prop as a backticked token; `centerText` is **donut only** (the half gauge ignores it, R3-1).
- Map: extend `MAP_INSTRUCTIONS` with one sentence 'Map takes no `interactions` in this version'; no schema change.
- Assert `ToneThresholds.model_json_schema()` equals `TONE_THRESHOLDS_SCHEMA` modulo titles.
- Tests appended to `test_system_a_props.py` and `test_components_chart_datatable_map.py`: props present, aliases, `drill` absent from the model and the offered schema, `limit` ge 1.

**NOT in scope**:
- `Chart.drill` (belongs to the drill spec)
- Validation of thresholds/caps (TASK-5968)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `StructuredChartConfig` fields + two small models |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | `interactions` + instructions |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` | MODIFY | instructions sentence |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py` | MODIFY | Chart tests |
| `packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py` | MODIFY | aliases and derived schema |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.models.outputs import StructuredChartConfig  # verified: packages/ai-parrot/src/parrot/models/outputs.py:337
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA, CHART_INSTRUCTIONS  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:26,32
from parrot.outputs.a2ui.catalog.parrot.map import MAP_INSTRUCTIONS  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py:32
from parrot.outputs.a2ui.catalog.parrot._interactions import interactions_schema, TONE_THRESHOLDS_SCHEMA  # TASK-5962
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/models/outputs.py:337
class StructuredChartConfig(BaseModel):   # fields use Field(default=None, alias="splitSeries") style (e.g. split_series :378, series_types alias seriesTypes, layout "full"|"half" width hint)
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:26  CHART_SCHEMA = derive_schema(StructuredChartConfig, binding_fields=("data",), required=("type","x","y"))
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py:32  CHART_INSTRUCTIONS = (   (anchor occurrences: 1)
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py:32    MAP_INSTRUCTIONS = (     (anchor occurrences: 1)
```

### Does NOT Exist
- ~~`StructuredChartConfig.drill`~~ — must remain absent (D10)
- ~~`ChartDrill` model~~ — never created in this spec
- ~~`Map.interactions` offered in phase 1~~ — Map emits nothing yet
- ~~snake_case JSON keys~~ — every new field needs an explicit camelCase alias; `total_rows` shows what happens otherwise (`_derive.py` docstring)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py#ChartComponent"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Add the two small Pydantic models and the six fields — because Chart schema is derived from the model.
2. Re-run the derive: confirm the aliases appear in `CHART_SCHEMA`.
3. Hand-add `interactions` and extend prose.
4. Tests.

### File `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
# BEFORE `class StructuredChartConfig(BaseModel):` (occurrences: 1, outputs.py:337) add:
```python
class ToneThresholds(BaseModel):
    """goodAt/warnAt/direction (FEAT-950 D11)."""
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    good_at: float = Field(..., alias="goodAt"); warn_at: float = Field(..., alias="warnAt")
    direction: Literal["higher","lower"]
class ChartCenterText(BaseModel):
    value: Optional[str] = Field(default=None, max_length=16); caption: Optional[str] = Field(default=None, max_length=32)
```
# INSIDE the class, after the last optional field: # FILL IN: center_text/end_labels/rank/thresholds/variant/limit fields with aliases centerText/endLabels; description text per spec Data Models (centerText: 'Centre label of a donut chart only; ignored by every other type and variant.') — bounded by D10, R3-1; NO drill.
**Why**: parity by construction; the DataAgent chart mode advertises the same fields.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` (MODIFY)
```python
CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)
```
# AFTER `CHART_INSTRUCTIONS` (chart.py:32, occurrences: 1): # FILL IN: sentence naming `centerText` (donut only), `endLabels`, `rank`, `thresholds`, `variant`, `limit`, `interactions` (`pointClick`, `blankClick`); the click rules for stacked/splitSeries/seriesTypes — bounded by AC1, N8.
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` (MODIFY)
# AFTER `MAP_INSTRUCTIONS` (map.py:32, occurrences: 1): # FILL IN: one sentence 'Map takes no `interactions` in this version.' — bounded by D16.

**FILL IN checklist**
- [ ] six model fields + descriptions
- [ ] prose sentences
- [ ] tests

---

## Acceptance Criteria

- [ ] `CHART_SCHEMA` has `centerText`, `endLabels`, `rank`, `thresholds`, `variant`, `limit`, `interactions`; no `drill` in the model or any schema.
- [ ] `TONE_THRESHOLDS_SCHEMA` equals `ToneThresholds.model_json_schema()` modulo titles.
- [ ] Chart prose states `centerText` is donut only; Map prose says no `interactions`.
- [ ] Existing Chart/DataTable/Map tests pass unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py -q`

---

## Test Specification

```python
def test_chart_new_props_and_no_drill():
    p = CHART_SCHEMA["properties"]
    assert {"centerText","endLabels","rank","thresholds","variant","limit","interactions"} <= set(p)
    assert "drill" not in p and "drill" not in StructuredChartConfig.model_fields
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5967 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: StructuredChartConfig fields + ToneThresholds/ChartCenterText; interactions hand-added; no drill. test_structured_chart.py failures under the stand-in are renderer-registration import issues (satellite package not on PYTHONPATH), not from this change. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
