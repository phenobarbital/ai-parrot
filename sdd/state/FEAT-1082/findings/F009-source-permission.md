---
id: F009
query_id: Q003
type: read
intent: "source-permission"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F009 — source-permission

## Summary

Hay un precedente con guard obligatorio por identidad de fuente tenant/slug y permiso source:read.

## Citations

- path: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py`
  lines: 85-131
  symbol: `LinkedSurfaceService`
  excerpt: await guard.authorize_source(
