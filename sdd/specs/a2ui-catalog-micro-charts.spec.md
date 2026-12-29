---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [a2ui, catalog, phase-gate, legacy-dashboards, micro-charts, ratio, indicator]
docs:
  policy: none
---

# Feature Specification: A2UI catalog — micro-chart variants, YoY pivot and the FEAT-977 gate openings

**Feature ID**: FEAT-984
**Date**: 2026-12-06
**Author**: Claude (the maintainers, 2026-12-06: "manda lo demas de una vez ... ya tenemos claridad en lo que queremos construir")
**Status**: approved (the maintainers, 2026-12-06)
**Target version**: the next catalog minor at implementation time (today's artifact is `parrot-catalog@1.7.0`,
`spec/version.lock`). Do not pin a number in code or tests before the export task runs.
**Counterparts**: navigator-svelte FEAT-1093 (renderer for group 4) and FEAT-1094 (renderer for group 5). Both
reserved 2026-12-06.

**Input.** The 2026-12-06 A2UI re-audit of the legacy exported dashboards
(`fieldsync:artifacts/legacy-dashboards-audit/data/_a2ui_reaudit_2026-12-06.json`), groups 4 and 5:

| Re-audit id | Status | Dashboards | What the legacy-report author draws |
|---|---|---|---|
| `mini-bars` | partial | 10 | "Top 3 market lift": 3 small navy columns (44 px tall) with labels, inside an info card |
| `heatmap-cells` | partial | 10 | heat-shaded pivot cells; a non-zero cell gets a navy outline on hover; zero cells are muted |
| `dot-row` | missing | 6 | "Training target dots": one 26 px circle per category, green ✓ / red ✗ / grey — with a label under it |
| `thermometer-gauge` | partial | 5 | one vertical tube per category (CIJ, EcoTank, Projector, Scanner), filled to N %, the % on top |
| `yoy-comparison` | partial | 3 | one small table per metric: months across, the current year row, then the prior year row muted |
| `variance-columns` | partial | 4 | ▲/▼ coloured by tone in a Δ column; plus troc pilot rows 9/10 ("% to forecast", ▲▼ column) |

Source HTML (fieldsync `artifacts/legacy-dashboards-audit/export-for-legacy-reports/`):
`epson__epson-program-dashboard__1b7a1820.html:408-413` (thermometer CSS) and `:533-538` (markup), `:183-185` and
`~:2625-2632` (mini-bars), `~:2570` (dot row JS); `pokemon__pokemon-incident-reporting-t-roc-reports__85aa579c.html:235-240`
(heat table hover); `finance__employee-profile-wm-assembly-t-roc-reports__3a1ca0b0.html:258-263`, `~:2810-2822` (YoY).

**Anchors.** Every `path:NN` below is verified on ai-parrot `origin/dev` `23612825cd` (2026-12-06), relative to
`packages/ai-parrot/src/parrot/` unless the path says otherwise.

---

## 1. Motivation & Business Requirements

Groups 4 and 5 are the last chart/table primitives that block a faithful rebuild of the legacy dashboards:

- **Group 4 — small chart primitives.** The catalog already has the right *shape* for small, display-only charts:
  `Chart.variant` (`'half' | 'split' | 'ranked'`, `models/outputs.py:544`) routes a chart to a dedicated tiny renderer
  instead of ECharts, and every variant is unclickable (`_conformance.py` "a chart with variant … emits no clicks").
  Mini-bars, the dot row and the thermometer are three more members of that family; they do not need new components.
  The heat-cell hover is renderer-only. YoY needs two optional pivot props, because today's renderer sorts pivot rows by
  total and pivot columns lexicographically, so a "2026 then 2025, Jan..Dec" table cannot be authored.
- **Group 5 — closed gates.** The vocabulary already shipped in FEAT-977 (catalog 1.5.0) behind two closed gates:
  the `ratio` measure (`ratio-subtotals`, D3) and the `indicator` format plus grouped `rowClick`
  (`grouped-interactions`, D8). ai-parrot work is only the gate opening, after navigator-svelte FEAT-1094 merges.

### Scope
- **In**: (M1) three new `Chart.variant` values; (M2) two optional `pivot` props; (M3) a new phase gate that keeps M1
  and M2 out of the offered schema until FEAT-1093 merges, then opens it; (M4) opening `ratio-subtotals` and
  `grouped-interactions`; (M5) guide/INSTRUCTIONS text and the artifact export.
