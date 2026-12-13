---
id: FW-003
query_id: Q006
type: wiki_page
intent: "MetricsToolkit public surface (FEAT-756) and parrot.metrics core registry (Q006–Q007)."
executed_at: 2026-12-12T01:14:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-003 — FEAT-756 shipped (15/15): `MetricsToolkit` has list/describe/query/explain with periods, comparison and A2UI envelopes; `MetricDefinition` carries `unit`, dimensions, time spec and a default shape

## Summary

`sdd/tasks/index/metric-definition-registry.json` reports FEAT-756 complete (15 tasks done, 2026-10-28). `parrot_tools.metrics` lazily exports `MetricsToolkit`, `resolve_period`, `comparison_period`, `series_buckets`, `KPIFigures`, `aggregate`, `figures`, `build_metric_envelope`, `build_linked_metric_envelope` and three executors (`QuerySlugExecutor`, `TransformerExecutor`, `RecipeExecutor`). `MetricsToolkit.query_metric(metric_id, period, by, filters, compare, shape, linked, pin, title)` executes a metric with a breakdown dimension and a comparison period and returns the value plus a ready A2UI envelope; `explain_metric` is LLM-free. `parrot.metrics.models` declares `MetricDefinition`, `DimensionSpec`, `TimeSpec`, `PeriodBinding`, `ComparisonPolicy`, shape models (`KPICardShape`, `ChartShape`, `DataTableShape`, `MapShape`) and a reserved `SemanticMetricSource`.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  symbol: `MetricsToolkit.query_metric`
  wiki_page_id: file:packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py
  excerpt: |
    def query_metric(self, metric_id, period, by, filters, compare, shape, linked, pin, title):
        Execute a metric and return its value plus a ready A2UI envelope.

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  symbol: `MetricsToolkit.explain_metric`
  excerpt: |
    def explain_metric(self, metric_id): Explain how a metric is computed without calling an LLM.

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  symbol: `MetricsToolkit.list_metrics`
  excerpt: |
    def list_metrics(self, search, program): List the metrics visible in this tenant.

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/__init__.py`
  symbol: `_LAZY`
  wiki_page_id: file:packages/ai-parrot-tools/src/parrot_tools/metrics/__init__.py (score 0.86)
  excerpt: |
    "resolve_period": ".periods", "comparison_period": ".periods", "series_buckets": ".periods",
    "KPIFigures": ".shapes", "aggregate": ".shapes", "figures": ".shapes",
    "build_metric_envelope": ".shapes", "build_linked_metric_envelope": ".shapes",
    "QuerySlugExecutor": ".executors", "TransformerExecutor": ".executors", "RecipeExecutor": ".executors",

- path: `packages/ai-parrot/src/parrot/metrics/models.py`
  symbol: `MetricDefinition`
  wiki_page_id: file:packages/ai-parrot/src/parrot/metrics/models.py
  excerpt: |
    class MetricDefinition: A tenant-scoped metric: vocabulary, semantics, default shape and executable source.
        def dimension(self, name_or_alias): Return a dimension matching its name or alias, case-insensitively.

- path: `packages/ai-parrot/src/parrot/metrics/models.py`
  symbol: `SemanticMetricSource`
  excerpt: |
    class SemanticMetricSource: A reserved FEAT-704 semantic metric declaration.

- path: `packages/ai-parrot/src/parrot/metrics/models.py`
  symbol: `ChartShape`
  excerpt: |
    class ChartShape: Configuration for a chart.

- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  symbol: `MetricView.list`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/metrics/registry.py#MetricView.list (score 0.89)
  excerpt: |
    Return effective metrics, optionally restricted to one program.

- path: `sdd/tasks/index/metric-definition-registry.json`
  symbol: `completed_at`
  excerpt: |
    {"feature_id":"FEAT-756","completed_at":"2026-10-28T01:40:36+00:00","n":15,"status":{"done":15}}

## Notes

- **Reuse**: the report's "QueryToolkit + MetricsToolkit" and its `current_period`/`baseline_period` resolution are done (`resolve_period`, `comparison_period`). `ChartHint.units` ← `MetricDefinition.unit` (VizToolkit §2) has its source.
- **Extend (not new)**: `explain_change` (mix/rate driver decomposition) is the one analysis tool that naturally lives *next to* `query_metric` — `query_metric(by=..., compare=...)` already returns the two-period, per-dimension rows that the decomposition needs; the decomposition arithmetic itself is not in the outline (**new**, bounded).
- `SemanticMetricSource` is "reserved": metrics backed by the semantic layer are declared but, per the docstring, not necessarily executable — check executors (no `SemanticExecutor` in `_LAZY`).
- [cross-lane: type=read, intent=confirm whether `executor_for` handles `SemanticMetricSource` or raises; confirm `query_metric` return model (`QueryMetricResult`) exposes rows per dimension for both periods]
