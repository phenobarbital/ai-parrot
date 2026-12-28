---
id: F005
query_id: Q005
type: grep
intent: "Trace agent definitions to runtime configuration"
executed_at: 2026-12-18T23:30:11Z
duration_ms: 0
parent_id: null
depth: 0
---

# F005 — Trace agent definitions to runtime configuration

## Summary

Toolkit configuration and replay appear in both core and tests. Crew definitions are a separate search hit.

## Citations

- path: `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`
  lines: 28
  excerpt: |
    from parrot.tools.dataset_manager.config import DatasetManagerConfig
- path: `packages/ai-parrot/src/parrot/datacatalog/refresh.py`
  lines: 26
  excerpt: |
    names = await manager.replay_datasources(descriptors)
- path: `packages/ai-parrot/src/parrot/interfaces/tools.py`
  lines: 559
  excerpt: |
    replayed = await dataset_manager.replay_datasources(datasources)
- path: `packages/ai-parrot/src/parrot/models/crew_definition.py`
  lines: 38
  excerpt: |
    class AgentDefinition(BaseModel):
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 824
  excerpt: |
    config_model = DatasetManagerConfig

## Notes

Bounded search sample, up to 35 results.
