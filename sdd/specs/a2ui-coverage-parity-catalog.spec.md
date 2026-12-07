---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, map, datatable, phase-gate, carlos-dashboards]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.models.outputs, parrot.outputs.a2ui.catalog.parrot.map, parrot.outputs.a2ui.catalog.parrot.datatable, parrot.outputs.a2ui.catalog.parrot.chart, parrot.outputs.a2ui.catalog._conformance_map, parrot.outputs.a2ui.catalog.parrot._interactions]
---

# Feature Specification: A2UI catalog — coverage-dashboard parity (map styling, layer control, filterable regions, table/donut props)

**Feature ID**: FEAT-985 (label `a2ui-coverage-parity-catalog`)
**Date**: 2026-12-07
**Author**: Claude (for Juan; from the second fidelity pass of the P3 "Epson Dashboard — Coverage" port)
**Status**: draft
**Target version**: the next `parrot-catalog` minor at gate-opening time (1.8.0 on `origin/dev` fd98012dfd); not pinned here.
**Counterparts** (one contract, defined HERE, consumed there):
- navigator-svelte **FEAT-1099** `sdd/specs/a2ui-coverage-parity-renderer.spec.md` — renders every prop below.
- navigator-report-builder **FEAT-44** `sdd/specs/coverage-parity-authoring.spec.md` — authoring, linter, colour policy, the P3 port.

Order (the FEAT-982/FEAT-1091 pattern, `_interactions.py:36-55`): (1) this feature adds the props behind two **closed** gates, so
the exported artifact stays byte-identical; (2) svelte FEAT-1099 ships the renderer against props set in its own tests; (3) one
gate task here opens each gate, bumps the minor, exports and RB re-vendors (FEAT-44 M1).

---

## 1. Motivation & Business Requirements

### Problem Statement
The P3 port of Carlos's "Epson Dashboard — Coverage" was rendered in the A2UI report harness on 2026-12-07 next to the original
(`epson.html`, Leaflet + Chart.js + inline SVG). Data parity is exact (10,634 stores, 63 regions); the look and the behaviour are
not. Reference captures (1440×1000, light theme): `navigator-report-builder/.parrot/cov-src/shots/orig-default.png`,
`orig-filter-retailer.png` (Retailer = Best Buy), `orig-covered-only.png`, `orig-filters-open.png`; the port's `port-v2-*.png`.
Visual parity is accepted on the renderer side (FEAT-1099 §5) and the authoring side (RB FEAT-44 §5); this spec's
acceptance is the contract. The gaps that no authoring can close come from props the catalog does not have:

| Original (epson.html) | Today's `Map` / `DataTable` / `Chart` | Missing prop |
|---|---|---|
| State fill = region hue **×** covered-% intensity: `mixHexColors(lighten(base,.82), darken(base,.28), ratio)` (E3:2412-2423) | a region layer takes `colorField` **or** `valueField`; both set → `valueField` wins (FEAT-982 D1, `_conformance_map.py:92-93`) | `MapLayer.intensityField` |
| Fixed colour per region (`REGION_COLORS`, E3:2030-2037) and per retailer (12-colour list in alphabetical order, E3:2097-2107) | first-seen palette per layer; two layers with the same `colorField` give one value two colours | `MapLayer.categoryColors` |
| Covered stores = flag, uncovered = dot (E3:2178-2184, 2263-2265) | every point is `L.circleMarker` | `MapLayer.markerShape` |
| "☑ Covered ☑ Uncovered" checkboxes that show/hide whole layers (E3:1356-1358, 2205-2217) | no layer visibility control; the layer id is shown in a colour-editor chip | `MapLayer.label`, `toggle`, `visible` |
| One retailer legend beside the map (E3:2271-2276) | one overlay legend block per layer, titled with the raw field name | `Map.legendPlacement` (merge is renderer behaviour) |
| `Tiles © Esri — Esri, DeLorme, NAVTEQ, USGS, NPS` (E3:2117) | fixed OSM attribution string over any tile URL | `Map.baseLayerAttribution` |
| Both maps redraw with the six filters (E3:1914-1924) | catalog text: "page and overlay filters do not narrow the map" (`map.py:49`) | `MapLayer.aggregate` + prose |
| Two static SVG maps: Canada left, US Albers with Alaska/Hawaii insets, white background (E3:1338-1350) | one Leaflet map in Web Mercator on a grey background | `Map.framing` |
| Covered % as `10%` (E3:1798 `fmtPercent0`) | ratio measures render with two decimals (`9.85%`) | measure `decimals` |
| Region table sorted by total, no total row (E3:1756-1758) | grouped tables sort groups by label and always add "Grand Total" | `groupSort`, `totalRow`, `totalLabel` |
| Donut: navy Covered / grey Uncovered, `1,047 (10%)` outside each slice, legend at the right (E3:1600-1660) | theme palette (navy / teal), category name as label, legend below | Chart `categoryColors`, `pointLabels: "value-pct"`, `legendPosition` |

