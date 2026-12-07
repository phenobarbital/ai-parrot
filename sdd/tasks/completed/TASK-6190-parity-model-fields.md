# TASK-6190: Model fields D1-D6, D9 + Chart `seriesDomain` (M1)

**Feature**: FEAT-985 — A2UI catalog: coverage- and dashboard-parity contract
**Spec**: `sdd/specs/a2ui-coverage-parity-catalog.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6192
**Assigned-to**: unassigned

---

## Context

Spec §2 D1-D6, D9, §2 "Data Models", §3 Module 1 (rev 0.4). The Map and Chart catalog schemas are derived from
`MapLayer` / `StructuredMapConfig` / `StructuredChartConfig` (`catalog/parrot/_derive.py`), so the wire vocabulary is
added here, in the Pydantic models. TASK-6192 already strips every one of these props (and the three aggregate `$defs`
and the `"value-pct"` literal) while `map-parity` / `report-parity` are closed, so the exported artifact stays
byte-identical; this task proves it on the real schemas.

---

## Scope

**Ladder**: R2 · reuses the `MapLayer` alias-field pattern (`models/outputs.py:829-861`), `StructuredMapConfig.base_layer` (`:952`) · est. 95 LOC

- Add the three models `MapAggregateHue`, `MapAggregateMeasure`, `MapLayerAggregate` (spec §2 Data Models) right above
  `class MapLayer`.
- `MapLayer` (after `color_scale`): `label`, `category_order` (`categoryOrder`, ≤ 64), `neutral_values`
  (`neutralValues`, ≤ 8), `intensity_field` (`intensityField`), `marker_shape` (`markerShape`, `dot|flag`), `toggle`,
  `visible`, `aggregate` — exactly the spec M1 skeleton.
- `StructuredMapConfig` (after `base_layer`): `legend_placement` (`legendPlacement`, `overlay|side`),
  `base_layer_attribution` (`baseLayerAttribution`, ≤ 200), `framing` (`geo|us-ca-insets`; TASK-6197 adds
  `us-insets`).
- `StructuredChartConfig`: widen `point_labels` to `Literal["last", "value-pct"]`; after `color_by` add
  `category_order`, `neutral_values`, `legend_position` (`legendPosition`, `bottom|right`), `series_domain`
  (`seriesDomain`, rev 0.4 D2).
- Extend `test_coverage_parity_gate.py` (created by TASK-6192) with the model and real-schema tests below.

**NOT in scope**: DataTable keys (TASK-6191), conformance rules (TASK-6193/6194), `tone`/`legendValues` (TASK-6195),
MapLayer `tone`/`splitFields`/`splitDomain` and `"us-insets"` (TASK-6197), the exported docstrings (TASK-6201).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | 3 models + 12 fields + `point_labels` enum |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` | MODIFY | model + real-schema gate tests |

---

## External Dependencies

None. (The only normative cross-repo edges of FEAT-985 attach to ai-parrot TASK-6201.)

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `f2254a7a5a` (2026-12-07).

### Verified Imports
```python
from parrot.models.outputs import MapLayer, StructuredMapConfig, StructuredChartConfig  # verified: outputs.py:775,903,372
from parrot.outputs.a2ui.catalog import get_component  # verified: test_map_regions_model_gate.py
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # verified: test_map_regions_conformance.py:9
# in models/outputs.py, already imported at :1/:5 — Optional, Union, Literal, List; BaseModel, Field, ConfigDict
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/models/outputs.py
class StructuredChartConfig(BaseModel):          # :372 (docstring exported as the Chart schema description — do not edit)
    point_labels: Optional[Union[bool, Literal["last"]]] = Field(   # :566-568, alias "pointLabels"
    color_by: Optional[Literal["series", "category"]] = Field(      # :572-574, alias "colorBy" (last field before validators)
class MapLayer(BaseModel):                       # :775 (docstring exported as $defs.MapLayer.description — do not edit)
    model_config = ConfigDict(populate_by_name=True)   # :797
    color_scale: Optional[Literal["blues", "heat"]] = Field(        # :858-860 (last field)
class StructuredMapConfig(BaseModel):            # :903 (docstring exported — do not edit)
    base_layer: Optional[str] = Field(           # :952-956, alias "baseLayer"

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py (from TASK-6192)
MAP_PARITY, REPORT_PARITY, MAP_PARITY_LAYER_PROPS, MAP_PARITY_MAP_PROPS, _gate_open
```

