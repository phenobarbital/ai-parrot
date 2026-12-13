---
id: F004
query_id: Q022,Q023
type: read
intent: "DatasetEntry + DatasetManager: fields, add_dataframe, get_dataset_entry, profiling/summary/quality tools, sources tree, cache_key"
executed_at: 2026-12-12T02:16:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-004, FW-002]
---

# F004 — DatasetManager (5811 lines) already is the dataset catalog: semantic column types, summary, data-quality, filters, semantic + catalog sources

## Summary

`parrot/tools/dataset_manager/tool.py` is 5811 lines. `DatasetEntry` keeps `metadata`, `description`, `usage_guidance`, `cache_ttl`,
`protected`, `source` and lazily computed `column_types`; `DatasetInfo` is the LLM-facing card (columns, column_types, shape, null_count,
row_count_estimate, cache_key, usage_do/dont). The manager already exposes profile-like tools — `get_metadata`, `get_datasets_summary`,
`get_dataframe_summary`, `check_data_quality` (NaN/duplicates/completeness, PBAC column filtering), `get_source_schema`,
`categorize_columns`, `generate_metrics_guide` — plus `add_semantic` (governed Semantic Layer model, FEAT-880), `load_catalog` /
`bind_catalog_source` (data catalog), `replay_datasources`, `store_dataframe`, filters (`define_filters`, `apply_filters`,
`suggest_filters`), computed columns and `spatial_filter`. There is **no** `chart_hint` attribute and `add_dataframe` has no such parameter.
Sources: memory, sql, table, query_slug, composite, mongo, airtable, smartsheet, iceberg, deltatable, opaque, authorizing, rls.

`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` ("A Toolkit and Data Catalog for PandasAgent") exposes most of what the research report calls a `DatasetCard`: `categorize_columns` (semantic types), `get_metadata(name, include_eda, include_samples, include_column_stats, include_metrics_guide, column)`, `_generate_eda_summary`, `_generate_column_statistics`, `_compute_single_column_stats`, `generate_metrics_guide`, `check_data_quality`, `check_dataframes_for_nans`, `get_dataframe_summary`. It has 10+ source kinds (`add_query`, `add_sql_source`, `add_table_source`, `add_semantic`, `add_composite_dataset`, Iceberg, Delta, Mongo, Airtable, Smartsheet), a `data_catalog` constructor argument with `load_catalog`/`bind_catalog_source`, Redis Parquet caching, an artifacts drain and a `store_dataframe` tool that pulls REPL results into the catalog.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 159-225
  symbol: `DatasetInfo`
  excerpt: |
    columns: List[str]; column_types: Optional[Dict[str, str]]  # integer, float, datetime, categorical_text, text...
    shape: Optional[Tuple[int, int]]; null_count: int; row_count_estimate: Optional[int]
    cache_ttl: int = 3600; cache_key: str  # from source.cache_key
    usage_do: List[str]; usage_dont: List[str]


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 231-311
  symbol: `DatasetEntry`, `DatasetEntry.__init__`
  excerpt: |
    def __init__(self, name, description=None, source=None, metadata=None, is_active=True,
                 auto_detect_types=True, cache_ttl=3600, no_cache=False, df=None, query_slug=None,
                 computed_columns=None, usage_guidance=None, protected: bool = False) -> None:
        self.metadata = metadata or {}


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 438-461
  symbol: `DatasetEntry.materialize`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 536-542
  symbol: `DatasetEntry.query_slug`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 590-667
  symbol: `DatasetEntry.to_info`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 693-693
  symbol: `DatasetManager`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1006-1016
  symbol: `DatasetManager.categorize_columns`
  excerpt: |
    Categorize DataFrame columns into semantic data types ... integer, float, datetime, categorical, boolean,
    categorical_text (low-cardinality text), text (high-cardinality text)


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1057-1142
  symbol: `get_dataframe_info` (L1057), `generate_metrics_guide` (L1086), `check_dataframes_for_nans` (L1142)


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1395-1404
  symbol: `DatasetManager.add_dataframe`
  excerpt: |
    def add_dataframe(self, name: str, df: pd.DataFrame, description: Optional[str] = None,
                      metadata: Optional[Dict[str, Any]] = None, is_active: bool = True,
                      computed_columns: Optional[List[Any]] = None,
                      usage_guidance: Optional[Dict[str, List[str]]] = None) -> str:


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1704-1730
  symbol: `DatasetManager.add_semantic`
  excerpt: |
    """Register a dataset backed by a governed Semantic Layer model (FEAT-880).
    Exactly one of ``toolkit`` or (``models_dir`` and ``dialect``) is required."""


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2477-2515
  symbol: `load_catalog` (L2477, `caller: CallerScope | None`), `bind_catalog_source` (L2498), `replay_datasources` (L2515)


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2805-2808
  symbol: `DatasetManager.get_dataset_entry`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2834-2856
  symbol: `DatasetManager.get_dataframe_summary`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 3309-3787
  symbol: `list_datasets` (L3309), `get_datasets_summary` (L3405), `get_metadata` (L3437), `get_dataframe` (L3659), `store_dataframe` (L3723), `fetch_dataset` (L3787)


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 4277-4368
  symbol: `get_source_schema` (L4277), `check_data_quality` (L4334)
  excerpt: |
    """Run data quality checks on datasets. Checks for NaN/null values, duplicates, and completeness ..."""
    # PBAC: apply column-level filtering before computing metrics so denied column names never appear


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 4907-5650
  symbol: `define_filters` (L4907), `get_filter_values` (L4979), `suggest_filters` (L5150), `apply_filters` (L5312), `get_manifest` (L5598), `spatial_filter` (L5650)


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py`
  lines: 90-156
  symbol: `DataSource.describe` (L90) (file is 156 lines; `cache_key` property is inside)


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py`
  lines: 159-351
  symbol: two `describe` implementations (file 471 lines)


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/excel_analyzer.py`
  lines: 1-440
  symbol: (module, 440 lines)

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.get_metadata`
  wiki_page_id: file:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py (resolved directly)
  excerpt: |
    def get_metadata(self, name, include_eda, include_samples, include_column_stats, include_metrics_guide, column):
        Get comprehensive metadata about a dataset.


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
  symbol: `DatasetManager.load_catalog`
  excerpt: |
    def load_catalog(self, caller): Resolve the view for ``caller`` and replay its descriptors on this manager.


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.store_dataframe`
  excerpt: |
    def store_dataframe(self, name, description): Store a computed DataFrame from python_repl_pandas into the catalog.


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetManager.add_composite_dataset`
  excerpt: |
    def add_composite_dataset(self, name, joins): Register a virtual composite dataset that JOINs existing datasets.


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  symbol: `DatasetEntry.__init__`
  excerpt: |
    def __init__(self, name, description, source, metadata, is_active, auto_detect_types, cache_ttl, no_cache, df,
                 query_slug, computed_columns, usage_guidance, protected)


