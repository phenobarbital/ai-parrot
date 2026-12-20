---
id: F024
query_id: Q024
type: read
intent: "Check read authorization after materialization"
executed_at: 2026-12-18T23:30:27Z
duration_ms: 0
parent_id: null
depth: 0
---

# F024 — Check read authorization after materialization

## Summary

Raw managers are rejected as sinks. Guarded publication rechecks subject and model and policy digests on reads.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/handoff.py`
  lines: 51-63
  excerpt: |
    def _is_raw_target(value: object) -> bool:
- path: `packages/ai-parrot-semantic/src/parrot/semantic/handoff.py`
  lines: 159-219
  symbol: `build_read_authorizer`
  excerpt: |
    def build_read_authorizer(

## Notes

Repository snapshot during research.
