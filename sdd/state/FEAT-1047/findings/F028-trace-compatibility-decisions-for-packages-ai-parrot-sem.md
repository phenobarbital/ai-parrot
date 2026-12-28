---
id: F028
query_id: Q028
type: git_log
intent: "Trace compatibility decisions for packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py"
executed_at: 2026-12-18T23:30:29Z
duration_ms: 1062
parent_id: null
depth: 0
---

# F028 — Trace compatibility decisions for packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py

## Summary

A dedicated change introduced trusted infrastructure exemptions. Preserve explicit host use cases.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
- 007dd9abbd feat(data-catalog): TASK-6232 — explicit TRUSTED_INTERNAL exemptions for trusted infrastructure
- c3e2049de4 fix(semantic-layer): metric-only column masks, exact truncation, precise audit pbac, read-time usage recheck (issue:7e1d9700c5c1)
- 32a7762eee fix(semantic-layer): return pre-RLS SQL to callers, keep governed SQL in the audit only (issue:22fbd14d96a9)

## Notes

90-day window.
