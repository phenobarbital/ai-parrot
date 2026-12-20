---
id: F019
query_id: Q019
type: read
intent: "Check model identity, dependencies and versioning"
executed_at: 2026-12-18T23:30:25Z
duration_ms: 0
parent_id: null
depth: 0
---

# F019 — Check model identity, dependencies and versioning

## Summary

Loaded models identify graph, policy and compiler versions separately. Use these for binding invalidation.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/loader.py`
  lines: 54-67
  symbol: `LoadedModel`
  excerpt: |
    class LoadedModel(BaseModel):
- path: `packages/ai-parrot-semantic/src/parrot/semantic/loader.py`
  lines: 124-131
  excerpt: |
    model=model,

## Notes

Repository snapshot during research.
