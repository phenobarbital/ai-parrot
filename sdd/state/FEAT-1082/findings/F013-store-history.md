---
id: F013
query_id: Q006
type: git_log
intent: "store-history"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F013 — store-history

## Summary

El historial confirma el uso del store compartido en el handler desde el cambio 854c115a9d del 17 de diciembre.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py`
  lines: 58-65
  symbol: `DataCatalogHandler.store`
  excerpt: PgCatalogStore.shared()
