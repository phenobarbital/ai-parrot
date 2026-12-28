# TASK-6851: Gate category-tiles: Chart variant 'tiles', iconMap, defaultIcon, totalTile

**Feature**: FEAT-1091 — A2UI catalog — thermometer targets and category tiles for the Epson Executive Summary
**Spec**: `sdd/specs/a2ui-catalog-epson-executive-summary.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6850
**Assigned-to**: unassigned

---

## Context

Spec §2 'Category tiles', Module 2, AC4–AC6.

---

## Scope

**Ladder**: R7 on R2 mechanics · reuses the variant enum strip (`_drop_enum_values`, _interactions.py:536) and interactions_schema · est. 80 LOC

- `"tiles"` in the `variant` Literal; fields `icon_map` (≤ 64 entries, values `^[a-z0-9-]+:[a-z0-9-]+$`), `default_icon` (same pattern), `total_tile: bool | str`.
- `CATEGORY_TILES`, `CATEGORY_TILE_PROPS`, `CATEGORY_TILE_VARIANTS`; closed gate drops the enum value and props.
- `pointClick` accepted on `variant: "tiles"`, still refused on other variants (find where the variant click rule lives; it is described in the `variant` field and in conformance).
- `test_category_tiles.py`.

**NOT in scope**: thermometer props (TASK-6850); release (TASK-6853).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | variant + 3 fields |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate constants + strip |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | icon validation + click rule |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py` | CREATE | tests |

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
- ~~`variant: "tiles"`~~, ~~`iconMap`~~, ~~`CATEGORY_TILES`~~ — not in the repo.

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
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py",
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
1. Model.
2. Gate.
3. Conformance: icon names, off-variant props, click rule.
4. Tests.

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY)
```python
# REPLACE the variant Literal (verified: models/outputs.py:544, occurrences: 1)
    variant: Optional[Literal["half", "split", "ranked", "minibars", "dots", "thermometer", "tiles"]] = Field(
# FILL IN: description adds "'tiles' = one tile per x (sum of y) with an icon; the only variant that emits pointClick."
# AFTER the TASK-6850 fields:
    icon_map: Optional[dict[str, str]] = Field(default=None, alias="iconMap", max_length=64,
        description="variant 'tiles': x value -> icon name '<prefix>:<name>', e.g. 'lucide:briefcase'.")
    default_icon: Optional[str] = Field(default=None, alias="defaultIcon", pattern=r"^[a-z0-9-]+:[a-z0-9-]+$",
        description="variant 'tiles': icon for values missing from iconMap.")
    total_tile: Optional[Union[bool, str]] = Field(default=None, alias="totalTile",
        description="variant 'tiles': add a highlighted total tile; a string sets its label.")
# FILL IN: field_validator on icon_map values with the same pattern
```
### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` (MODIFY)
```python
#: FEAT-1091: category tiles (closed until navigator-svelte FEAT-1171 renders them).
CATEGORY_TILES: Final[str] = "category-tiles"
CATEGORY_TILE_PROPS: Final[tuple[str, ...]] = ("iconMap", "defaultIcon", "totalTile")
CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)
# in offered_schema: if component == "Chart" and not _gate_open(CATEGORY_TILES): drop CATEGORY_TILE_VARIANTS from the
# variant enum (_drop_enum_values) and pop CATEGORY_TILE_PROPS
```

### FILL IN checklist
- [ ] locate the 'variant emits no point clicks' rule (prose in the variant description + any conformance/interaction check) and exempt 'tiles'

---

## Acceptance Criteria

- [ ] AC4: `"tiles"` and the props validate; bad icon names and > 64 entries rejected.
- [ ] AC5: closed gate → no `"tiles"` and no props in the offered schema.
- [ ] AC6: `pointClick` accepted on tiles, refused on other variants.
- [ ] AC9: no colour values.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py -q`

---

## Test Specification

```python
def test_tiles_gated(): ...
def test_icon_names_and_map_size(): ...
def test_tiles_allow_point_click(monkeypatch): ...
```

---

## Agent Instructions

1. Work in the feature worktree, never on `integ/epson-a2ui-parrot`.
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-epson-executive-summary.json`.
3. Verify the Codebase Contract before writing code.
4. Implement from the blueprint; complete every `FILL IN`; never change a fixed signature or path.
5. Run the Validation Commands; commit only the listed files.
6. Close with `parrot sdd task close TASK-6851 a2ui-catalog-epson-executive-summary verified` and fill in the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder unreachable at launch)
**Date**: 2026-12-28
**Notes**: Added variant 'tiles', iconMap (<=64, validated values), defaultIcon, totalTile to StructuredChartConfig; CATEGORY_TILES gate strips the enum value and props while closed; `_check_category_tiles` soft-drops off-variant/bad-icon props when open. Click rule lives in `_conformance._variant_problem` (Chart branch): 'tiles' exempted while the gate is open, other variants still refused. Tests: test_category_tiles.py + test_micro_charts.py + test_thermometer_targets.py (35 passed).

**Deviations from spec**: none
