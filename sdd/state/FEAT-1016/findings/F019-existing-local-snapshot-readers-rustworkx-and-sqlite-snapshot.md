---
id: F019
query_id: Q009
type: wiki_query
intent: "Existing read-through / snapshot cache layers in the knowledge stack (SQLiteGraphReader, wiki federation, plane cache)."
executed_at: 2026-12-11T21:40:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FW-009]
---

# F019 — No generic read-through cache exists, but two local-snapshot readers do: `SQLiteGraphReader` (rustworkx hydration, the brainstorm's Option D) and the vocabulary SQLite snapshot store (FEAT-824 decision d3)

## Summary

The query for a read-through/snapshot cache returned no generic cache layer in the knowledge stack. Two precedents exist. (1) `graphindex/sqlite_reader.py` — `SQLiteGraphReader` (FEAT-240) loads all nodes and edges of a SQLite artefact into an in-memory `rustworkx.PyDiGraph` (`load()`), serves HOT synchronous navigation from memory (`children`, `who_extends`, `find_model`) and COLD async lookups from the database (FTS5 search, source spans with an LRU body cache). That is the hydrate-then-traverse-in-Rust pattern the brainstorm files under Option D as a future optimisation; the code to build the graph from row iterators already exists. (2) ADR-0010 decision d3: "Local reads the ontology from a read-only SQLite snapshot by `(ontology_id, version)`" — implemented in FEAT-824 Phase 2 as the `snapshot` vocabulary backend built by `parrot ontology snapshot`. This is a versioned, immutable local snapshot keyed by a version number, the same invalidation idea as the brainstorm's `_plane_generations` watermark. Also relevant: `knowledge/retrieval/wiki_cache.py` holds L1 cache models with no persistence, and `ledger::issue:93f2022d934a` records a reader-protection bug in an existing wiki cache refresh (`ensure_fresh` releases the lock before readers finish) — the exact failure mode a TTL + generation cache must avoid.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/sqlite_reader.py`
  symbol: `SQLiteGraphReader`
  wiki_page_id: file:sdd/tasks/completed/TASK-1575-sqlite-graph-reader.md (score 0.70, query "graph reader snapshot cache read-through")
  excerpt: |
    `load()` opens the DB read-only (`file:...?mode=ro, uri=True`) and builds `_idx_by_id`, `_payload_by_id`, and
    `_model_index` from the `nodes` table, then adds all `edges` to the `rustworkx.PyDiGraph`.
    HOT sync navigation: list_models(), get_node(), children(), who_extends(), find_model()
    COLD async: search_symbols() (FTS5/BM25 over nodes_fts), get_source() (asyncio.to_thread + LRU cache)

- path: `docs/decisions/graph-backends-postgres-surrealdb.md`
  symbol: `Decision Metadata d3`
  wiki_page_id: file:docs/decisions/graph-backends-postgres-surrealdb.md
  excerpt: |
    - id: d3
      statement: Local reads the ontology from a read-only SQLite snapshot by (ontology_id, version)
      rationale: Read-mostly; eliminates a local daemon; works offline

- path: `wiki/knowledge/ontology-backend-programme.md`
  symbol: `Usage Examples`
  wiki_page_id: file:wiki/knowledge/ontology-backend-programme.md
  excerpt: |
    store = create_ontology_store()  # ONTOLOGY_BACKEND: "postgres" (default) or "snapshot"
    The `snapshot` backend needs no database. Its files are built with the `parrot ontology snapshot` command

- path: `packages/ai-parrot/src/parrot/knowledge/retrieval/wiki_cache.py`
  symbol: `WikiPage`
  wiki_page_id: file:sdd/proposals/ontology-backend.proposal.md (§2.1 row 33)
  excerpt: |
    L1 synthesis cache models; no persistence layer found

## Notes

- `SQLiteGraphReader` is tied to the SQLite schema (`nodes`, `edges`, `nodes_fts`) and to Odoo-flavoured navigation; the reusable part is the hydration + index-building step, which would need to accept rows from any `GraphPersistence.load_graph()` result instead of an aiosqlite cursor.
  [cross-lane: type=read, intent=graphindex/sqlite_reader.py load() — can the rustworkx hydration take (nodes, edges) lists from GraphPersistence.load_graph() so a non-SQLite backend reuses it]
- The brainstorm rejects SQLite as cache (Option B) on dialect-split grounds. For the *fixed-API* reads (`load_graph`, `neighbors`, `is_reachable`, `edges_incident`) no SQL dialect is involved at all — a rustworkx hydration from `load_graph()` serves them without DuckDB. DuckDB is only needed where dynamic `bqsql` text must run locally, and that requires a `bigquery→duckdb` transpile step the brainstorm labels "optional".
- A cache placed **above** the contracts (a wrapper that takes any `GraphPersistence` / `GraphDocumentStore` and adds generation-checked local reads) would serve Postgres, the planned SurrealDB stores and BigQuery alike; the brainstorm places it inside the BigQuery kernel.
- [cross-lane: type=grep, intent=the wiki cache named by issue:93f2022d934a (GitHubReviewer ensure_fresh) and FederatedWikiStore — any generation/TTL freshness helper worth reusing]
