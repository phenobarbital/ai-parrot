---
id: F002
query_id: Q002
type: read
intent: "Can a writer state the date of the source?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F002 — Writers cannot set valid time, so the last ingested version wins

## Summary

`_upsert_node` closes the current row with `now()` and inserts the new one with the column default, also `now()`. `UniversalNode` has no date field. Probe E ingested a May version and then a January one: the January text became current and both rows carry the ingestion date.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 309
  symbol: `_upsert_node`
  excerpt: |
    async def _upsert_node(self, conn: asyncpg.Connection, ctx: TenantContext, node: UniversalNode) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 348
  symbol: `_upsert_node close`
  excerpt: |
    SET validity = tstzrange(lower(validity), now())

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py`
  lines: 149
  symbol: `UniversalNode`
  excerpt: |
    class UniversalNode(BaseModel):

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 25
  symbol: `probe E`
  excerpt: |
    ### E. backfill: the older mail is ingested last

## Notes

The schema is bitemporal, the writer is not: valid time and transaction time are always equal.
