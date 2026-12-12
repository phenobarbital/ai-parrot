---
id: FC-006
query_id: Q026
type: grep
intent: "Data catalog + semantic source code location in ai-parrot (not querysource); DuckDB engine"
executed_at: 2026-12-12T02:20:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-006 — A full semantic layer package (`ai-parrot-semantic`), a governed `parrot.datacatalog`, and an in-process `DuckDBEngine` already ship

## Summary

Three subsystems the reference doc treats as future or absent exist at HEAD. (1) `packages/ai-parrot-semantic/` (a distribution not listed
in CLAUDE.md's package table) contributes `parrot.semantic`: `SemanticLayerToolkit` (821 lines) with `list_models`, `list_metrics`,
`get_dimensions`, `get_dimension_values`, `search_data_model`, `list_saved_queries`, `compile_query`, `query_metrics`, opt-in `run_sql`,
and **`save_result_as_dataset`**; a native engine, governance (guard, pbac, rls, masking, lineage, pipeline), audit, cache, an `ossie.py`
module, and an `accounting/` sub-layer with a DuckDB runtime. `SemanticDataSource(DataSource)` binds a model into DatasetManager.
(2) `parrot/datacatalog/` — `DataCatalog`, `CatalogView` (`slug`, `tables`, `authorize_sql`, `datasources`), `InMemoryCatalogStore`,
`PgCatalogStore`, clearance/tenant confinement. (3) `parrot/interfaces/duckdb_engine.py` — `DuckDBEngine` "in-process DuckDB over Arrow"
with `register`/`execute` (worker thread) and `to_arrow` for pandas/polars-like/Arrow frames; plus a `DuckDBSource` database-query source.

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
  lines: 1704-1730
  symbol: `DatasetManager.add_semantic`

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2477-2498
  symbol: `DatasetManager.load_catalog`, `bind_catalog_source`

## Notes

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
