---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, map, datatable, phase-gate, legacy-dashboards]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.models.outputs, parrot.outputs.a2ui.catalog.parrot.map, parrot.outputs.a2ui.catalog.parrot.datatable, parrot.outputs.a2ui.catalog.parrot.chart, parrot.outputs.a2ui.catalog._conformance_map, parrot.outputs.a2ui.catalog.parrot._interactions]
---

# Feature Specification: A2UI catalog — coverage- and dashboard-parity contract (map styling, layer control, filterable regions, table/donut props; P6 KPI/chart/pivot/map/Narrative props)

**Feature ID**: FEAT-985 (label `a2ui-coverage-parity-catalog`)
**Date**: 2026-12-07
**Author**: Claude (for the maintainers; from the second fidelity pass of the P3 "the client Dashboard — Coverage" port)
**Status**: draft
**Target version**: one `parrot-catalog` minor opens the three gates of this spec together: **1.9.0** (1.8.0 on `origin/dev`; the next free minor if another gate opens first) — D19.
**Counterparts** (one contract, defined HERE, consumed there):
- navigator-svelte **FEAT-1099** `sdd/specs/a2ui-coverage-parity-renderer.spec.md` — renders every prop below.
- navigator-report-builder **FEAT-44** `sdd/specs/coverage-parity-authoring.spec.md` — authoring, linter, colour policy, the P3 port.
- navigator-svelte **FEAT-1098** `sdd/specs/a2ui-dashboard-parity.spec.md` and navigator-report-builder **FEAT-43**
  `sdd/specs/rb-dashboard-parity.spec.md` (P6 HR Metrics) — render / author D12-D18 (rev 0.4).

**Colour policy (binding, rev 0.3):** the maintainers' colour decision of 2026-12-07 (`navigator-report-builder/.parrot/cov-src/
DECISION-COLORES.md`, mock option "A"): colours *make sense* and follow the **tenant theme**; the legacy exact colours are
not a target. A report names colour **roles**, never hex; the theme paints them (D2). The P6 parity specs (svelte
FEAT-1098 `a2ui-dashboard-parity`, RB FEAT-43 `rb-dashboard-parity`) use the same model — see "Relation to the P6
parity specs" after D11.

Order (the FEAT-982/FEAT-1091 pattern, `_interactions.py:36-55`): (1) this feature adds the props behind two **closed** gates, so
the exported artifact stays byte-identical; (2) svelte FEAT-1099 ships the renderer against props set in its own tests; (3) one
gate task here opens each gate, bumps the minor, exports and RB re-vendors (FEAT-44 M1).

---

## 1. Motivation & Business Requirements

### Problem Statement
The P3 port of the legacy "the client Dashboard — Coverage" was rendered in the A2UI report harness on 2026-12-07 next to the original
(`client.html`, Leaflet + Chart.js + inline SVG). Data parity is exact (10,634 stores, 63 regions); the look and the behaviour are
not. Reference captures (1440×1000, light theme): `navigator-report-builder/.parrot/cov-src/shots/orig-default.png`,
`orig-filter-retailer.png` (Retailer = Best Buy), `orig-covered-only.png`, `orig-filters-open.png`; the port's `port-v2-*.png`.
Visual parity is accepted on the renderer side (FEAT-1099 §5) and the authoring side (RB FEAT-44 §5); this spec's
acceptance is the contract. The gaps that no authoring can close come from props the catalog does not have:

| Original (client.html) | Today's `Map` / `DataTable` / `Chart` | Missing prop |
|---|---|---|
| State fill = region hue **×** covered-% intensity: `mixHexColors(lighten(base,.82), darken(base,.28), ratio)` (E3:2412-2423) | a region layer takes `colorField` **or** `valueField`; both set → `valueField` wins (FEAT-982 D1, `_conformance_map.py:92-93`) | `MapLayer.intensityField` |
| A stable colour per region and per retailer (the original hard-codes them: `REGION_COLORS`, E3:2030-2037; 12 colours over 18 retailers, E3:2097-2107) | first-seen palette per layer; two layers with the same `colorField` give one value two colours; colours are not the tenant's | colour roles (D2): `categoryOrder`, `neutralValues` on `MapLayer` |
| Covered stores = flag, uncovered = dot (E3:2178-2184, 2263-2265) | every point is `L.circleMarker` | `MapLayer.markerShape` |
| "☑ Covered ☑ Uncovered" checkboxes that show/hide whole layers (E3:1356-1358, 2205-2217) | no layer visibility control; the layer id is shown in a colour-editor chip | `MapLayer.label`, `toggle`, `visible` |
| One retailer legend beside the map (E3:2271-2276) | one overlay legend block per layer, titled with the raw field name | `Map.legendPlacement` (merge is renderer behaviour) |
| `Tiles © Esri — Esri, DeLorme, NAVTEQ, USGS, NPS` (E3:2117) | fixed OSM attribution string over any tile URL | `Map.baseLayerAttribution` |
| Both maps redraw with the six filters (E3:1914-1924) | catalog text: "page and overlay filters do not narrow the map" (`map.py:49`) | `MapLayer.aggregate` + prose |
| Two static SVG maps: Canada left, US Albers with Alaska/Hawaii insets, white background (E3:1338-1350) | one Leaflet map in Web Mercator on a grey background | `Map.framing` |
| Covered % as `10%` (E3:1798 `fmtPercent0`) | ratio measures render with two decimals (`9.85%`) | measure `decimals` |
| Region table sorted by total, no total row (E3:1756-1758) | grouped tables keep today's group order (not by total) and always add "Grand Total" | `groupSort`, `totalRow`, `totalLabel` |
| Donut: main measure (Covered) in a strong colour, the rest (Uncovered) grey, `1,047 (10%)` outside each slice, legend at the right (E3:1600-1660) | theme palette (navy / teal), category name as label, legend below | Chart `categoryOrder` + `neutralValues` (roles, D2), `pointLabels: "value-pct"`, `legendPosition` |

the legacy exact hex values are **not** reproduced (colour decision): the port shows the same *meaning* (main measure in
the tenant `primary`, the rest `neutral`, one stable identity colour per region/retailer) in the tenant's colours. The
difference is an accepted deviation in RB's fidelity sheet (FEAT-44 §5).

### Goals
- **G1 (Map styling).** `MapLayer` gains `label`, `categoryOrder`, `neutralValues`, `intensityField`, `markerShape`, `toggle`,
  `visible`; `Map` gains `legendPlacement`, `baseLayerAttribution`, `framing`.
- **G0 (colour roles).** The contract names the colour roles (`primary`, `neutral`, `categorical`, `intensity`,
  `positive`/`negative`), how a component asks for them, the deterministic value→colour assignment (stable across blocks
  and filters, at most 8 colours + "Others") and the colour maths, so every renderer paints the same report the same way
  for a given tenant theme. No prop added here carries a colour value.
- **G2 (filterable maps).** `MapLayer.aggregate` lets a region layer carry row-grain data that the renderer narrows with the
  page filters and then aggregates per region; the guide sentence "page and overlay filters do not narrow the map" is replaced by
  the rule in D6.
- **G3 (tables, donut).** DataTable measures gain `decimals`; grouped DataTable gains `groupSort`, `totalRow`,
  `totalLabel`; Chart gains `categoryOrder`, `neutralValues`, `pointLabels: "value-pct"`, `legendPosition`.
- **G4 (gates).** Two new phase gates, both **closed** at merge: `map-parity` (G1+G2) and `report-parity` (G3). While closed,
  `offered_schema` strips the props, conformance drops them as `UNKNOWN_PROP`, the guide segments are hidden and the exported
  artifact is byte-identical.
- **G6 (dashboard parity, rev 0.4).** The P6 props D12-D17 (KPICard `sparkline`; Chart `tone`, `legendValues`; pivot
  totals/`totalColumn`/`measures`/`delta`/`rowClick`, `variant: "compare"`; `framing: "us-insets"`, MapLayer `tone`,
  insets clicks, region `labelField`, `splitFields`/`splitDomain`; `Narrative`; `openOverlay` `subtitle`/`size`) behind a
  third closed gate `dashboard-parity` (D18); the three gates open in one minor (D19).
- **G5 (conformance).** With a gate closed its props are dropped as `UNKNOWN_PROP`; with it open, every invalid value is
  dropped with one `INVALID_PROP_VALUE` finding (`action: "dropped"`, the FEAT-977 D7 pattern). A malformed entry inside
  `categoryOrder`, `neutralValues` or `aggregate.measures` drops the whole prop. Conformance runs on the wire component before the Pydantic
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
- Deferred: `framing` values other than `us-ca-insets` and `us-insets` (D15), e.g. Mexico; a `Map.projection` prop.
- Dropped (colour decision 2026-12-07): `categoryColors` (`{value: "#hex"}`) on MapLayer and Chart, which rev 0.2 had
  proposed. No per-value or per-component colour value is added.
- `tone` (the role of a single-series Chart or a single-hue MapLayer) is defined here since rev 0.4 (D13, D15, gate
  `dashboard-parity`) and resolves through D2's roles. P3 needs no `tone`.
- Not here: RB-owned P6 contracts (viewer parameters C1, text templates C2, theme tokens and chrome C8 in FEAT-43) and
  renderer behaviour (FEAT-1098, FEAT-1099).

---

## Governing Decisions

decision audit not configured in this repository

---

## 2. Architectural Design

### Overview
All new props are optional and inert when unset, so the exported artifact and an agent-chat rendering are unchanged.
The one intended rendering change without new props is D2's scope: report surfaces paint by colour role (the maintainers, 2026-12-07).

**D1 — `label`, `toggle`, `visible` (MapLayer).** `label` is the display name of a layer (legend block heading, layer
control); default = `layer`. `toggle: true` puts the layer in the map's layer control (a checkbox with the layer's swatch and
marker shape); `visible: false` starts it hidden. `visible` without `toggle: true` is dropped (a layer nobody can show).

**D2 — Colour roles (MapLayer, Chart; replaces rev 0.2's `categoryColors`).** Normative for every renderer. A report never
carries a colour for a data mark; it asks for a **role** and the report theme paints it.

| Role | Painted by | Used for |
|---|---|---|
| `primary` | the report theme's primary: the tenant brand (`theme_color`) unless the report's **theme** pinned its own (theme configuration via the theme tools, never a component prop) | the main measure (Covered slice, coverage bars, KPI accent); categorical slot 0 |
| `neutral` | the theme's neutral grey (light or dark mode) | "the rest" (Uncovered), no data, blank, the "Others" bucket |
| `categorical` | 8 colours, built as below | identities (regions, retailers, series) |
| `intensity` | a function of a hue and t ∈ [0, 1], from `neutral` toward the hue (D3) | a ratio on top of a hue (covered % per region); a sequential value map (below) |
| `positive` / `negative` | the theme preset's semantic colours; **no tenant attribute feeds them** (only `primary` is tenant-derived), so they are the same for every tenant | deltas, alerts — not used by this feature |

*Categorical palette (normative).* Colours are compared normalised to lower-case `#rrggbb` (8-bit sRGB). Candidates in
order: `primary`; the theme's `palette` token entries in order; the derived slots 1…7 below in order. Walk the candidates,
dropping any colour already taken; the first 8 are `categorical[0..7]`. (So `primary` is always slot 0, a token entry equal
to `primary` or repeated is skipped, and a short token is completed from the derived slots.)
*Derived slots:* with `primary` → HSL (h, s, l), slot i (i = 1…7) = `hsl(h + k_i, clamp(s, 45 %, 62 %), L)`, k = 150°,
45°, 255°, 105°, 300°, 200°, 20°, L = 44 % in light mode and 64 % in dark mode, rounded to 8-bit sRGB (the maintainers' approved
mock). Where the theme tokens live (RB `rb_theme`, the CSS variables) is the theme's business (P6 C8, FEAT-1099 R3);
this contract fixes only the roles and the maths. Until the P6 `palette` token exists, every theme uses the derived slots.

