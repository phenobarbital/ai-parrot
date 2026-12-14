---
id: F001
query_id: Q001
type: read
intent: "Which of the requested capabilities already exist as columns?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F001 — The Postgres plane already has validity ranges, body, tags and vectors

## Summary

FEAT-520 shipped `node_versions` with a `validity` tstzrange, `tx_from`, `body`, `domain_tags jsonb`, `fts` and an exclusion constraint that forbids overlapping versions. `embeddings` is keyed by version and model. There is no index on `domain_tags`, and `edges` has no column for attributes. So this feature connects existing columns; it is not a new storage design.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 198
  symbol: `_ddl`
  excerpt: |
    def _ddl(schema: str) -> str:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 244
  symbol: `node_versions`
  excerpt: |
    domain_tags  jsonb,

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 245
  symbol: `node_versions EXCLUDE`
  excerpt: |
    EXCLUDE USING gist (concept_id WITH =, validity WITH &&)

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 285
  symbol: `embeddings`
  excerpt: |
    embedding    vector({resolve_pg_settings().embedding_dim}) NOT NULL,

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 53
  symbol: `PG_SCHEMA_VERSION`
  excerpt: |
    PG_SCHEMA_VERSION = "1"
