---
id: F008
query_id: Q029,Q030,Q031,Q032,Q038,Q039
type: grep
intent: "Chart catalog component, chart_to_surface / build_linked_surface / _validate_axes, RendererCapabilities, EChartsRenderer, TransformSpec DSL, validate_envelope LLM-origin block"
executed_at: 2026-12-12T02:24:00Z
duration_ms: 0
parent_id: null
depth: 2
merged_from: [FC-008, FW-007]
---

# F008 — A2UI chart plumbing at HEAD: every VizToolkit reuse target exists; anchors drifted; EChartsRenderer still has no marks, boxplot or seriesStyles handling

## Summary

All functions VizToolkit plans to reuse exist with unchanged shape: `CHART_SCHEMA = derive_schema(StructuredChartConfig, binding_fields=("data",),
required=("type","x","y"))`, `chart_to_surface` (L176, silently truncates `rows[:row_limit]`), `DEFAULT_ROW_LIMIT = 1000`, `ROWS_PATH`,
`build_surface`, `build_linked_surface`, `_validate_axes`, `RendererCapabilities.supported_components`, `degradation_record`,
`apply_transform`, `TransformSpec`/`TransformOp`, `LinkedDataSource(kind: Literal["query_slug"])`, `validate_envelope` with the
LLM-origin inline-data block. Several line anchors moved. `echarts.py` (673 lines) contains no `markLine`/`markPoint`/`markArea`/`boxplot`
and does not read `seriesStyles`/`thresholds`/`endLabels` either (zero matches) — and no Python renderer does: the only `seriesStyles`
references in `packages/*/src` are the model, the instructions string and a guide example. Six renderers register capabilities:
echarts (`{"Chart","Graph"}`), ssr_html, interactive_html, pdf (derived from SSRHTML's set), adaptive_cards, folium_map (`{"Map"}`).

FEAT-215 `structured-chart-output` (4/4, 2026-06-02) introduced the library-agnostic chart contract (`type`, `x`/`y` column references, flags) precisely to stop emitting raw ECharts/Vega specs — the same invariant the VizToolkit draft defends. The accepted brainstorm `a2ui-rich-visualizations` (2026-09-05, Option D) then decided a **third catalog, `viz-core`**, a grammar-of-graphics vocabulary (frame + `Series` children, mark × field × semantic colour, "describe what, never how"). Its package `parrot/outputs/a2ui/catalog/viz_core/` exists with `VIZ_CORE_CATALOG_ID`, nine guideline rules and a vendored `spec/catalog.json`, but the module docstring says `Graph` "is the first and, so far, only" registered component, and a sibling spec `a2ui-viz-core-charts` is referred to as future ("to test against later"). The Transform DSL v1 (`linked/dsl.py`, FEAT-598) is shipped: `apply_transform(frame, spec)` with ops select/rename/filter/sort/limit/derive/group_by/pivot/join/union, `TransformError(source_key, op_index, message)`, tested to run via `asyncio.to_thread`.

## Citations

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
  lines: 27-37
  symbol: `CHART_SCHEMA`
  excerpt: |
    CHART_SCHEMA: dict[str, Any] = derive_schema(StructuredChartConfig, binding_fields=("data",), required=("type", "x", "y"))
    CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)
    CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA


- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
  lines: 81-130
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

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/viz_core/__init__.py`
  symbol: `VIZ_CORE_INSTRUCTIONS`
  wiki_page_id: file:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/viz_core/__init__.py (score 1.00)
  excerpt: |
    ``viz-core`` is the third A2UI catalog ... a library-agnostic, "describe what, never how" visualization vocabulary.
    ``Graph`` (Module 2) is the first and, so far, only one.
    "2. ONE y axis per Chart. Never ask for two y scales. ..."
    "6. Color is semantic. Never send hex. ..."
    "3. ... Prepare the rows before binding (tidy, sorted, aggregated); the renderer does not transform data."


- path: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/viz_core/graph.py`
  symbol: `graph` (module)
  wiki_page_id: dir:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/viz_core
  excerpt: |
    graph.py — The ``Graph`` viz-core catalog component (FEAT-529 Module 2).


