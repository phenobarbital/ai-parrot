# TASK-6727: Fail-closed exclusion during session adoption

**Feature**: FEAT-1072 — Catalog Snapshot Exclusions
**Spec**: `sdd/specs/catalog-snapshot-exclusions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6726
**Assigned-to**: unassigned

## Context

Implement §3 M2, AC3–AC4. A session must honor its own trusted policy even when the owner cache has a matching published row.

## Scope

**Ladder**: R6 · reuses fail-closed `_snapshot_binding_fingerprint` (packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3785), `_register_lazy_catalog_slug` (packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3983) and `fetch_dataset` (packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5459) · est. ~3 LOC

- Check verified `stored.name` immediately after the manager policy guard.
- Exercise adoption with an existing owner snapshot and verify no hit/miss; exercise the server session lazy fetch path.
- Preserve the existing registration, borrowing and accounting paths.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Reject excluded verified catalog rows at fingerprint creation. |
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | Add direct adoption regression test. |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | Add end-to-end catalog session lazy-load test. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import pytest  # packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:13, packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py:11
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:29
from parrot.tools.dataset_manager.tool import DatasetEntry, DatasetManager  # packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:32
from parrot.handlers.user_objects import UserObjectsHandler  # packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py:21
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3749–3803`: `_snapshot_binding_fingerprint(self, name: str, entry: DatasetEntry, cache: CatalogSnapshotCache, stored_rows: Mapping[str, Any]) -> Optional[str]`; `stored = stored_rows.get(entry_id)` precedes the manager policy check, and `revision = policy.source_revisions.get(entry_id)` follows it.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3832,3842`: `_record_catalog_adoption(self, *, hits: int, misses: int) -> None`; `async seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]` (no accounting call if both counts zero).
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3983,4024,5459`: `_register_lazy_catalog_slug(self, ds: Any) -> None`; `_replay_datasources` registers trusted slugs; `async fetch_dataset(self, name: str, sql: Optional[str] = None, conditions: Optional[Dict[str, Any]] = None, force_refresh: bool = False) -> Dict[str, Any]`.
- `packages/ai-parrot/src/parrot/bots/data.py:883`: `borrow_catalog_snapshots(self, owner: PandasAgent) -> bool`, compares policies at line 902.
- `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:557,574,598`: `_published_cache(monkeypatch: pytest.MonkeyPatch, *, policy: DatasetCachePolicy | None = None, store: _RecordingSnapshotStore | None = None) -> tuple[CatalogSnapshotCache, _RecordingSnapshotStore, list[str]]` (async), `_lazy_session_manager(store: InMemoryCatalogStore) -> DatasetManager`, `async test_session_provenance(monkeypatch: pytest.MonkeyPatch) -> None`.
- `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py:415,433,445,454,465`: async `_public_slug_store() -> InMemoryCatalogStore`, `_count_slug_fetches(monkeypatch: pytest.MonkeyPatch) -> list[str]`, async `_published_public_cache(store: InMemoryCatalogStore, policy: DatasetCachePolicy) -> CatalogSnapshotCache`, `_catalog_agent(store: InMemoryCatalogStore, policy: DatasetCachePolicy | None) -> SimpleNamespace`, async `TestCatalogSessionSnapshotAdoption.test_catalog_session_slugs_adopt_public_snapshots(self, monkeypatch: pytest.MonkeyPatch) -> None`.
- `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:415`: async `UserObjectsHandler.configure_dataset_manager(self, request_session: Any, agent: "PandasAgent", agent_name: str = None, context: Optional[str] = None, *, request: Optional[Any] = None, scope: Optional[RequestScope] = None, permission_context: Optional[Any] = None) -> DatasetManager`.

### Does NOT Exist