*Scope (who must apply it).* Normative for **report surfaces** (a surface carrying a report theme / rendered by a report
host): there, every category-coloured mark, series and sequential map is painted from these roles **whether or not the
new props are set** — an intended rendering change for existing reports, required by the colour decision. The wire
artifact is unchanged while the gates are closed (D11). Agent-chat surfaces may keep their legacy colours (FEAT-1099 R3).

*How a component asks.* Category-coloured marks — a MapLayer with `colorField`; a Chart's donut/pie slices and
`colorBy: "category"` bars (category = `x`); the series of a multi-series Chart (category = the series key) — take the
`categorical` role; so do the segments of a `variant: "split"` bar and stacked series (category = the segment/series
column) and the bands of a split-fill region (D15: domain `splitDomain`, values = the band labels; a band's size = the sum
of its field over the layer's unfiltered rows). Two optional props
steer it (on MapLayer and Chart):
- `categoryOrder: [string]` (1-64 unique non-empty strings): the authored assignment order.
- `neutralValues: [string]` (1-8 unique non-empty strings): values drawn `neutral` (e.g. "Uncovered", "Unknown").

*Colour domain (report-wide).* All category-coloured marks of one **report** whose category column has the same name form
one domain (both retailer layers by `retailer`, a chart by `retailer` on another page): one value has one colour in every
block of the report (decision §4). Series of a multi-series chart form the domain named by the Chart's **`seriesDomain`** (rev 0.4, optional string,
`report-parity`: the name of the category column the series values come from, e.g. `worker_type`; the series names
are that column's values) — producers that pivot a category column into `y` series (RB's two-field `group_by`) must
set it; without it, fixed `y` fields form the domain `series:<chart id>` whose authored order is the `y` order. A
producer that folds surplus series into one aggregate series (RB caps at 12) lists that series' name in the chart's
`neutralValues`, so it is drawn `neutral` like OTHERS.
*Metadata precedence:* the domain's `categoryOrder` is the one of the first block **that sets `categoryOrder`**, and
independently its `neutralValues` the one of the first block **that sets `neutralValues`**, in canonical order = page order,
then component order in the page definition, then layer index. Metadata comes from the definition (all component props
are known when a surface is created), never from load or mount order; renderers do not merge lists; RB's design
lint flags disagreeing lists across the report as errors (FEAT-44 D2). *Report-wide metadata (rev 0.4):* a surface
shows one page, so the host may supply the report's domain table — RB emits
`metadata.extensions.rb_colour_domains: {<domain>: {categoryOrder?, neutralValues?, pages: [page id]}}` built from
the whole definition (RB FEAT-43 C8) — and when present it **wins** over the surface's own component tree.
*Cross-page domains:* a domain whose `pages` lists more than one page assigns only its authored values (and
`neutralValues`); every unlisted value is in OTHERS on every page, so no per-page size ranking can give it two colours.

*Assignment (deterministic).* Identity key of a value = `String(v)`, with two **reserved internal keys** that no data
value can equal: BLANK (`null`, `undefined`, `""`; label "(blank)") and OTHERS (label "Others"). A literal data value
"Others" or "(blank)" is an ordinary value.
1. Each value of the authored `categoryOrder` at index i **reserves slot i**, whether or not it is present in any loaded
   rows (so its colour survives subsets, refreshes and parameters). Indices ≥ 8 are in OTHERS.
2. Every other non-neutral value is ranked by **descending size on the unfiltered rows**, ties by Unicode code-point order
   of the key (no locale), and fills the free slots below 8 in that order; the rest is in OTHERS.
3. `neutralValues` (also when listed in `categoryOrder`, whose slot then stays unused) and BLANK are drawn `neutral`.
   OTHERS is drawn `neutral`.
*Size* of a value = Σ over the domain's blocks on the surface of: a point layer or a region layer without `aggregate` →
its rows with that value; a region layer with `aggregate` → Σ `hue.weight` over its rows (rows when no `hue` or no
`weight`); a Chart → its first `y` measure (series domain: Σ of that series); each contribution is a finite number ≥ 0,
anything else (null, negative, NaN, text) counts 0. Repeated views of one source count once per block (deterministic;
units may mix — author `categoryOrder` when they do, RB warns). Size ranking is computed per surface (a surface cannot
see another page's rows): **report-wide stability is guaranteed for authored values**; RB therefore requires
`categoryOrder` on every domain used on more than one page (a design-lint error, FEAT-44 D2), and unlisted values of
such a domain are OTHERS (above).
- *Why authored first, size second:* an authored list is known before any rows load, is identical in every block (also a
  block that sees only a subset of the values) and does not move when the data refreshes or server-side parameters re-run
  the sources (P6 D1); descending size keeps reports without a list deterministic and gives the largest identities
  their own colour. Alphabetical order was rejected: it gives colours to whoever sorts first, not to who matters.
- *Stability:* the assignment is computed **without** page/overlay filters (D6), legend toggles or layer toggles; narrowing
  never reassigns a colour (the original reassigns over the filtered set — an accepted deviation). A data refresh may move
  size-ranked values; authored ones never move. Stability is about the *value→colour* map: a region whose dominant
  `hue.field` value changes under a filter (D6 recomputes it) is drawn in the colour of its new value.

*Overflow and legend (normative).*
| Mark | Values in OTHERS / neutral | Tooltip | Legend / interactions |
|---|---|---|---|
| map point, region | each mark kept, drawn `neutral` | its real value | one "Others" row; toggling it hides all OTHERS marks |
| bar (`colorBy: "category"`), line/bar series | each bar/series kept, drawn `neutral` | real value / series name | one "Others" row toggles them all; clicks unchanged |
| pie/donut slice | OTHERS slices **merged** into one slice "Others" (sum of values) | "Others: n (p%) · k values" | one row; the merged slice emits no `pointClick`; `neutralValues` slices stay separate |
Legend membership: the values **present in the visible (filtered) data**, in assignment order — coloured slots, then
`neutralValues` in authored order, then "(blank)", then "Others" — absent values are not listed; slots never change.

*Sequential value maps* (`valueField`, existing): on report surfaces the fill is the `intensity` role on the `primary`
hue, t = the position today's `colorScale` scale computes (0…1), no value → `neutral`; `colorScale` (`blues`/`heat`) keeps
its meaning only off report surfaces. Single-series marks and layers without `colorField` take `categorical[i]` by
series/layer index (a single series → `primary`); `tone` (D13, D15) names another role. `markerColor` (existing, free colour)
stays in the catalog for agent chat; RB refuses it in report definitions (FEAT-44 D2).

Conformance (gate open): `categoryOrder`/`neutralValues` that are not lists of unique non-empty strings, exceed the
caps, or sit on a MapLayer without `colorField` or `splitFields` (on a split layer they steer the `splitDomain`
domain), or on a Chart without category-coloured marks or series (a single-series chart that is not donut/pie, not
`colorBy: "category"` and not `variant: "split"`), are dropped, one finding each. A value in both lists is legal
and drawn `neutral`.

**D3 — `intensityField` (MapLayer, region layers) — the `intensity` role.** A numeric column in `[0, 1]` (values outside
are clamped by the renderer). Requires `regions` **and** `colorField` (or `tone`, D15, which gives one hue); with
`valueField` set it is dropped (sequential fill already owns the lightness). This is the region map's **option A**: each
region's hue is the `categorical` colour of its `colorField` value (D2), and the intensity of that hue follows the field.
Renderer formula (normative): `fill = mixOKLab(neutral, hue, w)`, `w = 0.16 + 0.84 · clamp(t, 0, 1)` — linear
interpolation in OKLab from `neutral` (weight 0) to the hue (weight 1), converted back to sRGB, clamped and rounded per
8-bit channel. t = 0 keeps a faint hue (the region still reads as its region); t = 1 is the full hue. Non-numeric or null
t → `neutral` (the no-data fill). A region whose value is in Others has hue `neutral`. The legend shows the hue swatches
plus the line "Fainter = lower <intensity title>, stronger = higher" (it holds in light and dark mode). The original's
light/dark endpoints (E3:2412-2423) are not reproduced (colour decision).
This **adds** an encoding and does not change FEAT-982 D1 (`valueField` + `colorField` → `valueField` wins).

**D4 — `markerShape` (MapLayer, point layers).** `Literal["dot", "flag"]`, default `dot`. `flag` = a pennant in the layer's
encoded colour on a grey staff, anchored at the staff foot (E3:2178-2184). Dropped on a region layer.

**D5 — `legendPlacement`, `baseLayerAttribution`, `framing` (Map).**
- `legendPlacement: "overlay" | "side"` (default `overlay`): `side` = a column at the left of the map (E3:1345).
  Normative for both placements: layers sharing a `colorField` contribute **one** legend block with one entry per category
  following D2's legend-membership rule (present values in assignment order; then `neutralValues`, "(blank)", one
  "Others" row), coloured by the domain's assignment (D2); a hidden layer's categories leave the block unless another visible
  layer has them. Layout details are the renderer's (FEAT-1099 R7).
