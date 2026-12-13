---
id: FW-005
query_id: Q009
type: wiki_page
intent: "Semantic layer in ai-parrot: specs semantic-layer + datasetmanager-semantic-source + example agents — status and public API (Q009–Q010)."
executed_at: 2026-12-12T01:16:00Z
duration_ms: 0
parent_id: null
depth: 2
---

# FW-005 — The governed semantic layer shipped as its own distribution (`ai-parrot-semantic`, FEAT-704 26/26) with 10 `sl_*` tools, and `DatasetManager.add_semantic()` (FEAT-880 8/8) bridges it into the pandas workspace

## Summary

Three semantic features are complete in their per-spec indexes: FEAT-704 `semantic-layer` (26 done, 2026-10-26), FEAT-769 `semantic-layer-example` (8 done, 2026-10-29), FEAT-880 `datasetmanager-semantic-source` (8 done, 2026-11-12). The layer is a clean-room, `sqlglot`-based compiler (no sidemantic dependency — dropped for licensing in spec rev 0.3) over YAML models (dimensions, metrics, relationships, time grains second…year) with an adjacent `.policy.yaml` (roles, RLS pushdown, limits, masks), emitting DuckDB / Postgres / BigQuery SQL. `SemanticLayerToolkit` (`tool_prefix = "sl"`) exposes `list_models`, `list_metrics`, `get_dimensions`, `get_dimension_values`, `search_data_model`, `list_saved_queries`, `compile_query`, `query_metrics`, `run_sql`, `save_result_as_dataset`. The federated `querysource` repo has its own `querysource/semantic/` with a sidemantic compiler — an external-dependency fact only, not part of ai-parrot.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
  symbol: `SemanticLayerToolkit`
  lines: 38-43
  wiki_page_id: file:sdd/state/FEAT-769/findings/.audit/FW-001-toolkit-tool-surface.md (score 1.00); sym:…/toolkit.py#SemanticLayerToolkit.list_metrics (score 0.29)
  excerpt: |
    class SemanticLayerToolkit(AbstractToolkit):  tool_prefix = "sl", exclude_tools = ("reload",)
    async def query_metrics(self, query: SemanticQuery) -> SemanticQueryResult   (L200)
    async def save_result_as_dataset(self, result_id: str, name: str, description: str | None = None) -> dict (L546)

- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
  symbol: `SemanticLayerToolkit.__init__`
  lines: 44-108
  excerpt: |
    def __init__(self, **kwargs): models_dir (required), dialect (required), dataplane_guard=None, rls_registry=None,
    database_toolkit=None, signer=None, audit_storage=None, result_ttl_s=900, result_store_max=256,
    allow_raw_sql=False, dataset_manager_factory=None

- path: `wiki/tools/semantic-layer.md`
  symbol: `Governed semantic layer`
  wiki_page_id: file:wiki/tools/semantic-layer.md (score 0.76)
  excerpt: |
    Install the optional `ai-parrot-semantic` distribution and use its native, `sqlglot`-based compiler.
    It has no third-party semantic-engine dependency or adapter ...
    It emits native SQL for DuckDB, Postgres, and BigQuery; compilation is CPU work and runs off the event loop.

- path: `sdd/specs/datasetmanager-semantic-source.spec.md`
  symbol: `FEAT-880`
  wiki_page_id: file:sdd/specs/datasetmanager-semantic-source.spec.md
  excerpt: |
    DatasetManager.add_semantic(name, model=..., toolkit=... | models_dir=..., dialect=...)
    Every fetch runs the full governed path of the semantic layer under the caller's identity
    api_modules: [parrot.semantic.dataset_source]

- path: `sdd/specs/semantic-layer.spec.md`
  symbol: `FEAT-704`
  wiki_page_id: file:sdd/specs/semantic-layer.spec.md
  excerpt: |
    tags: [semantic-layer, sqlglot, clean-room, licensing, rls, pbac, mcp]  # rev 0.3 drops `sidemantic`

- path: `examples/agents/semantic/llm_metrics_agent.py`
  symbol: `llm_metrics_agent` (module)
  wiki_page_id: file:examples/agents/semantic/llm_metrics_agent.py (score 1.00)
  excerpt: |
    LLM-driven catalog->query agent over the governed semantic layer (FEAT-769 M3).

- path: `sdd/tasks/index/semantic-layer.json`
  symbol: `completed_at`
  excerpt: |
    {"feature_id":"FEAT-704","completed_at":"2026-10-26T23:34:06+00:00","n":26,"status":{"done":26}}

- path: `sdd/tasks/index/datasetmanager-semantic-source.json`
  symbol: `completed_at`
  excerpt: |
    {"feature_id":"FEAT-880","completed_at":"2026-11-12T00:02:19+00:00","n":8,"status":{"done":8}}

## Notes

- **The report's §2 is outdated.** It recommends "extend `parrot.metrics` as canonical catalog; do not adopt an external semantic layer". ai-parrot now has TWO semantic artifacts: `parrot.metrics` (KPI registry with default shape) and `parrot.semantic` (governed compile-on-demand layer). The proposal must state which one the analyst queries for what, instead of adding a third "QueryToolkit".
- **Reuse (zero new code)**: aggregations/pivots/cohort-style breakdowns "as verifiable SQL" = `sl_query_metrics` (typed `SemanticQuery`, pre-validated schema, fail-loud on out-of-scope) → `save_result_as_dataset` / `add_semantic` → pandas workspace. This covers the report's design decision #4 (DuckDB as query language) for governed data, including the `duckdb` dialect.
- **Constraint**: the governed tool path fails closed unless `ask(permission_context=…)` is used (FEAT-769 spec) — the analyst agent must propagate it.
- **Open**: `SemanticMetricSource` in `parrot.metrics` is only "reserved" (FW-003): no confirmed bridge metric-registry → semantic layer.
- The memory index note "FEAT-704 closed; sidemantic (AGPL) dropped" agrees with spec rev 0.3.
