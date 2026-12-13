---
# SDD flow type and base branch (FEAT-145).
# - type: feature  (default)  → base_branch: the base_branch in sdd/config.json (or any non-hotfix branch)
# - type: hotfix              → base_branch MUST be the hotfix_base in sdd/config.json
type: feature
base_branch: dev
# projects: parts of the codebase this doc concerns. Use the project areas of your
#   repository (`sdd/CONVENTIONS.md` § Project areas, or the `projects` list in
#   `sdd/config.json`). Unknown values warn, not fail.
projects: [ai-parrot, ai-parrot-embeddings]
# tags: free-form kebab-case keywords for organizing specs (e.g. memory, mcp).
tags: [bigquery, graph-backend, knowledge-plane, duckdb, ontology, pageindex]
---

# Brainstorm: BigQuery Serverless Graph & Knowledge Planes (`bigquery-graph-db`)

**Date**: 2026-12-11
**Author**: Jesus Lara / Antigravity
**Status**: exploration
**Recommended Option**: Option A

---

## Problem Statement

ArangoDB changed its license away from OSI-approved open source, and operating self-hosted or manually provisioned graph database clusters in the cloud carries prohibitive Total Cost of Ownership (TCO) — always-on compute, cluster upgrades, backup/HA operations, and dedicated DevOps overhead.

AI-Parrot currently relies on ArangoDB across several knowledge planes (`GraphIndex` persistence, `LLM Wiki` retrieval plane and source manifests, `Ontology` instance graph + AQL traversals, and `ArangoStore` vector retrieval). While `FEAT-540` established backend-neutral contracts and registries across GraphIndex, Wiki, and Ontology, `FEAT-520` added a PostgreSQL backend for GraphIndex and Wiki, and `FEAT-824` (`sdd/proposals/ontology-backend.proposal.md`) is exploring a PostgreSQL + SurrealDB direction, **there is no serverless, zero-infrastructure cloud-native backend** that eliminates always-on VM/cluster management across the entire knowledge stack.

This brainstorm explores introducing **Google BigQuery** as a first-class, **coexisting** serverless cloud-native backend across all five knowledge/retrieval planes:

1. **GraphIndex** BigQuery-backed persistence driver (`GraphPersistence` + optional capability protocols).
2. **LLM Wiki** retrieval plane (`BaseWikiStore`) and source manifest backend (`SourceManifestBackend` / `AsyncSourceManifestBackend`).
3. **Ontology** instance-graph & traversal plane (`GraphDocumentStore` + `OntologyTraversalStore` with a read-only `bqsql` dialect + `ExternalEndpointEdgeStore` for `FederatedGraphStore`).
4. **PageIndex** cloud persistence (introducing a thin FEAT-540-style backend registry with `"file"` and `"bigquery"` implementations for trees, node contents, segments, and embeddings).
5. **RAG Vector Store** (`parrot/stores/bigquery.py`, `BigQueryStore`) upgraded from legacy streaming inserts + brute-force `ML.DISTANCE` to cumulative DataFrame bulk loads and native BigQuery `VECTOR_SEARCH` / `SEARCH` indexes.

Who is affected:
- **Platform / Ops teams**: eliminate always-on graph clusters in favor of pay-per-query / pay-per-GB serverless GCP BigQuery datasets.
- **Agent & Knowledge Pipeline developers**: gain one unified cloud backend (`backend="bigquery"`) across GraphIndex, Wiki, PageIndex, Ontology, and RAG with dataset-per-tenant isolation and sub-second cached traversals.
- **Data engineers**: ingest knowledge artifacts using the same DataFrame/Arrow bulk-load idiom already established in `flowtask`.

---

## Constraints & Requirements

- **Coexistence, not forced removal**: BigQuery coexists alongside existing `sqlite`, `postgres`, `arangodb`, and future `surrealdb`/`helix` backends through the FEAT-540 registries. Removing ArangoDB from the workspace is explicitly out of scope here.
- **100% Pure BigQuery for v1**: All cloud persistence, vector search, full-text search, and graph storage live strictly inside Google BigQuery. Complementary GCP services (GCS staging buckets, BI Engine reservations, Spanner Graph, Firestore) are deferred to follow-up work.
- **Dataset-per-tenant isolation**: Each tenant maps deterministically to its own BigQuery dataset (e.g. `<prefix>_<sanitized_tenant_id>`), providing clean IAM, billing attribution, and drop-tenant boundaries.
- **Cumulative DataFrame / Arrow bulk load (flowtask idiom)**: Writes accumulate mutations into `pandas.DataFrame` / `pyarrow.Table` payloads and commit via BigQuery Load Jobs (`load_table_from_dataframe` / Arrow Parquet), **never** legacy `insert_rows_json` streaming inserts (which trigger the 90-minute streaming-buffer DML lockout) and **never** row-by-row single-row DML in batch paths.
- **Latency budget**: End-to-end query latency `< 2 seconds` is acceptable for direct BigQuery queries, paired with a **configurable local read-through cache / snapshot layer** (evaluated between **DuckDB** and **SQLite**) to serve hot multi-hop traversals in `< 50 ms`.
- **FEAT-540 conformance & import ceilings**:
  - Must pass the GraphIndex persistence conformance suite (`tests/knowledge/graphindex/persistence_conformance.py`), Wiki store contract tests, and Ontology contract/validator tests (`tests/knowledge/ontology/test_contracts.py`).
  - Must preserve the FEAT-540 framework-free graph tree and import ceilings (`tests/knowledge/test_import_ceilings.py` & `tests/knowledge/test_graph_tree_imports.py`) — `google-cloud-bigquery`, `duckdb`, `pyarrow`, and `pandas` must be lazily imported inside backend factories/methods, never at package root import time.
- **Ontology security & federation**:
  - Dedicated `bqsql` dialect with read-only AST validation (`validate_bqsql` via `sqlglot`) mirroring `sqlite_validation.py`, depth-bounded recursive CTEs, and query cost guardrails (`maximum_bytes_billed`).
  - Must implement `ExternalEndpointEdgeStore` (FEAT-1008) so BigQuery ontology planes can participate in `FederatedGraphStore`.
- **Validation strategy**: Offline unit/contract tests for CI without GCP credentials, plus real live GCP BigQuery integration tests (`@pytest.mark.bigquery_live`) executed against the team's paid GCP project using local credentials.
- **Async-first**: All blocking `google-cloud-bigquery` and DuckDB/Arrow I/O runs off the `asyncio` event loop via `asyncio.to_thread` (never blocking the aiohttp/gunicorn event loop).

---

## Options Explored

### Option A: Unified Append-Only BigQuery Lakehouse Plane + Configurable DuckDB Arrow Read-Through Cache

Build a shared, lightweight **BigQuery Knowledge Kernel** (`parrot.knowledge.bigquery`) implementing dataset-per-tenant provisioning, cumulative DataFrame/Arrow bulk loading (`load_table_from_dataframe` / Parquet load jobs), versioned append-only tables with current-state clustered views (`QUALIFY ROW_NUMBER() OVER (PARTITION BY ... ORDER BY seq DESC) = 1`), and a `_plane_generations` watermark table.

