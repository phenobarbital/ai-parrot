---
id: F013
query_id: Q013
type: read
intent: "Check persisted payload and grant restrictions"
executed_at: 2026-12-18T23:30:22Z
duration_ms: 0
parent_id: null
depth: 0
---

# F013 — Check persisted payload and grant restrictions

## Summary

The payload reuses the datasource union. Tenant keys are limited to global table or slug entries.

## Citations

- path: `packages/ai-parrot/src/parrot/datacatalog/models.py`
  lines: 33-42
  symbol: `matches`
  excerpt: |
    def matches(self, entry: CatalogEntry) -> bool:
- path: `packages/ai-parrot/src/parrot/datacatalog/models.py`
  lines: 86-123
  excerpt: |
    payload: DatasourceSpec

## Notes

Repository snapshot during research.
