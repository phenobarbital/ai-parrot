---
id: F017
query_id: Q017
type: read
intent: "Trace discovery, saved queries and authorization order"
executed_at: 2026-12-18T23:30:23Z
duration_ms: 0
parent_id: null
depth: 0
---

# F017 — Trace discovery, saved queries and authorization order

## Summary

Discovery checks the manifest and roles. Execution expands saved queries and checks rights, while the default database toolkit is trusted.

## Citations

- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
  lines: 91-99
  excerpt: |
    self._catalog = RoleCatalog(self._models)
- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
  lines: 127-152
  symbol: `list_metrics`
  excerpt: |
    async def list_metrics(self, model: str) -> list[dict]:
- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
  lines: 293-319
  symbol: `_run_governed`
  excerpt: |
    async def _run_governed(self, query: SemanticQuery, *, execute: bool) -> SemanticQueryResult | dict:

## Notes

Repository snapshot during research.
