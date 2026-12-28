---
id: F018
query_id: Q018
type: read
intent: "Identify execution boundary and connection selection"
executed_at: 2026-12-18T23:30:24Z
duration_ms: 0
parent_id: null
depth: 0
---

# F018 — Identify execution boundary and connection selection

## Summary

The executor obtains a driver and queries it directly. Passing a catalog to the database toolkit alone cannot enforce its SQL authorization here.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/execution.py`
  lines: 60-81
  symbol: `run_with_columns`
  excerpt: |
    async def run_with_columns(

## Notes

Repository snapshot during research.
