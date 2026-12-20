---
id: F025
query_id: Q025
type: read
intent: "Establish semantic integration baseline"
executed_at: 2026-12-18T23:30:28Z
duration_ms: 0
parent_id: null
depth: 0
---

# F025 — Establish semantic integration baseline

## Summary

DuckDB tests cover subject isolation, masking and optional-package failure. Extend this baseline with catalog denials.

## Citations

- path: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py`
  lines: 83-114
  excerpt: |
    async def test_e2e_semantic_dataset_fetch(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
- path: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py`
  lines: 138-161
  excerpt: |
    async def test_e2e_semantic_dataset_masking(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
- path: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py`
  lines: 252-255
  excerpt: |
    def test_add_semantic_missing_distribution(monkeypatch: pytest.MonkeyPatch) -> None:

## Notes

Repository snapshot during research.