- `baseLayerAttribution`: plain text (≤ 200 chars, no HTML) shown in the attribution control with `baseLayer`. Dropped
  without `baseLayer`.
- `framing: "geo" | "us-ca-insets" | "us-insets"` (default `geo`; **one enum, defined here**; `"us-insets"` is D15's,
  gate `dashboard-parity`): `us-ca-insets` is valid only when **every** layer is a region layer and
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
Grouped tables gain `groupSort: {"by": "<measure field>" | "label", "dir": "asc" | "desc"}` (unset = today's order, unchanged — the renderer's current group order per look, e.g. source order in the System A ledger; `dir`
omitted → `asc`; ties → label asc; nulls last; top-level groups only; a user's header sort overrides it),
`totalRow: bool` (default true = today; the grand-total row only) and `totalLabel: str` (≤ 40 chars; default the renderer's
label today: "Grand Total" in the System A look, else "Total"). Both are top-level DataTable props; D14 extends the same two
props to `variant: "pivot"` (no second name or shape).
`groupSort.by` must name a measure `field` or `label`, else dropped.

**D9 — Chart (`report-parity`).** `pointLabels` enum gains `"value-pct"`: on donut/pie slices, a label **outside** each slice
with a leader line, text `{value:,} ({pct:.0%})` where pct = value / Σ values of the visible slices (`1,047 (10%)`); other
chart types: as `true`. `legendPosition: "bottom" | "right"` (default bottom = today). Slice colours by role (D2):
the P3 donut sets `categoryOrder: ["Covered"]`, `neutralValues: ["Uncovered"]`, so Covered = `categorical[0]` = the
tenant `primary` and Uncovered = `neutral`.

**D11 — Gates.** `map-parity` requires `map-regions` to be open and hides D1-D6 props (`MAP_PARITY_PROPS` on MapLayer and Map,
incl. MapLayer `categoryOrder`/`neutralValues`); `report-parity` hides D8-D9 (incl. Chart `categoryOrder`/`neutralValues`).
The role model of D2 is renderer behaviour and needs no gate of its own: with the gates closed no prop steers it.
Each gate's guide sentence is a `⟦gate|…⟧` segment resolved by `render_instructions`. `GUIDE_MAX_CHARS` is never raised
(FEAT-982 G4): segments are written to fit, trimming wording elsewhere if needed at gate-opening time. A gate opens only after FEAT-1099's acceptance (§5 there) passes with a **pre-release P3 fixture**: the P3 definition
with the new props, loaded locally in the svelte dev harness (props set directly, no vendored artifact, never published).
The publishable P3 port is authored only after the gate opens and RB re-vendors (FEAT-44 M4) — no circular dependency. RB detects each gate
from a schema marker (`intensityField` on MapLayer; `groupSort` on DataTable; `sparkline` on KPICard for D18), the
`system_a._artifact_features` pattern. Rev 0.4: the gates do not open one by one — D19 opens all three in one minor.

### Dashboard parity (P6) — rev 0.4: the props svelte FEAT-1098 / RB FEAT-43 need, defined here
Rev 0.4 makes this spec the **one** catalog contract for both parity features (P3 Coverage and P6 HR Metrics): the
P6 specs (svelte FEAT-1098 `a2ui-dashboard-parity`, RB FEAT-43 `rb-dashboard-parity`, contracts C3-C7 and C10) listed
these props as "needs ai-parrot (not in FEAT-985)"; they are now D12-D18 here, behind a third closed gate
`dashboard-parity`, and all three gates open together in one catalog minor (D19). The P6 specs keep their RB-owned
contracts (C1 parameters, C2 templates, C8 theme tokens) and cite these decisions for every catalog prop.
Why extend this spec instead of a sibling: every P6 catalog prop either *extends* a prop defined here (`framing` enum,
`totalRow`/`totalLabel`, D2's colour domains, D3's hue source, D9's `value-pct` spelling) or shares its edit sites
(`models/outputs.py` MapLayer, `datatable.py`, `chart.py`, `_conformance_map.py`, `_interactions.py`) and its gate task;
a sibling would have to restate D2/D3/D5/D8 or cite them across specs, and two gate tasks would bump the version twice.

**Tone vocabulary (normative).** The new `tone` props name **colour roles** (D2): `Chart.tone`, `MapLayer.tone` and
`Narrative` section `tone` take values from `primary | neutral | positive | negative` (each prop lists its subset).
`KPICard.tone` (existing, `good|warn|bad|hl|neutral`, a tile tone) is unchanged and is not a colour-role prop.

**D12 — `KPICard.sparkline`** (`dashboard-parity`). `"bars" | "line"`, default `"bars"` = today. With `"line"` the
card's `series` (`[{date, value}]`, any grain — weekly/monthly points are allowed when `sparkline: "line"`; the "daily,
zero-filled" wording of `series` applies to `"bars"`) is drawn as a line with a dot on the last point, without period
chips; `periods` are not needed. `delta`, `trend`, `higherIsBetter`, `comparisonPeriod`, `sub` keep their meaning.
`sparkline` without `series` → dropped. It is the gate's **schema marker**: RB and svelte detect `dashboard-parity`
from `sparkline` in `KPICard.properties` (RB FEAT-43 RB10, the D11 marker pattern).

**D13 — Chart `tone`, `legendValues`** (`dashboard-parity`).
- `tone: "primary" | "neutral" | "positive" | "negative"`: the role of a **single-series** Chart that is not
  category-coloured (not donut/pie, not `colorBy: "category"`, no series field): its series is painted with that role
  instead of `categorical[0]` (D2). On a category-coloured or multi-series chart → dropped (D2 assigns those).
- `legendValues: "value" | "pct" | "value-pct"` (pie/donut only, else dropped): each legend row shows
  `"{label}  {value:,}"`, `"{label}  {pct:.1%}"` or `"{label}  {value:,} ({pct:.1%})"` (one decimal, the original's
  `690 (52.5%)`; D9's slice labels keep `.0%`), pct over the visible slices; rows in D2 legend order; clicking a row
  emits the slice's `pointClick` (the merged "Others" row emits none, D2).

**D14 — DataTable totals, pivot v2, compare** (`dashboard-parity`, except D8's grouped props).
- **One totals shape for grouped and pivot.** `totalRow: bool` (default true) and `totalLabel: str` (≤ 40) are D8's
  props, **top-level** on the DataTable, and apply to `variant: "grouped"` (D8, gate `report-parity`) and to
  `variant: "pivot"` (gate `dashboard-parity`: on a pivot they are dropped while it is closed). `totalLabel` default =
  the renderer's label for that variant today (grouped: "Grand Total" in the System A look, else "Total"; pivot:
  "Total"). New, pivot only: `totalColumn: bool` (default true = today's Total column).
- `pivot.measures: [{field, label, format?: "integer"|"number"|"percent"|"currency", decimals?: 0-4}]` (1-6; `decimals`
  as D8): metrics-as-rows — each measure is one row (label = `label`), columns from `pivot.column`, each row formatted
  with its own `format`. `pivot.measures` and `pivot.measure` are exclusive (both → `pivot.measures` dropped);
  with `pivot.measures`, `pivot.rows` is not required and `pivot.sort`/`mutedRows` are dropped. Cells: each measure is
  aggregated per column with `pivot.aggregate` (default `sum`) over the rows of that column; no row → empty cell.
  `decimals` applies to the row's own `format` (`number`, `percent`, `currency`; `integer` ignores it). Totals: unlike
  metrics are never summed across rows, so a `pivot.measures` table draws **no Total row** (`totalRow` is ignored);
  `totalColumn` (default true) gives each row the measure's `aggregate` over the **source rows** of all its columns (not over the column cells), except `format: "percent"`
  rows, whose total cell is empty.
- `pivot.delta: {label (≤ 40), higherIsBetter?: bool (default true)}`: a last column = last column − first column
  (in column order), signed, coloured `positive`/`negative` by `higherIsBetter`; never summed into totals.
- `interactions.rowClick` on `variant: "pivot"` (today refused): payload `{row: {<pivot.rows>: <row key>}}`; dropped
  on a `pivot.measures` table (its rows are measures, not keys) and on the Total row (no event).
- `variant: "compare"` + `compare: {key, column, measures: [{field, label (≤ 40), higherIsBetter? (default true)}] (1-6),
  defaultA?, defaultB?, sort?: "absDelta" | "key"}`: two selects with the distinct `column` values in row order
  (defaults: the last two), and per `key` the columns A, B, Δ = B − A for each measure; `sort: "absDelta"` (default)
  orders by |Δ| of the first measure (descending), then |Δ| of the second, then key (code-point ascending), null Δ
  last; `"key"` orders by key (code-point ascending). Rows are expected unique per (`key`, `column`); duplicates are
  summed per measure. A key present in only one period, or a null measure, shows an empty cell and an empty Δ. Fewer
  than two distinct periods, or A = B → "Choose two different periods to compare."; no row for either → "No data for
  either period."; a `defaultA`/`defaultB` that is not a period value falls back to the last two. `compare` without `variant: "compare"` (or the reverse) → dropped; `key`, `column`
  and `measures[].field` must be columns.

**D15 — Map: `framing: "us-insets"`, `MapLayer.tone`, insets clicks, region labels, split fill.**
- **`framing` is one enum, defined in D5: `"geo" | "us-ca-insets" | "us-insets"`.** `"us-ca-insets"` belongs to
  `map-parity`, `"us-insets"` to `dashboard-parity` (stripped from the enum while it is closed, like `value-pct`).
  `"us-insets"`: same validity as `us-ca-insets` (every layer a region layer, no `baseLayer`) **and** every layer has
  `regions: "us-states"`; the US alone in Albers USA with Alaska and Hawaii insets (50 states + DC), no Canada box.
  No other framing value and no `Map.projection` prop (deferred until a dashboard needs one).
- `MapLayer.tone: "primary" | "positive" | "negative"` (region layers without `colorField`/`splitFields`, else dropped;
  point layers: dropped — deferred): the single hue of the layer. With `valueField` it replaces `primary` as the hue of
  D2's sequential rule (`intensity` on `tone`); with `intensityField` it is D3's hue source (D3 already accepts it).
  `neutral` is not offered (a neutral→neutral ramp carries no information).
- **Insets clicks** (both insets framings): a region that has a row with a non-null value (`valueField`,
  `intensityField` or the split sum > 0) emits `featureClick` with the Leaflet payload `{properties: <row>, id}`; a
  click outside every region emits `blankClick`; a region drawn with the no-data fill emits nothing. The existing
  `featureClick`/`blankClick` reactions apply unchanged; no new event.
- **Region labels**: the existing `labelField` also applies to region layers in an insets framing (today: point
  markers only): a permanent label at the region centroid, text = the field's value as given (the producer
  pre-formats, e.g. `"12.3%"`), none for a region without a value. On a region layer in `geo` framing it is dropped.
- **Split fill**: `MapLayer.splitFields: [{field, label (≤ 40)}]` (2-4, numeric fields) + `splitDomain: <string>`
  (required with `splitFields`): each region is filled with hard-edged **vertical strips side by side, left → right in
  field order** (a horizontal linear gradient across the region's bounding box with hard stops at the cumulative
  shares), widths proportional to the fields (non-finite or negative values count 0; labels must be unique, else
  `splitFields` is dropped); band i is coloured by D2's assignment of `splitFields[i].label` in the colour domain named
  `splitDomain` (a category column name used elsewhere in the report, e.g. `term_type`, so the bands match charts
  coloured by that column; the domain's `categoryOrder`/`neutralValues` apply). Region layers in an insets framing
  only; exclusive with `colorField`, `valueField`, `intensityField`, `tone` (conformance drops `splitFields` +
  `splitDomain`); a region whose fields sum to 0 or are all null gets the no-data fill. Legend: the band labels in the domain's
  assignment order, with D2's neutral/Others rules (a label in OTHERS shares the one "Others" row).
  `categoryOrder`/`neutralValues` set on a split layer steer the `splitDomain` domain (D2 precedence).

**D16 — `Narrative`** (new component, `dashboard-parity`; absent from the offered catalog while closed). Props:
`title?, subtitle?, eyebrow?, meta?` (strings), `sections: [{heading (≤ 120), tone?: "primary" | "positive" |
"negative" (default "primary": the section's accent bar), paragraphs?: [string] (≤ 20), bullets?: [string] (≤ 20)}]`
(0-24; each string ≤ 2,000), `disclaimer?`, `agent?`. `agent: {instructions? (≤ 4,000: a short report-specific preamble; the analyst prompt lives
in the agent, the maintainers' P6 decision 2026-12-07), sections: [{label (≤ 80),
instruction (≤ 4,000)}] (1-12), concurrency?: 1-4 (3), retry?: 0-2 (1; the number of additional attempts per section after a failure),
retryDelayMs?: 0-10,000 (2,500), context?: string (≤ 24,000), contextIntro?: string (≤ 500), contextFrom?: [component id] (0-16), restrictions?:
[string ≤ 300] (≤ 4), exportRecordsFrom?: component id, exportFileName?: string (≤ 120), generateLabel?: string
(≤ 40), periodLabel?: string (≤ 80)}`. Without `agent` the block renders `sections` as plain text (no HTML, no
Markdown); with `agent` it starts empty with a Generate button and runs **only** when the viewer presses it — never on open, on a
parameter/filter change or automatically (the maintainers' P6 decision 2026-12-07). The request protocol (body
`{query, context, session_id}`, reply-text fields, Markdown through the renderer's sanitiser, the Excel export) is
renderer behaviour, fixed in svelte FEAT-1098 C7/SV10; the catalog names no agent, URL or credential — the renderer
takes the agent from the host's allow-listed `explain` capability. Display-only otherwise (no events).

**D17 — `openOverlay` args** (`dashboard-parity`). `subtitle: <dynamic string>` (shown under the title; `/$event/...`
paths resolve as for `title`) and `size: "narrow" | "wide"` (≈ 520 px / ≈ 1,180 px; default = today's width). Both
stripped from the args schema while the gate is closed.

**D18 — Gate `dashboard-parity`.** Requires `map-parity` and `report-parity` open. Hides D12-D17 (KPICard
`sparkline`; Chart `tone`, `legendValues`; DataTable `totalColumn`, pivot `measures`/`delta`, pivot
`totalRow`/`totalLabel`, pivot `rowClick`, `variant: "compare"` + `compare`; `framing: "us-insets"`; MapLayer `tone`,
`splitFields`, `splitDomain`, region `labelField`; the `Narrative` component; `openOverlay` `subtitle`/`size`). One
`⟦dashboard-parity|…⟧` guide segment per component touched, fitted to `GUIDE_MAX_CHARS` (never raised).

**D19 — One catalog release for the three gates (rev 0.4).** A single gate task (M6) opens `map-parity`,
`report-parity` and `dashboard-parity` together, bumps `PARROT_CATALOG_VERSION` to the next free minor (**1.9.0**:
`origin/dev` is 1.8.0 and no other spec reserves 1.9.0; if another gate opens first, the next free minor) and exports
once. Preconditions: svelte FEAT-1099 acceptance (§5 there, pre-release P3 fixture) **and** svelte FEAT-1098's
renderer modules (SV4-SV10) merged with their tests. Then, once: svelte re-vendors (FEAT-1098 SV11), RB re-vendors
(FEAT-44 M1, which records the `map-parity`/`report-parity` markers) and RB FEAT-43 RB10 adds the `dashboard-parity`
marker on the same vendored artifact (no second re-vendor).
*Why one release:* `dashboard-parity` requires both FEAT-985 gates anyway; the P6 props extend FEAT-985 props (the
`framing` enum, pivot totals, D2 domains), so opening FEAT-985 alone would publish an enum and a totals shape that change
one minor later; RB and svelte re-vendor the same files once instead of twice (FEAT-44 M1 and FEAT-43 RB10 /
FEAT-1098 SV11 would otherwise serialize two re-vendor rounds and two golden rewrites). *Cost:* the publishable P3
port (FEAT-44 M4) waits for the P6 renderer. *Merge ≠ deploy:* opening the gates needs the renderers **merged**;
publishing a report that uses the props in an environment needs the renderer (FEAT-1099, and for P6 FEAT-1098 incl.
the viewer modules SV1-SV3) **deployed** there first (FEAT-44 §7, FEAT-43 RB12). If the maintainers wants P3 published first, M6 splits without other changes:
1.9.0 opens `map-parity` + `report-parity`, the next minor opens `dashboard-parity` (open question §8).

### Relation to the P6 parity specs (svelte FEAT-1098 `a2ui-dashboard-parity`, RB FEAT-43 `rb-dashboard-parity`)
On `dev` since 2026-12-07 (svelte `b8f5077bb`, RB `49228f0`, both rev 0.2 "colour roles per the maintainers' decision"). They
already follow the colour decision; this rev uses their names and fixes the shared rules here, once.

| Topic | P6 (C4, C6, C8, SV3, SV5) | This spec (rev 0.3) | Choice |
|---|---|---|---|
| Roles | `primary`, `neutral`, `categorical` (8), `intensity`, `positive`/`negative` (C4) | same five roles (D2) | identical |
| Theme tokens | `rb_theme.tokens.palette` (2-8 `#rrggbb`), `positive`, `negative`; CSS `--rb-tone-{primary,neutral,positive,negative}`, `--rb-cat-0..7`, `--rb-palette-N` (D2, C8, SV3) | reuses them: `palette` feeds categorical candidates; FEAT-1099 R3 reads the variables when present | reuse, no parallel token; one shared resolver (P6 D2 says the same) |
| Order rule | `categoryOrder` (≤ 64) authored, then descending size on unfiltered rows, ties alphabetical; first 8 coloured, rest "Others" in `neutral`; `neutralValues` (≤ 8) | same names, caps and rule; adds reserved slots for authored values, the size definition per block kind, code-point tie order (portable "alphabetical"), the report-wide colour domain, metadata precedence and the Others rendering per mark type | identical rule, made precise here; P6 should cite D2 |
| Who owns `categoryOrder` / `neutralValues` | consumed from here (P6 rev 0.3 C4) | defined here for MapLayer and Chart, gates `map-parity` / `report-parity` | **settled** (rev 0.4): defined here; P6's other marks (`variant: "split"` segments, stacked series, `splitFields` bands) are D2 domains (D2, D15) |
| `primary` first with a `palette` token | "the theme's `palette` token, else derived from `primary`, `primary` first" (ambiguous with a token) | slot 0 is always `primary`; the token fills slots 1-7 | **clarified** per the decision ("`primary` first"; Covered must be the tenant colour) |
| `tone` | `Chart.tone`, `MapLayer.tone` (C4, C6), Narrative section `tone` (C7) | rev 0.4: defined here (D13, D15, D16), role names only | **settled**: one vocabulary (role names); Narrative's `neutral`/`risk` replaced by `primary`/`negative` |
| Catalog props P6 marked "needs ai-parrot" | C3-C7, C10, gate `dashboard-parity` (C9) | rev 0.4: D12-D18 here | **settled**: one contract, one release (D19) |
| `framing` | `"us-insets"` added by P6 C6 | one enum in D5 (`geo`, `us-ca-insets`, `us-insets`) | **settled**: owner here; gate per value |
| Totals | `totalRow`/`totalLabel` on pivots + `totalColumn` (C5) | D8 + D14: one top-level pair for grouped and pivot | **settled**: one name/shape; pivot use gated by `dashboard-parity` |
| Intensity | "a ramp from a hue toward `neutral`" (C4); `MapLayer.tone` + `intensityField` (C6) | D3: OKLab mix from `neutral` to the hue, w = 0.16 + 0.84·t | identical intent; the formula is normative here and P6 C6 reuses it |
| Hex identity colours | committed P6: "roles, never hex" (svelte D2, RB D5, O3 "nothing reused from C-D2") | none: `categoryColors` dropped | aligned (the design-clone draft still had hex; fixed before commit) |
| Chart palette order | committed SV5: slots from the shared resolver (`categoryOrder`, then size on unfiltered rows) | D2 | aligned |
| `positive`/`negative` | C8 tokens per theme | "the same for every tenant" (decision) | compatible: they are preset tokens and no tenant attribute feeds them (D2 normative); only `primary` is tenant-derived |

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
| `MapLayer` (`models/outputs.py:775`) | extends | 8 optional fields (D1-D4, D6) |
| `StructuredMapConfig` (`models/outputs.py:903`) | extends | 3 optional fields (D5) |
| `StructuredChartConfig` (`models/outputs.py:372`) | extends | `categoryOrder`, `neutralValues`, `legendPosition`, `seriesDomain`; `point_labels` enum (`:566`) |
| DataTable schema dict (`catalog/parrot/datatable.py:83-113`) | extends | measure `decimals`; `groupSort`, `totalRow`, `totalLabel` |
| `_check_map_layers` (`catalog/_conformance_map.py:112`) | extends | D1-D6 drops |
| `ENABLED_FEATURES` / gate constants (`catalog/parrot/_interactions.py:42-84`) | extends | two gates, closed |
| Map instructions (`catalog/parrot/map.py:38-49`) | modifies | D6 rule replaces the "do not narrow" clause behind `map-parity` |
| KPICard schema (`catalog/parrot/kpicard.py:116`) | extends | `sparkline` (D12) |
| `_ARGS["openOverlay"]` (`_interactions.py:260`) | extends | `subtitle`, `size` (D17) |
| package import list (`catalog/parrot/__init__.py:13`) | extends | new `narrative` module (D16) |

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
| M1: MapLayer / Map / Chart model fields | R2 | `MapLayer` field pattern with aliases — verified: `models/outputs.py:829-861`; `StructuredMapConfig.base_layer` — `:952` | G0, G1, G2, G3 | 13 `Field`s + 3 small models | ~95 |
| M2: DataTable schema additions | R2 | measure items dict — verified: `catalog/parrot/datatable.py:83-113` | G3 | dict entries | ~30 |
| M3: Gates + `offered_schema` strip | R2 | `MAP_REGIONS` / `MAP_REGION_PROPS` strip — verified: `_interactions.py:82-84`, `offered_schema` `:443` | G4 | 2 gate constants, 2 strip branches | ~40 |
| M4: Conformance | R2 | `_drop`, `_map_field_problem`, `_check_regions_open` — verified: `_conformance_map.py:23-112` | G5 | 6 checks (D1-D6), 2 checks (D8-D9) | ~140 |
| M5: Guide segments + layer summary | R2 | `⟦map-regions|…⟧` segment — verified: `map.py:40`; `_layer_summary_text` `:53` | G2, G4 | 2 gated segments, summary terms | ~25 |
| M6: Gate-opening task (one for the three gates, D19) | R6 | `ENABLED_FEATURES` — `_interactions.py:42`; `export.py:355-382` | G4 | set entry + version bump + export | ~5 |

Totals: 6 modules — reuse 5 · single change 1 · new 0 · deferred 5 · est. new LOC ~330

#### Delegation-eligible modules
| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | field names, aliases, types and defaults in D1-D9 | — |
| M2 | yes | D8 shapes | — |
| M3 | yes | FEAT-982 gate pattern | — |
| M4 | yes | one finding per drop, `action: "dropped"` | — |
| M5 | no | — | guide wording vs `GUIDE_MAX_CHARS` needs judgement |
| M6 | no | — | blocked-external: opens only after svelte FEAT-1099 and FEAT-1098 ship (D19) |
| M7, M8, M9 | yes | D12-D15 shapes | — |
| M10 | yes | D16 shape, `@register_component` pattern | — |

### Module 1: Model fields
- **Path**: `packages/ai-parrot/src/parrot/models/outputs.py`
- **Responsibility**: the wire contract D1-D6, D9.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/models/outputs.py:775 (MapLayer)
  class MapLayer(BaseModel):  # verified: models/outputs.py:775
      label: Optional[str] = Field(default=None, description="Display name of the layer (legend, layer control); default = layer.")
      category_order: Optional[List[str]] = Field(default=None, alias="categoryOrder", max_length=64,
          description="colorField values in colour-assignment order (theme categorical role; first 8 coloured, rest 'Others').")
      neutral_values: Optional[List[str]] = Field(default=None, alias="neutralValues", max_length=8,
          description="colorField values drawn in the theme's neutral colour (no categorical slot).")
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
      category_order: Optional[List[str]] = Field(default=None, alias="categoryOrder", max_length=64)
      neutral_values: Optional[List[str]] = Field(default=None, alias="neutralValues", max_length=8)
      legend_position: Optional[Literal["bottom", "right"]] = Field(default=None, alias="legendPosition")
      series_domain: Optional[str] = Field(default=None, alias="seriesDomain")   # rev 0.4 (D2), report-parity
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
  MAP_PARITY_LAYER_PROPS: Final[tuple[str, ...]] = ("label", "categoryOrder", "neutralValues", "intensityField",
                                                     "markerShape", "toggle", "visible", "aggregate")
  MAP_PARITY_MAP_PROPS: Final[tuple[str, ...]] = ("legendPlacement", "baseLayerAttribution", "framing")
  #: FEAT-985: DataTable/Chart parity props (closed until navigator-svelte FEAT-1099 renders them).
  REPORT_PARITY: Final[str] = "report-parity"
  ```
  `offered_schema` (`:443`) strips them while closed, as it strips `MAP_REGION_PROPS`; `"value-pct"` is removed from the
  `pointLabels` enum, and Chart `categoryOrder`/`neutralValues`/`legendPosition` from the Chart schema, while
  `report-parity` is closed.

### Module 4: Conformance
- **Path**: `catalog/_conformance_map.py` (Map), `catalog/_conformance.py` (DataTable/Chart, one helper each)
- **Interface Skeleton**:
  ```python
  # catalog/_conformance_map.py — called from _check_map_layers (verified :112) when map-parity is open
  def _check_parity_layer(comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any],
                          findings: list[Any]) -> None:
      """Drop, with one finding each: categoryOrder / neutralValues without colorField, not a list of unique non-empty
      strings, or over the cap (64 / 8); intensityField unless
      regions and (colorField or tone) — `tone` is read from the wire dict even before M9 adds its model field —, with
      valueField, or naming a non-numeric column; markerShape on a region layer; visible without
      toggle; aggregate without regions, or whose hue/measure fields name no column (ratio needs both sides)."""

  def _check_parity_map(comp: dict[str, Any], findings: list[Any]) -> None:
      """Drop baseLayerAttribution without baseLayer; framing 'us-ca-insets' unless every layer has regions and no baseLayer."""
  ```
  The Chart helper drops `categoryOrder`/`neutralValues` on a chart with no category-coloured marks (D2) and when malformed.
  `aggregate` changes which names the layer exposes: `colorField`/`intensityField`/`labelField` are checked against
  `{regionField, hue.field} ∪ measures` instead of `columns` when `aggregate` is set.

### Module 5: Guide
- **Path**: `catalog/parrot/map.py`, `catalog/parrot/datatable.py`, `catalog/parrot/chart.py`, `catalog/parrot/guide.py`
  (openOverlay args are documented only in `_REACTION_TEXT`, which gains a gated segment for D17)
- Two segments: `⟦map-parity|…⟧` (styling props, "colours are theme roles: order identities with `categoryOrder`, grey
  the rest with `neutralValues`; never a colour value", + the D6 filter rule; the closed form keeps today's "do not narrow" clause via
  `⟦*+!map-parity|…⟧`, the pattern at `map.py:47`) and `⟦report-parity|…⟧`. `_layer_summary_text` adds `label` and
  `aggregate=<n> measures` so the static degradation still describes the layer.

### Module 6: Gate opening (blocked-external, **one task for the three gates**, D19)
- Adds `map-parity`, `report-parity` and `dashboard-parity` to `ENABLED_FEATURES`, bumps `PARROT_CATALOG_VERSION` once
  (1.9.0, or the next free minor), exports, writes the `MapLayer` docstring Attributes for the new fields (exported
  verbatim as `$defs.MapLayer.description`, FEAT-982 D7). External preconditions: svelte FEAT-1099 §5 acceptance and
  svelte FEAT-1098 SV4-SV10 merged (D19).

#### Rev 0.4 modules (dashboard parity, D12-D19)

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M7: KPICard / Chart / openOverlay props + gate constant | R2 | KPICard schema dict (`catalog/parrot/kpicard.py`, `"sub"` at `:116`); Chart schema (`catalog/parrot/chart.py`); `_ARGS["openOverlay"]` (`_interactions.py:260`) | D12, D13, D17, D18 | 4 props, 2 args, `DASHBOARD_PARITY` + strip branches | ~70 |
| M8: DataTable pivot v2 + compare | R2 | `pivot` dict (`datatable.py:105`), `variant` enum (`:74`), D8's totals | D14 | schema entries + conformance helper | ~120 |
| M9: Map P6 props | R2 | M1's MapLayer fields; `_check_parity_layer` (M4); D5 `framing` | D15 | 3 MapLayer fields, enum value, checks | ~90 |
| M10: `Narrative` component | R7 | `@register_component` pattern (`catalog/parrot/photogallery.py:127`); package import list (`catalog/parrot/__init__.py:13`) | D16 | 1 component module + guide entry | ~150 |

M6 (gate opening) is **one** task for the three gates (D19). M5 adds the `⟦dashboard-parity|…⟧` segments in the same
pass as the other two (one guide-budget judgement). Rev 0.4 totals: 10 modules, est. new LOC ~760.

### Module 7: KPICard, Chart, openOverlay (D12, D13, D17) and the `dashboard-parity` constant
- **Path**: `catalog/parrot/kpicard.py`, `catalog/parrot/chart.py`, `catalog/parrot/_interactions.py`,
  `_conformance.py` (D13 cross-property drops), `models/outputs.py` (`StructuredChartConfig.tone`, `legend_values`).
  Order: M3 lands before M1/M2 (the strip must exist before fields are added, or the artifact changes); pivot
  `rowClick` lives in `_conformance._variant_problem` (M8 edits it there; with `measures` it stays the existing
  `EVENT_NOT_EMITTED_BY_VARIANT` error)
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py — next to MAP_PARITY / REPORT_PARITY (M3)
  #: FEAT-985 rev 0.4 (P6): dashboard parity (closed until navigator-svelte FEAT-1098 renders it; requires both gates above).
  DASHBOARD_PARITY: Final[str] = "dashboard-parity"
  DASHBOARD_PARITY_PROPS: Final[dict[str, tuple[str, ...]]] = {
      "KPICard": ("sparkline",), "Chart": ("tone", "legendValues"),
      "DataTable": ("totalColumn", "compare"),            # + pivot.measures/delta, pivot totals, "compare" enum value
      "Map": (),                                          # "us-insets" enum value; MapLayer: tone, splitFields, splitDomain
  }
  # catalog/parrot/kpicard.py — next to "sub"
  "sparkline": {"type": "string", "enum": ["bars", "line"], "description": "Series drawing: bars (default) or a line."},
  # models/outputs.py — StructuredChartConfig
  tone: Optional[Literal["primary", "neutral", "positive", "negative"]] = None
  legend_values: Optional[Literal["value", "pct", "value-pct"]] = Field(default=None, alias="legendValues")
  ```

### Module 8: DataTable pivot v2 and compare (D14)
- **Path**: `catalog/parrot/datatable.py`, `catalog/_conformance.py`, `catalog/parrot/_interactions.py` (pivot `rowClick`)
- Schema: `pivot.required` becomes `["column"]` with a conformance rule "exactly one of `measure`/`measures`; `rows`
  required with `measure`"; `pivot.measures` items `{field, label, format?, decimals?}` (1-6); `pivot.delta`;
  top-level `totalColumn`; `variant` enum + `"compare"`; `compare` object. Conformance helper
  `_check_pivot_v2(comp, findings)` drops per D14 (one finding each). While `dashboard-parity` is closed the offered
  and exported DataTable schema is **exactly today's** (`pivot.required` restored to `["rows", "column", "measure"]`,
  no `"compare"` in the enum, no new keys); this module ships that restoration with a closed-artifact equality test.

**Closed-artifact rule for M7-M10 (rev 0.4):** each module hides everything it adds (props, enum values, `$defs`,
descriptions, components, `required` changes) in the same task, with a byte-identical export test; the gate task (M6)
only flips `ENABLED_FEATURES`, bumps the version and exports.

### Module 9: Map P6 props (D15)
- **Path**: `models/outputs.py` (MapLayer `tone`, `split_fields`, `split_domain`; `framing` Literal + `"us-insets"`),
  `catalog/_conformance_map.py`
- **Interface Skeleton**:
  ```python
  class MapSplitField(BaseModel):
      field: str
      label: str = Field(max_length=40)
  # MapLayer additions
  tone: Optional[Literal["primary", "positive", "negative"]] = None
  split_fields: Optional[List[MapSplitField]] = Field(default=None, alias="splitFields", min_length=2, max_length=4)
  split_domain: Optional[str] = Field(default=None, alias="splitDomain")
  # StructuredMapConfig.framing: Optional[Literal["geo", "us-ca-insets", "us-insets"]]
  def _check_dashboard_layer(comp, index, layer, types, findings) -> None:
      """D15 drops: tone on a point layer or with colorField/splitFields; splitFields without splitDomain, outside an
      insets framing, with colorField/valueField/intensityField/tone, non-numeric fields; labelField on a region layer
      in geo framing; us-insets unless every layer is regions: 'us-states'."""
  ```

### Module 10: `Narrative` (D16)
- **Path**: new `catalog/parrot/narrative.py`; `catalog/parrot/__init__.py` (import); `catalog/parrot/guide.py` or the
  component guide text (gated segment)
- **Interface Skeleton**:
  ```python
  @register_component("Narrative")
  class NarrativeComponent:
      """The ``Narrative`` catalog component (display-only; gated by ``dashboard-parity``)."""
  ```
  Hidden from the offered catalog **and from the export** while `dashboard-parity` is closed. No component-level gate
  exists today (the export iterates every registered component), so **this module** adds it — never the gate task:
  `GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}` and `component_offered(name) -> bool`
  in `_interactions.py`, used by `offered_schema`, `export.py`, `catalog/__init__.py` (instructions) and
  `_conformance.py` (a closed-gate `Narrative` is an unknown component) — and proves the closed artifact
  byte-identical before it merges.


---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_map_parity_closed_strips_props` | M3 | closed gate: `offered_schema("Map")` has none of the 11 props; artifact byte-identical |
| `test_map_parity_closed_drops_unknown` | M3/M4 | closed: each prop dropped as `UNKNOWN_PROP` |
| `test_category_order_needs_color_field` | M4 | `categoryOrder`/`neutralValues` on a layer without `colorField`, or on a bar chart without `colorBy: "category"` → dropped with one finding |
| `test_category_order_shape_and_cap` | M4 | non-list, non-string or empty entry, duplicate, 65 (`categoryOrder`) / 9 (`neutralValues`) entries → dropped; 64 / 8 accepted |
| `test_category_colors_not_in_contract` | M3/M4 | `categoryColors` is in no schema (gates open or closed) and is dropped as `UNKNOWN_PROP` |
| `test_intensity_requires_regions_and_color_field` | M4 | point layer, neither colorField nor tone, valueField present → dropped; regions + tone (no colorField) kept |
| `test_intensity_non_numeric_dropped` | M4 | string column → dropped |
| `test_marker_shape_on_region_dropped` | M4 | |
| `test_visible_without_toggle_dropped` | M4 | |
| `test_aggregate_fields_checked` | M4 | hue/measure naming no column; ratio missing a side → dropped |
| `test_aggregate_exposes_measure_names` | M4 | `colorField: region`, `intensityField: tied_pct` valid against aggregated names |
| `test_framing_insets_needs_region_only` | M4 | a point layer or a baseLayer → `framing` dropped |
| `test_attribution_needs_base_layer` | M4 | |
| `test_group_sort_by_unknown_dropped` | M4 | D8 |
| `test_point_labels_value_pct_gated` | M3 | enum value present only with `report-parity` open |
| `test_no_colour_valued_prop_added` | M1 | no property added by this feature has a colour pattern/format or a name ending in `Color(s)` |
| `test_dashboard_parity_closed_strips_props` | M7-M10 | closed: no `sparkline`, Chart `tone`/`legendValues`, pivot v2 keys, `compare`, `"us-insets"`, MapLayer `tone`/`splitFields`/`splitDomain`, `Narrative`, overlay `subtitle`/`size`; artifact byte-identical |
| `test_dashboard_parity_requires_both_gates` | M7 | opening `dashboard-parity` alone in-test offers nothing until `map-parity` + `report-parity` are open |
| `test_series_domain_and_split_lists` | M1/M4 | `seriesDomain` accepted with `report-parity`; `categoryOrder` on a `variant: "split"` chart and on a split layer kept |
| `test_chart_tone_single_series_only` | M7 | `tone` on donut / `colorBy: "category"` / multi-series → dropped |
| `test_legend_values_pie_only` | M7 | `legendValues` on a bar chart → dropped |
| `test_sparkline_needs_series` | M7 | |
| `test_pivot_measures_exclusive` | M8 | `measure` + `measures` → `measures` dropped; `measures` without `rows` valid; 7 measures dropped |
| `test_pivot_totals_gated_by_variant` | M8 | `totalRow` on grouped with `report-parity` only: kept; on pivot: dropped until `dashboard-parity` |
| `test_pivot_rowclick_payload` | M8 | accepted on a pivot with `rows`; dropped with `measures` |
| `test_compare_variant_shape` | M8 | `compare` without the variant (and reverse) dropped; unknown columns dropped |
| `test_map_tone_rules` | M9 | point layer / with colorField → dropped; with valueField or intensityField kept |
| `test_split_fields_rules` | M9 | needs splitDomain + insets framing; exclusive with colorField/valueField/intensityField/tone; 1 or 5 fields dropped |
| `test_us_insets_requires_us_states` | M9 | a `ca-provinces` layer → `framing` dropped |
| `test_region_label_field_insets_only` | M9 | region `labelField` in `geo` → dropped |
| `test_narrative_schema_caps` | M10 | 13 agent sections, 25 sections, oversize strings → dropped; no agent name/URL field exists |
| `test_overlay_subtitle_size_gated` | M7 | args present only with the gate open |
| `test_single_release_opens_three_gates` | M6 | gate task: the three names in `ENABLED_FEATURES`, version = next minor, export check green |

### Integration Tests
| Test | Description |
|---|---|
| `test_release_artifact_matches_enabled_features` (existing) | stays green with both gates closed, without regenerating the artifact |
| `test_coverage_parity_example_open` | fixture-only gated example "Coverage map" (two toggle point layers with flag/dot sharing `colorField` + `categoryOrder`, one aggregated region layer with `intensityField`; a donut with `categoryOrder`/`neutralValues`) validates with the gates opened in-test and contains no hex |

### Validation Contract
tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_model_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_conformance.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_conformance.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_prose.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py
- packages/ai-parrot/tests/models/test_structured_map_config.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_styling_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_regions_prose.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog.py
markers: none

## 5. Acceptance Criteria

- [ ] With both gates closed the exported artifact is byte-identical to `origin/dev` (`export.py --check`).
- [ ] Every prop of D1-D9 and D12-D17 is offered, validated and documented when its gate is opened in-test; with
  `dashboard-parity` closed the exported artifact is byte-identical too.
- [ ] `framing` is one enum (`geo`, `us-ca-insets`, `us-insets`); `totalRow`/`totalLabel` are one top-level pair for
  grouped and pivot; every `tone` takes role names only.
- [ ] The gate task opens the three gates in one minor and exports once (D19).
- [ ] With the gates open, every drop in §4 emits exactly one `INVALID_PROP_VALUE` finding with `action: "dropped"`;
  with them closed, each prop is one `UNKNOWN_PROP`.
- [ ] `aggregate` makes `{regionField, regionName, hue.field} ∪ measures` the names `colorField`/`intensityField`/
  `valueField`/`labelField`/`tooltipTemplate` resolve against.
- [ ] A Map not named in a FilterBar's `targets` is never narrowed (guide text and FEAT-1099 R10).
- [ ] The Map guide states the D6 filter rule only when `map-parity` is open; closed, today's sentence is unchanged.
- [ ] `GUIDE_MAX_CHARS` is not raised.
- [ ] No prop added by this feature takes a colour value; `categoryColors` exists nowhere in the contract; the guide tells
  the author to use roles (`categoryOrder`, `neutralValues`), never colours.
- [ ] D2 (roles, palette derivation, assignment, Others) and D3 (OKLab intensity) are stated normatively in the exported
  `MapLayer`/Chart descriptions or the wiki page, so a second renderer can match FEAT-1099.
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
- ~~`categoryColors`~~ (MapLayer, Chart) — proposed in rev 0.2, dropped by the colour decision (D2).
- ~~`tone` on Chart/MapLayer, `sparkline`, `legendValues`, `totalColumn`, `pivot.measures`/`delta`, `compare`,
  `splitFields`/`splitDomain`, `Narrative`, `openOverlay.subtitle`/`size`~~ — added here in rev 0.4 (D12-D17).
- ~~`KPICard.tone` as a colour role~~ — it exists (`good|warn|bad|hl|neutral`) and stays a tile tone.
- ~~a `Map.projection` prop, `regionLabels`, `colorRange`~~ — not added.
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
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | (`pointLabels` enum, `categoryOrder`, `neutralValues`, `legendPosition`; anchor fixed at task time) | — | — |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | — | — | — |
| gate task: `catalog/base.py` (`PARROT_CATALOG_VERSION`), exported artifact + `version.lock` | MODIFY | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | `"sub": {` | `kpicard.py:116` | fixed at task time |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py` | MODIFY | `"enum": ["grouped", "pivot", "formatted"],` | `datatable.py:74` | fixed at task time |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `"openOverlay": {` | `_interactions.py:260` | fixed at task time |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/narrative.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` | MODIFY | (M10 component gate; anchor fixed at task time) | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | (M10 component gate for instructions; anchor fixed at task time) | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY | `_REACTION_TEXT` (M5, D17 overlay args segment) | — | fixed at task time |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/__init__.py` | MODIFY | `from parrot.outputs.a2ui.catalog.parrot import (` | `__init__.py:13` | fixed at task time |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_conformance.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_narrative_component.py` | CREATE | — | — | — |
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
- **Roles, not colours.** The only colour-valued map prop stays `markerColor` (agent chat; RB refuses it in reports,
  FEAT-44 D2). Charts keep `palette`/`positiveColor`/`negativeColor` (RB refuses them, `THEME_PROPS`).
- **Colour domain spans blocks and pages.** A renderer must take domain metadata from the definition and compute the
  assignment per surface, not per block (FEAT-1099 R3); a per-block implementation passes every single-block test and
  still breaks decision §4. Cross-page stability rests on authored `categoryOrder`, which RB requires (FEAT-44 D2).
- **Existing report maps with `colorScale`** lose `blues`/`heat` on report surfaces (D2 sequential rule): intended.
- **Guide budget.** Two new segments; wording is trimmed, never the cap raised.

### External Dependencies
None.

---

## 8. Open Questions

- [x] ~~`categoryColors` at Map level?~~ — *Resolved by the maintainers' colour decision 2026-12-07*: no `categoryColors`; the
  colour domain (D2) is surface-wide by column name, so no Map-level prop is needed.
- [x] ~~`framing` behind its own gate?~~ — *Closed in rev 0.4*: the three gates open in one release (D19), so a
  separate framing gate would buy nothing; `us-ca-insets` stays in `map-parity`, `us-insets` in `dashboard-parity`.
  (Also closes RB FEAT-43 Q9.)
- [x] One release for the three gates (D19, recommended) or P3 first (1.9.0 = `map-parity` + `report-parity`, next
  minor = `dashboard-parity`)? — *Closed — the maintainers 2026-12-07 (`.parrot/cov-src/DECISIONES-CRUCE.md`): one release 1.9.0 for the three gates (D19); TASK-6201 is not split.*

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
| 12 | Colour stability/rounding (ambiguity) | CONFIRM in part | colour maths and rounding defined; stability is FEAT-1099 R3 + the maintainers' Q1 | D3 |
| 13 | Table sort/decimals details (ambiguity) | CONFIRM | percent dropped; defaults, ties, nulls, scope | D8 |
| 14 | Tooltip formatting/gating (contradiction) | CONFIRM | gate covers D1-D6; null/unsupported/escaping rules | D7, D11 |
| 15 | Layer control/flag visuals (gap) | CONFIRM in part | `toggle: true` clarified; dimensions/order are renderer (FEAT-1099 R5/R6) | D1 |
| 16 | Edit sites omit files (contradiction) | CONFIRM | _conformance.py, chart.py, wiki, gate files; models listed as public | §2, §6 |

Summary: rev 0.2. Rows 6 and 12 spoke of exact/hex colours and of stability as an open question; rev 0.3 supersedes them
(D2, D3, D9: roles, stable assignment decided by the maintainers).

### 9b. Codex check of rev 0.3 (colour model across FEAT-985 / FEAT-1099 / FEAT-44)
Run: `codex exec --sandbox read-only` (codex-cli 0.174.0), neutral brief = the three rev 0.3 texts + DECISION-COLORES.md +
"is the colour model complete, consistent across the three specs, and implementable; what is missing or ambiguous?".
19 findings; 15 CONFIRM, 4 CONFIRM in part, 0 REJECT, 0 ESCALATE. Specs: A = FEAT-985, B = FEAT-1099, C = FEAT-44.

| # | Finding (sev, kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| COL-01 | Domain per surface/page, decision says "every block of the report" (H, contradiction) | CONFIRM in part | domain made report-wide; metadata from the definition, identical on every page by lint; size ranking stays per surface (a page cannot see another page's rows), so cross-page stability rests on authored order, made a lint error | A D2, B R3, C D2 (b) |
| COL-02 | Sequential `valueField`/`colorScale` maps outside the role model (H, gap) | CONFIRM | on report surfaces: `intensity` on `primary`, t = today's scale position, no value → `neutral`; `colorScale` only in agent chat | A D2, B R3, A §7 |
| COL-03 | Multi-series "categorical[i] in series order, 9+ neutral" breaks stability (H, contradiction) | CONFIRM | series are a colour domain (series field, or `series:<id>` with `y` order authored) | A D2, B R3 |
| COL-04 | Late registration of an earlier block can move authored colours (H, contradiction) | CONFIRM | metadata built from the surface's component tree before painting; only sizes arrive later; reverse-mount test | B R3, B §4/§5 |
| COL-05 | Absent authored values: reserve slot? (M, ambiguity) | CONFIRM | authored value at index i reserves slot i; ≥ 8 → Others; neutral+ordered keeps slot empty | A D2 |
| COL-06 | Size undefined for some encodings / bad numbers / mixed units (H, gap) | CONFIRM in part | rules for no `hue`/`weight`, non-finite/negative → 0, per-block counting; mixed units accepted as deterministic but linted (C D2 c) rather than a new "ranking source" prop | A D2, C D2 |
| COL-07 | `localeCompare` not portable (M, ambiguity) | CONFIRM | ties by Unicode code-point order of the key | A D2, B R3 |
| COL-08 | Precedence of the two lists unclear; layer order (M, ambiguity) | CONFIRM | per property, canonical page → component → layer order; lint uses it | A D2, B R3, C D2 |
| COL-09 | "(blank)"/"Others" collide with data; `String(v)` coalescing (M, gap) | CONFIRM | tagged internal keys BLANK/OTHERS; `String(v)` coalescing kept on purpose (today's `catKey`) | A D2, B R3 |
| COL-10 | Overflow only partly defined (bars, merged slice tooltip/click) (M, gap) | CONFIRM | overflow table per mark type; merged slice tooltip, no `pointClick` | A D2, B R3 |
| COL-11 | Legend membership for blank / absent values (M, gap) | CONFIRM | legend = present values in assignment order, then neutral, "(blank)", "Others"; slots unchanged | A D2/D5, B R3/R7 |
| COL-12 | Palette equality, duplicates, fallback indexing (M, ambiguity) | CONFIRM | normalised `#rrggbb`, candidates primary → token → derived, duplicates dropped, first 8 | A D2, B R3 |
| COL-13 | Pinned primary vs "no colour in a definition" (M, ambiguity) | CONFIRM | pinned primary is theme configuration, not a component prop; no change to theme tools | A D2, C D2 |
| COL-14 | positive/negative configurable vs "fixed across tenants" (M, contradiction) | CONFIRM in part | made normative: no tenant attribute feeds them (only `primary` is tenant-derived); per-preset tokens (P6 C8) remain allowed — they do not vary by tenant | A D2, B R3, A P6 table |
| COL-15 | Palette token not on `dev`; acceptance requires it (H, gap) | CONFIRM in part | acceptance no longer requires the token path (P6 SV3 owns `rb_theme.tokens.palette` → CSS and tests it end to end); here a unit test sets `--rb-palette-N`; until then the derived slots apply | A D2, B R3, B §5 |
| COL-16 | Recomputed dominant hue vs "every region keeps its colour" (M, contradiction) | CONFIRM | stability is per value; a state whose dominant region changes takes that region's colour | A D2, B §5 |
| COL-17 | `categoryColors` only warned; legacy `markerColor` unclear (M, gap) | CONFIRM | `categoryColors` refused like `markerColor`; stored definitions keep rendering, cannot be saved unchanged; read-only prod scan before merge | C D2, C M2, C §5 |
| COL-18 | Circular sequencing gate ↔ P3 acceptance ↔ vendoring (H, contradiction) | CONFIRM | renderer acceptance on a pre-release local P3 fixture; gate opens; RB vendors; publishable port last | A D11, B §5, C §5 |
| COL-19 | "Renders exactly as today" vs repainting report hosts (M, contradiction) | CONFIRM | A states the wire is unchanged and the one intended rendering change is D2's scope (report surfaces) | A §2 overview, A D2 |

The same table is in each of the three specs; the transcript is summarised in RB `.parrot/cov-src/REPORT-3.md`.

### 9c. Codex pass over the whole set (rev 0.4: FEAT-985, FEAT-1099, FEAT-44, FEAT-1098, FEAT-43)
Run: `codex exec --sandbox read-only` (codex-cli 0.174.0); neutral brief = the five rev 0.4 texts, the two binding
decision files (`DECISION-COLORES.md`, `DECISIONES-P6.md`) and the question "are these one consistent, implementable
contract across ai-parrot, RB and svelte for parity with the originals; what conflicts, gaps or ordering problems
remain?". 26 findings: 24 CONFIRM, 1 CONFIRM in part, 1 ESCALATE, 0 REJECT. A = FEAT-985, S3 = FEAT-1099, B3 =
FEAT-44, S6 = FEAT-1098, B6 = FEAT-43.

| # | Finding (sev, kind) | Disposition | Landed in |
|---|---|---|---|
| F01 | Series colour domain lost when RB pivots `group_by` into `y` (H, gap) | CONFIRM | A D2 `seriesDomain` (+ RB's folded series in `neutralValues`); B6 RB6; S3 R3 |
| F02 | Page-local metadata cannot guarantee report-wide colours; unlisted values ranked per page (H, gap) | CONFIRM | A D2 `rb_colour_domains` (host metadata wins; cross-page unlisted → Others); B6 C8/RB9 emits; S3 R3 consumes |
| F03 | Split marks are domains but cannot carry lists; lint omits `splitDomain` (H, conflict) | CONFIRM | A D2 conformance, D15; B3 D2 domain list; S6 SV5/SV8 |
| F04 | Effective parameters do not reach direct Map sources (H, gap) | CONFIRM | B6 RB1 (one `ParamState` for datasets, direct sources, linked descriptors; e2e test) |
| F05 | `narrative_context` has no model (H, gap) | CONFIRM | B6 §2.5 `NarrativeContextRef`, RB8 binding rules |
| F06 | RB authored-feature names do not join the gate names (H, conflict) | CONFIRM | B6 RB6/RB7/RB10 and B3 M1 use the gate names only |
| F07 | `report-parity` marker path / undefined helper (M, conflict) | CONFIRM | B3 D1/M1: `components.DataTable.properties.groupSort` |
| F08 | Cross-property rules not enforced by RB's schema walk (H, conflict) | CONFIRM | B6 RB6/RB7 own the D13-D15 checks with rejection tests; B3 M2 owns D2's list placement checks |
| F09 | RB7 validates aggregated Map fields against row columns; incomplete exclusivity (H, conflict) | CONFIRM | B6 RB7 (D6 namespace, full D15 exclusivity) |
| F10 | Closed-gate hiding deferred to the gate task (H, ordering) | CONFIRM | A M8/M10 + closed-artifact rule for M7-M10 |
| F11 | Intensity predicate still requires `colorField` (M, conflict) | CONFIRM | A M4 skeleton + test |
| F12 | Merge readiness treated as deploy readiness (H, ordering) | CONFIRM | A D19; B6 RB12 + §7; S6 §7 |
| F13 | SV3/SV7 module dependencies contradict O11 (M, ordering) | CONFIRM | S6 SV3, SV7 |
| F14 | Approved prod slug set is not an exact list (H, ambiguity) | CONFIRM | B6 RB11 slug table (create-only `_v2` ids + 3 new; existing slugs untouched) |
| F15 | Invalid parameter values both reset and 422 (M, conflict) | CONFIRM | B6 RB1 (static options → 422; `depends_on` options → reset, echoed) |
| F16 | Cascade DAG omits datasets; `where`/empty semantics (M, gap) | CONFIRM | B6 RB1 |
| F17 | C1 lacks daterange/number/control table (M, gap) | CONFIRM | B6/S6 C1 type table; S6 `RbParameters` |
| F18 | Narrative/KPI strings outside the template grammar (M, gap) | CONFIRM | B6/S6 C2 exact paths |
| F19 | Metrics-as-rows aggregation/totals undefined (M, ambiguity) | CONFIRM | A D14 |
| F20 | Compare duplicate/missing rules (M, ambiguity) | CONFIRM | A D14 |
| F21 | P6 legend in data order (M, conflict) | CONFIRM | S6 SV5 (domain order) |
| F22 | Split geometry / numeric sanitising (M, ambiguity) | CONFIRM | A D15; S6 SV8 |
| F23 | `retry` 0-2 vs "one retry" (M, conflict) | CONFIRM | A D16; S6 SV10 |
| F24 | Markdown narrative export has no owner (M, gap) | CONFIRM | S6 SV10 (`.md` export) |
| F25 | Acceptance depends on uncommitted inventory and open height/projection questions (M, ambiguity) | ESCALATE | the maintainers: RB FEAT-43 Q10 (inventory), svelte FEAT-1099 Q2/Q3; rule fixtures already required (RB11) |
| F26 | Revision leftovers (M6 "one per gate", `catalog-delta.md` CREATE, framing note, D6 vs Q3) (L, conflict) | CONFIRM in part | A ladder; S6 §6/§2.7; B6 Q3 closed as D6 (SQL); A §8's release question stays open on purpose (D19 is the default) |

Transcript: `/tmp/claude-1000/s/078647856250/scratchpad/codex-cruce-out.md` (summarised in RB `.parrot/cov-src/REPORT-CRUCE.md`).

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
| 0.3 | 2026-12-07 | Claude | rev 0.3 — colour policy per the maintainers 2026-12-07: D2 `categoryColors` (hex) replaced by colour roles (`categoryOrder`, `neutralValues`, surface colour domains, 8 + Others, stable under filters); D3 intensity = OKLab mix from `neutral` to the categorical hue (option A); D9 donut Covered = `primary`, Uncovered = `neutral`; gates, conformance, tests, acceptance updated; relation to the P6 parity specs; codex triage §9b |
| 0.4 | 2026-12-07 | Claude | rev 0.4 — one catalog contract for P3 and P6: D12-D18 (KPICard `sparkline`, Chart `tone`/`legendValues`, pivot v2 + compare, `us-insets`/MapLayer `tone`/insets clicks/region labels/split fill, `Narrative`, overlay `subtitle`/`size`) behind gate `dashboard-parity`; one `framing` enum; one totals shape for grouped and pivot; tone = role names; D19 one release (1.9.0) for the three gates; modules M7-M10; cross-check with FEAT-1098/43/1099/44 and codex pass (§9c) |
| 0.4.1 | 2026-12-07 | Claude | task-writing fixes: D8 `groupSort` unset = today's order (was wrongly stated as label asc); D14 measures-mode total column aggregates source rows; compare `higherIsBetter` default true; D2 split-band size = band-field sum over unfiltered rows |
| 0.4.2 | 2026-12-07 | Claude | from task writing: stray `---` in §4 removed; existing regression tests (artifact unchanged, guide, gates) added to the Validation Contract; M10 component gate declared (`GATED_COMPONENTS`, `component_offered`; `export.py`, `catalog/__init__.py`, `_conformance.py`); M5 edits `guide.py` `_REACTION_TEXT`; M7 edits `_conformance.py`; M3 before M1/M2; pivot rowClick in `_variant_problem` |
