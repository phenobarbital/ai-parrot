---
id: F006
query_id: Q026
type: grep
intent: "Data catalog + semantic source code location in ai-parrot (not querysource); DuckDB engine"
executed_at: 2026-12-12T02:20:00Z
duration_ms: 0
parent_id: null
depth: 2
merged_from: [FC-006, FW-005, FW-004]
---

# F006 — A full semantic layer package (`ai-parrot-semantic`), a governed `parrot.datacatalog`, and an in-process `DuckDBEngine` already ship

## Summary

Three subsystems the reference doc treats as future or absent exist at HEAD. (1) `packages/ai-parrot-semantic/` (a distribution not listed
in CLAUDE.md's package table) contributes `parrot.semantic`: `SemanticLayerToolkit` (821 lines) with `list_models`, `list_metrics`,
`get_dimensions`, `get_dimension_values`, `search_data_model`, `list_saved_queries`, `compile_query`, `query_metrics`, opt-in `run_sql`,
and **`save_result_as_dataset`**; a native engine, governance (guard, pbac, rls, masking, lineage, pipeline), audit, cache, an `ossie.py`
module, and an `accounting/` sub-layer with a DuckDB runtime. `SemanticDataSource(DataSource)` binds a model into DatasetManager.
(2) `parrot/datacatalog/` — `DataCatalog`, `CatalogView` (`slug`, `tables`, `authorize_sql`, `datasources`), `InMemoryCatalogStore`,
`PgCatalogStore`, clearance/tenant confinement. (3) `parrot/interfaces/duckdb_engine.py` — `DuckDBEngine` "in-process DuckDB over Arrow"
with `register`/`execute` (worker thread) and `to_arrow` for pandas/polars-like/Arrow frames; plus a `DuckDBSource` database-query source.

Three semantic features are complete in their per-spec indexes: FEAT-704 `semantic-layer` (26 done, 2026-10-26), FEAT-769 `semantic-layer-example` (8 done, 2026-10-29), FEAT-880 `datasetmanager-semantic-source` (8 done, 2026-11-12). The layer is a clean-room, `sqlglot`-based compiler (no sidemantic dependency — dropped for licensing in spec rev 0.3) over YAML models (dimensions, metrics, relationships, time grains second…year) with an adjacent `.policy.yaml` (roles, RLS pushdown, limits, masks), emitting DuckDB / Postgres / BigQuery SQL. `SemanticLayerToolkit` (`tool_prefix = "sl"`) exposes `list_models`, `list_metrics`, `get_dimensions`, `get_dimension_values`, `search_data_model`, `list_saved_queries`, `compile_query`, `query_metrics`, `run_sql`, `save_result_as_dataset`. The federated `querysource` repo has its own `querysource/semantic/` with a sidemantic compiler — an external-dependency fact only, not part of ai-parrot.

`sdd/tasks/index/data-catalog.json` reports FEAT-988 complete (24 tasks done, 2026-12-08). The package `packages/ai-parrot/src/parrot/datacatalog/` has eight modules: `catalog.py` (per-caller immutable views), `models.py` (`CatalogEntry`, `CatalogGrant`, `Confidentiality`, `TRUSTED_INTERNAL`), `caller.py` (`CallerScope`), `confine.py` (confines model-written requests to what an entry grants), `pg.py` / `store.py` (Postgres + in-memory stores), `refresh.py` (metadata-only refresh). Entries are organized by tenant, category, `data_type` and product, and an agent-facing `DatasetManager` is configured with a `data_catalog:` grant (categories / data_types), never credentials.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
  lines: 39-785
  symbol: `SemanticLayerToolkit`
  excerpt: |
    SemanticLayerToolkit — class L39-785: Catalog, compile and metric query surface ove[r governed semantic models]
    list_models L127-140 · list_metrics L142-149 · get_dimensions L151-160 · get_dimension_values L162-167
    search_data_model L169-185 · list_saved_queries L187-197 · compile_query L199-202 · query_metrics L204-208
    run_sql L455-548: Run opt-in SQL through identical go[vernance]
    save_result_as_dataset L550-648: Publish an owned res[ult as a dataset]


- path: `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py`
  lines: 26-69
  symbol: `SemanticDataSource`
  excerpt: |
    class SemanticDataSource(DataSource):
        """Dataset source backed by one governed semantic model."""
        def self_governed(self) -> bool: """Always True: the semantic layer governs access itself."""
        def has_builtin_cache(self) -> bool: """Always True: DatasetManager must not cache these rows."""
        def cache_key(self) -> str: return f"semantic:{self.toolkit._dialect}:{self.model}:{self.name}"


- path: `packages/ai-parrot-semantic/src/parrot/semantic/bootstrap.py`
  lines: 32-60
  symbol: `LocalSemanticToolkitTool`, `LocalSemanticLayerToolkit`


- path: `packages/ai-parrot-semantic/src/parrot/semantic/engines/native.py`
  lines: 1-541
  symbol: (module, 541 lines)


- path: `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py`
  lines: 1-338
  symbol: (module; siblings guard.py, pbac.py, rls.py, masking.py, lineage.py)


- path: `packages/ai-parrot-semantic/src/parrot/semantic/ossie.py`
  lines: 1-55
  symbol: (module, 55 lines)


- path: `packages/ai-parrot-semantic/src/parrot/semantic/accounting/runtime/duckdb.py`
  lines: 131-131
  symbol: `DuckDBRuntime`


- path: `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py`
  lines: 1-666
  symbol: (module, 666 lines)


- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 234-383
  symbol: `DataCatalog`
  excerpt: |
    DataCatalog — class L234-383: Cache source rows, never caller visibility or a resolved vi[ew]
    from_config L265-270 · resolve L323-378: Intersect grant, tenant, shadowing, active status ...


- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 387-552
  symbol: `CatalogView`
  excerpt: |
    slug L430-438: Return only visible query_slug descriptors ...
    tables L444-458: Group visible table descriptors by normalized schem[a]
    authorize_sql L460-507: Authorize all physical tables and force safe ...
    datasources L509-552: Copy visible descriptors, resolve env DSNs ...


- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 218-231
  symbol: `view_for_gate`
  excerpt: |
    Resolve a toolkit's ``data_catalog`` binding for the c[aller]


- path: `packages/ai-parrot/src/parrot/datacatalog/store.py`
  lines: 17-55
  symbol: `CatalogStore` (Protocol), `InMemoryCatalogStore`


- path: `packages/ai-parrot/src/parrot/datacatalog/pg.py`
  lines: 187-187
  symbol: `PgCatalogStore`


- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  lines: 33-202
  symbol: `to_arrow`, `DuckDBEngine`
  excerpt: |
    to_arrow L33-91: Convert a pandas, polars-like or Arrow frame to a ``pa.T[able]``
    DuckDBEngine L94-202: In-process DuckDB over Arrow: one root connection, per[-call cursors]
    register L121-138 · unregister L140-147 · registered L149-151 · execute L153-175: Run *sql* on a fresh cursor in a worker thre[ad]


- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/duckdb.py`
  lines: 32-32
  symbol: `DuckDBSource`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2477-2498
  symbol: `DatasetManager.load_catalog`, `bind_catalog_source`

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

- path: `packages/ai-parrot/src/parrot/datacatalog/models.py`
  symbol: `CatalogEntry`
  excerpt: |
    models.py — Catalog shapes, validation, and the code-only trusted sentinel.
    Each catalog entry has a lowercase name, optional fixed tenant, category, optional data_type and product,
    confidentiality, a typed datasource payload, and optional connection_env.


- path: `packages/ai-parrot/src/parrot/datacatalog/models.py`
  symbol: `CatalogGrant`
  excerpt: |
    CatalogGrant — agent-side category, type, product, name, and tenant filter.


- path: `packages/ai-parrot/src/parrot/datacatalog/confine.py`
  symbol: `confine` (module)
  excerpt: |
    confine.py — Confine model-written requests to what one catalog entry grants.


- path: `packages/ai-parrot/src/parrot/datacatalog/refresh.py`
  symbol: `refresh` (module)
  excerpt: |
    refresh.py — Metadata-only catalog refresh through existing datasource adapters.


- path: `wiki/tools/data-catalog.md`
  symbol: `dataset_manager.data_catalog`
  wiki_page_id: file:wiki/tools/data-catalog.md
  excerpt: |
    dataset_manager:
      data_catalog:
        categories: [finance]
        data_types: [fact]


- path: `sdd/specs/data-catalog.spec.md`
  symbol: `FEAT-988`
  wiki_page_id: file:sdd/specs/data-catalog.spec.md
  excerpt: |
    Feature Specification: Data Catalog — the only path to data for the query and database toolkits
    projects: [ai-parrot, ai-parrot-tools, ai-parrot-server, ai-parrot-semantic, docs]


- path: `sdd/tasks/index/data-catalog.json`
  symbol: `completed_at`
  excerpt: |
    {"feature_id":"FEAT-988","completed_at":"2026-12-08T05:52:02+00:00","n":24,"status":{"done":24}}

## Notes

- (merge) citation `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` :: `DatasetManager.add_semantic` is carried by F004; dropped here.
<!-- from FC-006 -->
- CONTRADICTS DataAnalystAgent.md §2 ("ai-parrot ya la tiene a medias", recommendation "no adoptar un semantic layer externo como motor…
  añadir importers") and the §2 table (which lists only `parrot.metrics` as own): a governed native semantic engine with catalog, RLS, PBAC,
  masking, lineage, audit and DatasetManager integration is already in the repo. The "QueryToolkit (DuckDB SQL validado + MetricsToolkit)"
  of roadmap Fase 1 maps onto `SemanticLayerToolkit.query_metrics` / `run_sql` + `MetricsToolkit` + `CatalogView.authorize_sql`.
- MAKES UNNECESSARY (as new code) the doc's "DuckDB como lenguaje de consulta del agente" plumbing: `DuckDBEngine` already does Arrow
  zero-copy registration and threaded execution. Whether it is wired to PandasAgent/DatasetManager today is UNVERIFIED (no consumer grep run).
- `save_result_as_dataset` is an existing "result by reference → dataset handle" bridge — the pattern the doc calls `ArtifactRef`.
- `SemanticDataSource` cache_key prefix `semantic:` is one more `DataSource.cache_key` family the VizToolkit `DatasetManagerResolver.version`
  must tolerate; and `has_builtin_cache=True`/`self_governed=True` mean a VizToolkit snapshot of semantic rows must not bypass governance.
- VizToolkit delivery-mode table lists `SQLQuerySource, TableSource, CompositeDataSource, InMemorySource "y el resto"` — "el resto" now
  includes `SemanticDataSource` (other distribution) and catalog-bound sources; snapshot is still the right default.
- Outline-level only: I read no method bodies in `parrot.semantic` or `parrot.datacatalog`; behaviours above are from docstring first lines.
- [cross-lane: type=wiki_page, intent=file:sdd/specs/semantic-layer.spec.md + data-catalog.spec.md — shipped scope, what `ossie.py` is (OSI/Ossie importer?), and whether sidemantic was dropped]
- [cross-lane: type=wiki_related, intent=who consumes parrot/interfaces/duckdb_engine.py DuckDBEngine]
<!-- from FW-005 -->
- **The report's §2 is outdated.** It recommends "extend `parrot.metrics` as canonical catalog; do not adopt an external semantic layer". ai-parrot now has TWO semantic artifacts: `parrot.metrics` (KPI registry with default shape) and `parrot.semantic` (governed compile-on-demand layer). The proposal must state which one the analyst queries for what, instead of adding a third "QueryToolkit".
- **Reuse (zero new code)**: aggregations/pivots/cohort-style breakdowns "as verifiable SQL" = `sl_query_metrics` (typed `SemanticQuery`, pre-validated schema, fail-loud on out-of-scope) → `save_result_as_dataset` / `add_semantic` → pandas workspace. This covers the report's design decision #4 (DuckDB as query language) for governed data, including the `duckdb` dialect.
- **Constraint**: the governed tool path fails closed unless `ask(permission_context=…)` is used (FEAT-769 spec) — the analyst agent must propagate it.
- **Open**: `SemanticMetricSource` in `parrot.metrics` is only "reserved" (FW-003): no confirmed bridge metric-registry → semantic layer.
- The memory index note "FEAT-704 closed; sidemantic (AGPL) dropped" agrees with spec rev 0.3.
<!-- from FW-004 -->
- **Reuse (zero new code)**: "data-catalog integrated" for the analyst = configure its `DatasetManager` with a `data_catalog` grant. The report never mentions this package (it predates it); its "DatasetManager++ catalog" layer is already built.
- **Constraint**: the catalog is declared "the only path to data for the query and database toolkits". A report-style `QueryToolkit` running DuckDB SQL over arbitrary sources must not open a second path around `confine.py`; DuckDB-over-already-materialized-frames is compatible, DuckDB attaching external sources is not.
- `refresh.py` persists *metadata* per entry — a possible home for a cached DatasetCard (**extend**, to verify).
- [cross-lane: type=read, intent=what metadata `refresh.py` stores per entry (columns/types/row counts?) and whether CatalogEntry has a free metadata field usable for chart_hint/card]