### Goals
- **G1 (Map styling).** `MapLayer` gains `label`, `categoryColors`, `intensityField`, `markerShape`, `toggle`, `visible`; `Map`
  gains `legendPlacement`, `baseLayerAttribution`, `framing`.
- **G2 (filterable maps).** `MapLayer.aggregate` lets a region layer carry row-grain data that the renderer narrows with the
  page filters and then aggregates per region; the guide sentence "page and overlay filters do not narrow the map" is replaced by
  the rule in D6.
- **G3 (tables, donut).** DataTable measures gain `decimals`; grouped DataTable gains `groupSort`, `totalRow`,
  `totalLabel`; Chart gains `categoryColors`, `pointLabels: "value-pct"`, `legendPosition`.
- **G4 (gates).** Two new phase gates, both **closed** at merge: `map-parity` (G1+G2) and `report-parity` (G3). While closed,
  `offered_schema` strips the props, conformance drops them as `UNKNOWN_PROP`, the guide segments are hidden and the exported
  artifact is byte-identical.
- **G5 (conformance).** With a gate closed its props are dropped as `UNKNOWN_PROP`; with it open, every invalid value is
  dropped with one `INVALID_PROP_VALUE` finding (`action: "dropped"`, the FEAT-977 D7 pattern). A malformed entry inside
  `categoryColors` or `aggregate.measures` drops the whole prop. Conformance runs on the wire component before the Pydantic
  model, the boundary FEAT-982 uses for the region props.

### Non-Goals (explicitly out of scope)
- Rendering anything: navigator-svelte FEAT-1099. Authoring policy (who may set colours): RB FEAT-44.
- Re-querying a layer's source on a filter change (rejected in D6: baked reports cannot re-query).
- Deferred: marker shapes beyond `dot` and `flag` (pin, square, icon URL) — when a dashboard in the audit needs one.
- Deferred: `intensityField` on point layers — no audited dashboard shades markers by a ratio.
- Deferred: diverging/quantile scales, custom intensity amounts — the original's 0.82 / 0.28 are the only ones in the audit.
- Deferred: a pixel `height` prop on Map — the renderer maps the grid height (FEAT-1099 D1); revisit if a non-grid host needs it.
- Deferred: FilterBar option counts weighted by a column (`{"sum": col}`). The original shows no counts and the
  existing `counts: false` + `multiple: false` already render its single-choice selects (applied to the P3 port, RB
  1c06415).
- Deferred: `framing` values other than `us-ca-insets` (e.g. `us-insets` alone, Mexico).

---

## Governing Decisions

decision audit not configured in this repository

---

## 2. Architectural Design

### Overview
All new props are optional and inert when unset, so an artifact that does not use them renders exactly as today.

**D1 — `label`, `toggle`, `visible` (MapLayer).** `label` is the display name of a layer (legend block heading, layer
control); default = `layer`. `toggle: true` puts the layer in the map's layer control (a checkbox with the layer's swatch and
marker shape); `visible: false` starts it hidden. `visible` without `toggle: true` is dropped (a layer nobody can show).

**D2 — `categoryColors` (MapLayer, Chart).** `{value: "#rrggbb"}`, at most 64 entries, values are 6-digit hex (the
`THEME_COLOR_PATTERN` shape). Keys are compared with the renderer's category key (`String(v)`, blank → `(blank)`).
A value without an entry keeps the palette colour. On MapLayer it needs `colorField`; on Chart it applies to category-coloured
marks (donut/pie slices, `colorBy: "category"` bars). Without `colorField` (Map) it is dropped with a finding.

**D3 — `intensityField` (MapLayer, region layers).** A numeric column in `[0, 1]` (values outside are clamped by the renderer;
non-numeric → the hue's light end). Requires `regions` **and** `colorField`; with `valueField` set it is dropped (sequential fill
already owns the lightness). Renderer formula (normative, mirrors E3:2412-2423): `fill = mix(lighten(hue, 0.82), darken(hue,
0.28), t)`, `t = clamp(value, 0, 1)`, in sRGB per 8-bit channel, where `lighten(c,a) = c + (255-c)·a`, `darken(c,a) = c·(1-a)`,
`mix(x,y,t) = x + (y-x)·t`, each result rounded to the nearest integer. The legend shows the hue swatches plus the line "Lighter = lower <intensity title>, darker = higher".
This **adds** an encoding and does not change FEAT-982 D1 (`valueField` + `colorField` → `valueField` wins).

