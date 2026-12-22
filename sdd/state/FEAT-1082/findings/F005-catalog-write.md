---
id: F005
query_id: Q004
type: read
intent: "catalog-write"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F005 — catalog-write

## Summary

La administración global requiere superusuario. Un administrador de tenant puede publicar un query_slug de su tenant con restricciones de fuente.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py`
  lines: 122-175
  symbol: `DataCatalogHandler`
  excerpt: entry.payload.kind == "query_slug" and entry.source_tenant == entry.tenant
