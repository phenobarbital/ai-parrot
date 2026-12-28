---
id: F026
query_id: Q026
type: read
intent: "Establish catalog compatibility baseline"
executed_at: 2026-12-18T23:30:28Z
duration_ms: 0
parent_id: null
depth: 0
---

# F026 — Establish catalog compatibility baseline

## Summary

Tests exercise caller isolation and source tenant replay. Retain these alongside semantic integration tests.

## Citations

- path: `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`
  lines: 152-160
  excerpt: |
    async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:
- path: `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`
  lines: 247-259
  excerpt: |
    async def test_load_catalog_uses_current_caller_and_isolates_session_managers(
- path: `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`
  lines: 452-459
  excerpt: |
    async def test_replay_reads_the_slug_of_the_source_tenant(monkeypatch: pytest.MonkeyPatch) -> None:

## Notes

Repository snapshot during research.