All five planes plug into this shared kernel:
- **GraphIndex (`BigQueryPersistence`)**: Implements `GraphPersistence`, `IncrementalPersistence`, `TemporalGraphPersistence` (natural fit with append-only versioned rows!), `EmbeddingPersistence`, `HybridRetrievalPersistence` (BigQuery `VECTOR_SEARCH` + `SEARCH` + RRF CTE), and `SourceCoherencePersistence`. Registered via `register_graph_backend`.
- **LLM Wiki (`BigQueryWikiStore` + `BigQuerySourceBackend`)**: Implements `BaseWikiStore` (following `PostgresWikiStore`'s U1 shared-schema pattern so wiki pages and graph nodes can coexist in the same tenant dataset without duplication, plus a dedicated `wiki_sources` table so `orphan_sources()` works accurately) and `AsyncSourceManifestBackend` wrapped in `AsyncSourceBackendBridge`. Registered via `register_wiki_backend` and `register_source_backend`.
- **Ontology (`BigQueryOntologyGraphStore` + `validate_bqsql`)**: Implements `GraphDocumentStore`, `OntologyTraversalStore` (`dialect = "bqsql"`), and `ExternalEndpointEdgeStore`. Uses `sqlglot` (`read="bigquery"`) for strict AST read-only validation against active views `documents` / `edges`. Registered via `register_ontology_backend` and `register_query_validator("bqsql", validate_bqsql)`.
- **PageIndex (`BigQueryPageIndexStore` + registry)**: Introduces a minimal FEAT-540-aligned store protocol & registry (`register_pageindex_backend`) with `"file"` (existing `JSONTreeStore`/`NodeContentStore`/`SegmentStore`/`NodeEmbeddingStore`) and `"bigquery"` (tables `pi_trees`, `pi_node_contents`, `pi_segments`, `pi_embeddings` loaded in bulk DataFrames).
- **RAG (`BigQueryStore` in `parrot/stores/bigquery.py`)**: Upgraded to use the shared bulk-load path (replacing `insert_rows_json` + `_wait_for_table_insert_ready` sleep loops), parameterized `VECTOR_SEARCH` + optional `CREATE VECTOR INDEX` + optional `SEARCH` index hybrid retrieval, and dataset-per-tenant support.

**Configurable Read-Through Local Cache (`cache="duckdb" | "sqlite" | "none"`):**
- Default for long-lived servers: **`duckdb`** (reusing `parrot.interfaces.duckdb_engine.DuckDBEngine` + `to_arrow`). When a plane's `_plane_generations` watermark changes (or TTL expires), the cache pulls active table slices via BigQuery `to_arrow()` (using BigQuery Storage Read API when installed) directly into DuckDB with **zero-copy Arrow ingestion**. Hot traversals (`load_graph`, `neighbors`, `is_reachable`, recursive CTEs, local vector cosine re-scoring) run in `< 20 ms`.
- Configurable **`cache="none"`** disables local state entirely for ephemeral/stateless Cloud Run workers or pure-SQL analytical runs.
- Optional **`cache="sqlite"`** fallback adapter is possible if a deployment cannot install the `duckdb` extra (though DuckDB is the primary recommended cache engine; see comparison table below).

✅ **Pros:**
- Append-only cumulative load (`WRITE_APPEND` load jobs) completely eliminates BigQuery DML concurrency quotas, 90-minute streaming-buffer lockouts, and per-row write latency.
- Naturally delivers `TemporalGraphPersistence` (`as_of`, `history`, `diff`) and atomic `apply_update` / `revert_commit` semantics by tagging every batch with a monotonic `seq` + `commit_id` (mirroring `PostgresPersistence`'s proven bitemporal discipline).
- Zero-copy Arrow transfer (`bq.QueryJob.to_arrow()` → `DuckDBEngine`) makes cache hydration 10–50× faster than row-by-row SQLite inserts and keeps SQL syntax very close to BigQuery Standard SQL (`sqlglot.transpile(..., read="bigquery", write="duckdb")`).
- One shared BigQuery client, credential resolver, dataset-per-tenant provisioner, and `maximum_bytes_billed` guardrail across all 5 planes (including `BigQueryStore`).
- Cleanly honors FEAT-540 lazy imports and import ceilings.

❌ **Cons:**
- Append-only log tables grow over time and require periodic background/explicit compaction (`CREATE OR REPLACE TABLE ... AS SELECT * FROM current_view`) to bound scan bytes.
- BigQuery lacks multi-statement cross-table ACID locks comparable to Postgres `SERIALIZABLE`; monotonic `seq` allocation and `compare_and_swap_page` require either BigQuery multi-statement scripting transactions (`BEGIN TRANSACTION ... COMMIT TRANSACTION`) or a lightweight single-writer/optimistic-version protocol.
- Adds DuckDB cache invalidation complexity (TTL + `_plane_generations` watermark polling) and requires `ai-parrot[bigquery,duckdb]` for full cached mode.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `google-cloud-bigquery` | BigQuery SQL, Load Jobs (`load_table_from_dataframe`), `VECTOR_SEARCH`, `SEARCH` | `3.47.0` installed; `>=3.30.0` in `[bigquery]` extra |
| `google-cloud-bigquery-storage` | High-throughput Arrow stream downloads (`to_arrow()`) for DuckDB hydration | `2.30.0` in `.venv`, **not yet declared** in `pyproject.toml` `[bigquery]` extra |
| `db-dtypes` | BigQuery dtype bridge for pandas/Arrow DataFrames | `1.9.0` in `.venv`; declare under `[bigquery]` extra |
| `pyarrow` | Zero-copy columnar interchange between BigQuery Load/Read and DuckDB | `26.0.1` installed; `>=25.0` in core `ai-parrot` |
| `duckdb` | In-process columnar/recursive-CTE read-through cache | `1.5.6` installed; `>=1.0` in `[duckdb]` extra |
| `sqlglot` | Read-only AST validator for `bqsql` + optional `bigquery→duckdb` transpilation | `30.30.0` installed; `>=30.1,<31` in core `ai-parrot` |
| `pandas` | Cumulative batch DataFrame assembly (flowtask idiom) | `3.1.1` installed; in core `ai-parrot` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py` — `DuckDBEngine` & `to_arrow` (FEAT-713)
- `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py` — `GraphBackendSpec`, `register_graph_backend`
- `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` — U1 bitemporal append-only + commit/revert semantics reference
- `packages/ai-parrot/src/parrot/knowledge/wiki/store.py` & `sources_backend.py` — `BaseWikiStore`, `register_wiki_backend`, `AsyncSourceBackendBridge`, `register_source_backend`
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`, `validators.py`, `sqlite_validation.py` — contracts, `ExternalEndpointEdgeStore`, and `sqlglot` AST validation template
- `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` — existing `BigQueryStore`

---

### Option B: BigQuery Source-of-Truth + Existing SQLite Engines as the Local Shadow Cache

Use BigQuery (with cumulative DataFrame/Arrow bulk load and dataset-per-tenant tables) as the durable cloud source of truth, and use **AI-Parrot's existing SQLite planes** (`SQLitePersistence`, `SQLiteWikiStore`, `SQLiteOntologyGraphStore`, `JSONTreeStore`) as the local read-through shadow cache synced from BigQuery on watermark change.

✅ **Pros:**
- **Zero new local query/cache engine code**: immediately inherits battle-tested SQLite FTS5/BM25 (`SQLiteWikiStore`), GraphIndex SQLite reader (`SQLiteGraphReader`), and `SQLiteOntologyGraphStore` (already passing all FEAT-540 contract suites).
- **Zero extra dependency for caching**: `aiosqlite>=0.17` is already in `ai-parrot` core; no need to install `duckdb`.
- Works identically offline once a tenant snapshot is synced locally.

❌ **Cons:**
- **Slow hydration**: BigQuery returns columnar Arrow/Parquet; materializing into SQLite requires row-by-row Python unpacking, `executemany` inserts, and FTS5 index rebuilds (seconds-to-tens-of-seconds for large repos/wikis vs. milliseconds in DuckDB).
- **Dialect split**: Local cache speaks `"sqlite"` SQL while cloud BigQuery speaks `"bqsql"` — dynamic ontology queries (`execute_query` / `execute_pattern`) and `FederatedGraphStore` (which enforces one shared `dialect` across planes in `federated_store.py:80-83`) either bypass the cache or require fragile cross-dialect transpilation for JSON functions, array types, and date semantics.
- **No native vector / columnar acceleration**: Local vector similarity in SQLite still falls back to Python/NumPy brute-force loops (`rank_by_cosine`).

📊 **Effort:** Medium–High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `google-cloud-bigquery` | Cloud tables, Load Jobs, `VECTOR_SEARCH`, `SEARCH` | `>=3.30.0` in `[bigquery]` extra |
| `aiosqlite` | Local shadow SQLite files per tenant | `0.22.1` installed; `>=0.17` in core |
| `pyarrow` / `pandas` | Bulk load to BigQuery | Core `ai-parrot` |
| `sqlglot` | `bqsql` validation + dialect translation | `>=30.1,<31` in core |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` — `SQLitePersistence`
- `packages/ai-parrot/src/parrot/knowledge/wiki/store.py` — `SQLiteWikiStore` (FTS5/BM25)
- `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` — `SQLiteOntologyGraphStore`
- `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py` — `validate_sqlite_query`
- `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` — `BigQueryStore`

---

### Option C: Pure Stateless BigQuery Drivers (No Local Cache Layer)

Implement thin, completely stateless BigQuery adapters for GraphIndex, Wiki, Ontology, PageIndex, and RAG (`BigQueryStore`) with **no local DuckDB or SQLite cache**. Every read executes directly as BigQuery Standard SQL (relying solely on BigQuery clustering, partitioning, `CREATE VECTOR INDEX`, `CREATE SEARCH INDEX`, and BigQuery's 24-hour exact-query result cache).

✅ **Pros:**
- Simplest architecture — zero local disk/RAM state, zero cache invalidation bugs, trivially safe across horizontally scaled stateless replicas (Cloud Run / GKE).
- Strong single-source-of-truth semantics: every read observes the latest committed BigQuery load job immediately.
- Smallest code surface and lowest maintenance burden.

❌ **Cons:**
- **Agent tool-loop latency amplification**: While one BigQuery query completes in `0.6–1.8 s` (within the `< 2 s` single-query target), an agent performing 5–8 sequential graph/ontology/wiki calls (`resolve_entity` → `neighbors` → `is_reachable` → `get_page` → `related`) accumulates `5–15 s` of pure DB wait time per turn.
- **On-demand scan cost floor**: BigQuery on-demand billing charges a **10 MiB minimum per referenced table per uncached query**; chatty interactive agent lookups (`get_page`, `get_document`, `edges_incident`) repeatedly pay cold-scan overhead when parameters vary.
- Does not deliver the requested local read-through cache for hot traversals.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `google-cloud-bigquery` | Direct SQL execution & bulk Load Jobs | `>=3.30.0` in `[bigquery]` extra |
| `pyarrow` / `pandas` | DataFrame bulk loading | Core `ai-parrot` |
| `sqlglot` | `bqsql` read-only AST validation | Core `ai-parrot` |

🔗 **Existing Code to Reuse:**
- All FEAT-540 registry seams (`graphindex/backends.py`, `wiki/store.py`, `wiki/sources_backend.py`, `ontology/contracts.py`, `ontology/validators.py`)
- `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`

---

### Option D (Unconventional): BigQuery Columnar Control Plane + In-Process `rustworkx` Graph Engine & DuckDB SQL Serving

Treat BigQuery exclusively as the **durable append-only columnar control plane, bulk-ingest sink, and `VECTOR_SEARCH` / `SEARCH` index store**, while serving *all* graph topology operations (`is_reachable`, multi-hop neighborhoods, `edges_incident`, community/centrality analytics, `load_graph`) by hydrating a tenant's active node/edge Arrow tables into AI-Parrot's existing **`rustworkx.PyDiGraph`** (native Rust graph library already in core `ai-parrot` and used by `graphindex/assemble.py`), paired with DuckDB only for relational/JSON SQL queries.

✅ **Pros:**
- **Microsecond graph traversals**: Multi-hop BFS/DFS, shortest paths, reachability, and centrality run in native Rust (`rustworkx`) — orders of magnitude faster than SQL `WITH RECURSIVE` CTEs in either BigQuery or DuckDB, and immune to BigQuery's recursive-CTE depth/memory ceilings.
- Reuses `rustworkx` + `GraphAssembler` already in `ai-parrot` core.
- Dramatically reduces BigQuery query costs for interactive graph reasoning.

❌ **Cons:**
- **RAM ceiling**: Requires a tenant's entire active topology to fit in process memory (great up to ~1–5M nodes/edges, breaks for very large enterprise graphs).
- **Dual local engine complexity**: Maintaining synchronization across BigQuery + `rustworkx` (topology) + DuckDB (relational/JSON `bqsql`) introduces a third state representation and more failure modes.
- Dynamic `bqsql` queries (`execute_query` / `execute_pattern`) still require SQL execution (BigQuery or DuckDB), so `rustworkx` only accelerates fixed-API traversal methods (`is_reachable`, `neighbors`, `edges_incident`).

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `google-cloud-bigquery` + `google-cloud-bigquery-storage` | Durable storage, bulk loads, `VECTOR_SEARCH`, `SEARCH` | `3.47.0` / `2.30.0` in `.venv` |
| `rustworkx` | Native Rust in-memory `PyDiGraph` traversals | `0.18.1` installed; in core `ai-parrot` |
| `duckdb` | Local relational/JSON SQL cache | `1.5.6` installed; `[duckdb]` extra |
| `pyarrow` / `pandas` / `sqlglot` | Arrow transport, bulk loads, `bqsql` validation | Core `ai-parrot` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/knowledge/graphindex/assemble.py` — `GraphAssembler` (`rustworkx`)
- `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py` — `DuckDBEngine`
- `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py` & `ontology/contracts.py`

---

### DuckDB vs. SQLite Decision Matrix (Local Read-Through Cache)

Because Round 2 explicitly asked us to decide between **DuckDB** and **SQLite** for the configurable read-through cache in front of BigQuery:

| Criterion | DuckDB (`duckdb>=1.0`, `DuckDBEngine`) | SQLite (`aiosqlite>=0.17`) | Winner |
|---|---|---|---|
| **BigQuery Arrow Hydration Speed** | **Zero-copy** from `pa.Table` (`query_job.to_arrow()` → DuckDB table/view in ms) | Row-by-row Python unpack + `executemany` + FTS5 rebuild (10–50× slower) | **DuckDB** |
| **SQL Dialect Parity with BigQuery (`bqsql`)** | High: columnar types, `ARRAY`/`LIST`, `STRUCT`, `QUALIFY`, `WITH RECURSIVE`, `sqlglot` `bigquery→duckdb` is near 1:1 | Low: no native arrays/structs, no `QUALIFY`, JSON stored as text blobs | **DuckDB** |
| **Vector / Hybrid Local Scoring** | Native `FLOAT[N]` + `array_cosine_similarity` vectorized SIMD | No native vector ops (Python/NumPy fallback) | **DuckDB** |
| **Full-Text Search (BM25)** | Requires DuckDB `fts` extension (`PRAGMA create_fts_index`) or delegating `search_fts` to BQ `SEARCH` | Built-in `FTS5` (already implemented in `SQLiteWikiStore`) | **SQLite** |
| **Existing Core Dependency** | Optional extra `ai-parrot[duckdb]` (already wired via `parrot.interfaces.duckdb_engine`) | Already in `ai-parrot` core | **SQLite** |
| **Concurrent Multi-Process File Access** | Single-writer file lock (in-memory per-process snapshot avoids this cleanly) | WAL mode supports multi-reader + single-writer | **Tie** (in-memory DuckDB avoids lock) |
| **Multi-Hop Graph Traversals** | Vectorized `WITH RECURSIVE` CTEs over Arrow (< 20 ms for 100k edges) | Row-oriented `WITH RECURSIVE` (< 50 ms for moderate graphs) | **DuckDB** |

**Decision:** Choose **DuckDB (in-memory per-process snapshot hydrated zero-copy via Arrow from BigQuery, with optional disk Parquet persistence)** as the **primary read-through cache** (`cache="duckdb"`), with **`cache="none"`** for stateless serverless execution. Keep the cache behind a small internal `LocalSnapshotCache` protocol so a `sqlite` fallback could be plugged in later if a zero-extra environment ever needs FTS5 offline without DuckDB — without paying the dialect-drift and slow-hydration tax in v1.

---

## Recommendation

**Option A** is recommended because:

1. **Direct architectural alignment with BigQuery's physics**: BigQuery is an append-optimized columnar warehouse, not an OLTP row store. Option A's cumulative DataFrame/Arrow bulk-load kernel (`load_table_from_dataframe` / `WRITE_APPEND`) + append-only versioned tables + `QUALIFY ROW_NUMBER()` current views turns BigQuery's biggest liabilities (single-row DML quotas, 90-minute streaming-buffer lockouts, per-query scan floor) into strengths — delivering `TemporalGraphPersistence` (`as_of`, `history`, `diff`) and commit/revert history almost for free.
2. **Solves latency & cost for interactive agent loops without breaking statelessness**: Option C's stateless-only approach fails under multi-hop agent loops (5–8 sequential calls × ~1.5 s = 10+ s + repeated 10 MiB scan floors). Option A's **configurable DuckDB Arrow cache** gives `< 20 ms` hot traversals while keeping `cache="none"` available for ephemeral serverless workers.
3. **Avoids Option B's dialect split and slow hydration**: Reusing SQLite as the cache (Option B) forces row-by-row deserialization from Arrow and splits ontology/query semantics across `bqsql` and `sqlite`. DuckDB ingests BigQuery's Arrow frames zero-copy via existing `DuckDBEngine` (`parrot/interfaces/duckdb_engine.py`) and speaks near-identical analytical SQL (`QUALIFY`, arrays, structs, recursive CTEs).
4. **Simpler than Option D while leaving the door open**: Option D's `rustworkx` layer is a clean future optimization on top of Option A's Arrow snapshot if a workload ever needs sub-millisecond million-edge PageRank/centrality, without introducing a third state engine in v1.

**Accepted tradeoffs:**
- Eventual consistency window (bounded by configurable TTL + lightweight `_plane_generations` check) when multiple horizontally scaled replicas use local DuckDB caches; local writes are write-through so a writer always sees its own commits immediately.
- Periodic compaction job needed on write-heavy datasets to prune superseded log rows from append-only tables.
- Strict atomic multi-tenant concurrency for `compare_and_swap_page` and monotonic `CommitReceipt.seq` relies on BigQuery multi-statement transactions (`BEGIN TRANSACTION ... COMMIT TRANSACTION`) on the tiny `_commits` / `_plane_generations` metadata tables (low write volume, never hit by bulk data loads).

---

## Feature Description

### User-Facing Behavior

- **Unified backend selection**: Users configure `backend: "bigquery"` across GraphIndex (`create_graph_persistence("bigquery", ...)`), LLM Wiki (`WikiProjectConfig(backend="bigquery")` / `create_wiki_store(..., backend="bigquery")`), Ontology (`create_ontology_graph_store("bigquery", ...)` / `FederatedGraphStore` planes), PageIndex (`PageIndexToolkit(..., backend="bigquery")`), and RAG (`BigQueryStore`).
- **Configuration & credentials**: Resolved consistently via `resolve_setting` (`BIGQUERY_PROJECT_ID`, `BIGQUERY_CREDENTIALS`, `BIGQUERY_LOCATION`, `BIGQUERY_DATASET_PREFIX`, `BIGQUERY_MAX_BYTES_BILLED`, `BIGQUERY_CACHE_MODE="duckdb"|"none"`, `BIGQUERY_CACHE_TTL_SECONDS`). Uses Application Default Credentials (ADC) when explicit service-account credentials are not set.
- **Dataset-per-tenant**: Opening any plane for tenant `acme` automatically resolves (and lazily provisions on first write) the dataset `<prefix>_acme` (sanitized to BigQuery's `[A-Za-z0-9_]` naming rules with a short SHA-256 suffix when sanitization collides). Missing tenant datasets read as empty per FEAT-540 `GraphPersistence` semantics — never as an error.
- **Bulk cumulative writes (flowtask-compatible)**: Callers can either call standard contract methods (`persist_graph`, `replace_document_slice`, `upsert_pages`, `upsert_nodes`, `add_documents`) — which assemble a DataFrame/Arrow table and execute a single bulk BigQuery Load Job — OR enter a batch context (`async with store.batch(): ...`) to accumulate multiple mutations (e.g., an ontology ingestion or wiki sync) into one cumulative DataFrame load and a single generation bump.
- **Ontology queries**: Authors declare `bqsql` templates in `TraversalPattern.query_templates["bqsql"]`, and `OntologyIntentResolver(dialect="bqsql")` generates validated read-only BigQuery Standard SQL.

### Internal Behavior

1. **Shared BigQuery Knowledge Kernel (`parrot/knowledge/bigquery/` — lazily imported, framework-free)**:
   - **`BigQueryClientManager`**: Wraps `google.cloud.bigquery.Client` (and optional `BigQueryReadClient` when `google-cloud-bigquery-storage` is present), runs all blocking calls in `asyncio.to_thread`, enforces `maximum_bytes_billed` on every query job, and handles lazy dataset provisioning (`dataset_id(tenant_id)`).
   - **`BulkLoadWriter`**: Accepts lists of Pydantic models/dicts or a `pandas.DataFrame` / `pyarrow.Table`, validates/coerces schema via PyArrow, writes via `client.load_table_from_dataframe` (or `load_table_from_file` with in-memory Parquet buffer) using `WRITE_APPEND` (zero streaming buffer), and optionally runs staged `MERGE` or `CREATE OR REPLACE TABLE` compaction when explicitly invoked (`compact()`).
   - **`GenerationTracker`**: Maintains a small `_plane_generations (plane STRING, generation INT64, updated_at TIMESTAMP, commit_seq INT64)` table per tenant dataset. Every write batch advances `generation` (and `commit_seq` for GraphIndex commits) inside a tiny BigQuery transaction or atomic `MERGE`, giving caches a cheap single-row freshness check.
   - **`DuckDBSnapshotCache`**: Wraps `DuckDBEngine` (`parrot/interfaces/duckdb_engine.py`) per tenant dataset. On read, checks local TTL; if expired, checks `_plane_generations` (single tiny query). Only tables whose plane generation advanced are pulled via `query_job.to_arrow()` and registered zero-copy in DuckDB. Local mutations perform write-through updates into the in-memory DuckDB tables so read-your-own-writes holds immediately. When `cache_mode="none"`, every read runs directly against BigQuery views.

2. **Plane Implementations (all registered lazily via FEAT-540 seams)**:
   - **GraphIndex (`BigQueryPersistence`)**:
     - Tables in tenant dataset: `gi_nodes_log`, `gi_edges_log`, `gi_commits`, `gi_commit_items`, `gi_embeddings`, `gi_files` + active views `gi_nodes_current`, `gi_edges_current` (`QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY commit_seq DESC) = 1` filtered by `NOT is_deleted`).
     - `apply_update` captures pre-images (including incident edges removed with a node), assigns monotonic `seq`, bulk-loads the commit/node/edge rows, and records `CommitReceipt`. `revert_commit` checks for later commits touching any item key (refusing with conflicting `commit_id`), then appends a new revert commit restoring pre-images.
     - `as_of(when)`, `history(concept_id)`, `diff(concept_id, t1, t2)` query the append-only log directly.
     - `hybrid_retrieve` fuses graph neighborhood (DuckDB cache or BQ `WITH RECURSIVE`), `VECTOR_SEARCH` on `gi_embeddings`, and `SEARCH` lexical match via RRF (`k=60`, matching `PostgresPersistence`).
   - **LLM Wiki (`BigQueryWikiStore` + `BigQuerySourceBackend`)**:
     - Shares the tenant dataset's append-only pattern (`wiki_pages_log`, `wiki_edges_log`, `wiki_page_attrs`, `wiki_embeddings`, `wiki_meta`, `wiki_sources_log`) with current views.
     - `search_fts` uses BigQuery `SEARCH(...)` (with `CREATE SEARCH INDEX` created during `rebuild_index()`) + token/BM25-style ranking; `search_vector` uses BigQuery `VECTOR_SEARCH` (falling back to exact cosine distance on small tables below BigQuery's vector-index minimum row threshold of 5,000 rows).
     - `compare_and_swap_page` uses a BigQuery multi-statement transaction (`BEGIN TRANSACTION` → verify current `content_hash` → append new version → `COMMIT TRANSACTION`) to preserve ADR audit safety (FEAT-578).
     - `BigQuerySourceBackend` implements `AsyncSourceManifestBackend` over `wiki_sources_log`, registered via `register_source_backend("bigquery", ...)` wrapped in `AsyncSourceBackendBridge`.
   - **Ontology (`BigQueryOntologyGraphStore` + `validate_bqsql`)**:
     - Mirrors `SQLiteOntologyGraphStore`'s proven schema: `_collections`, `_documents_log`, `_edges_log`, plus active views `documents` and `edges` (clustered by `collection, _key` and `collection, _from, _to`).
     - `dialect: ClassVar[str] = "bqsql"`.
     - `validate_bqsql(query, max_depth)` parses with `sqlglot.parse(query, read="bigquery")`, enforcing read-only `SELECT` / `WITH [RECURSIVE]`, allowlisted relations (`documents`, `edges`, and in-scope CTEs), allowlisted safe functions (`JSON_VALUE`, `JSON_EXTRACT_SCALAR`, `LOWER`, `COALESCE`, aggregates, etc.), no qualified cross-dataset/cross-project table references (preventing tenant escape!), and bounded recursive depth (`<= max_depth`).
     - Implements `ExternalEndpointEdgeStore.create_edges_with_external_endpoints(...)` so BigQuery planes work inside `FederatedGraphStore` alongside other `bqsql` planes.
   - **PageIndex (Protocol + Registry + `BigQueryPageIndexStore`)**:
     - Extracts lightweight structural Protocols (`TreeStoreProtocol`, `NodeContentStoreProtocol`, `SegmentStoreProtocol`, `NodeEmbeddingStoreProtocol`) and a `PageIndexBackendSpec` + `register_pageindex_backend` registry (`"file"` default wrapping existing stores; `"bigquery"` backed by `pi_trees`, `pi_node_contents`, `pi_segments`, `pi_embeddings` loaded cumulatively via DataFrames).
     - `PageIndexToolkit` accepts `backend: str = "file"` (defaulting to `"file"` for 100% backward compatibility) plus `backend_options: dict[str, Any] | None = None`.
   - **RAG Vector Store (`BigQueryStore` in `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`)**:
     - Replaces `insert_rows_json` + `_wait_for_table_insert_ready` sleep hacks with cumulative `load_table_from_dataframe` (Arrow/Parquet load job) — eliminating streaming-buffer DML failures when `delete_documents` runs immediately after `add_documents`.
     - Upgrades `similarity_search` to parameterized `@query_embedding` queries using `VECTOR_SEARCH` when a vector index exists (and exact `ML.DISTANCE` with query parameters — never string-interpolated float literals! — on small tables < 5,000 rows), adds `create_vector_index()` / `create_search_index()`, optional hybrid lexical+vector search, and dataset-per-tenant helper integration.

### Edge Cases & Error Handling

- **BigQuery Vector Index Minimum Row Threshold**: BigQuery `CREATE VECTOR INDEX` requires a minimum number of rows (~5,000 rows) before an IVF/TreeAH index activates; below that threshold (or while the index is building), queries automatically use brute-force `VECTOR_SEARCH(..., options => '{"use_brute_force": true}')` seamlessly without failing.
- **No Streaming Buffer Lockout**: Because all writes use Load Jobs (`load_table_from_dataframe`) instead of `insert_rows_json`, immediate subsequent `DELETE`/`MERGE`/compaction never fails with `UPDATE or DELETE statement over table ... would affect rows in the streaming buffer`.
- **Dataset-per-Tenant Naming & Security**: Tenant IDs containing hyphens, slashes, or uppercase characters are deterministically sanitized to valid BigQuery dataset IDs (`^[A-Za-z0-9_]{1,1024}$`) with a collision-proof hash suffix. `validate_bqsql` strictly forbids qualified `project.dataset.table` or `INFORMATION_SCHEMA` references in dynamic LLM queries so a query can never escape the tenant's dataset.
- **Cost Runaway Protection**: Every query job sets `QueryJobConfig(maximum_bytes_billed=...)` (configurable default, e.g., 1 GiB) and `default_dataset` scoped to the tenant dataset; exceeding the limit raises a clear `BigQueryCostLimitError` rather than silently running an expensive scan.
- **Missing Tenant Dataset**: Reads (`load_graph`, `get_page`, `get_all_nodes`, `list_trees`) catch `google.cloud.exceptions.NotFound` on an uninitialized tenant dataset and return empty results per FEAT-540 rules; non-`NotFound` errors (auth failures, quota exceeded, network errors) propagate unchanged and are never swallowed.
- **Empty DataFrame / Zero-Row Batch**: Bulk-load helpers short-circuit cleanly on empty batches without submitting redundant BigQuery Load Jobs.
- **DuckDB Cache Eviction / Failure**: If DuckDB cache hydration fails (e.g., OOM or invalid local temp file), log a warning and fall back cleanly to direct BigQuery execution (or raise if strict mode is set), without corrupting cloud state.
- **Import Ceilings**: Importing `parrot.knowledge.graphindex`, `parrot.knowledge.wiki.cli`, or `parrot.knowledge.ontology.schema` MUST NEVER import `google.cloud.bigquery`, `duckdb`, or `pandas`; all BigQuery modules are imported strictly through lazy `"module:callable"` factory paths.

---

## Capabilities

### New Capabilities

- `bigquery-knowledge-kernel`: Shared dataset-per-tenant BigQuery client manager, cumulative DataFrame/Arrow bulk loader, `_plane_generations` watermark tracker, compaction helper, and `maximum_bytes_billed` cost guardrails. *If not built*: Every plane would duplicate BigQuery auth, dataset provisioning, Arrow load-job logic, and cost limits, causing inconsistent schemas and streaming-buffer bugs.
- `bigquery-duckdb-read-cache`: Configurable opt-in local DuckDB Arrow read-through snapshot cache (`cache="duckdb" | "none"`) with generation-watermark invalidation and write-through updates. *If not built*: Multi-hop agent loops would suffer 5–15 s cumulative cold-query latency and repeated 10 MiB minimum scan charges on every interactive lookup.
- `graphindex-bigquery-backend`: `BigQueryPersistence` implementing `GraphPersistence` + `IncrementalPersistence`, `TemporalGraphPersistence`, `EmbeddingPersistence`, `HybridRetrievalPersistence`, and `SourceCoherencePersistence`, registered under `"bigquery"` in `graphindex/backends.py`. *If not built*: GraphIndex has no serverless cloud-native replacement for ArangoDB.
- `wiki-bigquery-backend`: `BigQueryWikiStore` (`BaseWikiStore`) and `BigQuerySourceBackend` (`AsyncSourceManifestBackend` + `AsyncSourceBackendBridge`), registered under `"bigquery"` in `wiki/store.py` and `wiki/sources_backend.py`. *If not built*: LLM Wiki cannot run its retrieval plane or source manifest serverlessly in BigQuery.
- `ontology-bigquery-backend`: `BigQueryOntologyGraphStore` (`GraphDocumentStore`, `OntologyTraversalStore`, `ExternalEndpointEdgeStore`) with `"bqsql"` dialect and `sqlglot`-based `validate_bqsql` AST validator registered in `ontology/contracts.py` and `ontology/validators.py`. *If not built*: Per-tenant ontology instance graphs and dynamic traversals would remain tied to ArangoDB or local SQLite.
- `pageindex-backend-registry-and-bigquery`: Backend-neutral PageIndex store protocols + registry (`"file"` default + `"bigquery"` implementation for trees, node contents, segments, and embeddings). *If not built*: PageIndex remains locked to local filesystem directories and cannot be hosted in BigQuery.

### Modified Capabilities

- `bigquery-vector-store` (`packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py`): Upgrade `BigQueryStore` from legacy `insert_rows_json` + string-interpolated `ML.DISTANCE` to cumulative DataFrame/Arrow bulk loading, parameterized `VECTOR_SEARCH` + `CREATE VECTOR INDEX` + optional `SEARCH` index hybrid search, and dataset-per-tenant helpers.
- `graphindex-core-seams` (FEAT-540): Register `"bigquery"` backend entries lazily in `graphindex/backends.py`, `wiki/store.py`, `wiki/sources_backend.py`, `ontology/contracts.py`, and `ontology/validators.py` without breaching import ceilings.
- `pageindex-toolkit`: Wire `PageIndexToolkit` (`parrot/knowledge/pageindex/toolkit.py`) to construct its stores through the new PageIndex backend registry while keeping `"file"` as the default.

### Deferred Capabilities

- Deferred: `gcp-complementary-services` — GCS staging buckets for multi-GB Parquet loads, BigQuery BI Engine reservations, Firestore/Spanner Graph hybrid planes. Would be justified if single tenant datasets exceed multi-terabyte scale or require sub-50 ms stateless global OLTP writes without local caching.
- Deferred: `arangodb-workspace-removal` — Removing `ArangoPersistence`, `ArangoDBWikiStore`, `ArangoOntologyGraphStore`, `ArangoStore`, and `parrot-formdesigner` Arango sinks across the workspace. Handled separately once BigQuery (and/or Postgres+SurrealDB under FEAT-824) reaches full production soak parity.
- Deferred: `aql-to-bqsql-auto-transpiler` — Automatic mechanical translation of legacy ArangoDB AQL strings into BigQuery Standard SQL. Authoring explicit `query_templates["bqsql"]` entries is safer and matches the SQLite precedent (`FEAT-998`).
- Deferred: `sqlite-local-cache-adapter` — Optional SQLite-backed local cache adapter (`cache="sqlite"`) for environments that cannot install `ai-parrot[duckdb]`. DuckDB Arrow caching covers the primary use case; add SQLite cache only if an edge deployment blocks the `duckdb` extra.
- Deferred: `cross-dialect-federation` — Allowing a single `FederatedGraphStore` to mix `"sqlite"` and `"bqsql"` planes simultaneously (currently `FederatedGraphStore` enforces a single dialect per federation). Would be justified if hybrid local-SQLite + cloud-BigQuery ontology federations are needed later.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/bigquery/` (new) | adds | Shared kernel (`client.py`, `bulk_loader.py`, `cache_duckdb.py`, `schema.py`, `config.py`), lazily imported only |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py` | modifies | Register lazy `"bigquery"` `GraphBackendSpec` (`extra="bigquery"`) |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_bigquery.py` (new) | adds | `BigQueryPersistence` implementing all 6 GraphIndex protocols |
| `packages/ai-parrot/src/parrot/knowledge/wiki/store.py` | modifies | Add lazy `"bigquery"` entry in `_BUILTIN_WIKI_BACKENDS` (or register via `register_wiki_backend`) |
| `packages/ai-parrot/src/parrot/knowledge/wiki/bigquery_store.py` & `bigquery_sources.py` (new) | adds | `BigQueryWikiStore` & `BigQuerySourceBackend` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py` | modifies | Register lazy `"bigquery"` source-manifest factory |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | modifies | Add lazy `"bigquery"` branch in `create_ontology_graph_store` (or register via `register_ontology_backend`) |
| `packages/ai-parrot/src/parrot/knowledge/ontology/bigquery_store.py` & `bqsql_validation.py` (new) | adds | `BigQueryOntologyGraphStore` (`dialect="bqsql"`, `ExternalEndpointEdgeStore`) & `validate_bqsql` |
| `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py` | modifies | Register `"bqsql"` validator lazily or on import of `bqsql_validation` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/backends.py` & `bigquery_store.py` (new) | adds | PageIndex store protocols, `"file"` + `"bigquery"` registry, BigQuery tree/content/segment/embedding stores |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | modifies | Accept `backend="file"` + `backend_options`, resolve stores via registry |
| `packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` | modifies | Upgrade `BigQueryStore` to DataFrame bulk load, parameterized `VECTOR_SEARCH`, vector/search indexes, dataset-per-tenant |
| `packages/ai-parrot/pyproject.toml` & `packages/ai-parrot-embeddings/pyproject.toml` | modifies | Declare `google-cloud-bigquery-storage>=2.25.0` and `db-dtypes>=1.2.0` in `[bigquery]` extra |
| `packages/ai-parrot/tests/knowledge/` & `packages/ai-parrot-embeddings/tests/` | adds | Offline unit/contract tests + `@pytest.mark.bigquery_live` GCP integration suite + import-ceiling verification |

---

## Code Context

### User-Provided Code

```python
# Source: user-provided
# No code snippets were pasted during discovery.
```

### Verified Codebase References

#### Classes & Signatures

```python
# From packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:102-191
@runtime_checkable
class GraphPersistence(Protocol):  # line 103
    async def persist_graph(self, ctx: Any, nodes: list[Any], edges: list[Any]) -> dict[str, Any]: ...  # line 125
    async def replace_document_slice(
        self, ctx: Any, document_uri: str, nodes: list[Any], edges: list[Any],
    ) -> dict[str, Any]: ...  # line 126
    async def load_graph(self, ctx: Any) -> tuple[list[Any], list[Any]]: ...  # line 133
    async def apply_update(self, ctx: Any, update: Any) -> Any: ...  # line 134
    async def get_commit(self, ctx: Any, commit_id: str) -> dict[str, Any] | None: ...  # line 135
    async def list_commits(
        self, ctx: Any, *, run_id: str | None = None, agent_id: str | None = None, limit: int = 50,
    ) -> list[dict[str, Any]]: ...  # line 136
    async def revert_commit(
        self, ctx: Any, commit_id: str, *, agent_id: str, run_id: str | None = None,
    ) -> Any: ...  # line 144
    async def close(self) -> None: ...  # line 152

@runtime_checkable
class IncrementalPersistence(Protocol):  # line 156
    async def is_stale(self, ctx: Any, source_uri: str, mtime: float, sha1: str) -> bool: ...  # line 159

@runtime_checkable
class TemporalGraphPersistence(Protocol):  # line 163
    async def as_of(self, ctx: Any, when: Any) -> tuple[list[Any], list[Any]]: ...  # line 166
    async def history(self, ctx: Any, concept_id: str) -> list[Any]: ...  # line 167
    async def diff(self, ctx: Any, concept_id: str, t1: Any, t2: Any) -> Any: ...  # line 168

@runtime_checkable
class EmbeddingPersistence(Protocol):  # line 172
    async def upsert_embeddings(self, ctx: Any, vectors: dict[str, Any], *, model: str = "") -> int: ...  # line 175

@runtime_checkable
class HybridRetrievalPersistence(Protocol):  # line 179
    async def hybrid_retrieve(self, ctx: Any, query: str, *, top_k: int = 10, **options: Any) -> list[Any]: ...  # line 182

@runtime_checkable
class SourceCoherencePersistence(Protocol):  # line 186
    async def file_hashes(self, ctx: Any) -> list[tuple[str, str]]: ...  # line 189
```

```python
# From packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py:22-116
class GraphBackendSpec(BaseModel):  # line 22
    name: str
    factory: str
    required_options: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    extra: str | None = None
    project_options: str | None = None

def register_graph_backend(spec: GraphBackendSpec) -> None: ...  # line 46
def graph_backend_names() -> tuple[str, ...]: ...  # line 55
def graph_backend_spec(name: str) -> GraphBackendSpec: ...  # line 60
async def create_graph_persistence(backend: str, **options: Any) -> GraphPersistence: ...  # line 94
```

```python
# From packages/ai-parrot/src/parrot/knowledge/wiki/store.py:714-1054, 3339
class WikiBackendSpec(BaseModel):  # line 714
    name: str
    kind: Literal["local", "server"]
    factory: Any
    resolve_options: Any = None
    is_built: str | None = None
    extra: str | None = None

def register_wiki_backend(
    name: str,
    factory: Callable[..., BaseWikiStore],
    *,
    kind: Literal["local", "server"] = "server",
    resolve_options: Callable[[Any], dict[str, Any]] | None = None,
) -> None: ...  # line 796

class BaseWikiStore(ABC):  # line 872
    supports_attrs: bool = False  # line 891
    async def upsert_pages(self, pages: list[WikiPageRecord]) -> int: ...  # line 919
    async def add_edges(self, edges: list[tuple]) -> int: ...  # line 922
    async def replace_source_slice(
        self, source_id: str, pages: list[WikiPageRecord], edges: Optional[list[tuple[str, str, str]]] = None,
    ) -> dict[str, Any]: ...  # line 925
    async def delete_page(self, concept_id: str) -> bool: ...  # line 933
    async def upsert_embedding(self, concept_id: str, vector: list[float], model: str = "") -> None: ...  # line 936
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]: ...  # line 940
    async def list_pages(
        self, category: Optional[str] = None, limit: int = 100, origin: Optional[list[str]] = None,
    ) -> list[dict[str, Any]]: ...  # line 943
    async def search_fts(self, query: str, category: Optional[str] = None, limit: int = 10) -> list[dict[str, Any]]: ...  # line 951
    async def search_vector(self, embedding: list[float], limit: int = 10) -> list[dict[str, Any]]: ...  # line 954
    async def neighbors(self, concept_id: str, rel: Optional[str] = None, direction: str = "both") -> list[dict[str, Any]]: ...  # line 957
    async def compare_and_swap_page(self, page: WikiPageRecord, expected_content_hash: Optional[str]) -> bool: ...  # line 999

def create_wiki_store(
    storage_dir: str | Path, wiki_name: str = "", backend: str = "sqlite", **kwargs: Any,
) -> BaseWikiStore: ...  # line 3339
```

```python
# From packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:49-116, 281
@runtime_checkable
class SourceManifestBackend(Protocol): ...  # line 50

@runtime_checkable
class AsyncSourceManifestBackend(Protocol): ...  # line 67

def register_source_backend(name: str, factory: SourceBackendFactory) -> None: ...  # line 87
def create_source_backend(name: str, **options: Any) -> SourceManifestBackend: ...  # line 98
class AsyncSourceBackendBridge: ...  # line 281
```

```python
# From packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:14-246
class UpsertResult(BaseModel):  # line 14
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0

class DynamicQuery(BaseModel):  # line 22
    dialect: str
    text: str
    bind_vars: dict[str, Any] = Field(default_factory=dict)
    collection_binds: dict[str, str] = Field(default_factory=dict)

class GraphDocumentStore(ABC): ...  # line 31
class OntologyTraversalStore(ABC):  # line 111
    dialect: ClassVar[str]  # line 114
class ExternalEndpointEdgeStore(ABC):  # line 174
    async def create_edges_with_external_endpoints(
        self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]], *, external_endpoint_ids: frozenset[str],
    ) -> int: ...  # line 182

def register_ontology_backend(name: str, factory: Callable[..., GraphDocumentStore]) -> None: ...  # line 202
def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore: ...  # line 212
```

```python
# From packages/ai-parrot/src/parrot/knowledge/ontology/validators.py:107-141
def register_query_validator(
    dialect: str, validator: Callable[[str, int | None], Awaitable[str]],
) -> None: ...  # line 107
async def validate_query(dialect: str, text: str, max_depth: int | None = None) -> str: ...  # line 120
```

```python
# From packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py:188, 201
class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore, ExternalEndpointEdgeStore):  # line 188
    dialect: ClassVar[str] = "sqlite"  # line 201

