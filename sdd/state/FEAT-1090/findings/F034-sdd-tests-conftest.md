---
id: F034
query_id: Q060
type: read
intent: "Test fixtures shared by the SDD tests."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-131]
---

# F034 — tests/sdd/conftest.py: imports core google assets and parrot.sdd.installer, patches installer privates

## Summary

`packages/ai-parrot/tests/sdd/conftest.py` (53 lines) imports `parrot.knowledge.wiki.google.assets` (core) and `parrot.sdd.installer`. Its one autouse fixture redirects user-level files to a throwaway home by monkeypatching `installer._agy_candidates` (reading `installer._AGY_SETTINGS`) and `google_assets.default_mcp_config_path`. It also exposes a `real_home` fixture. The SDD tests therefore live in the core distribution's test tree and depend on both packages.

## Citations

- path: `packages/ai-parrot/tests/sdd/conftest.py`
  lines: 7-13
  symbol: `imports`
  excerpt: |
    import pytest
    
    from parrot.knowledge.wiki.google import assets as google_assets
    from parrot.sdd import installer
    
    # Captured when pytest imports this conftest, before any test changes HOME.
    _REAL_HOME = Path.home()

- path: `packages/ai-parrot/tests/sdd/conftest.py`
  lines: 16-19
  symbol: `real_home`
  excerpt: |
    @pytest.fixture
    def real_home() -> Path:
        """The developer's home directory as it was before any test changed HOME."""
        return _REAL_HOME

- path: `packages/ai-parrot/tests/sdd/conftest.py`
  lines: 22-31
  symbol: `_isolate_user_level_configs`
  excerpt: |
    @pytest.fixture(autouse=True)
    def _isolate_user_level_configs(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:

- path: `packages/ai-parrot/tests/sdd/conftest.py`
  lines: 39-53
  symbol: `patches`
  excerpt: |
        agy_candidates = installer._agy_candidates
        mcp_config_path = google_assets.default_mcp_config_path
        monkeypatch.setattr(installer, "_agy_candidates", isolated_agy_candidates)
        monkeypatch.setattr(google_assets, "default_mcp_config_path", isolated_mcp_config_path)

## Notes

- The conftest applies to everything under `packages/ai-parrot/tests/sdd/`, which is also where the release smoke test `test_wheel_only_foreign_repo.py` lives; the release job runs that test with `--noconftest` (FC-124).
- The convention in `.claude/rules/codebase-conventions.md` is "Tests live next to their distribution: `packages/<dist>/tests/`".
- The size and contents of `packages/ai-parrot/tests/sdd/` beyond this file were not listed in this lane.
- [cross-lane: type=glob, intent=count and list the test files under packages/ai-parrot/tests/sdd/ and any other test directory importing parrot.sdd]
