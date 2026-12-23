---
id: F011
query_id: Q005
type: read
intent: "sdk-discovery"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F011 — sdk-discovery

## Summary

El extractor local del paso anterior devuelve un array de strings; el resultado no lleva tenant ni atributos de autorización.

## Citations

- path: `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-query-slugs.ts`
  lines: 36-60
  symbol: `listQuerySlugs`
  excerpt: return [...slugs]
