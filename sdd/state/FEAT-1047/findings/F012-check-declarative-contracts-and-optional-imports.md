---
id: F012
query_id: Q012
type: read
intent: "Check declarative contracts and optional imports"
executed_at: 2026-12-18T23:30:21Z
duration_ms: 0
parent_id: null
depth: 0
---

# F012 — Check declarative contracts and optional imports

## Summary

Nine variants share one discriminator. Context profiles cannot accompany a catalog grant.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py`
  lines: 118-131
  symbol: `DatasourceSpec`
  excerpt: |
    DatasourceSpec = Annotated[
- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py`
  lines: 137-166
  symbol: `DatasetManagerConfig`
  excerpt: |
    class DatasetManagerConfig(BaseModel):

## Notes

Repository snapshot during research.