- `exclude_entries` is introduced by TASK-6726; no per-entry metadata flag or runtime exclude method exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._snapshot_binding_fingerprint",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._record_catalog_adoption",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.seed_public_snapshot",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._register_lazy_catalog_slug",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._replay_datasources",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.borrow_catalog_snapshots",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#DatasetCachePolicy",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache.close",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#_published_cache",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#_lazy_session_manager",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#test_session_provenance",
    "sym:packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py#_public_slug_store",
    "sym:packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py#_count_slug_fetches",
    "sym:packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py#_published_public_cache",
    "sym:packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py#_catalog_agent",
    "sym:packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py#TestCatalogSessionSnapshotAdoption.test_catalog_session_slugs_adopt_public_snapshots",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler.configure_dataset_manager"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6727",
  "spec_path": "sdd/specs/catalog-snapshot-exclusions.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "modify",
      "expected_sha256": "b4ae6bf84ccd2ebae1174e5a59e51a0ac8d40cebec87fdd58719f4059196656a",
      "planned_changes": "Reject excluded verified catalog rows at fingerprint creation.",
      "blocks": [
        "impl-1"
      ]
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py",
      "action": "modify",
      "expected_sha256": "881ef5c40f5fec5f884fb22b3aaffe08c37a4c728cdab090cb3d946ecd508a1a",
      "planned_changes": "Add direct adoption regression test.",
      "blocks": [
        "impl-2"
      ]
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py",
      "action": "modify",
      "expected_sha256": "1f15878afdff46ed2a10e1ea8017988377dbf2659959b23b46a56a9f41b9fd18",
      "planned_changes": "Add end-to-end catalog session lazy-load test.",
      "blocks": [
        "impl-3"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "impl-1",
    "impl-2",
    "impl-3"
  ],
  "acceptance_criteria": [
    "AC3: excluded visits is lazy, unprotected and catalog-confined; only sales is adopted and exactly one visits source fetch occurs on demand.",
    "AC4: direct excluded adoption produces zero hits/misses; mixed adoption counts one hit and zero misses.",
    "Existing tests in both changed files pass; touched Python files pass ruff. AC5 feature-wide regression is covered by the cached spec validation contract."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py",
      "-q"
    ],
    [
      "pytest",
      "packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py",
      "-q"
    ]
  ]
}
```

## Implementation Notes

Use the manager policy and stored catalog row. Do not edit the existing lazy registration, borrow compatibility or metrics implementation. No cache miss should be generated for an excluded entry.

## Implementation Blueprint

### Steps (in order)

1. Add the exclusion guard using the verified stored row because descriptor aliases and owner policy are not authoritative for this manager.
2. Add the direct regression using an inclusive owner and excluded session to prove the adopter guard independently.
3. Verify the normal server session path registers both entries and materializes visits only on demand.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python id=impl-1
# occurrences: 1 (grep -Fc 'entries, and for any identity the cache did not publish.' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py, line 3757)
# REPLACE that sentence-ending line in the existing fingerprint docstring:
        entries, for any identity the cache did not publish, and for entries excluded
        by this manager's trusted policy.

# occurrences: 1 (grep -Fc '        revision = policy.source_revisions.get(entry_id)' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py, line 3787)
# BEFORE that anchor, immediately after the existing policy-is-None guard:
        if stored.name in policy.exclude_entries:
            return None
```

**Why** — Returning None takes the existing ineligible branch, which skips accounting and leaves the entry lazy.

### `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` (MODIFY)

```python id=impl-2
# occurrences: 1 (grep -Fc 'async def test_session_provenance(monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py, line 598)
# INSERT BEFORE the existing @pytest.mark.asyncio above the anchor:
@pytest.mark.asyncio
async def test_excluded_entry_is_never_adopted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A session exclusion overrides an otherwise matching published version."""
    cache, store, fetches = await _published_cache(monkeypatch)
    try:
        session = _lazy_session_manager(store)
        session.dataset_cache_policy = DatasetCachePolicy(enabled=True, exclude_entries={"sales"})
        accounting: list[tuple[int, int]] = []

        def record(*, hits: int, misses: int) -> None:
            accounting.append((hits, misses))

        monkeypatch.setattr(session, "_record_catalog_adoption", record)
        assert "public_sales" in fetches
        fetches.clear()
        assert await session.seed_public_snapshot(cache) == ()
        assert session._datasets["sales"]._df is None
        assert accounting == []
        assert fetches == []
    finally:
        await cache.close()
```

