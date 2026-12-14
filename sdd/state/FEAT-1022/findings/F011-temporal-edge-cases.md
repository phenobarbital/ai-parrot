---
id: F011
query_id: Q011
type: read
intent: "What breaks once valid time can be written?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 1
---

# F011 — Future dates and equal timestamps break today's read paths

## Summary

`load_graph` treats any open range as current, while `hybrid_retrieve` asks for ranges containing now; a future-dated version is visible to one and not the other (probe M). Two versions at the same instant leave an empty range, whose lower bound is NULL, and `history()` fails validation (probe L). Source dates make both cases common: a wrong sender clock, or two messages with the same date.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 724
  symbol: `load_graph predicate`
  excerpt: |
    WHERE upper_inf(nv.validity)

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 1221
  symbol: `as_of predicate`
  excerpt: |
    WHERE nv.validity @> $1::timestamptz

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 114
  symbol: `NodeVersionRow`
  excerpt: |
    class NodeVersionRow(BaseModel):

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 50
  symbol: `probe L`
  excerpt: |
    ### L. two versions at the same instant

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 53
  symbol: `probe M`
  excerpt: |
    ### M. future-dated version
