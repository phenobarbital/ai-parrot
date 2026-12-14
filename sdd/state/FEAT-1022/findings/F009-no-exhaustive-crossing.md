---
id: F009
query_id: Q009
type: read
intent: "Is there an operation that returns every node linked to several entities?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F009 — Hybrid retrieval unions, ranks and cuts; nothing intersects

## Summary

`graph_hybrid_retrieve` unions its legs, ranks them and returns at most 20, with no total or truncation flag (probe I). `find_references` lists the edges of one node, so the agent would have to intersect by itself. Plain SQL over the existing edges returned the exact set for two entities in the same probe.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py`
  lines: 1297
  symbol: `graph_hybrid_retrieve`
  excerpt: |
    async def graph_hybrid_retrieve(

- path: `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py`
  lines: 105
  symbol: `_HYBRID_RETRIEVE_LIMIT`
  excerpt: |
    _HYBRID_RETRIEVE_LIMIT = 20

- path: `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py`
  lines: 350
  symbol: `find_references`
  excerpt: |
    async def find_references(self, node_id: str) -> list[dict]:

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 40
  symbol: `probe I`
  excerpt: |
    ### I. exhaustive crossing vs ranked cut

## Notes

The tool docstring says the semantic leg is deliberately not wired.
