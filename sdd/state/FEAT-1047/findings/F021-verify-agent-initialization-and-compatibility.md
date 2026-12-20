---
id: F021
query_id: Q021
type: read
intent: "Verify agent initialization and compatibility"
executed_at: 2026-12-18T23:30:26Z
duration_ms: 0
parent_id: null
depth: 0
---

# F021 — Verify agent initialization and compatibility

## Summary

The manager is registered and sources replayed during bot setup. Caller-specific requirements need deferred resolution.

## Citations

- path: `packages/ai-parrot/src/parrot/interfaces/tools.py`
  lines: 371-429
  symbol: `_merge_agent_datasets_file`
  excerpt: |
    async def _merge_agent_datasets_file(self) -> None:
- path: `packages/ai-parrot/src/parrot/interfaces/tools.py`
  lines: 526-559
  symbol: `_register_dataset_manager`
  excerpt: |
    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:

## Notes

Repository snapshot during research.