**D4 — `markerShape` (MapLayer, point layers).** `Literal["dot", "flag"]`, default `dot`. `flag` = a pennant in the layer's
encoded colour on a grey staff, anchored at the staff foot (E3:2178-2184). Dropped on a region layer.

**D5 — `legendPlacement`, `baseLayerAttribution`, `framing` (Map).**
- `legendPlacement: "overlay" | "side"` (default `overlay`): `side` = a column at the left of the map (E3:1345).
  Normative for both placements: layers sharing a `colorField` contribute **one** legend block with one entry per category
  (alphabetical), coloured by the shared assignment (FEAT-1099 R3); a hidden layer's categories leave the block unless
  another visible layer has them. Layout details are the renderer's (FEAT-1099 R7).
- `baseLayerAttribution`: plain text (≤ 200 chars, no HTML) shown in the attribution control with `baseLayer`. Dropped
  without `baseLayer`.
- `framing: "geo" | "us-ca-insets"` (default `geo`): `us-ca-insets` is valid only when **every** layer is a region layer and
  there is no `baseLayer`: a static picture on a transparent background (the card's surface, white in the original), no tiles, no zoom/pan,
  Canada drawn left of the US, the US in Albers USA with Alaska and Hawaii as insets, using the same region geometry as
  `map-regions` (US territories other than DC are not drawn). Projection parameters are the renderer's (FEAT-1099 R9). Otherwise dropped with a finding.

**D6 — Filters narrow maps; `aggregate` (MapLayer).** New normative rule (replaces "page and overlay filters do not narrow the
map"): *a page FilterBar narrows a Map only when it names the Map in its `targets`; it then narrows each layer whose rows
carry the filter's column (column absent → that layer untouched), as for a DataTable*. Opt-in through `targets` keeps
every existing report unchanged (an untargeted FilterBar never narrows a map). Overlay filters follow the same rule. A point layer is narrowed row by row. A region layer whose rows
are already one per region cannot be re-derived, so it gains `aggregate`:

```json
"aggregate": {
  "hue":      {"field": "hue_region", "weight": "stores"},
  "measures": {
    "stores":        {"aggregate": "sum", "field": "stores"},
    "tied_pct":      {"aggregate": "ratio", "numerator": "tied_covered", "denominator": "tied_stores"},
    "managers":      {"aggregate": "countDistinct", "field": "manager_key"},
    "trainers":      {"aggregate": "countDistinct", "field": "trainer_key"}
  }
}
```
Semantics: after filtering, rows are grouped by `regionField`; each group yields one feature whose properties are
`regionField` (the code), `regionName` (the region asset's name, e.g. "Texas"), `hue.field` = the category with the largest Σ`hue.weight` (null/blank categories ignored; ties → alphabetical; `weight` omitted →
row count; no category left → null), and one
property per measure (`sum`, `ratio` = Σnum/Σden with 0 → null, `countDistinct` ignoring null/blank). `colorField`,
`intensityField`, `valueField`, `labelField` and every `{name}` of `tooltipTemplate` then address the **aggregated**
properties only (`regionField`, `regionName`, `hue.field`, measure names); conformance checks them against that set, not
against the row columns, whenever `aggregate` is set. Requires `regions`. A measure named `regionField`, `regionName` or
`hue.field` is dropped. Numbers: `sum`/`weight` read finite numbers (numeric strings parsed), anything else counts 0;
`ratio` with Σdenominator = 0 is null; null measures render as the no-data fill and an empty tooltip value. Filtering is
re-evaluated on every change and the hue is recomputed from the filtered rows (the original recomputes it too). A region
with no surviving rows yields no feature and is drawn with the no-data fill, as a region absent from the data is today. Without `aggregate`, a region layer is narrowed row by row
like a point layer (one row per region → regions simply drop out).
Worked input (P3, RB slug `rb_port_64219146_reg_rows`, 1,177 rows): one row per (retailer, region, state_code, market,
coverage, coverage_type, store_type, hue_region, manager_key, trainer_key) with `stores`, `tied_stores`, `tied_covered`; the six
filter columns carry the same names and values as the tables' source, so every page filter applies.
Verified on real data (RB slug `rb_port_64219146_reg_rows`, 1,177 rows): these rules re-aggregate to the original's
per-state values for all 63 states/provinces. Why the renderer and not a re-query: published reports are baked (no server at view time); every other widget already filters
client-side (`SurfaceFilters.apply`, the linked lane's `filterRows`); grouped-table ratios are already client-side (FEAT-977 D3).

**D7 — `tooltipTemplate` format specs.** The template keeps `str.format_map` syntax; the contract now names the specs the
renderer must honour: `{f:,}` thousands, `{f:.0%}`/`{f:.1%}` percent of a ratio, `{f:.0f}`/`{f:.2f}` fixed. Python's own
`str.format_map` already accepts them, so conformance does not change. A missing/null value renders empty; an
unsupported spec renders the raw value; output is text (escaped), never HTML.

**D8 — DataTable (`report-parity`).** Measure items gain `decimals` (int 0-4; display only; `ratio` and `avg` measures, a ratio shown as a
percentage; unset = today's formatting; rounding half away from zero as `Intl.NumberFormat`).
Grouped tables gain `groupSort: {"by": "<measure field>" | "label", "dir": "asc" | "desc"}` (default `{"by": "label", "dir": "asc"}` = today; `dir`
omitted → `asc`; ties → label asc; nulls last; top-level groups only; a user's header sort overrides it),
`totalRow: bool` (default true = today; the grand-total row only) and `totalLabel: str` (≤ 40 chars; default the renderer's "Grand Total").
`groupSort.by` must name a measure `field` or `label`, else dropped.

**D9 — Chart (`report-parity`).** `pointLabels` enum gains `"value-pct"`: on donut/pie slices, a label **outside** each slice
with a leader line, text `{value:,} ({pct:.0%})` where pct = value / Σ values of the visible slices (`1,047 (10%)`); other
chart types: as `true`. The P3 colours are `{"Covered": "#1F3864", "Uncovered": "#B0BEC5"}` (the original's bases). `legendPosition: "bottom" | "right"` (default bottom = today). `categoryColors` per D2.

**D11 — Gates.** `map-parity` requires `map-regions` to be open and hides D1-D6 props (`MAP_PARITY_PROPS` on MapLayer and Map); `report-parity` hides D8-D9.
Each gate's guide sentence is a `⟦gate|…⟧` segment resolved by `render_instructions`. `GUIDE_MAX_CHARS` is never raised
(FEAT-982 G4): segments are written to fit, trimming wording elsewhere if needed at gate-opening time. A gate opens only after FEAT-1099's acceptance (§5 there) passes with the P3 port. RB detects each gate
from a schema marker (`intensityField` on MapLayer; `groupSort` on DataTable), the `system_a._artifact_features` pattern.

### Component Diagram
```
models/outputs.py (MapLayer, StructuredMapConfig, StructuredChartConfig)   catalog/parrot/datatable.py, chart.py
            │                                                                            │
            └──► catalog/parrot/_interactions.py  (MAP_PARITY / REPORT_PARITY gates, offered_schema strip)
                            │
                            ├──► catalog/_conformance_map.py (D1-D6 checks)   catalog/_conformance.py (D8-D9 checks)
                            ├──► catalog/parrot/map.py (guide segments, _layer_summary_text)
                            └──► catalog/export.py  ──► parrot_catalog.json (+version.lock)  ──► RB vendor (FEAT-44)
                                                                                   └──► svelte renderer (FEAT-1099)
```

### Integration Points
| Existing Component | Integration Type | Notes |
|---|---|---|
| `MapLayer` (`models/outputs.py:775`) | extends | 7 optional fields (D1-D4, D6) |
| `StructuredMapConfig` (`models/outputs.py:903`) | extends | 3 optional fields (D5) |
| `StructuredChartConfig` (`models/outputs.py:372`) | extends | `categoryColors`, `legendPosition`; `point_labels` enum (`:566`) |
| DataTable schema dict (`catalog/parrot/datatable.py:83-113`) | extends | measure `decimals`; `groupSort`, `totalRow`, `totalLabel` |
| `_check_map_layers` (`catalog/_conformance_map.py:112`) | extends | D1-D6 drops |
| `ENABLED_FEATURES` / gate constants (`catalog/parrot/_interactions.py:42-84`) | extends | two gates, closed |
| Map instructions (`catalog/parrot/map.py:38-49`) | modifies | D6 rule replaces the "do not narrow" clause behind `map-parity` |

### Data Models
```python
# models/outputs.py — additions (aliases are the wire names)
class MapAggregateHue(BaseModel):
    field: str                      # category column of the rows
    weight: Optional[str] = None    # numeric column; None = row count

class MapAggregateMeasure(BaseModel):
    aggregate: Literal["sum", "ratio", "countDistinct"]
    field: Optional[str] = None     # sum / countDistinct
    numerator: Optional[str] = None # ratio
    denominator: Optional[str] = None

class MapLayerAggregate(BaseModel):
    hue: Optional[MapAggregateHue] = None
    measures: Dict[str, MapAggregateMeasure] = Field(default_factory=dict)
```

### New Public Interfaces
Props, plus the three Pydantic models above (`MapAggregateHue`, `MapAggregateMeasure`, `MapLayerAggregate`) in
`parrot.models.outputs`, and the conformance helpers in §3.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: MapLayer / Map / Chart model fields | R2 | `MapLayer` field pattern with aliases — verified: `models/outputs.py:829-861`; `StructuredMapConfig.base_layer` — `:952` | G1, G2, G3 | 10 `Field`s + 3 small models | ~90 |
| M2: DataTable schema additions | R2 | measure items dict — verified: `catalog/parrot/datatable.py:83-113` | G3 | dict entries | ~30 |
| M3: Gates + `offered_schema` strip | R2 | `MAP_REGIONS` / `MAP_REGION_PROPS` strip — verified: `_interactions.py:82-84`, `offered_schema` `:443` | G4 | 2 gate constants, 2 strip branches | ~40 |
| M4: Conformance | R2 | `_drop`, `_map_field_problem`, `_check_regions_open` — verified: `_conformance_map.py:23-112` | G5 | 6 checks (D1-D6), 2 checks (D8-D9) | ~140 |
| M5: Guide segments + layer summary | R2 | `⟦map-regions|…⟧` segment — verified: `map.py:40`; `_layer_summary_text` `:53` | G2, G4 | 2 gated segments, summary terms | ~25 |
| M6: Gate-opening task (one per gate) | R6 | `ENABLED_FEATURES` — `_interactions.py:42`; `export.py:355-382` | G4 | set entry + version bump + export | ~5 |

Totals: 6 modules — reuse 5 · single change 1 · new 0 · deferred 5 · est. new LOC ~330

#### Delegation-eligible modules
| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | field names, aliases, types and defaults in D1-D9 | — |
| M2 | yes | D8 shapes | — |
| M3 | yes | FEAT-982 gate pattern | — |
| M4 | yes | one finding per drop, `action: "dropped"` | — |
| M5 | no | — | guide wording vs `GUIDE_MAX_CHARS` needs judgement |
| M6 | no | — | blocked-external: opens only after svelte FEAT-1099 ships; version sequencing is Juan's call |

### Module 1: Model fields
- **Path**: `packages/ai-parrot/src/parrot/models/outputs.py`
- **Responsibility**: the wire contract D1-D6, D9.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/models/outputs.py:775 (MapLayer)
  class MapLayer(BaseModel):  # verified: models/outputs.py:775
      label: Optional[str] = Field(default=None, description="Display name of the layer (legend, layer control); default = layer.")
      category_colors: Optional[Dict[str, str]] = Field(default=None, alias="categoryColors",
          description="Fixed #rrggbb per colorField value (≤ 64); others keep the palette.")
      intensity_field: Optional[str] = Field(default=None, alias="intensityField",
          description="Region layers with colorField: numeric 0..1 column lightening/darkening each region's hue.")
      marker_shape: Optional[Literal["dot", "flag"]] = Field(default=None, alias="markerShape",
          description="Point marker shape; renderer default 'dot'.")
      toggle: Optional[bool] = Field(default=None, description="List the layer in the map's layer control (checkbox).")
      visible: Optional[bool] = Field(default=None, description="Initial visibility of a toggle layer; default true.")
      aggregate: Optional["MapLayerAggregate"] = Field(default=None,
          description="Region layers: group the (filtered) rows by regionField into hue + measures.")

  # modifies packages/ai-parrot/src/parrot/models/outputs.py:903 (StructuredMapConfig)
  class StructuredMapConfig(BaseModel):  # verified: models/outputs.py:903
      legend_placement: Optional[Literal["overlay", "side"]] = Field(default=None, alias="legendPlacement")
      base_layer_attribution: Optional[str] = Field(default=None, alias="baseLayerAttribution", max_length=200)
      framing: Optional[Literal["geo", "us-ca-insets"]] = Field(default=None)

  # modifies packages/ai-parrot/src/parrot/models/outputs.py:372 (StructuredChartConfig)
  class StructuredChartConfig(BaseModel):  # verified: models/outputs.py:372; point_labels at :566
      point_labels: Optional[Union[bool, Literal["last", "value-pct"]]]  # enum widened (D9)
      category_colors: Optional[Dict[str, str]] = Field(default=None, alias="categoryColors")
      legend_position: Optional[Literal["bottom", "right"]] = Field(default=None, alias="legendPosition")
  ```

### Module 2: DataTable schema
- **Path**: `catalog/parrot/datatable.py`
- **Responsibility**: D8.
- **Interface Skeleton**:
  ```python
  # modifies catalog/parrot/datatable.py:91 (measure item properties)
  "decimals": {"type": "integer", "minimum": 0, "maximum": 4, "description": "Display decimals (ratio/avg)."}
  # grouped-variant properties (next to "measures"):
  "groupSort": {"type": "object", "additionalProperties": False, "required": ["by"],
                "properties": {"by": {"type": "string"}, "dir": {"enum": ["asc", "desc"]}}},
  "totalRow": {"type": "boolean"}, "totalLabel": {"type": "string", "maxLength": 40}
  ```

### Module 3: Gates
- **Path**: `catalog/parrot/_interactions.py`
- **Interface Skeleton**:
  ```python
  #: FEAT-985: Map styling, layer control, filterable regions (closed until navigator-svelte FEAT-1099 renders them).
  MAP_PARITY: Final[str] = "map-parity"
  MAP_PARITY_LAYER_PROPS: Final[tuple[str, ...]] = ("label", "categoryColors", "intensityField", "markerShape",
                                                     "toggle", "visible", "aggregate")
  MAP_PARITY_MAP_PROPS: Final[tuple[str, ...]] = ("legendPlacement", "baseLayerAttribution", "framing")
  #: FEAT-985: DataTable/Chart parity props (closed until navigator-svelte FEAT-1099 renders them).
  REPORT_PARITY: Final[str] = "report-parity"
  ```
  `offered_schema` (`:443`) strips them while closed, as it strips `MAP_REGION_PROPS`; `"value-pct"` is removed from the
  `pointLabels` enum while `report-parity` is closed.

### Module 4: Conformance
- **Path**: `catalog/_conformance_map.py` (Map), `catalog/_conformance.py` (DataTable/Chart, one helper each)
- **Interface Skeleton**:
  ```python
  # catalog/_conformance_map.py — called from _check_map_layers (verified :112) when map-parity is open
  def _check_parity_layer(comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any],
                          findings: list[Any]) -> None:
      """Drop, with one finding each: categoryColors without colorField / non-hex / > 64 entries; intensityField without
      regions+colorField, with valueField, or naming a non-numeric column; markerShape on a region layer; visible without
      toggle; aggregate without regions, or whose hue/measure fields name no column (ratio needs both sides)."""

  def _check_parity_map(comp: dict[str, Any], findings: list[Any]) -> None:
      """Drop baseLayerAttribution without baseLayer; framing 'us-ca-insets' unless every layer has regions and no baseLayer."""
  ```
  `aggregate` changes which names the layer exposes: `colorField`/`intensityField`/`labelField` are checked against
  `{regionField, hue.field} ∪ measures` instead of `columns` when `aggregate` is set.

### Module 5: Guide
- **Path**: `catalog/parrot/map.py`, `catalog/parrot/datatable.py`, `catalog/parrot/chart.py`
- Two segments: `⟦map-parity|…⟧` (styling props + the D6 filter rule; the closed form keeps today's "do not narrow" clause via
  `⟦*+!map-parity|…⟧`, the pattern at `map.py:47`) and `⟦report-parity|…⟧`. `_layer_summary_text` adds `label` and
  `aggregate=<n> measures` so the static degradation still describes the layer.

### Module 6: Gate opening (blocked-external, one task per gate)
- Adds the gate to `ENABLED_FEATURES`, bumps `PARROT_CATALOG_VERSION`, exports, writes the `MapLayer` docstring Attributes
  for the new fields (exported verbatim as `$defs.MapLayer.description`, FEAT-982 D7).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_map_parity_closed_strips_props` | M3 | closed gate: `offered_schema("Map")` has none of the 10 props; artifact byte-identical |
| `test_map_parity_closed_drops_unknown` | M3/M4 | closed: each prop dropped as `UNKNOWN_PROP` |
| `test_category_colors_needs_color_field` | M4 | dropped with one finding |
| `test_category_colors_hex_and_cap` | M4 | non-hex value / 65 entries → dropped |
| `test_intensity_requires_regions_and_color_field` | M4 | point layer, missing colorField, valueField present → dropped |
| `test_intensity_non_numeric_dropped` | M4 | string column → dropped |
| `test_marker_shape_on_region_dropped` | M4 | |
| `test_visible_without_toggle_dropped` | M4 | |
| `test_aggregate_fields_checked` | M4 | hue/measure naming no column; ratio missing a side → dropped |
| `test_aggregate_exposes_measure_names` | M4 | `colorField: region`, `intensityField: tied_pct` valid against aggregated names |
| `test_framing_insets_needs_region_only` | M4 | a point layer or a baseLayer → `framing` dropped |
| `test_attribution_needs_base_layer` | M4 | |
| `test_group_sort_by_unknown_dropped` | M4 | D8 |
| `test_point_labels_value_pct_gated` | M3 | enum value present only with `report-parity` open |

### Integration Tests
| Test | Description |
|---|---|
| `test_release_artifact_matches_enabled_features` (existing) | stays green with both gates closed, without regenerating the artifact |
| `test_coverage_parity_example_open` | fixture-only gated example "Coverage map" (two toggle point layers with flag/dot + one aggregated region layer) validates with the gates opened in-test |

### Validation Contract
tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py
markers: none

---

## 5. Acceptance Criteria

- [ ] With both gates closed the exported artifact is byte-identical to `origin/dev` (`export.py --check`).
- [ ] Every prop of D1-D9 is offered, validated and documented when its gate is opened in-test.
- [ ] With the gates open, every drop in §4 emits exactly one `INVALID_PROP_VALUE` finding with `action: "dropped"`;
  with them closed, each prop is one `UNKNOWN_PROP`.
- [ ] `aggregate` makes `{regionField, regionName, hue.field} ∪ measures` the names `colorField`/`intensityField`/
  `valueField`/`labelField`/`tooltipTemplate` resolve against.
- [ ] A Map not named in a FilterBar's `targets` is never narrowed (guide text and FEAT-1099 R10).
- [ ] The Map guide states the D6 filter rule only when `map-parity` is open; closed, today's sentence is unchanged.
- [ ] `GUIDE_MAX_CHARS` is not raised.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.models.outputs import MapLayer, StructuredMapConfig, StructuredChartConfig  # verified: models/outputs.py:775,903,372
from parrot.outputs.a2ui.catalog._conformance_map import _check_map_layers  # verified: _conformance_map.py:112
from parrot.outputs.a2ui.catalog.parrot._interactions import ENABLED_FEATURES, MAP_REGIONS, MAP_REGION_PROPS, offered_schema  # verified: _interactions.py:42,82,84,443
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/models/outputs.py
class MapLayer(BaseModel):                       # line 775
    marker_color: Optional[str]                  # line 829 (alias markerColor)
    size_field: Optional[str]                    # line 837
    color_field: Optional[str]                   # line 840
    regions: Optional[Literal["us-states", "ca-provinces"]]  # line 845
    region_field: Optional[str]                  # line 848
    value_field: Optional[str]                   # line 855
    color_scale: Optional[Literal["blues", "heat"]]  # line 858
class StructuredMapConfig(BaseModel):            # line 903
    layers: List[MapLayer]                       # line 929
    base_layer: Optional[str]                    # line 952 (alias baseLayer)
    title: Optional[str]                         # line 957
class StructuredChartConfig(BaseModel):          # line 372
    point_labels: Optional[Union[bool, Literal["last"]]]  # line 566
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py
def _map_field_problem(key: str, value: Any, types: dict[str, Any]) -> str | None:  # line 23
def _check_regions_open(...)                     # line 76; valueField wins over colorField at :92-93
def _check_map_layers(comp: dict[str, Any], findings: list[Any]) -> None:  # line 112
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| gate strip | `offered_schema` | branch per gate | `_interactions.py:443` |
| `_check_parity_layer` | `_check_map_layers` | call per layer | `_conformance_map.py:112` |
| guide segments | `render_instructions` | `⟦gate|…⟧` | `map.py:40,47-49` |

### Does NOT Exist (Anti-Hallucination)
- ~~`MapLayer.label` / `category_colors` / `intensity_field` / `marker_shape` / `toggle` / `visible` / `aggregate`~~ — added here.
- ~~`StructuredMapConfig.legend_placement` / `base_layer_attribution` / `framing` / `height`~~ — `height` is not added at all.
- ~~a `Chart.palette` override per report~~ — `palette` exists in the catalog but RB refuses it as a theme prop (RB FEAT-44 D2).
- ~~any server-side re-query of Map layers on a filter change~~ — rejected (D6).

### Edit Sites (Blueprint Anchors)
Verified against: fd98012dfd

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `class MapLayer(BaseModel):` | `outputs.py:775` | 1 |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `class StructuredMapConfig(BaseModel):` | `outputs.py:903` | 1 |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `point_labels: Optional[Union[bool, Literal["last"]]] = Field(` | `outputs.py:566` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | `"aggregate": {"enum": ["sum", "count", "avg", "min", "max", "ratio"]},` | `datatable.py:91` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `MAP_REGIONS: Final[str] = "map-regions"` | `_interactions.py:82` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance_map.py` | MODIFY | `def _check_map_layers(comp: dict[str, Any], findings: list[Any]) -> None:` | `_conformance_map.py:112` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py` | MODIFY | `` "`blankClick` ({}) to open or close an overlay; page and overlay filters do not narrow the map. ⟧Display-only." `` | `map.py:49` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py` | MODIFY | (DataTable/Chart helpers; anchor fixed at task time) | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | (`pointLabels` enum, `categoryColors`, `legendPosition`; anchor fixed at task time) | — | — |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | — | — | — |
| gate task: `catalog/base.py` (`PARROT_CATALOG_VERSION`), exported artifact + `version.lock` | MODIFY | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- FEAT-982: props behind a closed gate, byte-identical artifact until the gate task; docstring Attributes written in the gate task.
- FEAT-977 D7: conformance drops what cannot be drawn, one finding per drop.

### Known Risks / Gotchas
- **`aggregate` changes name resolution.** A tooltip/colour field that only exists after aggregation must not be flagged as
  unknown — M4 resolves against aggregated names (AC 4).
- **Hex only.** Named CSS colours are accepted by `markerColor` today (`structured-map-colors.ts` `CANONICAL_COLORS`);
  `categoryColors` is hex-only so RB's theme-colour pattern can validate it.
- **Guide budget.** Two new segments; wording is trimmed, never the cap raised.

### External Dependencies
None.

---

## 8. Open Questions

- [ ] Should `categoryColors` also exist at Map level (shared by every layer with the same `colorField`) instead of per layer?
  Per layer is enough for P3 (the renderer shares colours across layers, FEAT-1099 D3). — *Owner: Juan*
- [ ] `framing: "us-ca-insets"` — ship with `map-parity` or behind its own gate (it is the largest renderer item)? — *Owner: Juan*

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; the input is the 2026-12-07 fidelity pass). An adversarial
> review of this spec's text was run with `codex exec --sandbox read-only`; its findings and dispositions are in the RB
> worktree's `cov-src/REPORT-2.md` and folded into rev 0.2 (table below).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | No reproducible parity baseline (gap) | CONFIRM | captures + viewport named; visual acceptance lives in FEAT-1099/FEAT-44 | §1 |
| 2 | Aggregation input may lack filter columns (gap) | CONFIRM | worked input with the six filter columns | D6 |
| 3 | Aggregated name resolution incomplete (gap) | CONFIRM | valueField, tooltip names, regionName; checked against aggregated set | D6, §5 |
| 4 | Insets framing too loose (ambiguity) | CONFIRM in part | background/geometry/territories normative; projection parameters stay with the renderer (FEAT-1099 R9, Q3 there) — contract-level parameters would over-constrain | D5 |
| 5 | Shared legend has no contract (gap) | CONFIRM | merge rule normative | D5 |
| 6 | Donut label placement/format (gap) | CONFIRM | outside + leader line, pct over visible slices, exact colours | D9 |
| 7 | Aggregation numeric/collision cases (gap) | CONFIRM | numeric parsing, zero denominator, name collisions dropped | D6 |
| 8 | Filtered regions not tied to the original (ambiguity) | CONFIRM | no-data fill; hue recomputed after filtering | D6 |
| 9 | Filtering changes existing behaviour (contradiction) | CONFIRM | maps narrow only when a FilterBar targets them | D6 |
| 10 | Gate dependencies/readiness (gap) | CONFIRM | requires map-regions; opens after FEAT-1099 §5 passes; framing question stays open | D11 |
| 11 | UNKNOWN_PROP vs INVALID_PROP_VALUE boundary (contradiction) | CONFIRM | closed/open split; whole-prop drop; FEAT-982 boundary | G5, §5 |
| 12 | Colour stability/rounding (ambiguity) | CONFIRM in part | colour maths and rounding defined; stability is FEAT-1099 R3 + Juan's Q1 | D3 |
| 13 | Table sort/decimals details (ambiguity) | CONFIRM | percent dropped; defaults, ties, nulls, scope | D8 |
| 14 | Tooltip formatting/gating (contradiction) | CONFIRM | gate covers D1-D6; null/unsupported/escaping rules | D7, D11 |
| 15 | Layer control/flag visuals (gap) | CONFIRM in part | `toggle: true` clarified; dimensions/order are renderer (FEAT-1099 R5/R6) | D1 |
| 16 | Edit sites omit files (contradiction) | CONFIRM | _conformance.py, chart.py, wiki, gate files; models listed as public | §2, §6 |

Summary: rev 0.2.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-system-a-and-interactions.md` — update: Map styling props, the filter rule (D6), table/donut props.
- **API modules**: `parrot.models.outputs`, `parrot.outputs.a2ui.catalog._conformance_map`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-07 | Claude | Initial draft from the P3 second fidelity pass |
| 0.2 | 2026-12-07 | Claude | codex review folded (see §9): maps narrow only when targeted; aggregate names incl. `regionName`/`valueField`/tooltip; numeric and empty-region rules; legend merge; insets background; colour maths; table/donut details; gate/finding boundary; edit sites |