- path: `sdd/proposals/a2ui-rich-visualizations.brainstorm.md`
  symbol: `Option D`
  wiki_page_id: file:sdd/proposals/a2ui-rich-visualizations.brainstorm.md (score 1.00)
  excerpt: |
    Status: accepted
    Recommended Option: D (viz-core grammar catalog) for charts, plus Option B's `Graph` and `Timeline` v2 ...
    Revision 1 recommended Option B: a typed `spec` discriminated union on the Parrot `Chart`, keyed on `type`.
    The two viz-core artifacts replace that axis with a grammar-of-graphics catalog ...


- path: `sdd/specs/structured-chart-output.spec.md`
  symbol: `FEAT-215`
  wiki_page_id: file:sdd/specs/structured-chart-output.spec.md
  excerpt: |
    teach the agent to emit the same agnostic contract the frontend already speaks (AppChartConfig: a chart type,
    x/y column references, flags like stacked/trendline/splitSeries, palette controls, plus flat data rows)


- path: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/dsl.py`
  symbol: `apply_transform`
  wiki_page_id: file:packages/ai-parrot/src/parrot/outputs/a2ui/linked/dsl.py
  excerpt: |
    def apply_transform(frame, spec): Apply ``spec.ops`` in order and return a new frame.
    class TransformError: def __init__(self, source_key, op_index, message)
    _op_select / _op_rename / _op_filter / _op_sort / _op_limit / _op_derive / _op_group_by / _op_pivot / _op_join / _op_union


- path: `packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py`
  symbol: `test_apply_transform_off_loop`
  wiki_page_id: sym:packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py#test_apply_transform_off_loop (score 0.76)
  excerpt: |
    apply_transform runs via asyncio.to_thread, not inline on the event loop.


- path: `packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py`
  symbol: `test_derived_chart_schema_has_all_config_fields`
  wiki_page_id: sym:…/test_catalog_parity.py#test_derived_chart_schema_has_all_config_fields (score 1.00)
  excerpt: |
    Every StructuredChartConfig alias except `data` is a CHART_SCHEMA property.


- path: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py`
  symbol: `echarts` (module)
  wiki_page_id: file:packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py (score 0.69)
  excerpt: |
    ECharts payload renderer (Module 5, satellite).

## Notes

- (merge) citation `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` :: `CHART_INSTRUCTIONS` is carried by F007; dropped here.
<!-- from FC-008 -->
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
<!-- from FW-007 -->
- **Decision conflict the proposal must surface (not in either reference doc).** The VizToolkit draft extends the *Parrot* `Chart` (`StructuredChartConfig` + `bands`/`annotations`/`seriesStyles`/`box`). The accepted brainstorm chose *viz-core* as the destination for richer chart semantics, and two of its rules contradict the draft's `select_chart` table: viz-core rule 2 forbids a second y axis ("ONE y axis per Chart") while the draft maps a second unit to `seriesAxes=right`; viz-core colour is semantic-only. Either (a) the analytic vocabulary lands on Parrot `Chart` as a deliberate short path while viz-core charts are unbuilt, or (b) it is specified as viz-core `Series`/mark vocabulary. This is a human decision → Open Question.
- **Reuse confirmed**: VizToolkit G2 ("new fields reach the wire by construction") is enforced by an existing parity test; `apply_transform`, `TransformError`, off-loop execution are as the draft states. Note the wiki outline shows `apply_transform(frame, spec)` — the draft's contract cites a `frames=` keyword; verify the exact signature.
- The draft's `_validate_axes`, `chart_to_surface`, `build_linked_surface`, `RendererCapabilities`, `degradation_record` were not resolved through the wiki in this lane.
- [cross-lane: type=read, intent=verify line anchors of the VizToolkit Codebase Contract at HEAD (outputs.py:304/337, builders.py:605/681, structured.py:176, renderers/__init__.py:51, echarts.py:76/107, linked/dsl.py:144 signature incl. `frames=`)]
- [cross-lane: type=git_log, intent=is there an `a2ui-viz-core-charts` spec/branch in flight (FEAT-529 follow-on) that would collide with extending StructuredChartConfig]
