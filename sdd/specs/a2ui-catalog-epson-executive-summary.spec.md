---
type: feature
base_branch: integ/epson-a2ui-parrot
projects: [ai-parrot]
tags: [a2ui, catalog, chart, carlos-dashboards, epson, executive-summary]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.models.outputs, parrot.outputs.a2ui.catalog.parrot._interactions, parrot.outputs.a2ui.catalog.parrot.chart]
---

# Feature Specification: A2UI catalog — thermometer targets and category tiles for the Epson Executive Summary

**Feature ID**: FEAT-1044 (label `a2ui-catalog-epson-executive-summary`)
**Date**: 2026-12-17
**Author**: Emmanuel Arroyo (with Claude)
**Status**: approved (Emmanuel, 2026-12-17)
**Target version**: `parrot-catalog` **1.9.0**, released by this feature together with FEAT-985's three gates
(Juan, 2026-12-17: we take FEAT-985 TASK-6201).
**Source brainstorm**: navigator-svelte `sdd/proposals/epson-executive-summary-a2ui.brainstorm.md`
(branch `integ/epson-a2ui-svelte`, commit `ff81947c7`), Option A. This spec is the **ai-parrot part** of that
initiative; navigator-svelte (renderer + look) and navigator-report-builder (port + preset) have their own specs.

---

## 1. Motivation & Business Requirements

### Problem Statement

Carlos maintains Epson's "Executive Summary" as a hand-written HTML dashboard rendered in a sandboxed iframe (API key in
the browser, transformations in JS, fixed colours). Juan's goal is to rebuild it as a native A2UI / Report Builder
report with the "Definitiva · Epson" look approved on 2026-12-16. Two of its sections cannot be expressed with the
parrot catalog 1.8.0:

- **Execution against training expectation** — one cylinder per product line filled to the actual share, with the
  expected share drawn as a target, a descriptive category bar above and a Target / Delta strip below. The catalog's
  `Chart` `variant: "thermometer"` only draws one tube per `x` filled to `y` (no target, no delta, no bar, no strip).
- **Headcount by position** — one tile per role with an icon, the count, the role label and a highlighted total tile;
  tapping a tile lists the people in that role. Nothing in the catalog draws data-driven tiles.

The catalog is the contract between the design agent, Report Builder (authoring + lint) and navigator-svelte
(rendering). Until these two pieces are declared here, the other repos cannot author or render them.

Everything else the Executive Summary needs from the catalog **already exists** behind FEAT-985's gates (notably
`Chart.legendValues` for the Events-by-Retailer pie, `tone`, overlay `subtitle`/`size`), pending the 1.9.0 release
(FEAT-985 TASK-6201). The report masthead (FEAT-1098 SV2, "C8") is a Report Builder ↔ navigator-svelte contract
(`rb_theme` / `rb_chrome`), not a catalog component.

### Goals
- G1. `Chart` `variant: "thermometer"` accepts a per-category target, shows a signed delta, and can draw the category
  header bar and the Target / Delta strip.
- G2. `Chart` gains `variant: "tiles"`: one tile per `x`, value from `y`, icon chosen from a map declared in the
  definition (with a default), optional highlighted total tile, and tile clicks usable by reactions.
