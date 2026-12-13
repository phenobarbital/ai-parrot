---
id: FW-008
query_id: Q017
type: wiki_query
intent: "Existing statistical / forecasting / anomaly tools anywhere in parrot_tools (Q017)."
executed_at: 2026-12-12T01:19:00Z
duration_ms: 0
parent_id: null
depth: 2
---

# FW-008 — Forecasting exists as `ProphetForecastTool` (wired into PandasAgent, returns plots); `WhatIfToolkit` covers scenario simulation; the wiki shows no hypothesis-test, anomaly, changepoint or decomposition tool

## Summary

`packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py` defines `ProphetForecastTool` ("Generate time series forecasts with Facebook Prophet and return plots") with `ProphetForecastArgs(dataframe, ds_column, y_column, periods=365, freq="D", include_history=True)`, a `context_provider` hook and `_save_forecast_plot` (image output). `PandasAgent` resolves and syncs it per request (`_get_prophet_tool`, `_prophet_context`, `_sync_prophet_tool`). A `WhatIfToolkit` (scenario state, actions, constraints, `simulate` with DatasetManager integration; spec `whatif-toolkit-decomposition`) exists in `parrot_tools`. Wiki queries for "forecast anomaly hypothesis test toolkit" returned only Prophet symbols and test stubs — no statsforecast, statsmodels-based, anomaly or changepoint tool surfaced.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py`
  symbol: `ProphetForecastArgs`
  lines: 24-56
  wiki_page_id: sym:packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py#ProphetForecastArgs (score 0.46)
  excerpt: |
    class ProphetForecastArgs(AbstractToolArgsSchema):
        dataframe: str; ds_column: str; y_column: str
        periods: int = Field(365, ge=1); freq: str = Field("D", min_length=1); include_history: bool = True

- path: `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py`
  symbol: `ProphetForecastTool`
  wiki_page_id: file:packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py
  excerpt: |
    class ProphetForecastTool: Generate time series forecasts with Facebook Prophet and return plots.
        def __init__(self, dataframes, alias_map, context_provider)
        def _run_forecast(self, args, dataframes, alias_map)
        def _save_forecast_plot(self, model, forecast, dataframe_name)

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent._sync_prophet_tool`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._sync_prophet_tool (score 0.76)
  excerpt: |
    Synchronize ProphetForecastTool with the agent's own dataframes and aliases.

- path: `packages/ai-parrot-tools/tests/test_whatif_resolution.py`
  symbol: `test_whatif_resolution` (module)
  wiki_page_id: file:packages/ai-parrot-tools/tests/test_whatif_resolution.py (score 0.68)
  excerpt: |
    Tests for WhatIfToolkit dataset resolution (names, aliases, casing).

- path: `sdd/specs/whatif-toolkit-decomposition.spec.md`
  symbol: `whatif-toolkit-decomposition`
  excerpt: |
    (present in sdd/specs and sdd/tasks/index — listing only; not read)

## Notes

- **Extend, not new**: a forecast tool, its Pydantic args, the per-request dataframe/alias resolution and its PandasAgent wiring already exist. The report's ForecastToolkit requirements that Prophet's tool lacks (from the outline): mandatory seasonal-naive baseline, rolling-origin CV, MASE/WAPE selection, panel (`id_cols`), prediction-interval *columns* returned as a table (it returns a plot → matplotlib-style image, which the conventions forbid for charts and the VizToolkit replaces with `yhat`/`lo_95`/`hi_95` columns + `ChartHint`). The cheapest path is a second engine behind the same tool contract/wiring (statsforecast as the report recommends) or a refactor of this tool to return a frame + hint; replacing vs. keeping Prophet is a decision.
- The report lists Prophet as "not needed if Nixtla is used" without knowing it is already a dependency and a wired tool — a removal/migration question, not a greenfield one.
- **New (no existing code found via wiki)**: hypothesis tests with deterministic test selection, effect size + CI, multiple-testing correction, anomaly detection (STL+MAD), changepoints, series decomposition. Absence is wiki-level evidence only.
- `WhatIfToolkit` is adjacent (scenario simulation), not a substitute for stats; memory `mem-3aaabee88dcd` records that its nested-Pydantic inputs crashed on LLM-shaped dict payloads — a pattern warning for the report's deeply nested `ForecastInput(series=SeriesSpec(dataset=DatasetRef(...)))` contracts.
- [cross-lane: type=grep, intent=which of prophet / statsmodels / scipy / statsforecast / duckdb / polars / pandera / ruptures are declared in any packages/*/pyproject.toml (and in which extra)]
- [cross-lane: type=grep, intent=grep parrot_tools for ttest|mannwhitney|shapiro|seasonal_decompose|STL|anomal|changepoint to confirm absence]