- **Out**: any new component; key-value list and KPI progress segment (FEAT-977 "Out of this feature", still out);
  sparklines inside KPICard (KPICard already has `series`); a clickable pivot cell; report-builder code (see §10).

## Governing Decisions (accepted by the maintainers, 2026-12-06 — see §8)

- **D1 — Variants, not components.** `Chart.variant` gains `"minibars" | "dots" | "thermometer"`. They reuse
  `Chart`'s existing `x`, `y` (first column), `limit`, `thresholds`, `valueFormat` and `title`; no new props.
  - `minibars`: the top `limit` rows of `x` by `y[0]` (default 3, the legacy top-3), drawn as small columns with the
    value above and the label below. It is the `ranked` variant drawn vertically, so it reuses the same top-N rule.
  - `dots`: one circle per row of `x`. Tone from `thresholds` when given, else from the sign of `y[0]`
    (≥ 0 good ✓, < 0 bad ✗, missing neutral —). That is exactly the legacy rule (`delta >= 0`).
  - `thermometer`: one vertical tube per row of `x`, filled to `y[0]`. With `valueFormat: "percent"` the value is a
    ratio clamped to [0, 1]; otherwise the fill is `y[0] / max(y)`. Optional `thresholds` colour the fill.
  - All three stay unclickable, like every other variant. No `_conformance.py` change is needed for that: the existing
    rule rejects `pointClick` on any chart with a `variant`.