- G3. Both additions live behind their own closed gates (the catalog's established pattern) and open in the release
  that navigator-svelte can render them.
- G4. The catalog artifact (`spec/parrot_catalog.json` + `version.lock`) is regenerated with `export.py` for the
  release, so navigator-svelte and Report Builder vendor it byte-identical.

### Non-Goals (explicitly out of scope)
- The navigator-svelte renderer and the `system-a-v2` look (navigator-svelte spec of this initiative).
- The Report Builder port, slugs and `epson` preset (navigator-report-builder spec of this initiative).
- The report masthead / chrome (FEAT-1098 SV2 "C8" — RB ↔ svelte contract, not catalog).
- `Chart.legendValues`, `tone`, overlay `subtitle`/`size`, `Narrative`: already implemented by FEAT-985
  (TASK-6190…6198); only their release (TASK-6201) is coordinated here.
- Deferred: `trainer-route-distance` — home-to-store distance and route; needs Juan's privacy decision and a
  server-side design.
- Deferred: `map-table-linking` — row ↔ marker selection in the Retailer stores and Visits windows.
- Deferred: `dashboard-pdf-and-image` — copy image / export PDF of the whole report.
- Deferred: `multi-value-filter-split` — the Event Presenter filter over multi-presenter cells.
- Deferred: `prod-publication-and-cutover` — creating the report in prod and replacing the iframe module.
- Rejected in brainstorm: a dedicated "Executive Summary" component (Option C) and server-rendered HTML in
  `HtmlDocument` (Option B) — see the brainstorm.

---

## Governing Decisions

- **DECISION-COLORES (Juan, 2026-12-07)**: no hex in report definitions; colour roles only. Both new pieces take
  colour from the theme (`tone` / primary), never from a definition hex. `iconMap` maps values to **icon names**, not
  colours.
- **D19 (FEAT-985, Juan 2026-12-07)**: one release (1.9.0) opens `map-parity`, `report-parity`, `dashboard-parity`
  together. This spec proposes adding its two gates to that same release (§8 Q1).
- **Data as Carlos has it (Juan, 2026-12-17)**: the port reproduces Carlos's figures; nothing in this spec changes data
  semantics.

---

## 2. Architectural Design

### Overview

Both additions follow the existing catalog mechanics:

1. New fields go on `StructuredChartConfig` (`parrot/models/outputs.py`); `CHART_SCHEMA` derives from it by
   construction (`chart.py:27`, `derive_schema`).
2. Each addition has a gate constant in `_interactions.py`; while closed, `offered_schema()` strips its props and enum
   value, so neither the design agent nor the exported artifact offers it.
3. The guide prose gets a `⟦<gate>|…⟧` segment in `chart.py`'s description, shown only while the gate is open.
4. Conformance (`_conformance.py`) drops a gated prop used while its gate is closed, and drops thermometer-target props
   used on a chart that is not `variant: "thermometer"` (soft finding, like FEAT-985's D17 strip).
5. Release: add the gate names to `ENABLED_FEATURES`, bump `PARROT_CATALOG_VERSION`, run
   `python -m parrot.outputs.a2ui.catalog.export --write <spec path>` and `--check`.

**Thermometer targets** (gate `thermometer-targets`, only meaningful with `variant: "thermometer"`):
- `targetField` — column holding each category's target in the same unit as `y` (ratios when `valueFormat` is
  `percent`). When set, the renderer draws the target on the tube and computes `delta = y − target`.
- `categoryHeader` — `true` draws the `x` labels as a descriptive bar above the tubes (not a selector; no click).
- `targetStrip` — `true` draws the Target / Delta strip under the tubes (target value and signed delta per category;
  sign always shown, never colour alone). Requires `targetField`.

**Category tiles** (gate `category-tiles`):
- `variant: "tiles"` — one tile per distinct `x`; the tile value is the **sum of `y` over the rows of that `x`**
  (so a definition can bind pre-aggregated counts or a per-row `1` column). Order follows `categoryOrder` when given,
  else data order.
- `iconMap` — object mapping `x` values to icon names (`<prefix>:<name>`, e.g. `lucide:briefcase`); at most 64 entries.
- `defaultIcon` — icon for values missing from `iconMap` (default: the renderer's generic icon).
- `totalTile` — `true` adds a highlighted tile with the sum of all tiles, labelled "Total"; a string sets the label.
- Tiles **do** emit `pointClick` with the tile's `x` value (an exception to "a chart with a variant emits no point
  clicks"), so a definition can `openOverlay` with the rows of that category. This is what replaces Carlos's hover-only
  roster tooltip with a tap.

### Component Diagram
```
StructuredChartConfig (+ targetField, categoryHeader, targetStrip, iconMap, defaultIcon, totalTile, "tiles")
        │  derive_schema
        ▼
CHART_SCHEMA ──► offered_schema(gates) ──► export.py ──► spec/parrot_catalog.json + version.lock
        │                                                        │
        ▼                                                        ▼ (vendored byte-identical)
_conformance (soft strips)                          navigator-svelte / navigator-report-builder
```

### Integration Points
| Component | Impact | Notes |
|---|---|---|
| `parrot/models/outputs.py` `StructuredChartConfig` | extends | 6 fields + `"tiles"` in the `variant` Literal |
| `catalog/parrot/_interactions.py` | extends | 2 gate constants + their prop tuples; `offered_schema` strips; `ENABLED_FEATURES` at release |
| `catalog/parrot/chart.py` | extends | two `⟦gate|…⟧` guide segments |
| `catalog/_conformance.py` | extends | soft strips for gated / misplaced props |
| `catalog/base.py` | modifies | `PARROT_CATALOG_VERSION` at release |
| `catalog/parrot/spec/parrot_catalog.json` + `version.lock` | regenerated | `export.py --write` |
| navigator-svelte / navigator-report-builder | depend on | vendor the 1.9.0 artifact (their specs) |

### Data Models
```python
# parrot/models/outputs.py — StructuredChartConfig (new fields, all optional)
target_field: Optional[str]          # alias targetField   — thermometer only
category_header: Optional[bool]      # alias categoryHeader — thermometer only
target_strip: Optional[bool]         # alias targetStrip    — thermometer only, needs targetField
icon_map: Optional[dict[str, str]]   # alias iconMap        — tiles only, ≤ 64 entries, values "<prefix>:<name>"
default_icon: Optional[str]          # alias defaultIcon    — tiles only, "<prefix>:<name>"
total_tile: Optional[Union[bool, str]]  # alias totalTile   — tiles only
# variant: + "tiles"
```

### New Public Interfaces
Gate names `"thermometer-targets"` and `"category-tiles"` and their prop tuples in `_interactions.py` (see §3).

---

## 3. Module Breakdown

#### Necessity Ladder
| Module | Rung | Reuses | Serves | Est. new LOC |
|---|---|---|---|---|
| M1 thermometer-targets | R7 (fields) on R2 mechanics | `StructuredChartConfig` (`outputs.py:372`), gate pattern (`_interactions.py:88`, `:536`) | G1, G3, AC1–AC3 | ~60 |
| M2 category-tiles | R7 (fields + variant) on R2 mechanics | same as M1; `pointClick` reaction machinery (`interactions_schema`) | G2, G3, AC4–AC6 | ~80 |
| M3 guide prose | R6 | `⟦gate|…⟧` segments (`chart.py:62`, `:73`) | G1, G2 | ~15 |
| M4 release 1.9.0 | R6 | `ENABLED_FEATURES` (`_interactions.py:42`), `PARROT_CATALOG_VERSION` (`base.py:56`), `export.py --write/--check` | G3, G4, AC7–AC8 | ~5 + artifact |
| M5 docs | R6 | `wiki/outputs/a2ui-system-a-and-interactions.md` | docs policy | ~40 (prose) |

Totals: reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 2 · deferred 5 · est. new LOC ~200.

#### Delegation-eligible modules
| Module | Eligible | Decided patterns / contracts |
|---|---|---|
| M1 | yes | Field names, aliases, types and gate name fixed in §2 Data Models; strip pattern = `DASHBOARD_PARITY_PROPS` |
| M2 | yes | Same; `"tiles"` dropped from the variant enum while closed (pattern `MICRO_CHART_VARIANTS`) |
| M3 | yes | Copy the segment style of `chart.py:62` |
| M4 | no | Release timing depends on §8 Q1 and on navigator-svelte rendering both pieces |
| M5 | yes | One subsection per gate |

### Module 1: Thermometer targets
- **Path**: `parrot/models/outputs.py`, `catalog/parrot/_interactions.py`, `catalog/_conformance.py`
- **Responsibility**: declare `targetField`, `categoryHeader`, `targetStrip`; gate `thermometer-targets`; soft-strip them
  when the gate is closed, when `variant` is not `"thermometer"`, or (`targetStrip`) when `targetField` is missing.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py
  THERMOMETER_TARGETS: Final[str] = "thermometer-targets"
  #: the Chart props ``thermometer-targets`` hides (only valid with variant "thermometer").
  THERMOMETER_TARGET_PROPS: Final[tuple[str, ...]] = ("targetField", "categoryHeader", "targetStrip")
  # offered_schema(): next to `if component == "Chart" and MICRO_CHARTS not in ENABLED_FEATURES:`  # verified: _interactions.py:536
  ```

### Module 2: Category tiles
- **Path**: same files as M1
- **Responsibility**: add `"tiles"` to the `variant` Literal and `iconMap`, `defaultIcon`, `totalTile`; gate
  `category-tiles`; validate icon names (`^[a-z0-9-]+:[a-z0-9-]+$`) and `iconMap` size (≤ 64); allow `pointClick` on
  `variant: "tiles"` only.
- **Interface Skeleton**:
  ```python
  # catalog/parrot/_interactions.py
  CATEGORY_TILES: Final[str] = "category-tiles"
  CATEGORY_TILE_PROPS: Final[tuple[str, ...]] = ("iconMap", "defaultIcon", "totalTile")
  CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)
  ```

### Module 3: Guide prose
- **Path**: `catalog/parrot/chart.py`
- **Responsibility**: one `⟦thermometer-targets|…⟧` and one `⟦category-tiles|…⟧` segment describing the props above in
  the guide's style (shown only when the gate is open).

### Module 4: Release 1.9.0
- **Path**: `catalog/parrot/_interactions.py` (`ENABLED_FEATURES`), `catalog/base.py`, `catalog/parrot/spec/`
- **Responsibility**: when navigator-svelte renders both pieces on its integration branch, add both gates to
  `ENABLED_FEATURES` together with FEAT-985 TASK-6201's three gates (Juan's OK, §8 Q1), bump to 1.9.0 and regenerate
  the artifact once. Mark FEAT-985 TASK-6201 as done by this feature in its index when closing.

### Module 5: Docs
- **Path**: `wiki/outputs/a2ui-system-a-and-interactions.md`
- **Responsibility**: document both gates, their props, the tiles click exception and the release they open in.

---

## 4. Test Specification

### Unit Tests
| Test | Module | What it checks |
|---|---|---|
| `test_thermometer_targets_fields_validate` | M1 | aliases, types, `targetStrip` without `targetField` flagged |
| `test_thermometer_targets_gate_closed_strips_props` | M1 | `offered_schema("Chart")` has none of the 3 props while closed |
| `test_thermometer_targets_off_variant_soft_strip` | M1 | props on a non-thermometer chart are dropped with a finding |
| `test_category_tiles_variant_and_props_gated` | M2 | `"tiles"` and the 3 props absent while closed, present when open |
| `test_category_tiles_icon_names_and_map_size` | M2 | invalid icon names and > 64 entries rejected |
| `test_category_tiles_allows_point_click` | M2 | `pointClick` accepted on tiles, still refused on other variants |
| `test_export_check_clean_after_release` | M4 | `export --check` exits 0 on the regenerated artifact |

### Integration Tests
| Test | What it checks |
|---|---|
| `tests/outputs/a2ui/catalog/test_micro_charts.py` (existing) | thermometer behaviour unchanged without the new props |
| `tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py` (existing) | FEAT-985 gates unaffected |
| `tests/outputs/a2ui/catalog/test_spec_vendored.py` (existing) | artifact and lock in sync |

### Validation Contract
tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_thermometer_targets.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_category_tiles.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_dashboard_parity_gate.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_guide_segments.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py
markers: none

### Test Data / Fixtures
Synthetic chart nodes only (no prod rows): four product lines with actual/target ratios; seven roles with counts.

---

## 5. Acceptance Criteria
- [ ] AC1. `StructuredChartConfig` accepts `targetField`, `categoryHeader`, `targetStrip` with the types in §2.
- [ ] AC2. While `thermometer-targets` is closed, the offered `Chart` schema and the exported artifact contain none of
  those props.
- [ ] AC3. Conformance soft-strips the thermometer-target props on a chart whose `variant` is not `"thermometer"`, and
  `targetStrip` without `targetField`, each with a finding.
- [ ] AC4. `variant` accepts `"tiles"`; `iconMap`, `defaultIcon`, `totalTile` validate as in §2 (icon pattern, ≤ 64).
- [ ] AC5. While `category-tiles` is closed, `"tiles"` and its props are absent from the offered schema and the artifact.
- [ ] AC6. `pointClick` is accepted on `variant: "tiles"` and still refused on the other variants.
- [ ] AC7. At release, both gates are in `ENABLED_FEATURES`, `PARROT_CATALOG_VERSION` is the agreed version, and
  `export --check` passes on the committed artifact and lock.
- [ ] AC8. Existing catalog tests (`test_micro_charts.py`, `test_dashboard_parity_gate.py`, `test_spec_vendored.py`,
  `test_catalog_parity.py`) pass unchanged.
- [ ] AC9. No colour values are introduced in the new props (icon names only).

---

## 6. Codebase Contract

Verified on `integ/epson-a2ui-parrot` @ `79cf1b3d20` (= `origin/dev` on 2026-12-17 morning).

### Verified Imports
```python
from parrot.models.outputs import StructuredChartConfig            # chart.py:20
from parrot.outputs.a2ui.catalog.parrot._derive import derive_schema  # chart.py:23
```

### Existing Class Signatures
```python
# parrot/models/outputs.py
class ToneThresholds(BaseModel): ...                                  # :337
class StructuredChartConfig(BaseModel): ...                           # :372
    thresholds: Optional[ToneThresholds] = Field(...)                 # :540
    variant: Optional[Literal["half", "split", "ranked", "minibars", "dots", "thermometer"]] = Field(...)  # :544
    legend_values: Optional[Literal["value", "pct", "value-pct"]] = Field(..., alias="legendValues")      # :592

# parrot/outputs/a2ui/catalog/parrot/chart.py
CHART_SCHEMA: dict[str, Any] = derive_schema(StructuredChartConfig, binding_fields=("data",), required=("type", "x", "y"))  # :27

# parrot/outputs/a2ui/catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset({...})                   # :42 (1.8.0 set: cross-filter … selection)
MICRO_CHART_VARIANTS: Final[tuple[str, ...]] = ("minibars", "dots", "thermometer")  # :88
DASHBOARD_PARITY: Final[str] = "dashboard-parity"                     # :114
DASHBOARD_PARITY_PROPS: Final[dict[str, tuple[str, ...]]] = {...}     # :116 — Chart: ("tone", "legendValues")
GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY}  # :127
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]: ...  # :517

