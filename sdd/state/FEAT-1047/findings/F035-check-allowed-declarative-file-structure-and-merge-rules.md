---
id: F035
query_id: Q035
type: read
intent: "Check allowed declarative file structure and merge rules"
executed_at: 2026-12-18T23:31:15Z
duration_ms: 0
parent_id: F031
depth: 2
---

# F035 — Check allowed declarative file structure and merge rules

## Summary

The agent datasets file validates against the manager configuration and merges with inline definitions. Use its validation path.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py`
  lines: 151-193
  symbol: `load_agent_datasets_file`
  excerpt: |
    def load_agent_datasets_file(assets_dir: Path) -> DatasetManagerConfig | None:
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py`
  lines: 206-270
  symbol: `merge_agent_datasets`
  excerpt: |
    def merge_agent_datasets(

## Notes

Repository snapshot during research.
