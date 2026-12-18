---
id: F023
query_id: Q023
type: read
intent: "Assess reuse of slug and catalog controls"
executed_at: 2026-12-18T23:30:27Z
duration_ms: 0
parent_id: null
depth: 0
---

# F023 — Assess reuse of slug and catalog controls

## Summary

The QuerySource toolkit has explicit catalog configuration and filter checks. Reuse those rules when considering slug-backed access.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 151-157
  excerpt: |
    self.data_catalog: Any = (
- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 911-920
  symbol: `_assert_filterable`
  excerpt: |
    async def _assert_filterable(

## Notes

Repository snapshot during research.
