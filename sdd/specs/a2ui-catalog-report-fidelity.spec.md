---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, system-a, fidelity, phase-gate, legacy-dashboards]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-system-a-and-interactions.md]
  api_modules: [parrot.outputs.a2ui.catalog.parrot.datatable, parrot.outputs.a2ui.catalog.parrot.kpicard, parrot.outputs.a2ui.catalog.parrot.chart, parrot.outputs.a2ui.catalog.parrot.infocard, parrot.outputs.a2ui.catalog.parrot.map, parrot.outputs.a2ui.catalog._conformance, parrot.outputs.a2ui.catalog.parrot._interactions]
---

# Feature Specification: A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)

**Feature ID**: FEAT-977
**Date**: 2026-12-05
**Author**: Claude (the maintainers asked to advance the the legacy-report author-pilot items that need ai-parrot)
**Status**: approved for implementation (the maintainers confirmed D1–D8 and the §8 answers on 2026-12-05)
**Target version**: `parrot-catalog@1.5.0`. FEAT-972 (ai-parrot PR #2288, catalog `1.4.0`, also edits `kpicard.py` and the
artifact) lands first: **implementation starts only after #2288 merges**, and every `kpicard.py`/artifact anchor below is
re-verified then.
**Counterparts**:
- navigator-svelte: renderer support for each new prop, landing **before** this repo exports it;
- report-builder: re-vendor afterwards.
- Shipped already, svelte-only: FEAT-1081 and FEAT-1082 (System A accounting notation).

**Input.**
- The the legacy-report author pilot of 5 Dec 2026 (fieldsync `artifacts/legacy-pilot/`: `expressibility.md`, `troc-0.jpg`, `flex-0.jpg`, `epson_dash-0.jpg`).
- navigator-svelte FEAT-1081 spec §8, items 1–7.