### Does NOT Exist
- ~~`MapLayer.label` / `category_order` / `neutral_values` / `intensity_field` / `marker_shape` / `toggle` / `visible` / `aggregate`~~ — added here.
- ~~`StructuredMapConfig.legend_placement` / `base_layer_attribution` / `framing` / `height`~~ — `height` is never added.
- ~~`category_colors` / `categoryColors`~~ (any model) — dropped by the colour decision; never add it.
- ~~`Dict`~~ is not imported in `models/outputs.py` — use the builtin `dict[str, MapAggregateMeasure]`.
- ~~`MapLayer.tone` / `split_fields`~~, ~~`StructuredChartConfig.tone` / `legend_values`~~ — TASK-6197 / TASK-6195.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/outputs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#MapLayer",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredMapConfig",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#offered_schema"
  ]
}
```

---

## Implementation Notes

- **Exported docstrings stay untouched** (`MapLayer`, `StructuredMapConfig`, `StructuredChartConfig`): they become
  schema `description`s in the artifact. Their Attributes entries are written by the gate task TASK-6201.
- No field carries a colour value (D2): `test_no_colour_valued_prop_added` walks every prop this feature adds.
- `StructuredChartConfig` is also the DataAgent's forced chart output type (`bots/data.py:2403`): the new optional fields
  become visible to that agent ungated, as FEAT-977's `pointLabels`/`colorBy` did. All are optional and inert when unset.
- `outputs.py` is 1,005 lines: add nothing beyond the blocks below.

---

## Implementation Blueprint

### Steps (in order)
1. Add the three aggregate models above `MapLayer` — *why*: D6 wire shape; `MapLayer.aggregate` references them.
2. Add the MapLayer, StructuredMapConfig and StructuredChartConfig fields — *why*: D1-D5, D9, D2 `seriesDomain`.
3. Run `test_filterbar_gate.py` + `test_export_artifact.py` FIRST — *why*: proves TASK-6192's strip hides every new
   prop and `$defs` (if red, the strip is missing a name: fix the strip list, not the artifact).
4. Extend `test_coverage_parity_gate.py`; mutation-check one assertion.

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY) — aggregate models
```python
# occurrences: 1 (verified: grep -cF 'class MapLayer(BaseModel):' outputs.py)
# BEFORE — insert above `class MapLayer(BaseModel):` (verified: outputs.py:775), after the two blank lines that precede it
class MapAggregateHue(BaseModel):
    """Dominant-category rule of an aggregated region layer (FEAT-985 D6)."""

    field: str = Field(..., description="Category column of the rows; the region takes the value with the largest weight.")
    weight: Optional[str] = Field(default=None, description="Numeric column summed per category; None = row count.")


class MapAggregateMeasure(BaseModel):
    """One aggregated region property (FEAT-985 D6)."""

    aggregate: Literal["sum", "ratio", "countDistinct"] = Field(..., description="sum | ratio (Σnum/Σden) | countDistinct.")
    field: Optional[str] = Field(default=None, description="sum / countDistinct: the row column.")
    numerator: Optional[str] = Field(default=None, description="ratio: column summed above the line.")
    denominator: Optional[str] = Field(default=None, description="ratio: column summed below the line.")


class MapLayerAggregate(BaseModel):
    """Region layers: group the (filtered) rows by regionField into hue + measures (FEAT-985 D6)."""

    hue: Optional[MapAggregateHue] = Field(default=None, description="Dominant category per region.")
    measures: dict[str, MapAggregateMeasure] = Field(
        default_factory=dict, description="Aggregated property name -> measure."
    )
