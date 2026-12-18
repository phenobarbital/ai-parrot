---
id: F022
query_id: Q022
type: read
intent: "Check per-session registration and failure handling"
executed_at: 2026-12-18T23:30:27Z
duration_ms: 0
parent_id: null
depth: 0
---

# F022 — Check per-session registration and failure handling

## Summary

Per-session synchronization drops changed descriptor fingerprints and registers pending names. A model change outside the descriptor needs another invalidation signal.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`
  lines: 715-752
  excerpt: |
    ``CallerScope.from_request_scope``, and registers ``view.datasources()`` on a
- path: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`
  lines: 785-815
  symbol: `_sync_catalog_datasources`
  excerpt: |
    async def _sync_catalog_datasources(
- path: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`
  lines: 881-913
  excerpt: |
    adapter = TypeAdapter(DatasourceSpec)

## Notes

Repository snapshot during research.
