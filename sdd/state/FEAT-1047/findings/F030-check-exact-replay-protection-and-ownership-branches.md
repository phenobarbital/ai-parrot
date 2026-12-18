---
id: F030
query_id: Q030
type: read
intent: "Check exact replay, protection and ownership branches"
executed_at: 2026-12-18T23:30:53Z
duration_ms: 0
parent_id: F015
depth: 1
---

# F030 — Check exact replay, protection and ownership branches

## Summary

Replay branches cover legacy descriptors while semantic registration writes a protected entry directly. Semantic conditions bypass the SQL branch.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2112-2196
  symbol: `add_semantic`
  excerpt: |
    def add_semantic(
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 3167-3195
  symbol: `load_catalog`
  excerpt: |
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 3270-3393
  symbol: `_replay_datasources`
  excerpt: |
    async def _replay_datasources(
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 4782-4784
  excerpt: |
    elif entry.source.self_governed:
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 4939-4950
  excerpt: |
    semantic_meta = dict(df.attrs.get("semantic") or {})

## Notes

Repository snapshot during research.
