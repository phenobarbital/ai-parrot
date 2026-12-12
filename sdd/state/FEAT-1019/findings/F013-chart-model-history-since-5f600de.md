---
id: F013
query_id: Q043
type: git_log
intent: "Recent activity on Chart model + chart catalog component + echarts renderer since 5f600de."
executed_at: 2026-12-12T01:12:00Z
duration_ms: 1200
parent_id: null
depth: 0
merged_from: [FG-003]
---

# F013 — Chart model / catalog / renderer changes since `5f600de`

## Summary

`5f600debe7` (2026-12-02, merge of PR #2218) is an ancestor of HEAD; HEAD is 3043 commits ahead (all refs incl. merged branches).
15 non-merge commits touched `models/outputs.py` and `catalog/parrot/chart.py` since then, from six merged a2ui-catalog features
(FEAT-950, 977, 982, 983, 984, 985). `outputs.py` grew +212 lines, `chart.py` +34. `echarts.py` has **no** commits in the range.
`StructuredChartConfig` gained many optional props (System A interactions, notation, styling, variants, tone/legendValues, parity fields, drill).

## Citations

- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  commit: `00a70cd0e8` 2026-12-03 — feat(a2ui-catalog-system-a-interactions): TASK-5967 — Chart and Map System A props (+50)

- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  commits: `de1abeff8a` (TASK-6145 KPI and Chart notation props, +14), `a63832725b` (TASK-6146 chart styling props, +17), `5af6767950` (TASK-6148 map sizeField/colorField) 2026-12-05

- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  commits: `2b056fac46` (TASK-6171 MapLayer region fields), `13546369f3` (TASK-6165 micro-charts gate + Chart variants) 2026-12-06

- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  commits: `f2a6677a61` (TASK-6190 parity model fields, +80), `8faff0fa28` (TASK-6195 KPI sparkline, chart tone/legendValues, overlay args), `54551e4039` (TASK-6197 map parity props) 2026-12-07

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
  commits: `844eefd186` (TASK-6177 Chart.drill schema, DRILL_INVALID), `e6726e1d7d` / `9f2a621df7` (TASK-6179 gated guide text), `9f4ad7b94e` (TASK-6199 gated parity guide segments), `ebd0366e29` (gate interaction prose in INSTRUCTIONS) 2026-12-03..07

- diffstat `5f600de..HEAD`:
  `packages/ai-parrot/src/parrot/models/outputs.py` +212 · `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` +404 ·
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` +69 · `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` +34 ·
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py` +49 · `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py` +10 ·
  `packages/ai-parrot/src/parrot/tools/toolkit.py` +30

- unchanged since `5f600de` (absent from the diffstat):
  `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/adapters/structured.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/dsl.py`,
  `packages/ai-parrot/src/parrot/metrics/models.py`

## Notes

<!-- from FG-003 -->
- **VizToolkit §6 anchors**: stale for `outputs.py` (:304 / :333 / :334 / :337 / :392 / :412), `chart.py` (:26 / :32 / :61),
  `catalog/__init__.py` (:111 / :763 / :912), `catalog/base.py` (:82), `builders.py` (:605 / :681 — shifted ≤10 lines),
  `linked/models.py` (:207, and `LinkedDataSource` itself changed: FEAT-972 *a2ui-linked-host-source* added a host source, so
  "kind only admits query_slug" must be re-verified), `tools/toolkit.py` (:225). Still valid as written: `echarts.py` (:76 / :93 / :107),
  `adapters/structured.py` (:67 / :77 / :176), `renderers/__init__.py` (:51 / :75), `linked/dsl.py` (:34 / :144), `metrics/models.py` (:179).
- The catalog introduced a **gate mechanism** (cross-filter, micro-charts, map-regions, overlays, dashboard-parity gates; catalog
  version now ≥1.8.0) and gated INSTRUCTIONS prose. New Chart vocabulary (bands / annotations / seriesStyles / boxplot) should be
  added the same way (a gate + version bump), which the VizToolkit draft does not mention.
- Possible overlap to check before adding fields: "thresholds", "endLabels", "variant", "notation", "tone" already exist on Chart
  (TASK-5967 / 6145 / 6146 / 6165 / 6195) — `thresholds` may already cover `annotation.role=threshold|reference`; "Chart variants"
  (micro-charts) may cover sparkline-like needs. `validate_envelope` grew +404 lines, so M10's insertion point must be re-read.
- [cross-lane: type=read, intent=StructuredChartConfig at HEAD — list every field added since 5f600de (thresholds, endLabels, variant, notation, tone, legendValues, drill, interactions) and map them against proposed bands/annotations/seriesStyles/box]
- [cross-lane: type=grep, intent=catalog gate mechanism (gate names, version constant) in outputs/a2ui/catalog/__init__.py and LinkedDataSource.kind after FEAT-972]
