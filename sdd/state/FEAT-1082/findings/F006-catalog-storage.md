---
id: F006
query_id: Q004
type: read
intent: "catalog-storage"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F006 — catalog-storage

## Summary

Las entradas persistentes se identifican por UUID y por nombre en el tenant. La tabla base no contiene agent_id.

## Citations

- path: `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql`
  lines: 2-25
  symbol: `navigator.data_catalog`
  excerpt: UNIQUE (tenant, name)