**Anchors.** Every `path:NN` is verified on ai-parrot `origin/dev` `b8268ba095`. The catalog files are byte-identical to
`5a93dff967` (PR #2289). `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`; `MODELS` =
`packages/ai-parrot/src/parrot/models/outputs.py`; `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## 1. Motivation & Business Requirements

the maintainers' goal is that a person or Claude can rebuild any of the legacy dashboards faithfully from the catalog. After FEAT-1081
and FEAT-1082 (renderer-only), the remaining differences need vocabulary the catalog does not have.

| # | the legacy-report author does | Catalog today | Evidence |
|---|---|---|---|
| 1 | 3–4 grouping levels | `groupBy` offered `maxItems` 2; gate `nested-grouping` closed (`CAT/parrot/_interactions.py:51-53`) | troc-0 Division › Program |
| 2 | margin % subtotal = Σ EBITDA / Σ Revenue | measure `aggregate` ∈ {sum,count,avg,min,max} (`CAT/parrot/datatable.py:67-80`); a ratio subtotal is averaged | troc-0 "Margin %" |
| 3 | compact KPI `$5.46M`, signed variance `+$110.6K` | `KPICard.format` ∈ {percent,currency,number} (`CAT/parrot/kpicard.py:48-56`); Chart has no number format | troc-0 KPIs, chart labels |
| 4 | boxed point labels, dashed projected line, one colour per category | nothing (`MODELS:419-466`, `:526`) | troc-0 trends |
| 5 | section banner ("Actuals as of October 2026") | `InfoCard.variant` ∈ {default, hero} (`CAT/parrot/infocard.py:30`) | troc-0, client |
| 6 | bubble size by value, legend by category | `MapLayer.markerColor` only (`MODELS:768-798`) | flex-0 map |
| 7 | ▲▼ indicator column in a grouped ledger; row click on a grouped row | `formats` kinds badge/bar/threshold/heat (`CAT/parrot/datatable.py:93-127`); rowClick on grouped rejected (`CAT/_conformance.py:503-506`) | troc-0 "EBITDA Indicator" |

## Governing Decisions (confirmed by the maintainers, 2026-12-05)

- **D1 — Renderer first, then catalog (FEAT-950 D25 order).** Each item exports only after navigator-svelte implements it.
  Items that change what an agent may author go behind a feature gate in `ENABLED_FEATURES`, like `cross-filter` and
  `filterbar-v2`. Purely additive optional props with a safe renderer fallback (the old renderer ignores them) ship
  ungated.
- **D2 — Nesting: open `nested-grouping`** (cap 4). No new schema; the renderer has accepted up to 4 levels since
  navigator-svelte FEAT-1081 (`groupRows`). Open it after FEAT-1081 merges and the readiness check (3-level and 4-level
  fixtures render) passes.
- **D3 — Ratio subtotal as a measure kind**: `{field, aggregate: "ratio", numerator, denominator, label?}`.
  - The cell shows the row's own `field` value.
  - Subtotals and the grand total compute Σnumerator / Σdenominator over the group.
  - `numerator`/`denominator` must be other measures, or columns in the rows. A dangling name is a validator error.
  - Rejected alternative: producer-supplied subtotal rows. They break client-side filtering, which cross-filter needs.
  - **Gated** behind `ratio-subtotals`: a renderer that does not know `ratio` would print an averaged or summed
    subtotal, a wrong number that looks right (Flex "% Worked" total: the legacy-report author 73.71%, unweighted mean 75.3%).
- **D4 — Notation as two props, not new format values.** The `format` enums stay as they are; KPICard and Chart gain:
  - `notation: "full" | "compact"` (default `full`);
  - `signDisplay: "auto" | "always"` (default `auto`).
  - `compact` has **no threshold**; it is opt-in per KPI or chart, and its digits are a fixed renderer rule read off
    the legacy dashboards (troc-0, epson_dash-0): |v| ≥ 1,000,000 → 2 decimals and `M` (`$5.46M`, `($2.91M)`);
    |v| ≥ 1,000 → 1 decimal and `K` (`($193.9K)`, `+$110.6K`, `13.2K`); below that, whole (`+$0`). Percent is not
    compacted. The catalog INSTRUCTIONS describe the rule; they do not make it configurable.
  - the legacy-report author uses full notation where he wants it (client KPI `$4,487,678`, every ledger cell), so the default stays
    `full`.
  - Accounting parentheses stay a **look** decision (System A, navigator-svelte FEAT-1082), not catalog vocabulary.
  - Chart also gains `valueFormat: "number" | "currency" | "percent"`, the one meaning the chart lacks today.
- **D5 — Chart styling, all optional and ungated (renderer fallback = ignore):**
  - `pointLabels: boolean | "last"`;
  - `seriesStyles: {<series>: {line: "solid" | "dashed" | "dotted"}}`;
  - `colorBy: "series" | "category"`.
- **D6 — Banner as an `InfoCard.variant: "banner"`**, not a new component: a full-width navy title strip with an optional
  `asOf`. A nested chart inside the banner (client hero) is out of scope; it needs `Card` composition.
- **D7 — Map bubbles:** `MapLayer` gains `sizeField` (numeric; radius scaled by `sqrt`) and `colorField` (categorical;
  renderer legend). A flat US base map (no tiles) stays out: `baseLayer` is a free string, and the renderer decides.
- **D8 — Grouped ledger interactions (M7, in scope), gated behind `grouped-interactions`:**
  - a `formats` kind `indicator` (`{kind: "indicator", up?: tone, down?: tone}`) that shows ▲ for a positive value and
    ▼ for a negative one, coloured by tone. In troc-0 "EBITDA Indicator" it appears on leaf rows only; group and total
    rows stay blank.
  - `rowClick` on a `grouped` DataTable: clicking a group row emits the group's keys down to its level (a first-level
    group gives `region`; a second-level one gives `region` and `type`); clicking a leaf row behaves like a flat table.
    `_conformance.py:503-506` stops rejecting it for `grouped` when the gate is open; pivot and server-paged stay rejected.
    Event contract: `/$event/row` holds only the group columns down to the clicked level for a group row, and the
    whole row for a leaf row, so `{"path": "/$event/row/region"}` works on both.
  - It is the last ai-parrot task, so if the renderer side slips, 1.5.0 ships without it and the gate stays closed.
- **D9 — One release.** Everything ships as `parrot-catalog@1.5.0`: every prop is additive with today's behaviour as
  default, and each bump costs two re-vendor PRs. Gates stay closed until their renderer counterpart is merged.
- **Out of this feature**:
  - key-value list, status-dot row, KPI progress segment (new components; separate spec);
  - grouped-ledger structure controls (group sort, default expanded, hide the "Rows" column, footer colour);
  - a Map legend prop and a FilterBar reset button;
  - page tabs above the hero.

## 2. Architectural Design

All changes follow the existing catalog mechanics:
- **Derived props** (Chart, DataTable columns, Map) are fields on the Pydantic models in `MODELS`, exported through
  `derive_schema`.
- **Hand-added props** are dict entries in `CAT/parrot/<component>.py`.
- Each component's `INSTRUCTIONS` gains one sentence per new prop. A gated prop's sentence is wrapped as
  `⟦feature|text⟧` and resolved by `render_instructions` (`CAT/parrot/_interactions.py:392-402`).
- The soft conformance validator (`CAT/_conformance.py`) gets rules for D3 (dangling numerator/denominator, ratio on a
  non-grouped variant) and D7 (`sizeField` not numeric).
- Gate (D1/D2): add `"nested-grouping"` to `ENABLED_FEATURES` (`CAT/parrot/_interactions.py:37`). It is add-only, like
  FEAT-967.
- Version: bump `PARROT_CATALOG_VERSION` (`CAT/base.py:56`) to `1.5.0`, then regenerate the artifact and the lock with
  `python -m parrot.outputs.a2ui.catalog.export --write CAT/parrot/spec/parrot_catalog.json` (`CAT/export.py:381-411`).
  `scripts/a2ui/check_catalog_version.py` enforces the strictly greater semver.
- Guide examples (`CAT/parrot/guide_examples.py`) gain one example per item. `revendor.py` ships them to the renderers as
  valid fixtures (`expected.json`).

## 3. Module Breakdown

| Module | What | Gate | Renderer counterpart (navigator-svelte) |
|---|---|---|---|
| M1 | Open `nested-grouping` (D2): `ENABLED_FEATURES`, gated guide text, tests flip from 2 to 4 | gate flip | FEAT-1081 `groupRows` 4 levels (done, PR #2479); readiness = the `nested_grouped_table_3` fixture renders |
| M2 | Ratio measure (D3): `datatable.py:67-80` measures schema, validator rule, guide example | gate `ratio-subtotals` (an old renderer would print a sum, a wrong number) | `rich-table.ts` `groupRows`/`grandTotals` compute Σn/Σd |
| M3 | Notation (D4): KPICard `notation`, `signDisplay` (`kpicard.py:48-56`); Chart `valueFormat`, `notation`, `signDisplay` (`MODELS` next to `y_axis_label` `:472`) | ungated (fallback = full notation) | `formatKpiValue` / `formatAxisValue` honour them |
| M4 | Chart styling (D5): `pointLabels`, `seriesStyles`, `colorBy` (`MODELS` after `limit` `:543`) | ungated | `chart-option.ts` |
| M5 | `InfoCard.variant: "banner"` (D6) (`infocard.py:30`) | ungated (fallback = default card) | `A2uiInfoCard` banner style |
| M6 | Map `sizeField`, `colorField` (D7) (`MODELS` next to `marker_color` `:798`) | ungated (fallback = fixed markers) | map layer bubbles + legend |
| M7 | ▲▼ `formats` kind `indicator`; grouped `rowClick` (D8, `_conformance.py:503-506`) | gate `grouped-interactions` | rich-table leaf glyph; group-row `setFilter` with the level's keys |
| M8 | Version 1.5.0, artifact and lock, guide, fixtures, `expected.json`; re-vendor proof (`revendor.py` on scratch trees) | — | re-vendor PRs in svelte and report-builder |

M1–M7 are independent in code; M7 is scheduled last among them. M8 runs last. The gates `ratio-subtotals` and
`grouped-interactions` are **declared closed** by M2/M7; opening each one is a one-line follow-up once its renderer
counterpart is merged (FEAT-950 TASK-5994 pattern), not part of these tasks.

## 4. Test Specification
- Every new prop:
  - a schema test (present in the exported artifact, correct enum/type);
  - a validator test (an invalid value is dropped or truncated with the right finding code);
  - a guide example rendered into the valid fixtures.
- M1: `T/catalog/test_interactions.py:94` and `T/catalog/test_conformance_props.py:104-109` flip to open (4 kept, 5
  truncated); closed-state tests pin the closed state through monkeypatch, as FEAT-967 does.
- M2: Σn/Σd documented by an example with known numbers. A dangling `numerator`/`denominator`, a ratio while the gate
  is closed, or a ratio on a non-grouped variant drops that measure with the existing soft `INVALID_PROP_VALUE` (the
  `formats.threshold` pattern), not a new code.
- M8:
  - `T/catalog/test_export_artifact.py:49` and `:170-:173` are updated to 1.5.0;
  - `check_catalog_version.py` passes;
  - `export --check` is clean.
- Mutation-check every new assertion.
- **Guide budget.** `build_guide()` with every feature on is 10,442 of `GUIDE_MAX_CHARS` 10,500 today, so the new
  examples are **fixture-only**: an `EXAMPLES` entry may carry `"guide": False`; it is validated by the tests and written
  by `revendor.py`, but `_examples_section` never prints it.
- **Artifact freshness.** `test_committed_artifact_is_fresh` fails as soon as a schema changes, so the first task bumps
  `PARROT_CATALOG_VERSION` to `1.5.0` and every schema-changing task re-runs `export --write`; M8 proves the re-vendor.

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_validation_v1.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py
- packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_notation_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_chart_styling_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_map_bubbles.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py
markers: none

## 5. Acceptance Criteria
- [x] the maintainers confirmed D1–D9 (2026-12-05).
- [ ] M3 notation: `compact` documented with the fixed M/K rule; no threshold prop.
- [ ] M2 and M7 gated (`ratio-subtotals`, `grouped-interactions`), closed until the renderer lands.
- [ ] Each module exports only after its renderer counterpart is merged in navigator-svelte.
- [ ] `parrot-catalog@1.5.0` exported, lock regenerated, version guard passes.
- [ ] Re-vendor proven on scratch copies of navigator-svelte and report-builder.
- [ ] No existing valid fixture becomes invalid.

## 6. Codebase Contract (verified on `origin/dev` `b8268ba095`)
- `CAT/base.py:56` `PARROT_CATALOG_VERSION = "1.3.0"` on dev today; `"1.4.0"` once #2288 merges.
- `CAT/parrot/_interactions.py`:
  - `ENABLED_FEATURES` (:37) = `{"cross-filter", "filterbar-v2"}`;
  - `FEATURE_REACTIONS` (:30-36);
  - `max_group_levels()` (:51-53);
  - `offered_schema` sets `groupBy.maxItems` (:367-368);
  - `render_instructions` (:392-402).
- `CAT/parrot/datatable.py`:
  - `groupBy` with `maxItems: 4` as the full contract (:61-66);
  - measures `{field, aggregate, label?}`, `additionalProperties: false`, aggregate enum (:67-80);
  - pivot enum (:89);
  - `formats` (:93-127);
  - INSTRUCTIONS (:137-143).
- `CAT/parrot/kpicard.py`: `format` enum (:48-56); INSTRUCTIONS (:158).
- `CAT/parrot/chart.py`: hand-added props (:33), INSTRUCTIONS (:41-62).
- `CAT/parrot/infocard.py`: `variant` enum `["default","hero"]` (:30).
- `CAT/parrot/map.py`: INSTRUCTIONS (:34-46); `_layer_summary_text` (:51-71).
- `CAT/_conformance.py`:
  - `groupBy` truncation (:357-366);
  - Text callout tones (:98-99, :399-421);
  - rowClick rejected on grouped, pivot and server-paged tables (:503-506).
- `MODELS`:
  - `TableColumn.format` free string (:638-641);
  - `StructuredChartConfig` (:364-543), `y_axis_label` (:472), `endLabels` (:526), `palette` (:448),
    `colorBySign` (:452-466);
  - `MapLayer` (:768-798), `marker_color` (:798);
  - `StructuredMapConfig` (:848+), `baseLayer` (:897).
- `CAT/export.py:381-411` (`--write`, `--check`); `scripts/a2ui/check_catalog_version.py`; `scripts/a2ui/revendor.py`.
- Tests:
  - `T/catalog/test_interactions.py:29`, `:94`;
  - `T/catalog/test_conformance_props.py:104-109`;
  - `T/catalog/test_system_a_props.py:68`;
  - `T/catalog/test_guide.py:122`, `:193`;
  - `T/conftest.py:66-80` (`enable_all_features`);
  - `T/catalog/test_export_artifact.py:49`, `:170-:173`.

**Does not exist**:
- a `notation` or `signDisplay` prop;
- a ratio aggregate;
- a Chart `valueFormat`;
- a Section/Banner component;
- Map size or colour fields;
- an `indicator` format kind.

## 7. Implementation Notes & Constraints
- Optional props default to today's behaviour; no existing valid fixture may change meaning.
- Never hand-edit the exported artifact or the lock.
- The renderer readiness for every gate is recorded in that gate's task Completion Note (FEAT-950 TASK-5994 pattern).

## 8. Open Questions — resolved by the maintainers, 2026-12-05
1. D3 ratio subtotal: **gated** behind `ratio-subtotals`.
2. D4 compact: **no threshold**; fixed M (2 decimals) / K (1 decimal) / whole rule, opt-in per component.
3. M7 ▲▼ and grouped `rowClick`: **in this release** (D8), gated behind `grouped-interactions`, last task.
4. Release: **one `1.5.0`** (D9).

## Design Compliance
N/A for fieldsync rules R2/R3/R5 (no endpoint, no `app.py`). R1: reuses the catalog's own `derive_schema`, gate and
export mechanics; no new helper. R4: each validator rule is a small function. R6: tests use the real exported artifact
and real fixtures, no doubles.

## Revision History
- 0.1 (2026-12-05): draft from the the legacy-report author pilot and navigator-svelte FEAT-1081 §8; anchors from a read-only survey of
  `5a93dff967` (identical catalog files on `b8268ba095`).
- 0.2 (2026-12-05): approved. the maintainers' answers to §8: ratio gated, compact without threshold (M/K rule read off troc-0
  and epson_dash-0), M7 in scope as D8 behind `grouped-interactions`, one 1.4.0 (D9).
- 0.3 (2026-12-05): task-time findings: guide budget (fixture-only examples), version bump first, ratio findings reuse
  `INVALID_PROP_VALUE`, grouped `rowClick` event contract.
- 0.4 (2026-12-05): target `1.5.0`, because FEAT-972 (#2288) takes `1.4.0`; implementation waits for #2288.