```
**Why**: spec §2 Data Models verbatim (builtin `dict` instead of the unimported `Dict`).

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY) — MapLayer
```python
# occurrences: 1 (verified: grep -cF 'default=None, alias="colorScale", description="Sequential palette for valueField; renderer default '"'"'blues'"'"'."' outputs.py)
# AFTER — insert below the closing `    )` of `color_scale` (verified: outputs.py:858-860), still inside MapLayer
    label: Optional[str] = Field(
        default=None, description="Display name of the layer (legend, layer control); default = layer."
    )
    category_order: Optional[List[str]] = Field(
        default=None,
        alias="categoryOrder",
        max_length=64,
        description="colorField values in colour-assignment order (theme categorical role; first 8 coloured, rest 'Others').",
    )
    neutral_values: Optional[List[str]] = Field(
        default=None,
        alias="neutralValues",
        max_length=8,
        description="colorField values drawn in the theme's neutral colour (no categorical slot).",
    )
    intensity_field: Optional[str] = Field(
        default=None,
        alias="intensityField",
        description="Region layers with colorField: numeric 0..1 column lightening/darkening each region's hue.",
    )
    marker_shape: Optional[Literal["dot", "flag"]] = Field(
        default=None, alias="markerShape", description="Point marker shape; renderer default 'dot'."
    )
    toggle: Optional[bool] = Field(default=None, description="List the layer in the map's layer control (checkbox).")
    visible: Optional[bool] = Field(default=None, description="Initial visibility of a toggle layer; default true.")
    aggregate: Optional[MapLayerAggregate] = Field(
        default=None, description="Region layers: group the (filtered) rows by regionField into hue + measures."
    )
```

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY) — StructuredMapConfig
```python
# occurrences: 1 (verified: grep -cF 'description="Optional base-tile/style hint (e.g. OSM tile URL or Mapbox style id).",' outputs.py)
# AFTER — insert below the closing `    )` of `base_layer` (verified: outputs.py:952-956)
    legend_placement: Optional[Literal["overlay", "side"]] = Field(
        default=None, alias="legendPlacement", description="Legend as an overlay (default) or a column left of the map."
    )
    base_layer_attribution: Optional[str] = Field(
        default=None,
        alias="baseLayerAttribution",
        max_length=200,
        description="Plain-text attribution shown with baseLayer (no HTML).",
    )
    framing: Optional[Literal["geo", "us-ca-insets"]] = Field(
        default=None, description="geo (default) or a static insets picture of region layers (no tiles, no zoom)."
    )
```

### `packages/ai-parrot/src/parrot/models/outputs.py` (MODIFY) — StructuredChartConfig
```python
# occurrences: 1 (verified: grep -cF 'point_labels: Optional[Union[bool, Literal["last"]]] = Field(' outputs.py)
# REPLACE the first line only (outputs.py:566); the description line :567 stays VERBATIM
    point_labels: Optional[Union[bool, Literal["last", "value-pct"]]] = Field(
        default=None, alias="pointLabels", description="Value label on every point (true) or only the last ('last')."
    )
# pointLabels is offered in every phase, so its description must not change (byte-identical closed artifact); the
# value-pct wording belongs to the guide segment (TASK-6199) and the docstring (TASK-6201).
```
```python
# occurrences: 1 (verified: grep -cF 'default=None, alias="colorBy", description="Default series. category: one palette colour per x category."' outputs.py)
# AFTER — insert below the closing `    )` of `color_by` (verified: outputs.py:572-574), before `@field_validator("data", mode="before")`
    category_order: Optional[List[str]] = Field(
        default=None, alias="categoryOrder", max_length=64, description="Category/series values in colour-assignment order."
    )
    neutral_values: Optional[List[str]] = Field(
        default=None, alias="neutralValues", max_length=8, description="Values drawn in the theme's neutral colour."
    )
    legend_position: Optional[Literal["bottom", "right"]] = Field(
        default=None, alias="legendPosition", description="Legend below (default) or right of the chart."
    )
    series_domain: Optional[str] = Field(
        default=None,
        alias="seriesDomain",
        description="Category column the y series come from (colour domain of the series), e.g. worker_type.",
    )
