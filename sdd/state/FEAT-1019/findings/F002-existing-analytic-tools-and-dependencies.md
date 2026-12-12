---
id: F002
query_id: Q033,Q034
type: grep
intent: "Existing analytic code in tools (stats tests, forecasting, anomaly, correlation, profiling) and which analysis libs are already declared"
executed_at: 2026-12-12T02:12:00Z
duration_ms: 0
parent_id: null
depth: 2
merged_from: [FC-002, FW-008]
---

# F002 — ai-parrot-tools already ships a stats / forecast / EDA tool family, registered in TOOL_REGISTRY, with `stats` and `forecasting` extras

## Summary

The reference doc proposes building Stats/Forecast/Profiling toolkits from scratch. At HEAD `parrot_tools` already contains nine single-purpose
analytic `AbstractTool`s — hypothesis tests (scipy), regression (numpy+scipy), correlation, seasonality/stationarity (statsmodels ADF+KPSS+
`seasonal_decompose`), Prophet forecasting, quick EDA (incl. outlier detection via IQR/z-score/IsolationForest and semantic type suggestion),
ydata-profiling report, sensitivity, Monte Carlo, break-even, what-if — all in `TOOL_REGISTRY`. `ai-parrot-tools` declares extras
`stats = ["scipy>=1.11", "statsmodels>=0.14"]` and `forecasting = ["prophet==1.2.1"]`. They are heterogeneous: some return `ToolResult`, some a
bare dict; they resolve frames from `_parent_agent.dataframes` or an injected dict (not DatasetManager handles); two write PNG/HTML files; none
auto-selects a test, corrects for multiple comparisons, reports CIs, or validates against a baseline. Not declared anywhere: statsforecast,
polars, pandera, ruptures, pingouin (0 matches in any `pyproject.toml`). duckdb is an optional extra in core and in ai-parrot-semantic.

`packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py` defines `ProphetForecastTool` ("Generate time series forecasts with Facebook Prophet and return plots") with `ProphetForecastArgs(dataframe, ds_column, y_column, periods=365, freq="D", include_history=True)`, a `context_provider` hook and `_save_forecast_plot` (image output). `PandasAgent` resolves and syncs it per request (`_get_prophet_tool`, `_prophet_context`, `_sync_prophet_tool`). A `WhatIfToolkit` (scenario state, actions, constraints, `simulate` with DatasetManager integration; spec `whatif-toolkit-decomposition`) exists in `parrot_tools`. Wiki queries for "forecast anomaly hypothesis test toolkit" returned only Prophet symbols and test stubs — no statsforecast, statsmodels-based, anomaly or changepoint tool surfaced.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py`
  lines: 17-74
  symbol: `StatisticalTestInput`, `TEST_DISPATCH`, `StatisticalTestsTool`
  excerpt: |
    test_type: str = Field(description="Test type: 'ttest', 'anova', 'chi_square', 'mann_whitney', 'kruskal_wallis', 'normality'")
    alpha: float = Field(default=0.05, ...)
    TEST_DISPATCH = {"ttest": "_run_ttest", "anova": "_run_anova", "chi_square": "_run_chi_square",
                     "mann_whitney": "_run_mann_whitney", "kruskal_wallis": "_run_kruskal_wallis", "normality": "_run_normality"}


- path: `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py`
  lines: 75-81
  symbol: `StatisticalTestsTool._get_dataframe`
  excerpt: |
    if self._parent_agent and hasattr(self._parent_agent, "dataframes"):
        df = self._parent_agent.dataframes.get(df_name)


- path: `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py`
  lines: 106-116
  symbol: `StatisticalTestsTool._cohens_d`, `_eta_squared`


- path: `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py`
  lines: 150-320
  symbol: `_run_ttest`, `_run_anova`, `_run_chi_square`, `_run_mann_whitney`, `_run_kruskal_wallis`, `_run_normality`
  excerpt: |
    stat, p_value = scipy_stats.ttest_ind(g1, g2, alternative=input_data.alternative)
    f_stat, p_value = scipy_stats.f_oneway(*groups)
    stat, p_value = scipy_stats.shapiro(data)


- path: `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py`
  lines: 24-160
  symbol: `ProphetForecastArgs`, `ProphetForecastTool`
  excerpt: |
    dataframe: str; ds_column: str; y_column: str; periods: int = 365; freq: str = "D"; include_history: bool = True
    name = "prophet_forecast"
    return await loop.run_in_executor(None, self._run_forecast, args, dataframes, alias_map)
    from prophet import Prophet  # lazy


- path: `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py`
  lines: 236-243
  symbol: `ProphetForecastTool._save_forecast_plot`
  excerpt: |
    filename = f"prophet_forecast_{dataframe_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"


- path: `packages/ai-parrot-tools/src/parrot_tools/seasonaldetection.py`
  lines: 21-22
  symbol: (imports)
  excerpt: |
    from statsmodels.tsa.stattools import acf, adfuller, kpss, pacf
    from statsmodels.tsa.seasonal import seasonal_decompose


- path: `packages/ai-parrot-tools/src/parrot_tools/seasonaldetection.py`
  lines: 90-581
  symbol: `SeasonalDetectionTool` (`_perform_adf_test` L240, `_perform_kpss_test` L294, `_perform_seasonal_decomposition` L349, `_infer_frequency` L398, `_execute` L581 → `Dict[str, Any]`)


- path: `packages/ai-parrot-tools/src/parrot_tools/regression_analysis.py`
  lines: 16-141
  symbol: `RegressionInput`, `RegressionAnalysisTool` (`_fit_linear` L66, `_predict_with_ci` L120)


- path: `packages/ai-parrot-tools/src/parrot_tools/correlationanalysis.py`
  lines: 84-260
  symbol: `CorrelationAnalysisTool` (name `correlation_analysis`; builds altair heatmap/bar)


- path: `packages/ai-parrot-tools/src/parrot_tools/quickeda.py`
  lines: 77-90
  symbol: `QuickEdaTool` (name `quick_eda`; HTML report with altair)


- path: `packages/ai-parrot-tools/src/parrot_tools/quickeda.py`
  lines: 798-899
  symbol: `EdaUtils.detect_outliers` (L802, methods iqr / zscore / IsolationForest L836), `EdaUtils.suggest_data_types` (L846), `EdaUtils.memory_usage_analysis` (L899)


- path: `packages/ai-parrot-tools/src/parrot_tools/edareport.py`
  lines: 9-118
  symbol: `EdaReportTool`
  excerpt: |
    from ydata_profiling import ProfileReport
    name: str = "eda_report"


- path: `packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py`
  lines: 42-42
  symbol: `SensitivityAnalysisTool`


- path: `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py`
  lines: 169-169
  symbol: `WhatIfToolkit`


- path: `packages/ai-parrot-tools/src/parrot_tools/chart.py`
  lines: 151-165
  symbol: `ChartTool` (name `generate_chart`; altair/plotly image output — NOT the A2UI path)


- path: `packages/ai-parrot-tools/src/parrot_tools/__init__.py`
  lines: 23-233
  symbol: `TOOL_REGISTRY`
  excerpt: |
    "correlation_analysis": "parrot_tools.correlationanalysis.CorrelationAnalysisTool",
    "eda_report": "parrot_tools.edareport.EdaReportTool",
    "metrics": "parrot_tools.metrics.toolkit.MetricsToolkit",
    "prophet_forecast": "parrot_tools.prophetforecast.ProphetForecastTool",
    "quick_eda": "parrot_tools.quickeda.QuickEdaTool",
    "regression_analysis": "parrot_tools.regression_analysis.RegressionAnalysisTool",
    "seasonal_detection": "parrot_tools.seasonaldetection.SeasonalDetectionTool",
    "sensitivity_analysis": "parrot_tools.sensitivity_analysis.SensitivityAnalysisTool",
    "statistical_tests": "parrot_tools.statistical_tests.StatisticalTestsTool",
    "montecarlo": ..., "breakeven": ..., "whatif": ..., "whatif_toolkit": ...


- path: `packages/ai-parrot-tools/pyproject.toml`
  lines: 60-115
  symbol: optional-dependencies
  excerpt: |
    analysis = ["pandas>=2.0", "numpy>=1.26", "autoviz>=0.1"]
    charts = ["altair>=5.0", "vl-convert-python>=1.0"]
    stats = ["scipy>=1.11", "statsmodels>=0.14"]
    forecasting = ["prophet==1.2.1"]


- path: `packages/ai-parrot/pyproject.toml`
  lines: 180-270
  symbol: dependencies / extras
  excerpt: |
    "pandas>=2.0.0",  "pyarrow>=25.0",
    duckdb = ["duckdb>=1.0"]   # In-process DuckDB engine (parrot.interfaces.duckdb_engine)


- path: `packages/ai-parrot-semantic/pyproject.toml`
  lines: 15-15
  symbol: extras
  excerpt: |
    duckdb = ["duckdb>=1.0"]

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

<!-- from FC-002 -->
- MAKES LARGELY UNNECESSARY (as new builds) DataAnalystAgent.md §7/§8 rows: `run_hypothesis_test` (→ `StatisticalTestsTool`),
  `decompose_series` + ADF/KPSS guardrail (→ `SeasonalDetectionTool`), `forecast` (→ `ProphetForecastTool`), regression OLS
  (→ `RegressionAnalysisTool`), `profile_dataset` depth=full (→ `EdaReportTool`/`QuickEdaTool`), outlier part of `detect_anomalies`
  (→ `EdaUtils.detect_outliers`). The gap is REFACTOR, not construction: (a) uniform `ToolResult` return, (b) frame resolution through
  DatasetManager instead of `_parent_agent.dataframes`, (c) the missing methodology: auto test selection, Levene/Welch, Holm/BH,
  CI + effect size as mandatory outputs, rolling-origin CV + seasonal-naive baseline, (d) data columns instead of PNG/HTML files.
- CONTRADICTS doc §7 recommendation "statsforecast as core / Prophet not needed": Prophet is the already-installed, already-wired forecaster;
  statsforecast would be a NEW dependency. Decision for the spec, not a given.
- CONFIRMS doc on ydata-profiling: `edareport.py:9` imports `ydata_profiling` at module top (the doc says the package is unmaintained,
  renamed fg-data-profiling) — an existing liability, independent of this feature.
- Only `PandasAgent` wires any of these by default (Prophet, WhatIf); the other seven are registry-only, i.e. opt-in per agent config.
- Negative checks run as uncut `grep -c`: `statsforecast|polars|pandera|ruptures|pingouin` over `packages/*/pyproject.toml` + root = 0 hits
  (root `pyproject.toml:148` has `numba>=0.57.0`).
- `IsolationForest` use needs scikit-learn, declared only in `ai-parrot-advisors` (`pyproject.toml:33`) — lazy import inside the function.
- [cross-lane: type=git_log, intent=age/last-touch of statistical_tests.py, regression_analysis.py, seasonaldetection.py — are they maintained or legacy?]
<!-- from FW-008 -->
- **Extend, not new**: a forecast tool, its Pydantic args, the per-request dataframe/alias resolution and its PandasAgent wiring already exist. The report's ForecastToolkit requirements that Prophet's tool lacks (from the outline): mandatory seasonal-naive baseline, rolling-origin CV, MASE/WAPE selection, panel (`id_cols`), prediction-interval *columns* returned as a table (it returns a plot → matplotlib-style image, which the conventions forbid for charts and the VizToolkit replaces with `yhat`/`lo_95`/`hi_95` columns + `ChartHint`). The cheapest path is a second engine behind the same tool contract/wiring (statsforecast as the report recommends) or a refactor of this tool to return a frame + hint; replacing vs. keeping Prophet is a decision.
- The report lists Prophet as "not needed if Nixtla is used" without knowing it is already a dependency and a wired tool — a removal/migration question, not a greenfield one.
- **New (no existing code found via wiki)**: hypothesis tests with deterministic test selection, effect size + CI, multiple-testing correction, anomaly detection (STL+MAD), changepoints, series decomposition. Absence is wiki-level evidence only.
- `WhatIfToolkit` is adjacent (scenario simulation), not a substitute for stats; memory `mem-3aaabee88dcd` records that its nested-Pydantic inputs crashed on LLM-shaped dict payloads — a pattern warning for the report's deeply nested `ForecastInput(series=SeriesSpec(dataset=DatasetRef(...)))` contracts.
- [cross-lane: type=grep, intent=which of prophet / statsmodels / scipy / statsforecast / duckdb / polars / pandera / ruptures are declared in any packages/*/pyproject.toml (and in which extra)]
- [cross-lane: type=grep, intent=grep parrot_tools for ttest|mannwhitney|shapiro|seasonal_decompose|STL|anomal|changepoint to confirm absence]
