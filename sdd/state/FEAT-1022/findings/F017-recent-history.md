---
id: F017
query_id: Q017
type: git_log
intent: "What changed in this area recently?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F017 — Stable area: last change to the Postgres backend was on 2026-10-15

## Summary

In the 60 days before this research the GraphIndex source changed on 2026-10-15 (FEAT-540 core seams: protocols, backend registry, conformance suite) and 2026-10-27 (FEAT-760 lint and code graph fixes). `persist_postgres.py` was last touched by `3fcb5271ea` on 2026-10-15.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py`
  lines: 172
  symbol: `EmbeddingPersistence`
  excerpt: |
    class EmbeddingPersistence(Protocol):

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 207
  symbol: `PostgresPersistence`
  excerpt: |
    class PostgresPersistence:

## Notes

No open branch on this topic was found in `git ls-remote`.
