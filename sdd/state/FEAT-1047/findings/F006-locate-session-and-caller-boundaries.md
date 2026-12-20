---
id: F006
query_id: Q006
type: grep
intent: "Locate session and caller boundaries"
executed_at: 2026-12-18T23:30:11Z
duration_ms: 0
parent_id: null
depth: 0
---

# F006 — Locate session and caller boundaries

## Summary

Session loading and direct calls have distinct callers. Both need coverage.

## Citations

- path: `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`
  lines: 229
  excerpt: |
    await session.load_catalog(caller)
- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 934
  excerpt: |
    await mirror.load_catalog()
- path: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`
  lines: 910
  excerpt: |
    dataset_manager.bind_catalog_source(descriptor.name, descriptor.metadata)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 3167
  excerpt: |
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 3184
  excerpt: |
    resolved_caller = caller if caller is not None else current_caller()

## Notes

Bounded search sample, up to 35 results.
