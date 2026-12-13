---
id: FC-005
query_id: Q024,Q025
type: read
intent: "MetricsToolkit tools + periods + executors: public tool names and result shapes; MetricDefinition fields"
executed_at: 2026-12-12T02:18:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-005 — `parrot.metrics` + `MetricsToolkit`: four LLM tools, period/compare/dimension support, A2UI envelope out, semantic-metric source kind

## Summary

`MetricsToolkit` (350 lines) exposes exactly four public tools: `list_metrics`, `describe_metric`, `query_metric`, `explain_metric`.
`query_metric(metric_id, period, by, filters, compare, shape, linked, pin, title)` resolves a declared dimension, a period preset
(`resolve_period`) and returns a `QueryMetricResult` "value plus a ready A2UI envelope" (shape `KPICard | Chart | DataTable | Map`), linked
surfaces only for `query_slug`/`transformer` sources. `explain_metric` describes HOW a metric is computed (source, slug) "without calling an
LLM" — it is NOT a driver/variance decomposition. `MetricDefinition` carries `unit`, `format`, `higher_is_better`, `dimensions`, `time`,
`comparison`, `default_shape`, `source`; source kinds are `query_slug`, `transformer`, `recipe` and **`semantic_metric`** (model + metric),
i.e. the metric registry already delegates to the semantic layer.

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

## Notes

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
