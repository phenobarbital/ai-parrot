---
id: F032
query_id: Q032
type: read
intent: "Verify member visibility and saved query expansion"
executed_at: 2026-12-18T23:30:54Z
duration_ms: 0
parent_id: F017
depth: 1
---

# F032 — Verify member visibility and saved query expansion

## Summary

Role filtering, member checks and saved query expansion already exist. Reuse for both discovery and execution.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/catalog.py`
  lines: 26-49
  symbol: `visible_members`
  excerpt: |
    def visible_members(self, model: str, roles: frozenset[str], *, authorized: bool) -> list[ModelMember]:
- path: `packages/ai-parrot-semantic/src/parrot/semantic/catalog.py`
  lines: 50-74
  symbol: `check_query_rights`
  excerpt: |
    def check_query_rights(self, query: SemanticQuery, roles: frozenset[str]) -> None:
- path: `packages/ai-parrot-semantic/src/parrot/semantic/catalog.py`
  lines: 75-96
  symbol: `expand_saved_query`
  excerpt: |
    def expand_saved_query(self, query: SemanticQuery) -> SemanticQuery:

## Notes

Repository snapshot during research.
