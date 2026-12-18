---
id: F015
query_id: Q015
type: read
intent: "Compare registration, replay, refresh and materialization"
executed_at: 2026-12-18T23:30:22Z
duration_ms: 0
parent_id: null
depth: 0
---

# F015 — Compare registration, replay, refresh and materialization

## Summary

Explicit semantic registration imports the optional implementation lazily. Self-governed sources skip the standard wrapper. Q030 recovers the omitted middle of this long file.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1326-1329
  excerpt: |
    if source.self_governed:
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2112-2162
  symbol: `add_semantic`
  excerpt: |
    def add_semantic(

## Notes

Repository snapshot during research.