## Notes

<!-- from FC-004 -->
- LINE DRIFT vs VizToolkit §6 (verified at 5f600de): `DatasetEntry` 212 → **231**; `metadata` 248 → 265ish; `materialize` 419 → **438**;
  `query_slug` 517 → **536**; `DatasetManager` 668 → **693**; `add_dataframe` 1291 → **1395**; `get_dataset_entry` 2644 → **2805**.
  Signatures are unchanged, so M9's design still applies; only the anchors need re-verifying.
- CONFIRMS VizToolkit "Does NOT Exist": `chart_hint` (0 hits for `ChartHint|chart_hint` anywhere in `packages`, uncut count in FC-007).
- MAKES PARTLY UNNECESSARY DataAnalystAgent.md `DatasetCard`/`ColumnCard`/`profile_dataset(depth="card")`: `DatasetInfo` + `get_metadata`
  + `check_data_quality` + `categorize_columns` already produce name/physical+semantic type/null counts/shape/row estimate/quality warnings.
  What `DatasetCard` adds that is NOT there: `grain`, `candidate_keys`, `time_column`/`inferred_freq`, per-column `top_values`/quantiles/
  `outlier_pct`, a content `version` hash. Those are extensions of `DatasetInfo`/`get_metadata`, not a parallel model.
- Reuse for "datos por referencia": `store_dataframe` (L3723) + `get_dataframe` (L3659) + names/aliases already give handles; analytic tools
  can register outputs with `add_dataframe` and return the name.
- I did not read `get_metadata` (L3437-3595) or `check_data_quality` beyond L4368: the exact output fields above are from docstrings/model.
- [cross-lane: type=wiki_page, intent=dataset_manager/spatial + filtering packages — precedent for adding a typed sub-capability (contracts.py + compiler.py) next to tool.py instead of growing the 5.8k-line file]
- (merge) citation `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` :: `DatasetManager.drain_artifacts` is carried by F003; dropped here.
- (merge) citation `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` :: `_terminal_fetch_error` is carried by F003; dropped here.
<!-- from FW-002 -->
- **Reuse**: ProfilingToolkit of the report ≈ `get_metadata` + `check_data_quality` + `categorize_columns`. `profile_dataset`/`describe_column` should not be new tools; at most a typed `DatasetCard` *view* over `get_metadata` output (**extend**): grain, candidate keys, time column/inferred frequency and the "date as text / decimal comma / numeric ID" notes are not visible in the outline (**new**, small).
- **Reuse**: "data-catalog integrated" already exists as the `data_catalog=` argument + `load_catalog` (see FW-004); semantic layer as `add_semantic` (FW-005).
- VizToolkit M9 premise holds: `DatasetEntry.__init__` has no `chart_hint` parameter; `add_dataframe(name, df, description, metadata, is_active, computed_columns, usage_guidance)` matches the draft's signature.
- Join guardrail of the report (cardinality/coverage) would attach to `add_composite_dataset` — no evidence in the outline that it checks row explosion (**open**).
- [cross-lane: type=read, intent=read `_generate_eda_summary`, `_compute_single_column_stats`, `check_data_quality` bodies to list exactly which DatasetCard fields exist (outliers, top values, duplicates, candidate keys)]
- [cross-lane: type=grep, intent=does `add_composite_dataset` validate join cardinality / row explosion]
