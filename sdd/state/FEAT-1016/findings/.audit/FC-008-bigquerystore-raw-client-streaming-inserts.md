---
id: FC-008
query_id: Q022
type: read
intent: "BigQueryStore: connection handling, add_documents, similarity_search, delete; raw google client or asyncdb."
executed_at: 2026-12-11T21:34:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-008 — `BigQueryStore` uses the raw sync Google client with its own `to_thread` wrapper; brainstorm claims hold

## Summary

`parrot/stores/bigquery.py` (1375 lines, ai-parrot-embeddings) imports `google.cloud.bigquery`, `pandas`,
`numpy` and `sklearn` at module top and builds its own `bq.Client` in `connection()` — the same
service-account/ADC branch that the asyncdb driver has (FC-010), copied. Blocking calls go through a local
`_thread_func` (`asyncio.to_thread`); `_execute_query` itself is sync. The brainstorm's two defects are
confirmed: `add_documents` uses `insert_rows_json` inside a retry loop with `asyncio.sleep(1.0)` and a
`_wait_for_table_insert_ready` poller, and `similarity_search` interpolates the embedding as a float-array
literal into the SQL text. The store already has dataset/table lifecycle helpers
(`dataset_exists`, `create_dataset(location="US")`, `collection_exists`, `create_collection`,
`prepare_embedding_table`) that a "kernel" would otherwise re-write.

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

## Notes

- Package direction matters for the "one shared kernel" claim: `BigQueryStore` ships from
  `ai-parrot-embeddings`, the proposed kernel from core `ai-parrot` (`parrot/knowledge/bigquery/`).
  The satellite may import core, so the store can consume a core kernel; the reverse is not allowed. A kernel
  placed under `parrot/knowledge/` would make a RAG vector store depend on the knowledge tree — a neutral home
  such as `parrot/interfaces/` (next to `duckdb_engine.py`, `database.py`, `google.py`) avoids that.
- Line refs in the brainstorm: `add_documents` L449 ✓, `insert_rows_json` "line 527" → actually L527-529 ✓,
  `similarity_search` L583 ✓, literal array "619-630" ✓ (L618-630).
- `metadata_filters` are also string-built into the WHERE clause (L633-640 onward) — same injection surface as
  the embedding literal; parameterizing only the embedding leaves it open.
