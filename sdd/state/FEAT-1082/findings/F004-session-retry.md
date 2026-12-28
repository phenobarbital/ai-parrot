---
id: F004
query_id: Q003
type: read
intent: "session-retry"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F004 — session-retry

## Summary

Las pruebas existentes verifican aislamiento de sesión y reintentos que omiten duplicados.

## Citations

- path: `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py`
  lines: 251-281
  symbol: `test_patch_context_with_extra_slugs`
  excerpt: skipped_query_slugs
