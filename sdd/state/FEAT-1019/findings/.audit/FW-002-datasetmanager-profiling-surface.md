---
id: FW-002
query_id: Q004
type: wiki_page
intent: "DatasetManager API outline: entries, sources, metadata, profiling, tools exposed to the LLM (Q004–Q005)."
executed_at: 2026-12-12T01:13:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-002 — `DatasetManager` already profiles datasets (EDA summary, per-column stats, semantic column types, data-quality checks, metrics guide) and is catalog-aware

## Summary

`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` ("A Toolkit and Data Catalog for PandasAgent") exposes most of what the research report calls a `DatasetCard`: `categorize_columns` (semantic types), `get_metadata(name, include_eda, include_samples, include_column_stats, include_metrics_guide, column)`, `_generate_eda_summary`, `_generate_column_statistics`, `_compute_single_column_stats`, `generate_metrics_guide`, `check_data_quality`, `check_dataframes_for_nans`, `get_dataframe_summary`. It has 10+ source kinds (`add_query`, `add_sql_source`, `add_table_source`, `add_semantic`, `add_composite_dataset`, Iceberg, Delta, Mongo, Airtable, Smartsheet), a `data_catalog` constructor argument with `load_catalog`/`bind_catalog_source`, Redis Parquet caching, an artifacts drain and a `store_dataframe` tool that pulls REPL results into the catalog.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.get_metadata`
  wiki_page_id: file:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py (resolved directly)
  excerpt: |
    def get_metadata(self, name, include_eda, include_samples, include_column_stats, include_metrics_guide, column):
        Get comprehensive metadata about a dataset.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.categorize_columns`
  excerpt: |
    def categorize_columns(df): Categorize DataFrame columns into semantic data types.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager._generate_eda_summary`
  excerpt: |
    def _generate_eda_summary(self, df): Generate EDA summary for a DataFrame.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager._compute_single_column_stats`
  excerpt: |
    def _compute_single_column_stats(self, series): Compute statistics for a single column.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.check_data_quality`
  excerpt: |
    def check_data_quality(self, names): Run data quality checks on datasets.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.__init__`
  excerpt: |
    def __init__(self, df_prefix, generate_guide, include_summary_stats, auto_detect_types, policy_guard,
                 dataplane_guard, usage_rules, expose_admin_tools, contexts, data_catalog)

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.add_semantic`
  excerpt: |
    def add_semantic(self, name): Register a dataset backed by a governed Semantic Layer model (FEAT-880).

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.load_catalog`
  excerpt: |
    def load_catalog(self, caller): Resolve the view for ``caller`` and replay its descriptors on this manager.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.store_dataframe`
  excerpt: |
    def store_dataframe(self, name, description): Store a computed DataFrame from python_repl_pandas into the catalog.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.drain_artifacts`
  excerpt: |
    def drain_artifacts(self): Return accumulated artifacts and clear the internal list.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.add_composite_dataset`
  excerpt: |
    def add_composite_dataset(self, name, joins): Register a virtual composite dataset that JOINs existing datasets.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetEntry.__init__`
  excerpt: |
    def __init__(self, name, description, source, metadata, is_active, auto_detect_types, cache_ttl, no_cache, df,
                 query_slug, computed_columns, usage_guidance, protected)

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `_terminal_fetch_error`
  excerpt: |
    Build the ToolResult-shaped error dict for a terminal fetch failure.

## Notes

- **Reuse**: ProfilingToolkit of the report ≈ `get_metadata` + `check_data_quality` + `categorize_columns`. `profile_dataset`/`describe_column` should not be new tools; at most a typed `DatasetCard` *view* over `get_metadata` output (**extend**): grain, candidate keys, time column/inferred frequency and the "date as text / decimal comma / numeric ID" notes are not visible in the outline (**new**, small).
- **Reuse**: "data-catalog integrated" already exists as the `data_catalog=` argument + `load_catalog` (see FW-004); semantic layer as `add_semantic` (FW-005).
- VizToolkit M9 premise holds: `DatasetEntry.__init__` has no `chart_hint` parameter; `add_dataframe(name, df, description, metadata, is_active, computed_columns, usage_guidance)` matches the draft's signature.
- Join guardrail of the report (cardinality/coverage) would attach to `add_composite_dataset` — no evidence in the outline that it checks row explosion (**open**).
- [cross-lane: type=read, intent=read `_generate_eda_summary`, `_compute_single_column_stats`, `check_data_quality` bodies to list exactly which DatasetCard fields exist (outliers, top values, duplicates, candidate keys)]
- [cross-lane: type=grep, intent=does `add_composite_dataset` validate join cardinality / row explosion]