# From packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py:62-83
class FederatedGraphStore(GraphDocumentStore, OntologyTraversalStore):  # line 62
    # Invariant (lines 80-82): all planes in one federation must share a single `dialect`.
```

```python
# From packages/ai-parrot/src/parrot/knowledge/pageindex/
class JSONTreeStore: ...  # store.py:23
class NodeContentStore: ...  # content_store.py:80
class SegmentStore: ...  # segment_store.py:25
class NodeEmbeddingStore: ...  # embedding_store.py:47
class PageIndexToolkit(AbstractToolkit): ...  # toolkit.py:224 (wires stores at lines 356-392)
```

```python
# From packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py:23-640
class BigQueryStore(AbstractStore):  # line 23
    async def add_documents(self, documents: List[Document], table: str = None, dataset: str = None, ...) -> None: ...  # line 449 (currently uses insert_rows_json at line 527)
    async def similarity_search(self, query: str, table: str = None, dataset: str = None, ...) -> List[SearchResult]: ...  # line 583 (currently uses ML.DISTANCE with literal array at line 619-630)
```

```python
# From packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:33, 94
def to_arrow(frame: Any, *, decimal_columns: tuple[str, ...] = (), allow_float: bool = False) -> "pa.Table": ...  # line 33
class DuckDBEngine:  # line 94
    def __init__(self, *, threads: int = 4, database: str = ":memory:") -> None: ...  # line 97
