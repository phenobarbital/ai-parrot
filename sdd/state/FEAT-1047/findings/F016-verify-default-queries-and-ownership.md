---
id: F016
query_id: Q016
type: read
intent: "Verify default queries and ownership"
executed_at: 2026-12-18T23:30:23Z
duration_ms: 0
parent_id: null
depth: 0
---

# F016 — Verify default queries and ownership

## Summary

The model is fixed and caller context is required. Supplied parameters replace defaults and results include audit and truncation metadata.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py`
  lines: 37-45
  excerpt: |
    super().__init__(routing_meta=routing_meta)
- path: `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py`
  lines: 83-103
  symbol: `current_owner`
  excerpt: |
    def current_owner(self) -> str | None:
- path: `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py`
  lines: 105-124
  symbol: `fetch`
  excerpt: |
    async def fetch(self, **params: Any) -> pd.DataFrame:

## Notes

Repository snapshot during research.
