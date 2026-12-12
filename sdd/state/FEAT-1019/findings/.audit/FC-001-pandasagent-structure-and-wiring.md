---
id: FC-001
query_id: Q020,Q021,Q040
type: grep
intent: "Symbol outline of bots/data.py: PandasAgent class, tool wiring, prompt, ask(); who subclasses it; skills wiring"
executed_at: 2026-12-12T02:10:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-001 — PandasAgent at HEAD (1d20e977eb): structure, default tools, prompt layers, no skills mixin

## Summary

`packages/ai-parrot/src/parrot/bots/data.py` is **3833 lines** (the reference doc says ~2870). `PandasAgent(IntentRouterMixin, BasicAgent)`
already wires three core tools by default — `PythonPandasTool`, **`ProphetForecastTool`** and `ToJsonTool` — plus the `DatasetManager` tools,
and optionally `WhatIfTool`. Its prompt is a `PromptBuilder` with three domain layers. It has a per-request data-tool router (FEAT-931:
`_deferred_data_tools`, `DataToolRoute`). It does **not** inherit `SkillRegistryMixin`; no class in `packages/*/src` subclasses `PandasAgent`
(only docstring examples in mixins). There is no `DataAgent`/`DataAnalystAgent` class — only an HTTP `DataAnalystHandler`.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 492-492
  symbol: `PandasAgent`
  excerpt: |
    class PandasAgent(IntentRouterMixin, BasicAgent):

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 848-906
  symbol: `PandasAgent._get_default_tools`
  excerpt: |
    pandas_tool = PythonPandasTool(dataframes=None, generate_guide=True, ...)
    prophet_tool = ProphetForecastTool(dataframes=self.dataframes,
        alias_map=self._get_dataframe_alias_map(), context_provider=self._prophet_context)
    if self._enable_scenarios:
        whatif_tool = WhatIfTool()
    core_tools: List[AbstractTool] = [pandas_tool, prophet_tool, ToJsonTool()]
    if self._dataset_router_enabled:
        # FEAT-931: held out of the persistent ToolManager; injected per request on DATA_ANALYSIS only.
        self._deferred_data_tools = core_tools
    ...
    dm_tools = self._dataset_manager.get_tools()

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 269-275
  symbol: `_build_pandas_prompt_builder`
  excerpt: |
    builder = PromptBuilder.default()
    builder.add(DATAFRAME_CONTEXT_LAYER)
    builder.add(STRICT_GROUNDING_LAYER)
    builder.add(DATA_INSTRUCTIONS_LAYER)

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 2037-2037
  symbol: `PandasAgent.ask`
  excerpt: |
    async def ask(

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 2138-2192
  symbol: `PandasAgent.ask` (a2ui_component hint)
  excerpt: |
    a2ui_component = kwargs.pop("a2ui_component", None)
    ...
    output_mode = set_output_shape(ctx, OutputShape(OutputMode.A2UI, a2ui_component))

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 138-138
  symbol: `PandasAgentResponse`

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 464-476
  symbol: `DataToolRoute`, `DataRouteDecision`

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 1678-1678
  symbol: `PandasAgent._dataset_catalog_summary`

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 3435-3435
  symbol: `PandasAgent._infer_data_variable_from_tools`

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 3578-3619
  symbol: `PandasAgent._inject_data_from_variable`, `_inject_multi_data_from_variables`

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 3701-3721
  symbol: `PandasAgent._get_prophet_tool`, `_prophet_context`, `_sync_prophet_tool`

- path: `packages/ai-parrot/src/parrot/bots/mixins/narrative.py`
  lines: 29-34
  symbol: `NarrativeMixin`
  excerpt: |
    class NarrativeMixin(SkillRegistryMixin):
        class MyAgent(NarrativeMixin, InfographicAuthoringMixin, PandasAgent): ...

- path: `packages/ai-parrot/src/parrot/bots/studio/agent.py`
  lines: 132-132
  symbol: `AgentStudioAgent`
  excerpt: |
    class AgentStudioAgent(SkillRegistryMixin, Agent):

- path: `packages/ai-parrot/src/parrot/bots/fireflies_insights.py`
  lines: 103-103
  symbol: `FirefliesInsightsAgent`
  excerpt: |
    class FirefliesInsightsAgent(SkillRegistryMixin, Agent):

- path: `packages/ai-parrot/src/parrot/bots/abstract.py`
  lines: 363-516
  symbol: `AbstractBot._skills_dir` / `skills_dir` kwarg

- path: `packages/ai-parrot-server/src/parrot/handlers/agents/data.py`
  lines: 11-11
  symbol: `DataAnalystHandler`

- path: `packages/ai-parrot/src/parrot/bots/prompts/data.py`
  lines: 212-212
  symbol: (prompt text)
  excerpt: |
    You can use: pandas, numpy, altair, plotly, scipy, statsmodels, scikit-learn, pmdarima, prophet, geopandas, ...

## Notes

- CONTRADICTS DataAnalystAgent.md §3 ("data.py ronda las 2.870 líneas"): 3833 at HEAD. The symbols it names
  (`_infer_data_variable_from_tools`, `_inject_data_from_variable`, `_inject_multi_data_from_variables`, `a2ui_component=`) do exist.
- CONTRADICTS the doc's implicit premise that forecasting is absent: a Prophet tool is a DEFAULT PandasAgent tool today.
- The prompt at `prompts/data.py:212` advertises statsmodels/pmdarima/prophet for REPL code, but the sanitizer allowlist does not include
  them (see FC-009) — a prompt/allowlist mismatch worth resolving in the spec.
- Reuse candidate for "methodology layer": `SkillRegistryMixin` + `skills_dir` already exist and are used by two shipped agents and
  `NarrativeMixin`; a `DataAnalystAgent(SkillRegistryMixin, PandasAgent)` needs no new skills machinery. Negative verified with a full
  (uncut) grep of `PandasAgent\)|class DataAgent|class .*Analyst` over `packages/*/src` (non-test): zero subclasses.
- `build/lib*` copies of these files exist under `packages/*/build/` — stale build artifacts, ignore them in greps.
- [cross-lane: type=wiki_page, intent=IntentRouterMixin / FEAT-931 dataset router semantics — does routing already gate which analytic tools are offered per turn?]
