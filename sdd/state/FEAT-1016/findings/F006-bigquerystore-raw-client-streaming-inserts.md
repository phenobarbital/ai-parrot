---
id: F006
query_id: Q022
type: read
intent: "BigQueryStore: connection handling, add_documents, similarity_search, delete; raw google client or asyncdb."
executed_at: 2026-12-11T21:34:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-008, FW-005]
---

# F006 — `BigQueryStore` uses the raw sync Google client with its own `to_thread` wrapper; brainstorm claims hold

## Summary

**FC-008** — `parrot/stores/bigquery.py` (1375 lines, ai-parrot-embeddings) imports `google.cloud.bigquery`, `pandas`,
`numpy` and `sklearn` at module top and builds its own `bq.Client` in `connection()` — the same
service-account/ADC branch that the asyncdb driver has (FC-010), copied. Blocking calls go through a local
`_thread_func` (`asyncio.to_thread`); `_execute_query` itself is sync. The brainstorm's two defects are
confirmed: `add_documents` uses `insert_rows_json` inside a retry loop with `asyncio.sleep(1.0)` and a
`_wait_for_table_insert_ready` poller, and `similarity_search` interpolates the embedding as a float-array
literal into the SQL text. The store already has dataset/table lifecycle helpers
(`dataset_exists`, `create_dataset(location="US")`, `collection_exists`, `create_collection`,
`prepare_embedding_table`) that a "kernel" would otherwise re-write.

**FW-005** — BigQuery integrations found, with their client path:

| Integration | Path | Client |
|---|---|---|
| `BigQueryToolkit(SQLToolkit)` | `parrot/bots/database/toolkits/bigquery.py` | asyncdb `bigquery` driver ("natively — no SQLAlchemy path") |
| `BigQuerySource(AbstractDatabaseSource)` | `parrot/tools/databasequery/sources/bigquery.py` | asyncdb `bigquery` driver; `sqlglot_dialect = "bigquery"`; named params via `conn.fetch_all(sql, **params)` |
| `AsyncDBSink` (tabular branch) | `packages/parrot-formdesigner/.../services/sinks/asyncdb_store.py` | asyncdb `bigquery.write` / `create_table` / `query`; tenant = dataset id |
| `BigQueryStore(AbstractStore)` | `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` | raw `google.cloud.bigquery` (`bq.QueryJobConfig`, own `_thread_func`, own `dataset_exists` / `create_dataset`) |

No loader or `parrot_tools` BigQuery module surfaced. The house rule ("Database access and drivers → asyncdb") and three of four precedents point at the asyncdb driver as the client layer; the brainstorm's kernel (`BigQueryClientManager` wrapping `google.cloud.bigquery.Client` + `asyncio.to_thread`) never mentions asyncdb. Reusable pieces already in the tree: `_validate_bq_resource` (project/dataset identifier check), `parrot.interfaces.database.get_default_credentials("bigquery")` (reads `BIGQUERY_CREDENTIALS` / `BIGQUERY_PROJECT_ID`), `AbstractDatabaseSource`'s sqlglot validation with dialect `bigquery`, and `BigQueryStore.dataset_exists` / `create_dataset(location="US")`. Outside this repo, flowtask's `CopyToBigQuery` (the "flowtask idiom" the brainstorm cites) already implements DataFrame load jobs, staging-table MERGE, transactional delete+insert and DataFrame→BigQuery type conversion on top of the asyncdb driver.

