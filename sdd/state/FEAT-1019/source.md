---
kind: inline
jira_key: null
fetched_at: 2026-12-12T01:02:20Z
summary_oneline: DataAnalystAgent híbrido tools-first (análisis, forecasting, capa semántica, data-catalog) + vocabulario analítico de Chart, priorizando reuso
---

# Source (inline, user request)

> data-analyst-agent -- Usar @artifacts/analysis/DataAnalystAgent.md como referencia de investigacion para construir un agente hibrido con prioridad a las herramientas, skills y funcionalidades de analysis, forecasting, capa semántica y data-catalog integrados, hacer uso de @artifacts/analysis/VizToolkit.proposa.md para la construcción de un vocabulario analitico de visualizacion de entidades, todo esto debe investigarse contra el codebase actual, enfocandose en la no-inversión en nuevo código, en la reutilización del código y/o en el refactor para ampliar funcionalidades antes de construir algo nuevo.

## Reference documents (read in full, not copied here)

- `artifacts/analysis/DataAnalystAgent.md` — research report. Recommends a tools-first hybrid: single-loop agent,
  6–8 deterministic toolkits (Profiling, Query/Metrics, Stats, Forecast, Anomaly/Drivers, Viz, Report) over
  DatasetManager handles, `ToolResult`/`ArtifactStore`/`Provenance` envelope, DatasetCard, numeric Verifier,
  SKILL.md methodology layer, PythonREPLTool as escape hatch, `parrot.metrics` as canonical semantic catalog.
  Its own caveat: the codebase was NOT read directly (PR/commit descriptions only).
- `artifacts/analysis/VizToolkit.proposa.md` — draft spec, verified against commit `5f600de`. Extends
  `StructuredChartConfig` (bands, annotations, seriesStyles, boxplot), adds `ChartHint`/`select_chart`/
  `validate_chart_data`/`VizToolkit.build_chart`, `DatasetEntry.chart_hint`, renderer capability flags.
  Wire stays semantic A2UI (no Vega-Lite/Plotly/ECharts specs).

## Explicit constraint from the requester

Investigate against the CURRENT codebase; prefer no new code → reuse → refactor-to-extend → build new, in that order.
