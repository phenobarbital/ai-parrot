---
id: FW-005
query_id: Q003
type: wiki_query
intent: "Every existing BigQuery integration in the repo (stores, tools, database toolkit sources, loaders, asyncdb usage)."
executed_at: 2026-12-11T21:38:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-005 — Four BigQuery integrations exist; three go through the asyncdb `bigquery` driver and only `BigQueryStore` uses the raw google client. The brainstorm's `BigQueryClientManager` would be a second raw-client wrapper

## Summary

BigQuery integrations found, with their client path:

| Integration | Path | Client |
|---|---|---|
| `BigQueryToolkit(SQLToolkit)` | `parrot/bots/database/toolkits/bigquery.py` | asyncdb `bigquery` driver ("natively — no SQLAlchemy path") |
| `BigQuerySource(AbstractDatabaseSource)` | `parrot/tools/databasequery/sources/bigquery.py` | asyncdb `bigquery` driver; `sqlglot_dialect = "bigquery"`; named params via `conn.fetch_all(sql, **params)` |
| `AsyncDBSink` (tabular branch) | `packages/parrot-formdesigner/.../services/sinks/asyncdb_store.py` | asyncdb `bigquery.write` / `create_table` / `query`; tenant = dataset id |
| `BigQueryStore(AbstractStore)` | `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` | raw `google.cloud.bigquery` (`bq.QueryJobConfig`, own `_thread_func`, own `dataset_exists` / `create_dataset`) |

No loader or `parrot_tools` BigQuery module surfaced. The house rule ("Database access and drivers → asyncdb") and three of four precedents point at the asyncdb driver as the client layer; the brainstorm's kernel (`BigQueryClientManager` wrapping `google.cloud.bigquery.Client` + `asyncio.to_thread`) never mentions asyncdb. Reusable pieces already in the tree: `_validate_bq_resource` (project/dataset identifier check), `parrot.interfaces.database.get_default_credentials("bigquery")` (reads `BIGQUERY_CREDENTIALS` / `BIGQUERY_PROJECT_ID`), `AbstractDatabaseSource`'s sqlglot validation with dialect `bigquery`, and `BigQueryStore.dataset_exists` / `create_dataset(location="US")`. Outside this repo, flowtask's `CopyToBigQuery` (the "flowtask idiom" the brainstorm cites) already implements DataFrame load jobs, staging-table MERGE, transactional delete+insert and DataFrame→BigQuery type conversion on top of the asyncdb driver.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/bigquery.py`
  symbol: `BigQueryToolkit._acquire_asyncdb_connection`
  wiki_page_id: file:packages/ai-parrot/src/parrot/bots/database/toolkits/bigquery.py (score 0.77, query "BigQuery")
  excerpt: |
    BigQuery uses the asyncdb ``bigquery`` driver natively. No SQLAlchemy path.
    def _get_asyncdb_driver(self) -> str:
        return "bigquery"
    # For the ``bigquery`` driver, ``engine()`` exposes ``google.cloud.bigquery.Client``, which has no ``.fetch()``
    # BigQuery asyncdb driver does not support pooling; always single.
    async with await self._connection.connection() as wrapper:
        yield wrapper  # asyncdb bigquery driver object, not wrapper.engine()

- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py`
  symbol: `BigQuerySource`
  wiki_page_id: file:packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py (score 0.70, query "BigQuery")
  excerpt: |
    @register_source("bigquery")
    class BigQuerySource(AbstractDatabaseSource):
        driver = "bigquery"
        sqlglot_dialect = "bigquery"
    ...
        db = self._get_db("bigquery", dsn, params or None)
        async with await db.connection() as conn:
            rows = await conn.fetch_all(sql, tables=tables)   # named @tables parameter

- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py`
  symbol: `_validate_bq_resource`
  excerpt: |
    _BQ_RESOURCE_RE = _re.compile(r"^[A-Za-z0-9_\-\.]+$")
    def _validate_bq_resource(name: str, context: str) -> str:
        """Validate a BigQuery project or dataset identifier."""

- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py`
  symbol: `BigQuerySource.get_default_credentials`
  excerpt: |
    from parrot.interfaces.database import get_default_credentials
    return get_default_credentials("bigquery")

- path: `packages/parrot-formdesigner/src/parrot_formdesigner/services/sinks/asyncdb_store.py`
  symbol: `AsyncDBSink`
  wiki_page_id: file:sdd/tasks/completed/TASK-2423-asyncdb-sink.md (score 0.87, query "asyncdb bigquery driver write dataframe load_table_from_dataframe")
  excerpt: |
    Verified the installed `asyncdb` API surface ...: `asyncdb.AsyncDB(driver=..., dsn=...)` factory;
    `bigquery.write`/`create_table`/`query`.
    Resolved by using the tenant as the BigQuery dataset id (`dataset_id = tenant`) and `collection` as the table id

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 83-96
  symbol: `BigQueryStore._execute_query`
  wiki_page_id: sym:packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py#BigQueryStore._execute_query (wiki_code_outline)
  excerpt: |
    _execute_query(self, query: str, job_config: Optional[bq.QueryJobConfig]=None) -> List[Dict[str, Any]]   # L83-89
    _thread_func(self, func, *args, **kwargs)  — "Run a synchronous function in an async context."        # L91-96

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 186-222
  symbol: `BigQueryStore.create_dataset`
  excerpt: |
    dataset_exists(self, dataset: str=None) -> bool                      # L186-198
    create_dataset(self, dataset: str=None, location: str='US') -> Any   # L200-222

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 407-447
  symbol: `BigQueryStore._wait_for_table_insert_ready`
  excerpt: |
    _wait_for_table_insert_ready(self, table_id: str, max_wait_seconds: int=30, poll_interval: float=0.5) -> bool

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 819-968
  symbol: `BigQueryStore._mmr_algorithm`
  excerpt: |
    _mmr_algorithm(...)        — "Core MMR algorithm implementation (same as PgVectorStore)."      # L819-915
    _compute_similarity(...)   — "Compute similarity between two embeddings (same as PgVectorStore)." # L917-968

- path: `flowtask/components/CopyToBigQuery.py` (namespace `flowtask`, other repository)
  lines: 25-888
  symbol: `CopyToBigQuery`
  wiki_page_id: flowtask::file:flowtask/components/CopyToBigQuery.py (score 0.60, query "BigQuery")
  excerpt: |
    _wait_for_load_job(self, load_job, description='LoadJob')          # L318-331
    _load_to_staging(self, conn, temp_table, column_types, json_columns)   # L462-480
    _delete_and_insert_safe(...) — "Transactional DELETE + INSERT using a staging table."  # L482-553
    _merge_dataframe(...) — "Atomic MERGE: update existing rows + insert new rows in one DML."  # L555-626
    _convert_dataframe_to_bigquery_types(self, df, column_types)       # L659-765

## Notes

- `BigQueryStore` is 1375 lines and its own docstrings say `_mmr_algorithm` and `_compute_similarity` are copies of `PgVectorStore`'s — an existing duplication in the file the brainstorm wants to modify; a refactor candidate independent of BigQuery (a shared MMR helper in `parrot/stores/`).
- `BigQueryToolkit` notes that the asyncdb driver "does not support positional `$N` parameters via `conn.fetch()`" while `BigQuerySource` passes named parameters as keyword arguments to `fetch_all`. The exact parameter contract of the driver must be read from the installed package.
  [cross-lane: type=read, intent=asyncdb/drivers/bigquery.py — signature of write() (DataFrame / load job / WRITE_APPEND support), query parameters, job_config passthrough (maximum_bytes_billed, default_dataset), create_dataset, to_arrow output; and whether write() uses insert_rows_json or load_table_from_dataframe]
- [cross-lane: type=grep, intent=parrot/interfaces/database.py get_default_credentials("bigquery") — exact keys returned, and whether BigQueryStore.connection() uses it or reads parrot.conf directly]
- Dataset-per-tenant already has one precedent: `AsyncDBSink` maps tenant → BigQuery dataset id.
- If the asyncdb driver lacks a needed feature (cost cap, Arrow results, multi-statement transactions), the user owns asyncdb (`/home/jesuslara/proyectos/asyncdb`), so the gap can be closed in the driver rather than by a parallel client in ai-parrot.
- Federated hits in other repositories (flowtask `GCSToBigQuery`, querysource `DWHDestination`) are not ai-parrot code and were not followed.
