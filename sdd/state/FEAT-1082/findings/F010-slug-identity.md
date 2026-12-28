---
id: F010
query_id: Q004
type: read
intent: "slug-identity"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F010 — slug-identity

## Summary

QuerySource distingue definiciones públicas y de tenant; la resolución de tenant no recurre a public. get_allowed comprueba guard y vista del llamante.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`
  lines: 207-254
  symbol: `SlugCatalog.get_allowed`
  excerpt: record = await self.get(slug, tenant=tenant)
