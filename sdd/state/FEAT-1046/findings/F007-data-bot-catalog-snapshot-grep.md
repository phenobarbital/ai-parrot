---
id: F007
query_id: Q017
type: grep
intent: "Locate _catalog_snapshot_operation and direct-call clone creation in the data bot."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-008]
parent_id: null
depth: 0
---

# F007 — bots/data.py: _catalog_snapshot_operation and direct clone creation

## Summary

3 matches. `_catalog_snapshot_operation` is an `asynccontextmanager` at 938; it creates a clone directly at 961; its single entry point is `_refresh_stack.enter_async_context(self._catalog_snapshot_operation())` at 2667, inside the ask path. No other `create_session_clone` / `session_clone` reference exists in the file.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 938
  symbol: `_catalog_snapshot_operation`
  excerpt: |
        async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 961
  symbol: `_catalog_snapshot_operation (direct clone)`
  excerpt: |
                        clone = shared_tool.create_session_clone(dataset_manager=manager)

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 2667
  symbol: `ask path (enter_async_context)`
  excerpt: |
                await _refresh_stack.enter_async_context(self._catalog_snapshot_operation())

## Notes

- The owning class is assumed to be `PandasAgent` (the handler imports it from `..bots.data`, agent.py:1603); the class header was not read.
