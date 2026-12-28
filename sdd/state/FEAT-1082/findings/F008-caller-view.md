---
id: F008
query_id: Q004
type: read
intent: "caller-view"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F008 — caller-view

## Summary

La vista aplica tenant, estado activo, grant y clearance del consumidor.

## Citations

- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 451-515
  symbol: `DataCatalog.resolve`
  excerpt: row.is_active
