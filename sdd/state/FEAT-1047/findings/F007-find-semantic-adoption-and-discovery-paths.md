---
id: F007
query_id: Q007
type: grep
intent: "Find semantic adoption and discovery paths"
executed_at: 2026-12-18T23:30:11Z
duration_ms: 0
parent_id: null
depth: 0
---

# F007 — Find semantic adoption and discovery paths

## Summary

Semantic tests exercise explicit binding with a toolkit and with a model directory. This bounded sample is test-heavy.

## Citations

- path: `packages/ai-parrot-semantic/tests/accounting/test_toolkit.py`
  lines: 88
  excerpt: |
    listed = await toolkit.list_metrics("troc")
- path: `packages/ai-parrot-semantic/tests/accounting/test_toolkit.py`
  lines: 118
  excerpt: |
    await toolkit.list_metrics()  # no tenant from argument, context or default
- path: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py`
  lines: 78
  excerpt: |
    dm.add_semantic("sales", model="orders", toolkit=toolkit, **kwargs)
- path: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py`
  lines: 102
  excerpt: |
    message = dm.add_semantic("sales", model="orders", models_dir=str(models_dir), dialect="duckdb")
- path: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py`
  lines: 147
  excerpt: |
    toolkit = SemanticLayerToolkit(models_dir=models_dir, dialect="duckdb", dataplane_guard=_EvaluatorGuard())

## Notes

Bounded search sample, up to 35 results.