```

#### Verified Imports

```python
# All imports verified against live .venv at HEAD 2b44a0432c3b8c58cc440f4455999eb652e689ad:
from parrot.knowledge.graphindex.protocols import (
    GraphPersistence,
    IncrementalPersistence,
    TemporalGraphPersistence,
    EmbeddingPersistence,
    HybridRetrievalPersistence,
    SourceCoherencePersistence,
    edge_key,
    CapabilityUnavailable,
)  # packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py:11-191
from parrot.knowledge.graphindex.backends import (
    GraphBackendSpec,
    register_graph_backend,
    graph_backend_names,
    graph_backend_spec,
    create_graph_persistence,
)  # packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py:22-94
from parrot.knowledge.wiki.store import (
    BaseWikiStore,
    WikiBackendSpec,
    register_wiki_backend,
    wiki_backend_names,
    wiki_backend_spec,
    create_wiki_store,
    _BUILTIN_WIKI_BACKENDS,
)  # packages/ai-parrot/src/parrot/knowledge/wiki/store.py:714-3339
from parrot.knowledge.wiki.sources_backend import (
    SourceManifestBackend,
    AsyncSourceManifestBackend,
    AsyncSourceBackendBridge,
    register_source_backend,
    create_source_backend,
)  # packages/ai-parrot/src/parrot/knowledge/wiki/sources_backend.py:49-281
from parrot.knowledge.wiki.runtime import persistence_for_project  # packages/ai-parrot/src/parrot/knowledge/wiki/runtime.py:34
from parrot.knowledge.wiki.project import WikiProjectConfig, WikiNamespaceConfig, resolve_setting  # packages/ai-parrot/src/parrot/knowledge/wiki/project.py:188,590,883
from parrot.knowledge.ontology.contracts import (
    GraphDocumentStore,
    OntologyTraversalStore,
    ExternalEndpointEdgeStore,
    DynamicQuery,
    UpsertResult,
    register_ontology_backend,
    create_ontology_graph_store,
)  # packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:14-212
from parrot.knowledge.ontology.validators import (
    register_query_validator,
    validate_query,
    validate_aql,
)  # packages/ai-parrot/src/parrot/knowledge/ontology/validators.py:36-120
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore  # packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py:188
from parrot.knowledge.ontology.sqlite_validation import validate_sqlite_query  # packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py:252
from parrot.knowledge.ontology.federated_store import FederatedGraphStore  # packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py:62
from parrot.knowledge.ontology.schema import TraversalPattern, TenantContext  # packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:402,775
from parrot.knowledge.pageindex.store import JSONTreeStore  # packages/ai-parrot/src/parrot/knowledge/pageindex/store.py:23
from parrot.knowledge.pageindex.content_store import NodeContentStore  # packages/ai-parrot/src/parrot/knowledge/pageindex/content_store.py:80
from parrot.knowledge.pageindex.segment_store import SegmentStore  # packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:25
from parrot.knowledge.pageindex.embedding_store import NodeEmbeddingStore  # packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:47
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit  # packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:224
from parrot.stores import AbstractStore, supported_stores  # packages/ai-parrot/src/parrot/stores/__init__.py:7-37
from parrot.stores.bigquery import BigQueryStore  # packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py:23
from parrot.interfaces.duckdb_engine import DuckDBEngine, to_arrow  # packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py:33,94
from parrot.conf import BIGQUERY_CREDENTIALS, BIGQUERY_PROJECT_ID, BIGQUERY_DATASET  # packages/ai-parrot/src/parrot/conf.py:322-324
```

#### Key Attributes & Constants

- `parrot.conf.BIGQUERY_CREDENTIALS`, `BIGQUERY_PROJECT_ID` (fallback `"navigator"`), `BIGQUERY_DATASET` (fallback `"navigator"`) (`packages/ai-parrot/src/parrot/conf.py:322-324`)
- `parrot.stores.supported_stores["bigquery"]` → `"BigQueryStore"` (`packages/ai-parrot/src/parrot/stores/__init__.py:13`)
- `parrot.knowledge.wiki.store._BUILTIN_WIKI_BACKENDS` → `{"sqlite", "memory", "arangodb", "postgres"}` (`packages/ai-parrot/src/parrot/knowledge/wiki/store.py:784-789`)
- `TraversalPattern.query_templates` → `dict[str, str]` (`packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:432`)
- `SQLiteOntologyGraphStore.dialect` → `"sqlite"` (`packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py:201`)
- `BaseWikiStore.supports_attrs` → `bool = False` (`packages/ai-parrot/src/parrot/knowledge/wiki/store.py:891`)
- `CEILINGS` import-budget tests (`packages/ai-parrot/tests/knowledge/test_import_ceilings.py:16-26`): `ontology.schema <= 240`, `graphindex <= 800`, `graphindex.builder <= 1200`, `wiki.cli <= 850`

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.knowledge.graphindex.BigQueryPersistence`~~ — does not exist yet
- ~~`parrot.knowledge.wiki.BigQueryWikiStore`~~ — does not exist yet
- ~~`parrot.knowledge.wiki.BigQuerySourceBackend`~~ — does not exist yet
- ~~`parrot.knowledge.ontology.BigQueryOntologyGraphStore`~~ — does not exist yet
- ~~`parrot.knowledge.ontology.validate_bqsql`~~ — does not exist yet
- ~~`parrot.knowledge.pageindex.register_pageindex_backend`~~ — PageIndex has no backend registry yet
- ~~`parrot.knowledge.pageindex.BigQueryTreeStore`~~ — does not exist yet
- ~~`google-cloud-bigquery-storage` in `packages/ai-parrot/pyproject.toml` or `packages/ai-parrot-embeddings/pyproject.toml`~~ — installed transitively in `.venv` (`2.30.0`) but NOT yet declared in `[bigquery]` extras