## Citations

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 1-23
  symbol: `BigQueryStore`
  excerpt: |
    from sklearn.metrics.pairwise import cosine_similarity, euclidean_distances
    from google.cloud import bigquery as bq
    from google.oauth2 import service_account
    import pandas as pd
    class BigQueryStore(AbstractStore):

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 83-125
  symbol: `BigQueryStore.connection`
  excerpt: |
    def _execute_query(self, query, job_config=None):
        query_job = self._connection.query(query, job_config=job_config)
        return list(query_job.result())
    async def _thread_func(self, func, *args, **kwargs):
        return await asyncio.to_thread(func, *args, **kwargs)
    ...
    self._connection = bq.Client(credentials=self.credentials, project=self._project_id)

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 186-447
  symbol: `BigQueryStore.create_dataset`
  excerpt: |
    dataset_exists L186, create_dataset(dataset=None, location="US") L200, collection_exists L224,
    create_collection L238, drop_collection L299, prepare_embedding_table L336,
    _wait_for_table_insert_ready(table_id, max_wait_seconds=30, poll_interval=0.5) L407

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 518-545
  symbol: `BigQueryStore.add_documents`
  excerpt: |
    if attempt == 0:
        await asyncio.sleep(1.0)
    errors = await self._thread_func(self._connection.insert_rows_json, table_ref, rows_to_insert)

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 612-632
  symbol: `BigQueryStore.similarity_search`
  excerpt: |
    embedding_literal = "[" + ",".join([str(float(val)) for val in query_embedding]) + "]"
    sql_query = f"""SELECT ..., {distance_func}({embedding_column}, {embedding_literal}) as distance
    FROM `{table_id}` WHERE {embedding_column} IS NOT NULL"""

- path: `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`
  lines: 701-1160
  symbol: `BigQueryStore.mmr_search`
  excerpt: |
    mmr_search L701, _fetch_embeddings_for_mmr L778, _mmr_algorithm L819, _compute_similarity L917,
    delete_documents L970, delete_documents_by_filter L1050, delete_documents_by_ids L1097, delete_all_documents L1156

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

*From FC-008:*
- Package direction matters for the "one shared kernel" claim: `BigQueryStore` ships from
  `ai-parrot-embeddings`, the proposed kernel from core `ai-parrot` (`parrot/knowledge/bigquery/`).
  The satellite may import core, so the store can consume a core kernel; the reverse is not allowed. A kernel
  placed under `parrot/knowledge/` would make a RAG vector store depend on the knowledge tree — a neutral home
  such as `parrot/interfaces/` (next to `duckdb_engine.py`, `database.py`, `google.py`) avoids that.
- Line refs in the brainstorm: `add_documents` L449 ✓, `insert_rows_json` "line 527" → actually L527-529 ✓,
  `similarity_search` L583 ✓, literal array "619-630" ✓ (L618-630).
- `metadata_filters` are also string-built into the WHERE clause (L633-640 onward) — same injection surface as
  the embedding literal; parameterizing only the embedding leaves it open.

*From FW-005:*
- `BigQueryStore` is 1375 lines and its own docstrings say `_mmr_algorithm` and `_compute_similarity` are copies of `PgVectorStore`'s — an existing duplication in the file the brainstorm wants to modify; a refactor candidate independent of BigQuery (a shared MMR helper in `parrot/stores/`).
- `BigQueryToolkit` notes that the asyncdb driver "does not support positional `$N` parameters via `conn.fetch()`" while `BigQuerySource` passes named parameters as keyword arguments to `fetch_all`. The exact parameter contract of the driver must be read from the installed package.
  [cross-lane: type=read, intent=asyncdb/drivers/bigquery.py — signature of write() (DataFrame / load job / WRITE_APPEND support), query parameters, job_config passthrough (maximum_bytes_billed, default_dataset), create_dataset, to_arrow output; and whether write() uses insert_rows_json or load_table_from_dataframe]
- [cross-lane: type=grep, intent=parrot/interfaces/database.py get_default_credentials("bigquery") — exact keys returned, and whether BigQueryStore.connection() uses it or reads parrot.conf directly]
- Dataset-per-tenant already has one precedent: `AsyncDBSink` maps tenant → BigQuery dataset id.
- If the asyncdb driver lacks a needed feature (cost cap, Arrow results, multi-statement transactions), the user owns asyncdb (`/home/jesuslara/proyectos/asyncdb`), so the gap can be closed in the driver rather than by a parallel client in ai-parrot.
- Federated hits in other repositories (flowtask `GCSToBigQuery`, querysource `DWHDestination`) are not ai-parrot code and were not followed.
