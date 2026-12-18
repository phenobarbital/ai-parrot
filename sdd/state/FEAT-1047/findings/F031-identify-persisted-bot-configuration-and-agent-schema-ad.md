---
id: F031
query_id: Q031
type: grep
intent: "Identify persisted bot configuration and agent schema adapters"
executed_at: 2026-12-18T23:30:54Z
duration_ms: 0
parent_id: F005
depth: 1
---

# F031 — Identify persisted bot configuration and agent schema adapters

## Summary

The file loader validates the manager projection and crew definitions are separate. Inspect both before choosing a declaration surface.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 824
  excerpt: |
    config_model = DatasetManagerConfig
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py`
  lines: 15
  excerpt: |
    from parrot.tools.dataset_manager.config import DatasetManagerConfig
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py`
  lines: 151
  excerpt: |
    def load_agent_datasets_file(assets_dir: Path) -> DatasetManagerConfig | None:
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py`
  lines: 193
  excerpt: |
    return DatasetManagerConfig.model_validate(expanded)
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py`
  lines: 270
  excerpt: |
    DatasetManagerConfig.model_validate(projection)

## Notes

Bounded search sample, up to 35 results.
