---
id: F008
query_id: Q008
type: read
intent: "Can the graph leg go from a topic to the emails that mention it?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F008 — Seeding the graph leg with a topic or a person returns only the seed

## Summary

The recursive step joins on `e.src = h.concept_id`, so it only follows outgoing edges. Emails point at people and topics, so probe C got nothing but the seed from either, while seeding with an email reached both. The leg does not filter by relation kind either.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 1584
  symbol: `hybrid_retrieve hood`
  excerpt: |
    ON e.src = h.concept_id AND e.validity @> {as_of_ph}::timestamptz

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 15
  symbol: `probe C`
  excerpt: |
    ### C. graph leg direction
