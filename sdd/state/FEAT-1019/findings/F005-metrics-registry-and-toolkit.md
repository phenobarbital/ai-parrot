---
id: F005
query_id: Q024,Q025
type: read
intent: "MetricsToolkit tools + periods + executors: public tool names and result shapes; MetricDefinition fields"
executed_at: 2026-12-12T02:18:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-005, FW-003]
---

# F005 — `parrot.metrics` + `MetricsToolkit`: four LLM tools, period/compare/dimension support, A2UI envelope out, semantic-metric source kind

## Summary

`MetricsToolkit` (350 lines) exposes exactly four public tools: `list_metrics`, `describe_metric`, `query_metric`, `explain_metric`.
`query_metric(metric_id, period, by, filters, compare, shape, linked, pin, title)` resolves a declared dimension, a period preset
(`resolve_period`) and returns a `QueryMetricResult` "value plus a ready A2UI envelope" (shape `KPICard | Chart | DataTable | Map`), linked
surfaces only for `query_slug`/`transformer` sources. `explain_metric` describes HOW a metric is computed (source, slug) "without calling an
LLM" — it is NOT a driver/variance decomposition. `MetricDefinition` carries `unit`, `format`, `higher_is_better`, `dimensions`, `time`,
`comparison`, `default_shape`, `source`; source kinds are `query_slug`, `transformer`, `recipe` and **`semantic_metric`** (model + metric),
i.e. the metric registry already delegates to the semantic layer.

`sdd/tasks/index/metric-definition-registry.json` reports FEAT-756 complete (15 tasks done, 2026-10-28). `parrot_tools.metrics` lazily exports `MetricsToolkit`, `resolve_period`, `comparison_period`, `series_buckets`, `KPIFigures`, `aggregate`, `figures`, `build_metric_envelope`, `build_linked_metric_envelope` and three executors (`QuerySlugExecutor`, `TransformerExecutor`, `RecipeExecutor`). `MetricsToolkit.query_metric(metric_id, period, by, filters, compare, shape, linked, pin, title)` executes a metric with a breakdown dimension and a comparison period and returns the value plus a ready A2UI envelope; `explain_metric` is LLM-free. `parrot.metrics.models` declares `MetricDefinition`, `DimensionSpec`, `TimeSpec`, `PeriodBinding`, `ComparisonPolicy`, shape models (`KPICardShape`, `ChartShape`, `DataTableShape`, `MapShape`) and a reserved `SemanticMetricSource`.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  lines: 39-350
  symbol: `MetricsToolkit`
  excerpt: |
    MetricsToolkit — class L39-350: Tenant-scoped metric registry tools: list, descri[be, query, explain]
    list_metrics L110-135 · describe_metric L137-139 · query_metric L189-315 · explain_metric L317-350


- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  lines: 189-222
  symbol: `MetricsToolkit.query_metric`
  excerpt: |
    async def query_metric(self, metric_id: str, period: PeriodPreset | None = None, by: str | None = None,
        filters: dict[str, Any] | None = None, compare: bool | None = None,
        shape: Literal["KPICard", "Chart", "DataTable", "Map"] | None = None,
        linked: bool = False, pin: bool = False, title: str | None = None) -> QueryMetricResult:
        """Execute a metric and return its value plus a ready A2UI envelope."""
        ...
        if linked and definition.source.kind not in ("query_slug", "transformer"):
            raise ValueError("only query_slug/transformer metrics can be linked")


- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  lines: 317-324
  symbol: `MetricsToolkit.explain_metric`
  excerpt: |
    """Explain how a metric is computed without calling an LLM."""


- path: `packages/ai-parrot/src/parrot/metrics/models.py`
  lines: 125-170
  symbol: `QuerySlugSource`, `TransformerSource`, `RecipeSource`, `SemanticMetricSource`
  excerpt: |
    class SemanticMetricSource(BaseModel):
        kind: Literal["semantic_metric"] = "semantic_metric"
        model: str
        metric: str


