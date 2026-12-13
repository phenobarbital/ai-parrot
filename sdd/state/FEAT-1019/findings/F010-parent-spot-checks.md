---
id: F010
query_id: Q024,Q034,Q037,Q040
type: grep
intent: "Parent spot-check of cross-lane follow-ups: semantic_metric executor, shape emitter, agent hooks, working-memory ops, Prophet/stat-test return shapes, EDA fields"
executed_at: 2026-12-12T02:40:00Z
duration_ms: 0
parent_id: FC-005
depth: 2
merged_from: [FC-010]
---

# F010 — Spot-checks: `semantic_metric` metrics cannot execute; stat tests return prose; Prophet already returns rows; EDA has top-5 values and duplicates

## Summary

One chained grep resolved seven cross-lane follow-ups. `executor_for` raises `MetricSourceUnavailable` for `semantic_metric` sources, so the
metric registry does NOT yet delegate to the semantic layer. `metrics/shapes.py` builds charts with the plain `build_chart` / `build_surface`
builders (no `StructuredChartConfig`, no `chart_to_surface`). `StatisticalTestsTool` returns `ToolResult(success=True, result="\n".join(lines))`
— prose, with no Levene / Welch / multiple-testing / confidence-interval code in the file. `ProphetForecastTool` already returns the forecast
rows (`forecast.to_dict(orient="records")`, `forecast_columns`) inside a `ToolResult`, next to its PNG. The working-memory DSL has
`CORRELATE`, `GROUP_CORRELATE`, `DESCRIBE` operations. DatasetManager EDA computes duplicate rows and per-column top-5 `value_counts`.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/executors.py`
  lines: 314-323
  symbol: `executor_for`
  excerpt: |
    """Dispatch on ``source.kind``; ``semantic_metric`` raises ``MetricSourceUnavailable`` (FEAT-704)."""
    if source.kind == "semantic_metric":
        raise MetricSourceUnavailable("semantic_metric sources are reserved for FEAT-704 and cannot run here")


- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/shapes.py`
  lines: 21-21
  symbol: (import)
  excerpt: |
    from parrot.outputs.a2ui.builders import build_chart, build_datatable, build_surface


- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/shapes.py`
  lines: 141-198
  symbol: `build_metric_envelope`


- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 1721-1721
  symbol: `_route_data_tools`


- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 1835-1835
  symbol: `_guard_answer`


- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 3140-3140
  symbol: `_collect_deferred_data_tools`


- path: `packages/ai-parrot/src/parrot/tools/working_memory/models.py`
  lines: 35-104
  symbol: `OperationType`, `OperationSpecInput`
  excerpt: |
    CORRELATE = "correlate"  ...  GROUP_CORRELATE = "group_correlate"  DESCRIBE = "describe"


- path: `packages/ai-parrot/src/parrot/tools/working_memory/internals.py`
  lines: 664-757
  symbol: `_exec_correlate`, `_exec_group_correlate`, `_exec_describe`


- path: `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py`
  lines: 112-175
  symbol: `_execute`
  excerpt: |
    return ToolResult( ... "forecast": forecast.to_dict(orient="records"), "forecast_columns": list(forecast.columns),


- path: `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py`
  lines: 152-338
  symbol: `_run_ttest`
  excerpt: |
    return ToolResult(success=True, result="\n".join(lines))


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2901-2971
  symbol: `_generate_eda_summary`, `_generate_column_statistics`, `_compute_single_column_stats`
  excerpt: |
    "duplicate_rows": self._safe_duplicate_count(df),
    "most_common": value_counts.head(5).to_dict(),

## Notes

<!-- from FC-010 -->
- RESOLVES FW-003 vs FC-005: `SemanticMetricSource` is declared but not executable → bridging `parrot.metrics` to `parrot.semantic` is one
  missing executor, not an existing capability.
- A grep of `statistical_tests.py` for `levene|multipletests|confidence|ci_|welch|equal_var` returned no line: the methodology gap of the
  reference report (auto-selection, corrections, CI) is real even though the tool exists.
- Three chart producers exist or are proposed: LLM structured output (`StructuredChartConfig`), `metrics/shapes.py` (`build_chart`), and the
  drafted `VizToolkit` (`chart_to_surface`). Only the first and third carry the rich Chart props.
- `grep -n "SkillRegistryMixin" bots/data.py` returned no line: PandasAgent itself has no skills mixin (composition happens in subclasses).
- A grep for `CATALOG_VERSION|_GATES` in `catalog/__init__.py` returned nothing: the gate mechanism FG-003 describes is NOT located by this
  check; its symbol names are unverified.
- No `class Porygon` under `packages/*/src` or `agents/` by file-name grep (only a test file mentions it): the Porygon composition in
  `wiki/bots/pandas-agent-capabilities.md` is documentation, its source location is unverified.