# parrot/outputs/a2ui/catalog/base.py
PARROT_CATALOG_VERSION: Final[str] = "1.8.0"                          # :56

# parrot/outputs/a2ui/catalog/export.py
def main(argv: Sequence[str] | None = None) -> int: ...               # :389 — --write PATH / --check PATH
```

### Integration Points
- `export.py` writes the artifact and a sibling `version.lock`; `--check` returns 1 on drift.
- FEAT-985 (`sdd/specs/a2ui-coverage-parity-catalog.spec.md`): TASK-6190…6200 done; TASK-6201 (open the three gates,
  1.9.0) pending.

### Does NOT Exist (Anti-Hallucination)
- ~~`StructuredChartConfig.target_field` / `targetField`~~, ~~`categoryHeader`~~, ~~`targetStrip`~~ — not on the model
  (query: `grep -n "target_field\|targetField" parrot/models/outputs.py`).
- ~~`variant: "tiles"`~~, ~~`iconMap`~~, ~~`defaultIcon`~~, ~~`totalTile`~~ — not in the model or the artifact.
- ~~gate `"thermometer-targets"`~~ / ~~`"category-tiles"`~~ — not in `_interactions.py`.
- ~~catalog 1.9.0~~ — `PARROT_CATALOG_VERSION` is `"1.8.0"`; nothing exported 1.9.0 yet.
- ~~a masthead / report-chrome catalog component~~ — chrome is RB ↔ svelte (`rb_theme`/`rb_chrome`, FEAT-1098 C8).

### Edit Sites (Blueprint Anchors)
Base commit `79cf1b3d20`. Paths relative to `packages/ai-parrot/src/parrot/`.

| File | Action | Anchor (verbatim) | path:NN | Count |
|---|---|---|---|---|
| `models/outputs.py` | MODIFY | `variant: Optional[Literal["half", "split", "ranked", "minibars", "dots", "thermometer"]] = Field(` | `models/outputs.py:544` | 1 |
| `models/outputs.py` | MODIFY | `legend_values: Optional[Literal["value", "pct", "value-pct"]] = Field(` (new fields after it) | `models/outputs.py:592` | 1 |
| `outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `MICRO_CHART_VARIANTS: Final[tuple[str, ...]] = ("minibars", "dots", "thermometer")` | `_interactions.py:88` | 1 |
| `outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `if component == "Chart" and MICRO_CHARTS not in ENABLED_FEATURES:` | `_interactions.py:536` | 1 |
| `outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY (M4) | `ENABLED_FEATURES: frozenset[str] = frozenset(` | `_interactions.py:42` | 1 |
| `outputs/a2ui/catalog/parrot/chart.py` | MODIFY | `"⟦dashboard-parity|` | `chart.py:73` | 1 |
| `outputs/a2ui/catalog/base.py` | MODIFY (M4) | `PARROT_CATALOG_VERSION: Final[str] = "1.8.0"` | `base.py:56` | 1 |
| `outputs/a2ui/catalog/_conformance.py` | MODIFY | soft-strip site next to `_strip_overlay_extras` | `_conformance.py:466` | 1 |
| `tests/outputs/a2ui/catalog/test_thermometer_targets.py` | CREATE | — | — | — |
| `tests/outputs/a2ui/catalog/test_category_tiles.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Gate mechanics exactly as FEAT-984 (`micro-charts`) and FEAT-985 (`dashboard-parity`): constants in
  `_interactions.py`, strip in `offered_schema`, soft strips in `_conformance.py`, guide segments `⟦gate|…⟧`.
- Never edit `spec/parrot_catalog.json` by hand: regenerate with `export.py --write`, then `--check`.

### Known Risks / Gotchas
- **Release coupling**: opening the gates before navigator-svelte renders them would offer props the renderer ignores.
  Open them only when the svelte pieces exist on `integ/epson-a2ui-svelte` (M4).
- **TASK-6201 ownership**: FEAT-985's task, taken here with Juan's OK (2026-12-17). Its acceptance criteria (FEAT-985
  spec) apply to M4 as well; the three FEAT-985 gates open only when navigator-svelte renders them (FEAT-1098/1099).
- **`origin/dev` moves**: on 2026-12-17 `origin/dev` advanced to `cb081a1721`; merge `dev` into the integration branch
  before M4 so the release includes everything already on `dev`.
- **Tiles value semantics**: the value is the sum of `y` per `x`; a definition that binds one row per person must bind
  a constant-1 column (decided in the Report Builder spec).

### External Dependencies
None new.

---

## 8. Open Questions
- [x] Q1. Who releases 1.9.0 — *Owner: Juan (2026-12-17)*: this feature does — FEAT-985 TASK-6201 (open `map-parity`,
  `report-parity`, `dashboard-parity`) plus `thermometer-targets` and `category-tiles`, in one export, on
  `integ/epson-a2ui-parrot`.
- [x] Scope of the first delivery — *Resolved in brainstorm*: the six sections with real data and the Definitiva look,
  plus the key interactions; the rest in a second wave.
- [x] Cylinders with targets — *Resolved in brainstorm*: extend the existing `thermometer` variant (M1).
- [x] Source of the tile icons — *Resolved in brainstorm*: an icon map declared in the report definition, with a
  default (M2 `iconMap` / `defaultIcon`).
- [x] Data semantics — *Resolved in brainstorm (Juan 2026-12-17)*: data as Carlos has it; nothing here changes data.
- [x] Category tiles: a `Chart` variant or a separate component — *Resolved here*: a `Chart` variant (`"tiles"`), to
  reuse `x`/`y`, `categoryOrder`, theming and reactions instead of adding a component.
- [x] FEAT-1098 SV2 + C4 — *Resolved in brainstorm (Juan 2026-12-17)*: taken by this initiative; C4 (`legendValues`)
  already exists in FEAT-985, SV2 belongs to the RB/svelte specs.

---

## 9. Design Research Cross-Check
Status: skipped (source brainstorm status is `exploration`, not `accepted`).

---

## 10. Documentation
- `wiki/outputs/a2ui-system-a-and-interactions.md`: a section per gate (`thermometer-targets`, `category-tiles`), their
  props, the tiles `pointClick` exception and the release they open in.
