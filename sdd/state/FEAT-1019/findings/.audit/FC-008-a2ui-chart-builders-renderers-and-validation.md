---
id: FC-008
query_id: Q029,Q030,Q031,Q032,Q038,Q039
type: grep
intent: "Chart catalog component, chart_to_surface / build_linked_surface / _validate_axes, RendererCapabilities, EChartsRenderer, TransformSpec DSL, validate_envelope LLM-origin block"
executed_at: 2026-12-12T02:24:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-008 — A2UI chart plumbing at HEAD: every VizToolkit reuse target exists; anchors drifted; EChartsRenderer still has no marks, boxplot or seriesStyles handling

## Summary

All functions VizToolkit plans to reuse exist with unchanged shape: `CHART_SCHEMA = derive_schema(StructuredChartConfig, binding_fields=("data",),
required=("type","x","y"))`, `chart_to_surface` (L176, silently truncates `rows[:row_limit]`), `DEFAULT_ROW_LIMIT = 1000`, `ROWS_PATH`,
`build_surface`, `build_linked_surface`, `_validate_axes`, `RendererCapabilities.supported_components`, `degradation_record`,
`apply_transform`, `TransformSpec`/`TransformOp`, `LinkedDataSource(kind: Literal["query_slug"])`, `validate_envelope` with the
LLM-origin inline-data block. Several line anchors moved. `echarts.py` (673 lines) contains no `markLine`/`markPoint`/`markArea`/`boxplot`
and does not read `seriesStyles`/`thresholds`/`endLabels` either (zero matches) — and no Python renderer does: the only `seriesStyles`
references in `packages/*/src` are the model, the instructions string and a guide example. Six renderers register capabilities:
echarts (`{"Chart","Graph"}`), ssr_html, interactive_html, pdf (derived from SSRHTML's set), adaptive_cards, folium_map (`{"Map"}`).

## Citations

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
  lines: 27-37
  symbol: `CHART_SCHEMA`
  excerpt: |
    CHART_SCHEMA: dict[str, Any] = derive_schema(StructuredChartConfig, binding_fields=("data",), required=("type", "x", "y"))
    CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)
    CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
  lines: 39-78
  symbol: `CHART_INSTRUCTIONS`
  excerpt: |
    "Use Chart to visualize numeric series over a categorical/temporal axis. "
    ... "System A props: `centerText` ... `endLabels` ... `rank` ... `thresholds` ({goodAt, warnAt, direction}), `variant` "
    ⟦cross-filter| ... ⟧ ⟦drill| ... ⟧ " Display-only."

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
  lines: 81-110
  symbol: `ChartComponent`, `ChartComponent.lower`
  excerpt: |
    @register_component("Chart")
    class ChartComponent:
        def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
            """Lower a Chart to a Basic Catalog ``Card{child: Column}`` tree. ..."""
            children.append(BasicNode(component="Text", text=title, metadata={"extensions": {"parrot_role": "title"}}))

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/adapters/structured.py`
  lines: 67-77
  symbol: `ROWS_PATH`, `DEFAULT_ROW_LIMIT`
  excerpt: |
    ROWS_PATH = "/rows"
    DEFAULT_ROW_LIMIT = 1000

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/adapters/structured.py`
  lines: 176-201
  symbol: `chart_to_surface`
  excerpt: |
    def chart_to_surface(
    ...
    data_model = {"rows": list(rows[:row_limit])}

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py`
  lines: 83-83
  symbol: `build_surface`

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py`
  lines: 140-150
  symbol: `build_chart`
  excerpt: |
    def build_chart(*, chart_type: str, x: str, y: Sequence[str], title: str | None = None, data_binding: str | None = None,
                    show_legend: bool = True, surface_id: str = "chart", data_model: dict[str, Any] | None = None) -> CreateSurface:

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py`
  lines: 611-611
  symbol: `_validate_axes`
  excerpt: |
    def _validate_axes(component: dict[str, Any], keys: Collection[str], frames: Mapping[str, Any]) -> None:

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py`
  lines: 687-687
  symbol: `build_linked_surface`

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py`
  lines: 51-108
  symbol: `RendererCapabilities` (L51), `supported_components` (L75), `register_a2ui_renderer` (L108)
  excerpt: |
    supported_components: set[str] = Field(default_factory=set)

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/degrade.py`
  lines: 46-46
  symbol: `degradation_record`
  excerpt: |
    def degradation_record(node: BasicNode, reason: str) -> dict[str, Any]:

- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py`
  lines: 76-107
  symbol: `_SERIES_TYPE` (L76), `_ROW_NATIVE_TYPES` (L93), registration (L96-106), `EChartsRenderer` (L107)
  excerpt: |
    _ROW_NATIVE_TYPES = frozenset({"gauge", "funnel", "treemap", "heatmap", "waterfall", "radar"})
    @register_a2ui_renderer(_SURFACE_NAME, RendererCapabilities(interactive=False, supports_actions=False, supports_updates=False,
        output="application/json", supported_catalog_ids=[BASIC_CATALOG_ID, DEFAULT_CATALOG_ID, VIZ_CORE_CATALOG_ID],
        supported_components={"Chart", "Graph"}))

- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py`
  lines: 192-506
  symbol: `EChartsRenderer._build_option` (L192; `trendline = bool(props.get("trendline"))` L218; `if trendline and series:` L302), `_build_graph_option` (L396), `_linear_trend` (L485), `_build_row_native_series` (L506)

- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/ssr_html.py`
  lines: 172-180
  symbol: (renderer registration)

- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py`
  lines: 900-908
  symbol: (renderer registration; file is 85 KB)

- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/pdf.py`
  lines: 86-98
  symbol: (renderer registration)
  excerpt: |
    supported_components=SSRHTMLRenderer.capabilities.supported_components - {"Video", "AudioPlayer"},

- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/adaptive_cards.py`
  lines: 212-219
  symbol: (renderer registration)

- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/folium_map.py`
  lines: 262-269
  symbol: (renderer registration, `supported_components={"Map"}`)

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py`
  lines: 81-212
  symbol: `Select` (L81), `Rename` (L87), `Filter` (L93), `GroupBy` (L101), `Sort` (L114), `Limit` (L120), `Derive` (L137), `Pivot` (L144), `Join` (L159), `Union_` (L167), `TransformOp` (L173), `PythonTransform` (L178), `TransformSpec` (L192), `LinkedDataSource` (L207)
  excerpt: |
    class LinkedDataSource(BaseModel):
        kind: Literal["query_slug"] = "query_slug"
        slug: str
        tenant: str | None = None
        is_multiquery: bool = False

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py`
  lines: 241-284
  symbol: `DerivedDataSource` (L241), `HostDataSource` (L284)

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/dsl.py`
  lines: 34-144
  symbol: `TransformError` (L34), `apply_transform` (L144)

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py`
  lines: 85-171
  symbol: `INLINE_DATA_NOT_ALLOWED_FOR_LLM` (L85), `ProducerOrigin` (L171)

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py`
  lines: 116-1232
  symbol: `_STRUCTURED_INLINE_DATA_COMPONENTS` (L116), `validate_envelope` (L1024), LLM-origin block (L1226-1232)
  excerpt: |
    _STRUCTURED_INLINE_DATA_COMPONENTS = frozenset({"Chart", "DataTable", "Map"})
    if origin is ProducerOrigin.LLM and comp.component in _STRUCTURED_INLINE_DATA_COMPONENTS:
        ... "code": INLINE_DATA_NOT_ALLOWED_FOR_LLM,

## Notes

- LINE DRIFT vs VizToolkit §6 / Edit Sites (5f600de → 1d20e977eb): `build_chart` 134 → **140** · `_validate_axes` 605 → **611** ·
  `build_linked_surface` 681 → **687** · `INLINE_DATA_NOT_ALLOWED_FOR_LLM` base.py 82 → **85** · `_STRUCTURED_INLINE_DATA_COMPONENTS`
  111 → **116** · `validate_envelope` 763 → **1024** · LLM-origin `if` 912 → **1226** · `CHART_SCHEMA` chart.py 26 → **27** ·
  `CHART_INSTRUCTIONS` 32 → **39** · `ChartComponent.lower` 61 → ~**87** · echarts registration "100 aprox." → **96-106**.
  UNCHANGED: `chart_to_surface` 176, `DEFAULT_ROW_LIMIT` 77, `ROWS_PATH` 67, `build_surface` 83, `RendererCapabilities` 51,
  `supported_components` 75, `degradation_record` 46, `_SERIES_TYPE` 76, `_ROW_NATIVE_TYPES` 93, `EChartsRenderer` 107,
  `TransformError` 34, `apply_transform` 144, `LinkedDataSource` 207. All verbatim anchor lines in the Edit Sites table still exist.
- CONFIRMS VizToolkit: no `markLine|markPoint|markArea|boxplot` in `echarts.py` (0 hits); `build_chart` builder has no `series_types`;
  `LinkedDataSource.kind` only `"query_slug"`; `chart_to_surface` truncates silently (two sites, L201 and L256); `trendline` is renderer-fitted.
- NEW FACT the spec lacks: `LinkedDataSource` now has `tenant` and `is_multiquery`, and the module has `DerivedDataSource` (L241) and
  `HostDataSource` (L284) next to it — VizToolkit §6 lists only `kind/slug/conditions/request/target`. Open question Q8 (linked
  constructor contract) must be re-researched against this larger model.
- NEW GAP (answers part of VizToolkit Q3): `seriesStyles`, `thresholds`, `endLabels`, `centerText`, `variant` are in the model and
  instructions but NOT consumed by any Python renderer (uncut grep over `packages/*/src` py/ts/svelte: only model + instructions + example).
  They are drawn, if at all, by the external Svelte frontend. So "EChartsRenderer dibuja las cuatro capacidades" (M6) would make the
  Python renderer AHEAD of its own baseline for one prop (`seriesStyles`) and the G6 "degrade with a record" rule is already violated today
  for System-A props. M5 (`supported_chart_features`) is therefore more valuable than the draft assumes, and should cover existing props.
- ssr_html / interactive_html / pdf each register separately; I did not read how they draw `Chart` (VizToolkit Q3 stays open). `pdf` reuses
  SSRHTML's component set, suggesting ssr_html is the shared path for those two.
- `CHART_INSTRUCTIONS` is already long and uses ⟦gate|…⟧ conditional segments — the pattern to follow for documenting `annotations` as
  TOOL-origin only (M3), instead of prose.
- [cross-lane: type=wiki_query, intent=how ssr_html/interactive_html render Chart — delegate to EChartsRenderer or own path]
