---
id: F007
query_id: Q027,Q028
type: read
intent: "Verify VizToolkit contract §6 against HEAD: ChartType, SeriesMark, StructuredChartConfig fields and line numbers; has Chart already grown analytic fields"
executed_at: 2026-12-12T02:22:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-007]
---

# F007 — `StructuredChartConfig` at HEAD: `seriesStyles` ALREADY exists (as a dict keyed by y column); bands / annotations / boxplot / ChartHint do not; anchors drifted ~35 lines

## Summary

At HEAD (1d20e977eb) `StructuredChartConfig` starts at `outputs.py:372` (VizToolkit §6 says 337). Since 5f600de it gained a block of
"System A" fields — `centerText`, `endLabels`, `rank`, `thresholds`, `variant`, `limit`, `valueFormat`, `notation`, `signDisplay`,
`pointLabels`, **`seriesStyles`**, `colorBy`, `categoryOrder`, `neutralValues`, `legendPosition`, `seriesDomain`, `tone`, `legendValues` —
and three helper models before it (`ToneThresholds`, `ChartCenterText`, `ChartSeriesStyle`). `series_styles` is
`Optional[dict[str, ChartSeriesStyle]]` with `ChartSeriesStyle.line: Literal["solid","dashed","dotted"]` (FEAT-977 D5). That directly
collides with VizToolkit M1, which proposes `series_styles: Optional[List[Optional[SeriesStyle]]]` parallel to `y`. `ChartType` (L304) is
unchanged — no `boxplot`. `ChartHint`, `ChartIntent`, `ChartBand`, `ChartAnnotation`, `ChartBox`, `bands`, `annotations` have zero
definitions anywhere in `packages` (the 9 raw hits for the pattern are the existing `series_styles`/`seriesStyles` lines and `build/` copies).

## Citations

- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 304-321
  symbol: `ChartType`
  excerpt: |
    ChartType = Literal["bar", "horizontalBar", "line", "area", "scatter", "pie", "donut", "radar",
                        "map", "gauge", "funnel", "waterfall", "heatmap", "treemap"]


- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 323-334
  symbol: `XAxisMode`, `SeriesMark`, `SeriesAxis`
  excerpt: |
    XAxisMode = Literal["category", "time"]
    SeriesMark = Literal["bar", "line", "area"]
    SeriesAxis = Literal["left", "right"]


- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 337-347
  symbol: `ToneThresholds`
  excerpt: |
    good_at: float = Field(..., alias="goodAt")
    warn_at: float = Field(..., alias="warnAt")


- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 351-361
  symbol: `ChartCenterText`


- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 364-369
  symbol: `ChartSeriesStyle`
  excerpt: |
    class ChartSeriesStyle(BaseModel):
        """Per-series line style of a Chart (FEAT-977 D5)."""
        model_config = ConfigDict(populate_by_name=True, extra="forbid")
        line: Literal["solid", "dashed", "dotted"] = Field(default="solid", description="Line dash of the series.")


- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 372-411
  symbol: `StructuredChartConfig`
  excerpt: |
    class StructuredChartConfig(BaseModel):
        type: ChartType = Field(..., description="Chart type")        # L407
        x: str = Field(...)                                           # L408
        y: List[str] = Field(...)                                     # L409
        stacked: Optional[bool]                                       # L410
        trendline: Optional[bool] = Field(default=None, description="Show trend line")   # L411


- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 422-449
  symbol: `StructuredChartConfig.x_axis_mode` (L422, alias xAxisMode), `series_types` (L427, alias seriesTypes), `y_axis_labels` (L437), `series_axes` (L447, alias seriesAxes)


- path: `packages/ai-parrot/src/parrot/models/outputs.py`
  lines: 529-593
  symbol: `StructuredChartConfig` System-A fields
  excerpt: |
    center_text (L529) · end_labels (L534) · rank (L539) · thresholds: Optional[ToneThresholds] (L540)
    variant: Optional[Literal["half","split","ranked","minibars","dots","thermometer"]] (L544) · limit (L551)
    value_format (L552) · notation (L557) · sign_display (L561) · point_labels (L566)
    series_styles: Optional[dict[str, ChartSeriesStyle]] = Field(default=None, alias="seriesStyles",
        description="Per y column style, e.g. {'budget': {'line': 'dashed'}}.")   (L569-570)
    color_by (L572) · category_order (L575) · neutral_values (L578) · legend_position (L581)
    series_domain (L584) · tone (L589) · legend_values (L592)


- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py`
  lines: 524-524
  symbol: (example)
  excerpt: |
    "seriesStyles": {"budget": {"line": "dashed"}},


- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
  lines: 67-67
  symbol: `CHART_INSTRUCTIONS`
  excerpt: |
    "Styling: `pointLabels` (true = value on every point | 'last'), `seriesStyles` ({y column: {line ...

## Notes

<!-- from FC-007 -->
- CONTRADICTS VizToolkit §2/§6: (a) "~~`StructuredChartConfig.series_styles`~~ — los crea M1" — it exists; (b) the proposed wire
  `"seriesStyles": ["solid", "dashed"]` is INVALID against today's schema, which requires `{"yhat": {"line": "dashed"}}`
  (`ChartSeriesStyle` is `extra="forbid"`); (c) proposed `SeriesStyle = Literal[...]` alias duplicates `ChartSeriesStyle.line`.
  Reuse-first resolution: drop `seriesStyles` from M1 entirely, make `ChartHint.series_styles` a `dict[str, ChartSeriesStyle]`, and delete
  the "len(seriesStyles) == len(y)" validator and `ChartFeature "seriesStyles"` novelty (it is an existing capability, see FC-008 for who draws it).
- CONTRADICTS VizToolkit §6 line anchors: `ChartType` 304 ✔ · `SeriesMark` 333 ✔ · `SeriesAxis` 334 ✔ · `StructuredChartConfig`
  337 → **372** · `series_types` 392 → **427** · `series_axes` 412 → **447**. Edit-site anchor text
  `SeriesAxis = Literal["left", "right"]` is still verbatim at L334.
- CONFIRMS VizToolkit "Does NOT Exist" for `bands`, `annotations`, `box`, `boxplot`, `histogram`, `ChartHint`, `ChartIntent`.
- NEW overlap to weigh: `thresholds: ToneThresholds {goodAt, warnAt, direction}` already expresses a reference/threshold semantic — it may
  cover part of `ChartAnnotation(kind="line", role="threshold")`; `endLabels`/`pointLabels` cover some labeling needs. `valueFormat`
  (`number|currency|percent`) mirrors `MetricDefinition.format`, so `ChartHint.units` → axes could also set `valueFormat`.
- G1's "sin romper envelopes existentes" is harder now: the model has ~40 fields and `derive_schema` exposes each; a model-level validator
  ("boxplot iff box") runs for every existing producer.
- Raw count note: `grep -c "ChartHint|ChartIntent|ChartBand|ChartAnnotation|ChartBox|boxplot|series_styles"` over `packages/**/*.py` = 9,
  all `series_styles` (src + stale `build/lib*` copies); none of the other six names matched.
- [cross-lane: type=git_log, intent=commit(s) for FEAT-977 D5 that added ChartSeriesStyle/seriesStyles and FEAT "System A" props — date relative to 5f600de]
