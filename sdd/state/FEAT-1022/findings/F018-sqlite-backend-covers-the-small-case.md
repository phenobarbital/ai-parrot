---
id: F018
query_id: Q018
type: read
intent: "Could the graph live in SQLite?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F018 — SQLite already isolates tenants and can filter attributes and cross entities

## Summary

`SQLitePersistence` keeps one file per tenant, so two tenants with the same node id do not touch each other. Over its existing tables, plain SQL filtered by subject and date and returned the exact crossing of two entities. It shares three gaps with Postgres: edge attributes are lost, a late older load wins, and the body is not searchable. It has no history and no vectors in the graph plane; the wiki plane does store vectors in SQLite and ranks them by cosine similarity. Document ids derive from the source URI, so a URI built from the checksum gives equal files one id and an edited file another.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 139
  symbol: `SQLitePersistence`
  excerpt: |
    class SQLitePersistence:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 162
  symbol: `_db_path`
  excerpt: |
    def _db_path(self, ctx: TenantContext) -> Path:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 79
  symbol: `nodes_fts`
  excerpt: |
    CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py`
  lines: 118
  symbol: `_make_node_id`
  excerpt: |
    def _make_node_id(source_uri: str, suffix: str) -> str:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 936
  symbol: `upsert_embedding`
  excerpt: |
    async def upsert_embedding(self, concept_id: str, vector: list[float], model: str = "") -> None: ...

- path: `sdd/state/FEAT-1022/probe-sqlite-output.txt`
  lines: 2
  symbol: `sqlite probe`
  excerpt: |
    2. crossing: [('mail:1', 'Weekly plan'), ('mail:2', 'Layout')] | since april: [('mail:2', 'Layout')]

## Notes

Synthetic data; volume and concurrent writers were not measured.