---

## Parallelism Assessment

- **Internal parallelism**: High after Phase 1 (the shared BigQuery kernel + DuckDB read-through cache). Once `parrot/knowledge/bigquery/` lands, the five plane implementations are cleanly separable by module and test suite:
  1. **Wave 1 (foundational, sequential)**: Shared BigQuery Knowledge Kernel + DuckDB Arrow Read-Through Cache (`parrot/knowledge/bigquery/`) + `[bigquery]` extra deps.
  2. **Wave 2 (parallelizable in independent worktrees)**:
     - Stream A: `GraphIndex` (`persist_bigquery.py` + `persistence_conformance` + temporal/hybrid tests)
     - Stream B: `LLM Wiki` (`bigquery_store.py` + `bigquery_sources.py` + wiki contract tests)
     - Stream C: `Ontology` (`bigquery_store.py` + `bqsql_validation.py` + federation/contract tests)
     - Stream D: `PageIndex` (store protocols + registry + `bigquery_store.py` + toolkit wiring)
     - Stream E: `RAG Store` (`packages/ai-parrot-embeddings/src/parrot/stores/bigquery.py` upgrade)
  3. **Wave 3 (convergence, sequential)**: Registry wiring in shared entry points (`graphindex/backends.py`, `wiki/store.py`, `wiki/sources_backend.py`, `ontology/contracts.py`, `ontology/validators.py`), import-ceiling verification (`test_import_ceilings.py`, `test_graph_tree_imports.py`), and live GCP `@pytest.mark.bigquery_live` end-to-end validation.
