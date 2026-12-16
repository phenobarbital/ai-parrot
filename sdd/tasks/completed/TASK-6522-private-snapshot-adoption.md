# TASK-6522: Adopt authorized snapshots in private managers

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6521
**Assigned-to**: unassigned

## Context

An authorized name can survive a change in its source or restrictions. Recheck identity on every adoption.

## Scope

**Ladder**: R7 · reuses DatasetManager.bind_catalog_source verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2892. Does NOT Exist `seed_public_snapshot` (query `rg -n seed_public_snapshot packages/*/src -g "*.py"`) · est. 100 LOC (M2 total)

Uses TASK-6521 CatalogSnapshotCache and DatasetCachePolicy in tool.py. Cover the cases below with offline fakes.

**NOT in scope**: Cross-worker distribution, host migration, new dependencies or edits outside this table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Retain lazy semantics and prevent cross-session writes. |
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | Compare distinct entries and frames to detect aliasing. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:56
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy  # TASK-6521
import pytest
```

### Existing Signatures to Use

```python
class DatasetEntry:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:251
    def evict(self) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:560
class DatasetManager(AbstractToolkit):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871
    def bind_catalog_source(self, name: str, metadata: Optional[Dict[str, Any]]) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2892
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909
class QuerySlugSource(DataSource):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:56
    def cache_key(self) -> str:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:143
    async def fetch(self, **params) -> pd.DataFrame:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216
```

### Does NOT Exist

At base revision before dependencies land:

- `CatalogSnapshotCache` — There is no public catalog publisher with revision fencing. Search `rg -n CatalogSnapshotCache packages/*/src -g "*.py"` returned no matches.
- `seed_public_snapshot` — No session-aware version adoption method exists. Search `rg -n seed_public_snapshot packages/*/src -g "*.py"` returned no matches.
- `borrow_catalog_snapshots` — No explicit scoped-bot handoff exists for catalog versions. Search `rg -n borrow_catalog_snapshots packages/*/src -g "*.py"` returned no matches.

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
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py#QuerySlugSource"
  ]
}
```

## Implementation Notes

Use a canonical fingerprint over application namespace, grant, entry ID, exposed name, catalog and source tenants, slug, revision, effective permanent filters, column restrictions and computation policy. Unrepresentable keys bypass sharing.  Preserve disabled behavior and the existing catalog authorization boundary. Follow §2 and §8.

## Implementation Blueprint

### Steps (in order)

1. Verify server binding independently of supplied metadata. Match the complete owner fingerprint after caller synchronization and PBAC. Reject governed, masked, private, user-added, refresh-bound or unregistered entries so a name cannot grant access.
2. Track seed provenance with weak references to the entry and exact frame. Replace only an unchanged seed or eligible lazy slot. Evict obsolete seeds on withdrawal or expiry, preserve session replacements and leave misses lazy. Keep force-refresh private.
3. Copy column metadata independently. Use copy-on-write only where verified, otherwise make an independent copy. Reject nested mutable cells unless fully isolated to protect owner and siblings.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

Anchor at `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871` (occurrences: 1, grep -Fc)

```text
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:
```

Place imports at module level and declarations at class scope before the anchored method and its decorators. Retain lazy semantics and prevent cross-session writes.

```python
from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy

dataset_cache_policy: DatasetCachePolicy | None = None
def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> tuple[str, ...]:
    """Adopt only exact authorized bindings, drop obsolete seeds and preserve local replacements. Fail closed."""
    # FILL IN: Retain lazy semantics and prevent cross-session writes.
```

### `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` (MODIFY)

Anchor at `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:148` (occurrences: 1, grep -Fc)

```text
async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:
```

Append module-level tests after the anchored definition. Compare distinct entries and frames to detect aliasing.

```python
@pytest.mark.asyncio
async def test_session_provenance() -> None:
    """Test session provenance."""
    # FILL IN: arrange and assert the named §4 case below.

@pytest.mark.asyncio
async def test_copy_isolation() -> None:
    """Test copy isolation."""
    # FILL IN: arrange and assert the named §4 case below.
```

### FILL IN checklist

- [ ] Retain lazy semantics and prevent cross-session writes.
- [ ] Compare distinct entries and frames to detect aliasing.
- [ ] Complete all marked decisions and validation cases. Leave no placeholders.

## Acceptance Criteria

- [ ] Verify server binding independently of supplied metadata. Match the complete owner fingerprint after caller synchronization and PBAC. Reject governed, masked, private, user-added, refresh-bound or unregistered entries so a name cannot grant access.
- [ ] Track seed provenance with weak references to the entry and exact frame. Replace only an unchanged seed or eligible lazy slot. Evict obsolete seeds on withdrawal or expiry, preserve session replacements and leave misses lazy. Keep force-refresh private.
- [ ] Copy column metadata independently. Use copy-on-write only where verified, otherwise make an independent copy. Reject nested mutable cells unless fully isolated to protect owner and siblings.
- [ ] All cases below pass offline and changes stay within the declared files.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

- `test_session_provenance` — Cover alias spoofing, new source revision, different columns, filter or tenant, protected entries, local replacements and revocation.
- `test_copy_isolation` — Edit cells and column metadata, exercise unsafe mutable objects and disabled copy-on-write. Verify sibling and owner isolation.

Use a recording store, synthetic sales and visits, two tenants, fake time and barriers. Compare with uncached aggregates. Count source fetches and metadata reads separately.

## Agent Instructions

Read the spec and project conventions, check dependencies in `sdd/tasks/index/shared-catalog-dataset-snapshots.json` and reverify anchors before editing. Follow $sdd-start, run scoped validation and commit only declared targets. Use parrot sdd task finalize with completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6522
- Feature: shared-catalog-dataset-snapshots
- Implementation SHA: 4b75990e47dc250a9199e8d53645509ce6c08b25
- Closed at (UTC): 2026-12-16T03:14:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deferred | issue:78d7594a767e — seed_public_snapshot cannot adopt with PgCatalogStore (reads store._entries) |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 496s · Tokens: 4173044 in / 18376 out |
