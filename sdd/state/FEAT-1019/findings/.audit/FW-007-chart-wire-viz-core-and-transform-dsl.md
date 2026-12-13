---
id: FW-007
query_id: Q012
type: wiki_page
intent: "How charts reach A2UI today; recorded decisions about the chart wire; TransformSpec DSL reuse (Q012, Q015, Q016)."
executed_at: 2026-12-12T01:18:00Z
duration_ms: 0
parent_id: null
depth: 2
---

# FW-007 — Two chart vocabularies coexist: the Parrot `Chart` (`StructuredChartConfig`, FEAT-215) and an accepted-but-barely-started `viz-core` grammar catalog (FEAT-529, only `Graph` registered); the Transform DSL is shipped and off-loop

## Summary

FEAT-215 `structured-chart-output` (4/4, 2026-06-02) introduced the library-agnostic chart contract (`type`, `x`/`y` column references, flags) precisely to stop emitting raw ECharts/Vega specs — the same invariant the VizToolkit draft defends. The accepted brainstorm `a2ui-rich-visualizations` (2026-09-05, Option D) then decided a **third catalog, `viz-core`**, a grammar-of-graphics vocabulary (frame + `Series` children, mark × field × semantic colour, "describe what, never how"). Its package `parrot/outputs/a2ui/catalog/viz_core/` exists with `VIZ_CORE_CATALOG_ID`, nine guideline rules and a vendored `spec/catalog.json`, but the module docstring says `Graph` "is the first and, so far, only" registered component, and a sibling spec `a2ui-viz-core-charts` is referred to as future ("to test against later"). The Transform DSL v1 (`linked/dsl.py`, FEAT-598) is shipped: `apply_transform(frame, spec)` with ops select/rename/filter/sort/limit/derive/group_by/pivot/join/union, `TransformError(source_key, op_index, message)`, tested to run via `asyncio.to_thread`.

## Citations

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

- **Decision conflict the proposal must surface (not in either reference doc).** The VizToolkit draft extends the *Parrot* `Chart` (`StructuredChartConfig` + `bands`/`annotations`/`seriesStyles`/`box`). The accepted brainstorm chose *viz-core* as the destination for richer chart semantics, and two of its rules contradict the draft's `select_chart` table: viz-core rule 2 forbids a second y axis ("ONE y axis per Chart") while the draft maps a second unit to `seriesAxes=right`; viz-core colour is semantic-only. Either (a) the analytic vocabulary lands on Parrot `Chart` as a deliberate short path while viz-core charts are unbuilt, or (b) it is specified as viz-core `Series`/mark vocabulary. This is a human decision → Open Question.
- **Reuse confirmed**: VizToolkit G2 ("new fields reach the wire by construction") is enforced by an existing parity test; `apply_transform`, `TransformError`, off-loop execution are as the draft states. Note the wiki outline shows `apply_transform(frame, spec)` — the draft's contract cites a `frames=` keyword; verify the exact signature.
- The draft's `_validate_axes`, `chart_to_surface`, `build_linked_surface`, `RendererCapabilities`, `degradation_record` were not resolved through the wiki in this lane.
- [cross-lane: type=read, intent=verify line anchors of the VizToolkit Codebase Contract at HEAD (outputs.py:304/337, builders.py:605/681, structured.py:176, renderers/__init__.py:51, echarts.py:76/107, linked/dsl.py:144 signature incl. `frames=`)]
- [cross-lane: type=git_log, intent=is there an `a2ui-viz-core-charts` spec/branch in flight (FEAT-529 follow-on) that would collide with extending StructuredChartConfig]