```
**Why**: spec M1 skeleton. `pointLabels` is a 1.8.0 prop offered in every phase, so only its enum may change while
closed (and TASK-6192 restores even that); its description must stay byte-identical.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` (MODIFY)
```python
# APPEND at the end of the file (reuses GATES_1_8_0, the `gates` fixture and `_committed()` from TASK-6192)
from parrot.models.outputs import MapLayer, StructuredChartConfig, StructuredMapConfig  # move to the import block

_LAYER_PROPS = set(ix.MAP_PARITY_LAYER_PROPS)
_MAP_PROPS = set(ix.MAP_PARITY_MAP_PROPS)
_CHART_PROPS = {"categoryOrder", "neutralValues", "legendPosition", "seriesDomain"}


def _offered(name: str) -> dict:
    return ix.offered_schema(name, get_component(name).definition.schema_)


def test_fields_by_alias_and_name():
    # FILL IN: MapLayer / StructuredMapConfig / StructuredChartConfig accept each new field by alias and by name;
    #   markerShape 'pin', framing 'mexico', legendPosition 'top', 65 categoryOrder entries rejected — AC1
    ...


def test_map_parity_closed_strips_props(gates):
    gates()
    # FILL IN: _offered("Map") has none of the 11 props, no MapAggregate*/MapLayerAggregate $defs, and
    #   == _committed()["components"]["Map"] minus allowedParents/allowedChildren keys the export adds (compare the
    #   offered dict to the artifact entry) — spec §4 test_map_parity_closed_strips_props
    ...


def test_map_parity_open_offers_props(gates):
    gates(ix.MAP_PARITY)
    # FILL IN: all 8 layer props + 3 map props present; framing enum == ["geo", "us-ca-insets"]
    ...


def test_report_parity_chart_real_schema(gates):
    # FILL IN: closed -> none of _CHART_PROPS and pointLabels == _committed()["components"]["Chart"]["properties"]
    #   ["pointLabels"]; gates(ix.REPORT_PARITY) -> all present and "value-pct" offered
    ...


def test_no_colour_valued_prop_added(gates):
    gates(ix.MAP_PARITY, ix.REPORT_PARITY)
    # FILL IN: for every prop name in _LAYER_PROPS | _MAP_PROPS | _CHART_PROPS (+ MapAggregate* defs): its schema has
    #   no "format": "color", no pattern containing "#", and no name ending in "Color"/"Colors"; "categoryColors"
    #   appears nowhere in json.dumps of the Map/Chart offered schemas — spec §4 / AC "no colour value"
    ...
```

### FILL IN checklist
- [ ] five tests above; the closed-schema comparisons read the committed artifact, never a regenerated one

---

## Acceptance Criteria

- [ ] AC1 — the models accept every new field by alias and by name; out-of-enum values and over-cap lists are rejected.
- [ ] Closed (1.8.0 set): `offered_schema("Map")`/`("Chart")` equal the committed artifact entries; open: every prop offered.
- [ ] `test_filterbar_gate.py`, `test_export_artifact.py`, `test_chart_styling_props.py`, `test_map_bubbles.py`,
      `test_map_regions_model_gate.py` pass unchanged; the artifact is not regenerated.
- [ ] No prop added takes a colour value; `categoryColors` exists nowhere.
- [ ] `ruff check` clean on `models/outputs.py` (pre-existing findings outside the edited blocks left alone).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_styling_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py -q`
- `pytest packages/ai-parrot/tests/models/test_structured_map_config.py -q`

---

## Test Specification

See the blueprint: alias/name round-trip, enum/cap rejection, real-schema strip closed (equal to the committed
artifact entry) and offer open, no colour-valued prop.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-coverage-parity-catalog --feature-id FEAT-985`).
2. Confirm TASK-6192 is `done` (its strip must exist, or the artifact moves).
3. Re-run every `grep -cF` above; implement from the blueprint; run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files; close with `parrot sdd task close TASK-6190 a2ui-coverage-parity-catalog verified`.

---

## Completion Note

Implemented as blueprint (3 aggregate models, MapLayer/StructuredMapConfig/StructuredChartConfig fields). Artifact byte-identical (closed). Validation commands green. Pre-existing ruff finding in outputs.py untouched.