- **Cross-feature independence**: Several open SDD specs touch adjacent files:
  - `helixdb-provider` (26/26 open): also registers a backend in `graphindex/backends.py`, `wiki/store.py`, `wiki/sources_backend.py`, `ontology/contracts.py` — trivial additive merges in registries, zero implementation overlap.
  - `ontology-backend` (1/22 open) and `procedural-graph-plane` (1/20 open): touch `ontology/` contracts/stores; nearly complete.
  - `pageindex-llm-walk-guided-descent` (6/6 open): touches `pageindex/` retrieval/toolkit — coordinate before editing `pageindex/toolkit.py` in Stream D.
- **Recommended isolation**: `mixed`
- **Rationale**: Wave 1 (shared kernel) and Wave 3 (registry wiring + live integration) run sequentially in the feature worktree, while the five Wave 2 plane implementations (GraphIndex, Wiki, Ontology, PageIndex, `BigQueryStore`) touch completely disjoint files and can execute in parallel task worktrees without merge conflicts.

---

## Open Questions

- [ ] **Dataset naming prefix & GCP location defaults**: Should tenant datasets default to `parrot_<tenant>` in `US` (configurable via `BIGQUERY_DATASET_PREFIX` and `BIGQUERY_LOCATION`), or reuse `BIGQUERY_DATASET` as the prefix? — *Owner: Jesus Lara*
- [ ] **Compaction policy for append-only tables**: Should log compaction (`CREATE OR REPLACE TABLE ... AS SELECT * FROM current_view`) run explicitly via CLI/admin method (`store.compact()`), or auto-trigger when a table's log-to-live row ratio exceeds a threshold (e.g. `> 5x`)? — *Owner: Jesus Lara*
- [ ] **Shared U1 vs. separate GraphIndex & Wiki tables in BigQuery**: Should `BigQueryPersistence` and `BigQueryWikiStore` share one unified `gi_nodes_log` / `gi_edges_log` table pair inside the tenant dataset (like `PostgresPersistence` + `PostgresWikiStore` U1 in FEAT-520), or keep separate `gi_*` and `wiki_*` tables for simpler independent compaction and `dump_edges()` scoping? — *Owner: Jesus Lara*
- [ ] **Live test GCP dataset lifecycle**: What GCP project ID / dataset prefix (e.g., `parrot_test_<uuid>`) and cleanup teardown policy should `@pytest.mark.bigquery_live` use so live test runs leave zero orphaned datasets? — *Owner: Jesus Lara*
- [ ] **BigQuery `BigQueryStore` backward compatibility**: Should `BigQueryStore` in `parrot/stores/bigquery.py` keep a `legacy_streaming=False` escape hatch or switch unconditionally to DataFrame Load Jobs + parameterized `VECTOR_SEARCH`? — *Owner: Jesus Lara*
