---
id: F005
query_id: Q005
type: read
intent: "Can a relation carry a role such as from, to or cc?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F005 — Postgres drops edge attributes and keeps one edge per pair and kind

## Summary

`_upsert_edge` stores only `domain_tags['evidence_ref']`; every other tag is lost on reload (probe H). The no-op check ignores tags too. A partial unique index allows one current row per (src, dst, rel), so a sender who is also in cc keeps one edge of two (probe N).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 388
  symbol: `_upsert_edge`
  excerpt: |
    async def _upsert_edge(

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 403
  symbol: `_upsert_edge evidence`
  excerpt: |
    evidence_ref = edge.domain_tags.get("evidence_ref")

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 486
  symbol: `_row_to_edge`
  excerpt: |
    def _row_to_edge(row: asyncpg.Record) -> Optional[UniversalEdge]:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 278
  symbol: `edges_current_unique_idx`
  excerpt: |
    CREATE UNIQUE INDEX IF NOT EXISTS edges_current_unique_idx

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py`
  lines: 184
  symbol: `UniversalEdge`
  excerpt: |
    class UniversalEdge(BaseModel):

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 37
  symbol: `probe H`
  excerpt: |
    ### H. edge attributes

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 56
  symbol: `probe N`
  excerpt: |
    ### N. sender who is also in cc

## Notes

Roles therefore have to be a list on one edge, not one edge per role.
