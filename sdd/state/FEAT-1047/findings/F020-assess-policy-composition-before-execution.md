---
id: F020
query_id: Q020
type: read
intent: "Assess policy composition before execution"
executed_at: 2026-12-18T23:30:26Z
duration_ms: 0
parent_id: null
depth: 0
---

# F020 — Assess policy composition before execution

## Summary

The pipeline authorizes resources before applying RLS and masks. A catalog integration must preserve the order and final guard.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py`
  lines: 152-188
  symbol: `govern`
  excerpt: |
    async def govern(
- path: `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py`
  lines: 224-256
  excerpt: |
    """Usage rights, RLS, masking, positive guard, render and provenance."""

## Notes

Repository snapshot during research.