- path: `packages/ai-parrot/src/parrot/metrics/models.py`
  lines: 179-210
  symbol: `MetricDefinition`
  excerpt: |
    id: MetricId; name: str; tenant: str | None; program: str | None; aliases: list[str]; example_phrases: list[str]
    unit: str | None = None
    format: Literal["percent", "currency", "number"] | None = None
    higher_is_better: bool | None = True
    dimensions: list[DimensionSpec]; time: TimeSpec; comparison: ComparisonPolicy
    default_shape: ShapeSpec; source: MetricSource; visibility: Visibility = "tenant"


- path: `packages/ai-parrot/src/parrot/metrics/models.py`
  lines: 268-281
  symbol: `MetricMatch`, `ResolvedPeriod`
  excerpt: |
    class MetricMatch(BaseModel): metric; score; lane: Literal["alias", "embedding"]; ambiguous: bool = False;
        requested_period: PeriodPreset | None; requested_dimension: str | None


- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  lines: 187-187
  symbol: `describe` (registry)


- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/periods.py`
  lines: 1-245
  symbol: (module, 245 lines)


- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/executors.py`
  lines: 1-336
  symbol: (module, 336 lines)


- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/shapes.py`
  lines: 1-285
  symbol: (module, 285 lines)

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

<!-- from FC-005 -->
- CONFIRMS DataAnalystAgent.md §2 (catalog canonical = `parrot.metrics`; modules models/store/loader/importers/matching/registry present:
  `metrics/{context,errors,importers,loader,matching,models,registry,store,suggestions}.py`).
- CONFIRMS VizToolkit §6 `MetricDefinition` at `metrics/models.py:179`, `unit` L190, `format` L191 — no drift.
- CONTRADICTS / NARROWS DataAnalystAgent.md `explain_change`: the name collides in spirit with the existing `explain_metric`, which is a
  definition explainer. A mix/rate driver decomposition does not exist; but its INPUTS do — `query_metric(by=<dimension>, period=...,
  compare=...)` already returns per-dimension values for current vs comparison period. `explain_change` is therefore a thin deterministic
  layer over repeated `query_metric`/executor calls, not a new query path ("no SQL libre" is already enforced by the registry).
- Ambiguity handling the doc asks for ("si es ambiguo, preguntar") already has a carrier: `MetricMatch.ambiguous`.
- `query_metric` already emits charts as A2UI envelopes (`shapes.py`) — a second chart producer next to the proposed `VizToolkit`; the
  spec must decide whether `VizToolkit.select_chart` and `metrics/shapes.py` share one selector.
- I did not read `periods.py`, `executors.py`, `shapes.py` bodies (line counts only) nor `QueryMetricResult` fields.
- [cross-lane: type=wiki_page, intent=file:packages/ai-parrot-tools/src/parrot_tools/metrics/shapes.py — how the shape emitter builds a Chart envelope (does it call chart_to_surface / build_linked_surface?)]
<!-- from FW-003 -->
- **Reuse**: the report's "QueryToolkit + MetricsToolkit" and its `current_period`/`baseline_period` resolution are done (`resolve_period`, `comparison_period`). `ChartHint.units` ← `MetricDefinition.unit` (VizToolkit §2) has its source.
- **Extend (not new)**: `explain_change` (mix/rate driver decomposition) is the one analysis tool that naturally lives *next to* `query_metric` — `query_metric(by=..., compare=...)` already returns the two-period, per-dimension rows that the decomposition needs; the decomposition arithmetic itself is not in the outline (**new**, bounded).
- `SemanticMetricSource` is "reserved": metrics backed by the semantic layer are declared but, per the docstring, not necessarily executable — check executors (no `SemanticExecutor` in `_LAZY`).
- [cross-lane: type=read, intent=confirm whether `executor_for` handles `SemanticMetricSource` or raises; confirm `query_metric` return model (`QueryMetricResult`) exposes rows per dimension for both periods]