- **D2 — YoY is a pivot.** `pivot` gains two optional props:
  - `sort: "total" | "key-desc" | "key-asc" | "source"`: row order. Default `"total"` (today's behaviour).
  - `mutedRows: string[]`: row keys drawn muted (the legacy `tr.prior-row`), e.g. `["2025"]`. Max 12 items.
  - Column order: the existing lexicographic sort stays; the INSTRUCTIONS tell the model to send months as ISO dates
    (`2026-01-01`), which already sort and shorten correctly. No `columnOrder` prop (§8 Q3, decided).
  - Rejected alternative: a `KPICard`/`Chart` YoY mode. the legacy-report author draws a table, and a pivot is already a table.
- **D3 — One new gate, `micro-charts`, for D1 and D2.** Same pattern as FEAT-977: the full contract carries the new
  values; `offered_schema()` strips them while the gate is closed; the gate opens in a one-line follow-up after
  navigator-svelte FEAT-1093 merges. Reason: an older renderer draws an unknown variant as a full ECharts bar chart
  (`Chart.svelte:398-403` only branches on `ranked`/`split`), a plausible-looking but wrong widget.
- **D4 — Open `ratio-subtotals` and `grouped-interactions`** in `ENABLED_FEATURES` (`parrot/_interactions.py:39`)
  after navigator-svelte FEAT-1094 merges. Each gate is its own task so either can open alone. No schema change:
  the vocabulary already exists (`parrot/datatable.py:75-88`, `:132-146`).
- **D5 — One export.** Everything that is open at export time ships in one catalog minor. If FEAT-1094 lands first,
  D4 may ship in its own minor; the order does not matter.

---

## 2. Architectural Design

### 2.1 Chart variants — `models/outputs.py`
`StructuredChartConfig.variant` (`models/outputs.py:544`) widens its `Literal` to
`["half", "split", "ranked", "minibars", "dots", "thermometer"]`; its description lists the three new values. The
`limit` description (`:551`) becomes "Top-N for `ranked` and `minibars`". The Chart catalog schema is derived from
this model (the string `"ranked"` exists only at `models/outputs.py:544` in Python), so no hand-written schema
changes. The INSTRUCTIONS line in `parrot/chart.py:59` and the guide line in `parrot/guide.py:92` gain the new values
inside a `⟦micro-charts|…⟧` gated segment, so they only appear when the gate is open (`render_instructions`,
`parrot/_interactions.py:418`).

### 2.2 Pivot props — `parrot/datatable.py`
`pivot.properties` (`parrot/datatable.py:89-99`) gains `sort` (enum above) and `mutedRows`
(`{"type": "array", "items": {"type": "string"}, "maxItems": 12}`). `additionalProperties: False` stays.

### 2.3 Gate — `parrot/_interactions.py`
- New constant next to `RATIO_SUBTOTALS`/`GROUPED_INTERACTIONS` (`:61`, `:63`):
  `MICRO_CHARTS: Final[str] = "micro-charts"`.
- `offered_schema()` (`:362`) gets two branches, written like the existing DataTable ones (`:396-410`):
  - `Chart` and gate closed: remove the three values from the `variant` enum (the model emits
    `anyOf[0].enum`; report-builder reads it the same way, `tests/test_system_a_tables_from_artifact.py:44` there).
  - `DataTable` and gate closed: pop `sort` and `mutedRows` from `pivot.properties`.
- `_conformance.py` soft validator: when the gate is closed, an LLM-authored chart with one of the three variants
  drops `variant` with a finding (it then renders as a plain chart), and `pivot.sort`/`pivot.mutedRows` are stripped.
  Same treatment as the closed `indicator` format (`_conformance.py` "kind == indicator and GROUPED_INTERACTIONS not
  in ENABLED_FEATURES").

### 2.4 Gate openings
`ENABLED_FEATURES` (`parrot/_interactions.py:39`) is extended, never replaced: one task adds `"ratio-subtotals"`,
one adds `"grouped-interactions"`, one adds `"micro-charts"`. Each updates the comment block above it (`:36-38`) with
the navigator-svelte PR that unblocked it, and flips the closed-gate assertions that pin today's state:
`tests/outputs/a2ui/catalog/test_export_artifact.py:399-402` (asserts `"ratio"`, `"numerator"`, `"indicator"` are
absent from the artifact).

### 2.5 Guide budget
`GUIDE_MAX_CHARS` is 10 500 (`parrot/guide.py:20`) and FEAT-979 had to trim wording to stay under it
(ai-parrot commit `ff915cdc09`). New guide text is one short clause per variant, gated; measure it in every phase.

---

## 3. Module Breakdown

| # | Module | Files | Depends on |
|---|---|---|---|
| M1 | Chart variants in the model + gated INSTRUCTIONS/guide text | `models/outputs.py`, `parrot/chart.py`, `parrot/guide.py` | — |
| M2 | Pivot `sort` / `mutedRows` | `parrot/datatable.py` | — |
| M3 | `micro-charts` gate: constant, `offered_schema` branches, soft-validator stripping | `parrot/_interactions.py`, `_conformance.py` | M1, M2 |
| M4a | Open `ratio-subtotals` | `parrot/_interactions.py`, tests | navigator-svelte FEAT-1094 merged |
| M4b | Open `grouped-interactions` | `parrot/_interactions.py`, tests | navigator-svelte FEAT-1094 merged |
| M4c | Open `micro-charts` | `parrot/_interactions.py`, tests | M3 + navigator-svelte FEAT-1093 merged |
| M5 | Bump `PARROT_CATALOG_VERSION` (`catalog/base.py:56`) to the next minor and re-export (`python -m parrot.outputs.a2ui.catalog.export --write …`, then `--check`) | `catalog/base.py`, `parrot/spec/parrot_catalog.json`, `parrot/spec/version.lock` | the gates that are open at that moment |

M1–M3 can merge before any renderer work; they are invisible while the gate is closed. M4a/M4b/M4c are one-line
changes plus test flips, and each waits for its renderer PR.

---

## 4. Test Specification

New tests live next to the FEAT-977 ones (`tests/outputs/a2ui/catalog/`):

- `test_micro_charts.py`
  - gate closed: `offered_schema("Chart", …)` has no `minibars`/`dots`/`thermometer`; `offered_schema("DataTable", …)`
    has no `pivot.sort`/`pivot.mutedRows`; an LLM envelope using them validates with a finding and the props stripped.
  - gate open (`monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"micro-charts"})`, the pattern in
    `test_conformance_filterbar.py:68`): the three variants and both pivot props validate; `pointClick` on a
    `minibars` chart is still rejected ("variant … emits no clicks").
  - `render_instructions` hides the gated clause when closed and shows it when open.
  - guide length ≤ `GUIDE_MAX_CHARS` with the gate open and closed.
- Gate-opening tasks: the existing closed-state tests in `test_ratio_measure.py` and `test_grouped_interactions.py`
  keep passing (they set the gate explicitly); `test_export_artifact.py:399-402` flips to assert presence.
- `tests/outputs/a2ui/conftest.py:76` (the "every gate open" set) gains `"micro-charts"`.

Rule 6 note: these are schema/validator tests over plain dicts and the real exported artifact; no request/session
doubles are involved.

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_micro_charts.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_ratio_measure.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_grouped_interactions.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_interactions.py
markers: none

## 5. Acceptance Criteria

1. With `micro-charts` closed, the exported artifact is byte-identical to today's
   (M1–M3 are invisible), and `version.lock` is not bumped by M1–M3 alone.
2. With `micro-charts` open, the artifact offers `Chart.variant` ∋ `minibars`, `dots`, `thermometer` and
   `pivot.sort`, `pivot.mutedRows`; none of them accepts `pointClick`.
3. After M4a/M4b, the artifact offers `aggregate: "ratio"` with `numerator`/`denominator`, the `indicator` format, and
   accepts `rowClick` on a `grouped` table; pivot and server-paged tables still reject `rowClick`.
4. Each gate opening names the navigator-svelte PR that unblocked it, in the `ENABLED_FEATURES` comment.
5. Guide length stays ≤ `GUIDE_MAX_CHARS` in every phase.

---

## 6. Codebase Contract (verified on `origin/dev` `23612825cd`)

**Verified symbols / anchors**
- `models/outputs.py:544` — `variant: Optional[Literal["half", "split", "ranked"]] = Field(`
- `models/outputs.py:551` — `limit: Optional[int] = Field(default=None, ge=1, description="Top-N for the `ranked` variant.")`
- `outputs/a2ui/catalog/parrot/_interactions.py:39` — `ENABLED_FEATURES: frozenset[str] = frozenset({"cross-filter", "filterbar-v2", "nested-grouping", "overlays"})`
- `…/_interactions.py:61` — `RATIO_SUBTOTALS: Final[str] = "ratio-subtotals"`
- `…/_interactions.py:63` — `GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"`
- `…/_interactions.py:356` — `def _is_indicator_branch(branch: dict[str, Any]) -> bool:`
- `…/_interactions.py:362` — `def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:`
- `…/_interactions.py:418` — `def render_instructions(text: str) -> str:`
- `outputs/a2ui/catalog/parrot/datatable.py:75` — measures `"aggregate": {"enum": ["sum", "count", "avg", "min", "max", "ratio"]}`
- `…/datatable.py:89` — `"pivot": {`; `:97` — `"aggregate": {"enum": ["sum", "count", "avg", "min", "max"]},`
- `…/datatable.py:138` — `"kind": {"const": "indicator"},`
- `outputs/a2ui/catalog/parrot/chart.py:59` — `"('half' gauge only | 'split' segmented bar | 'ranked' top-N list) and `limit` (>= 1, with ranked). "`
- `outputs/a2ui/catalog/parrot/guide.py:20` — `GUIDE_MAX_CHARS: Final[int] = 10_500`
- `…/guide.py:92` — `"'split' for status proportions; 'ranked' for top-N.",`
- `outputs/a2ui/catalog/_conformance.py:606` — `grouped_ok = variant == "grouped" and _ix.GROUPED_INTERACTIONS in _ix.ENABLED_FEATURES`
- `outputs/a2ui/catalog/base.py:56` — `PARROT_CATALOG_VERSION: Final[str] = "1.7.0"`
- `outputs/a2ui/catalog/parrot/spec/version.lock` — `"version": "1.7.0"`
- tests: `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py:399-402`,
  `test_grouped_interactions.py`, `test_ratio_measure.py`, `packages/ai-parrot/tests/outputs/a2ui/conftest.py:76`

**Edit Sites** (`grep -c` on `23612825cd`)

| Pattern | File | Count |
|---|---|---|
| `ENABLED_FEATURES: frozenset` | `parrot/_interactions.py` | 1 |
| `"ranked"` | `models/outputs.py` | 1 |
| `'ranked' top-N list` | `parrot/chart.py` | 1 |
| `'ranked' for top-N` | `parrot/guide.py` | 1 |
| `grouped_ok = ` | `_conformance.py` | 1 |
| `RATIO_SUBTOTALS not in _ix.ENABLED_FEATURES` | `_conformance.py` | 1 |
| `GROUPED_INTERACTIONS not in _ix.ENABLED_FEATURES` | `_conformance.py` | 1 |

**Does not exist** (counts are 0 under `outputs/a2ui/` and `models/outputs.py` on `23612825cd`):
`minibars`, `thermometer`, `"dots"`, `mutedRows`, `micro-charts`, `MICRO_CHARTS`. Do not import or reference
them before M1/M3 create them.

---

## 7. Implementation Notes & Constraints

- The parallel 2026-12-06 reservations `a2ui-catalog-drill-navigation`, `a2ui-page-finish-catalog`,
  `a2ui-map-regions-catalog` and `a2ui-photo-gallery` (ai-parrot commits `75f988b0be`, `3dec19970d`, `acf94f8402`,
  `8af215581c`) may edit `models/outputs.py`, `parrot/chart.py`, `parrot/guide.py` and the artifact. Rebase before M5
  and re-measure the guide; export once.
- Opening `grouped-interactions` makes grouped `rowClick` valid. If the drill-navigation spec defines its own grouped
  click contract, the two must agree on `/$event/row` (FEAT-977 D8: group columns down to the clicked level).

## 8. Open Questions (the maintainers)

- [x] **Q1 — Variants vs. a new `MicroChart` component.** Recommendation: variants (D1). They reuse `x`/`y`/`limit`/
  `thresholds`, the "no clicks" rule and the renderer dispatch that `ranked`/`split` already use. **Accepted by the maintainers, 2026-12-06.**
- [x] **Q2 — Gate `micro-charts`, or ship D1/D2 ungated?** Recommendation: gate (D3). An old renderer draws
  `minibars` as a full bar chart, which is wrong-but-plausible; that is the reason FEAT-977 gated ratio. **Accepted by the maintainers, 2026-12-06.**
- [x] **Q3 — YoY column order: ISO months only, or add `pivot.columnOrder: "sorted" | "source"`?** Recommendation:
  ISO months (D2), no new prop; revisit only if a dashboard needs non-date columns in a custom order. **Accepted by the maintainers, 2026-12-06.**
- [x] **Q4 — `dots` tone without `thresholds`: sign of `y[0]` (the legacy rule)?** Recommendation: yes; `thresholds`
  overrides it. **Accepted by the maintainers, 2026-12-06.**
- [x] **Q5 — `thermometer` fill without `valueFormat: "percent"`: `y / max(y)`?** Recommendation: yes; a fixed target
  per tube is out (it would need a second column, and no the legacy-report author dashboard uses one). **Accepted by the maintainers, 2026-12-06.**
- [x] **Q6 — `minibars` default `limit`: 3?** Recommendation: 3 (the legacy "Top 3 market lift"); `ranked` keeps 10. **Accepted by the maintainers, 2026-12-06.**

## 9. Design Research Cross-Check
Not run. the maintainers approved the spec on 2026-12-06 without it; a Codex review of the implementation runs at
`/sdd-codereview` time instead.

## 10. Documentation / Report-builder note
navigator-report-builder needs no code change: `reportbuilder/design/system_a.py:155` reads
`CHART_VARIANTS = _enum("Chart", "variant")` from the vendored artifact, so it learns the new variants on its next
re-vendor. Its `tests/test_system_a_authoring.py:205` (`for variant in ("split", "ranked", "half")`) keeps passing;
extending it to the new variants is optional.

## Design Compliance (ARCHITECTURE.md)
- [x] R1 Library-first: reuses the FEAT-977 gate machinery (`offered_schema`, `render_instructions`, the soft
      validator) and the existing `Chart.variant`/`limit`/`thresholds` props. No new helper.
- [x] R1 Repo reuse: searched `outputs/a2ui` and `models/outputs.py` for the new names (all 0, §6).
- [x] R2 Endpoints: N/A (catalog schema only).
- [x] R2 Plain-handler module touched: N/A.
- [x] R3 app.py delta: N/A.
- [x] R4 Complexity: each `offered_schema` branch is a short `if`, like the existing four; to be checked with
      `ruff`/`flake8` in M3.
- [x] R5 Layering: schema (model/catalog) → gate (`_interactions`) → validator (`_conformance`); no cross-layer logic.
- [x] R6 Test doubles: none; schema tests over real dicts and the exported artifact.

## Revision History
- 2026-12-06 — draft (Claude), from the 2026-12-06 re-audit groups 4 and 5.
- 2026-12-06 — approved (the maintainers): Q1–Q6 accepted as recommended (variants, `micro-charts` gate, ISO month order,
  `dots` tone from sign with `thresholds` overriding, `thermometer` fill = value / max(y) unless percent, `minibars`
  default limit 3). Parallel-build sequencing: M1–M3 are implementable now; the gate openings (M4a/M4b/M4c) and the
  version bump + export (M5) are `blocked-external` (catalog version sequencing, decided by the maintainers after the parallel
  build). M1 ships with M3's Chart branch and M2 with M3's DataTable branch, so the committed artifact stays fresh
  after every task.
