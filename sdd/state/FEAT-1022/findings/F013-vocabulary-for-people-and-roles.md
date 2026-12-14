---
id: F013
query_id: Q013
type: read
intent: "Are there node and edge kinds for people and senders?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F013 — No person or sender kind; the house precedent is tags, not new enum members

## Summary

`NodeKind` and `EdgeKind` have no person, email or sent-by member. The `UniversalEdge` docstring records the FEAT-392 decision to express domain semantics through tags on existing kinds. Readers skip rows with an unknown kind, so new members would hide nodes from older versions.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py`
  lines: 36
  symbol: `NodeKind`
  excerpt: |
    class NodeKind(str, Enum):

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py`
  lines: 64
  symbol: `EdgeKind`
  excerpt: |
    class EdgeKind(str, Enum):

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py`
  lines: 205
  symbol: `UniversalEdge tags`
  excerpt: |
    through tags instead of new enum members).