**Why** — The inclusive owner actually published the matching sales frame. Any accidental fingerprint computation would produce a hit, so the test detects adoption and accounting regressions.

### `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (MODIFY)

```python id=impl-3
# occurrences: 1 (grep -Fc '    async def test_catalog_session_slugs_adopt_public_snapshots(self, monkeypatch: pytest.MonkeyPatch) -> None:' packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py, line 465)
# INSERT inside TestCatalogSessionSnapshotAdoption, BEFORE the anchor's existing decorator:
    @pytest.mark.asyncio
    async def test_catalog_session_excluded_slug_loads_on_demand(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An excluded public slug remains catalog-confined and loads only when requested."""
        fetches = _count_slug_fetches(monkeypatch)
        store = await _public_slug_store()
        policy = DatasetCachePolicy(enabled=True, exclude_entries={"visits"})
        cache = await _published_public_cache(store, policy)
        try:
            assert fetches == ["public_sales"]
            session = await UserObjectsHandler().configure_dataset_manager({}, _catalog_agent(store, policy))
            for name in ("sales", "visits"):
                entry = session._datasets[name]
                assert not entry.protected
                assert entry._df is None
                assert getattr(entry.source, "_inner", entry.source).catalog_confined
            assert fetches == ["public_sales"]
            session.dataset_cache_policy = policy
            accounting: list[tuple[int, int]] = []

            def record(*, hits: int, misses: int) -> None:
                accounting.append((hits, misses))

            monkeypatch.setattr(session, "_record_catalog_adoption", record)
            fetches.clear()
            assert await session.seed_public_snapshot(cache) == ("sales",)
            assert accounting == [(1, 0)]
            assert fetches == []
            assert session._datasets["visits"]._df is None
            await session.fetch_dataset("visits")
            assert fetches == ["public_visits"]
            assert session._datasets["visits"]._df is not None
        finally:
            await cache.close()
```

**Why** — This uses the real handler registration, per-session policy and lazy fetch entry point with synthetic source rows.

### FILL IN checklist

- [ ] Apply the verified inserts with their surrounding context, confirm all tests and acceptance criteria, and resolve any formatting/import-order issues within the declared files.

## Acceptance Criteria

- [ ] AC3: excluded visits is lazy, unprotected and catalog-confined; only sales is adopted and exactly one visits source fetch occurs on demand.
- [ ] AC4: direct excluded adoption produces zero hits/misses; mixed adoption counts one hit and zero misses.
- [ ] Existing tests in both changed files pass; touched Python files pass ruff. AC5 feature-wide regression is covered by the cached spec validation contract.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py -q`

## Test Specification

Run both new regression tests and their existing file suites. The feature tier also runs the scoped bot lifecycle regression from §4.

## Agent Instructions

1. Work in the feature worktree provisioned by `sdd-start`; read the spec and verify dependencies in `sdd/tasks/index/catalog-snapshot-exclusions.json`.
2. Reverify imports, signatures, anchor counts and delegation hashes before implementing. Refresh the contract if required.
3. Mark the task in progress via the SDD workflow, implement the blueprint and run the validation commands. Run `ruff check` on touched Python files.
4. Commit only declared implementation files. Finalize using `parrot sdd task finalize` with actual completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6727
- Feature: catalog-snapshot-exclusions
- Implementation SHA: 89f0cb255decc018cea41b6bc0fb8560ca96a70d
- Closed at (UTC): 2026-12-21T22:20:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 248s · Tokens: n/a |
