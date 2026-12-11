---
kind: file
jira_key: null
file_path: sdd/proposals/bigquery-graph-db.brainstorm.md
file_sha256: 4c4107da3335dcbb11b7f1abf00c81e9b5efc2cfeda6681859f7cfd575c73241
fetched_at: 2026-12-11T21:05:00Z
summary_oneline: "Evaluate the bigquery-graph-db brainstorm (Option A: BigQuery kernel + DuckDB cache across 5 knowledge planes) against the code; improve reuse and refactoring"
---

# Source

**Request (user, inline):** "evaluate this brainstorm to the code, improve re-utilization and refactor of code".

**Document:** `sdd/proposals/bigquery-graph-db.brainstorm.md` (653 lines, committed `b05273b2c5`).
The document is not copied here; it is read from its path.

## What the brainstorm proposes (digest)

- Problem: ArangoDB left OSI licensing; no serverless, zero-infrastructure backend exists for the
  knowledge stack. FEAT-540 gave backend-neutral registries, FEAT-520 a PostgreSQL backend
  (GraphIndex + Wiki), FEAT-824 explores PostgreSQL + SurrealDB for Ontology.
- Recommended **Option A**: a shared `parrot.knowledge.bigquery` kernel (`BigQueryClientManager`,
  `BulkLoadWriter`, `GenerationTracker`, `DuckDBSnapshotCache`) with dataset-per-tenant,
  append-only log tables + `QUALIFY ROW_NUMBER()` current views, load jobs only.
- Five planes on top of it:
  1. GraphIndex `BigQueryPersistence` (6 protocols) — `graphindex/persist_bigquery.py`.
  2. Wiki `BigQueryWikiStore` + `BigQuerySourceBackend`.
  3. Ontology `BigQueryOntologyGraphStore` + `validate_bqsql` (dialect `bqsql`), `ExternalEndpointEdgeStore`.
  4. PageIndex: new store protocols + `register_pageindex_backend` registry, `"file"` + `"bigquery"`.
  5. RAG `BigQueryStore` upgrade: load jobs, parameterized `VECTOR_SEARCH`, vector/search indexes.
- Local cache: DuckDB (via `parrot.interfaces.duckdb_engine.DuckDBEngine`), `cache="duckdb"|"none"`.
- Five open questions: dataset prefix/location, compaction policy, shared U1 vs separate tables,
  live-test dataset lifecycle, `BigQueryStore` backward compatibility.

## What this proposal must answer

1. Does every code reference in the brainstorm hold against `dev` today?
2. Which parts of the proposed new code already exist (in the repo or in `asyncdb`/`navconfig`),
   so that they are reused instead of written again?
3. Which existing code should be refactored into shared pieces first, so that the BigQuery backend
   is the third consumer of a shared layer and not a third copy?
