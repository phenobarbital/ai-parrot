---
id: FW-001
query_id: Q001
type: wiki_page
intent: "Orient: PandasAgent / DataAgent classes, their module and API outline (Q001–Q003)."
executed_at: 2026-12-12T01:12:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-001 — `PandasAgent` already carries a dataset router, Prophet forecasting, EDA metadata and infographic/map finalizers; there is no separate `DataAgent` class

## Summary

`packages/ai-parrot/src/parrot/bots/data.py` defines `PandasAgent` plus response models (`PandasAgentResponse`, `PandasMetadata`, `SummaryStat`, `DatasetResult`) and a dedicated prompt builder (`_build_pandas_prompt_builder`). The agent already wires a per-request "deferred data tool bundle" (REPL, **Prophet**, ToJson, live DatasetManager tools), a Tier-1 dataset router (`DataToolRoute`, `DataRouteDecision`, `_route_data_tools`), an output guardrail hook (`_guard_answer`) and a `generate_eda` constructor flag. "DataAgent" appears only as a label in FEAT-983 tests about `StructuredChartConfig`; the wiki shows no `DataAgent` class.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent`
  wiki_page_id: file:packages/ai-parrot/src/parrot/bots/data.py (resolved directly)
  excerpt: |
    class PandasAgent: A specialized agent for data analysis using pandas DataFrames.
    def __init__(self, name, enable_scenarios, tools, system_prompt, df, query, capabilities, generate_eda,
                 cache_expiration, temperature, max_iterations, output_routing, output_routing_config,
                 python_repl_execution_mode ...

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent._collect_deferred_data_tools`
  excerpt: |
    Return the per-request data tool bundle (REPL, Prophet, ToJson, live DatasetManager tools).

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent._get_prophet_tool`
  excerpt: |
    Get the ProphetForecastTool instance (registered first, then deferred).

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent._route_data_tools`
  excerpt: |
    Classify whether this turn requires DatasetManager/REPL tools, non-data tools, or no tools.

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent._guard_answer`
  excerpt: |
    Give the answer ``ask()`` returns an OUTPUT guardrail verdict (FEAT-893).

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `_build_pandas_prompt_builder`
  excerpt: |
    Create a PromptBuilder for PandasAgent with domain layers.

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent._infer_data_variable_from_tools`
  excerpt: |
    Strict-mode inference of a ``data_variable`` from the current turn.

- path: `packages/ai-parrot/tests/outputs/a2ui/catalog/test_dataagent_chart_schema.py`
  symbol: `test_never_advertises_drill_or_interactions`
  wiki_page_id: file:packages/ai-parrot/tests/outputs/a2ui/catalog/test_dataagent_chart_schema.py (score 1.00)
  excerpt: |
    from parrot.models.outputs import StructuredChartConfig
    assert "drill" not in StructuredChartConfig.model_fields

## Notes

- **Reuse**: the report's "single agent, one loop, REPL as fallback" is the existing `PandasAgent`; a `DataAnalystAgent` is a subclass/mixin composition, not a new bot family. `_guard_answer` (FEAT-893) is the natural hook for the numeric Verifier (**extend**).
- **Extend**: `_collect_deferred_data_tools` is where new analysis toolkits would join the per-request bundle; `_build_pandas_prompt_builder` is where the "senior analyst" identity layer goes.
- Constraint for VizToolkit: FEAT-983 tests assert `StructuredChartConfig` must NOT gain `drill`/`interactions` fields — new fields (`bands`, `annotations`, …) must keep that test green.
- [cross-lane: type=read, intent=confirm line numbers of `_collect_deferred_data_tools`, `_guard_answer`, `generate_eda` usage and which default tools PandasAgent registers]
