# TASK-6521: Publish public snapshots and share neutral metadata

**Feature**: FEAT-1034 — Shared Catalog Dataset Snapshots
**Spec**: `sdd/specs/shared-catalog-dataset-snapshots.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Repeated public loads dominate cold configuration. Reuse only anonymous results.

## Scope

**Ladder**: R7 · reuses DataCatalog.resolve verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:323 and DatasetRefreshService._validate_source verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:891. Does NOT Exist `CatalogSnapshotCache` (query `rg -n CatalogSnapshotCache packages/*/src -g "*.py"`) · est. 195 LOC (M1 total)

Only catalog.py, the new owner and local catalog tests change. Cover the cases below with offline fakes.

**NOT in scope**: Cross-worker distribution, host migration, new dependencies or edits outside this table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | CREATE | Keep publication worker-local and independent of the live manager. |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | Share neutral reads only and fence invalidate across borrowers. |
| `packages/ai-parrot/tests/datacatalog/test_catalog.py` | MODIFY | Count reads separately from authorization decisions. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.catalog import DataCatalog  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
from parrot.datacatalog.caller import CallerScope  # verified: packages/ai-parrot/src/parrot/datacatalog/caller.py:27
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:56
from parrot.tools.dataset_manager.refresh import DatasetRefreshService  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:810
from __future__ import annotations
from typing import TYPE_CHECKING, Literal
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from parrot.tools.dataset_manager.tool import DatasetManager
import pytest
```

### Existing Signatures to Use

```python
class DataCatalog:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:234
    def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:265
    async def _rows(self, effective_tenants: frozenset[str], now: float) -> tuple[CatalogEntry, ...]:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:294
    async def resolve(self, caller: CallerScope) -> CatalogView:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:323
    def invalidate(self) -> None:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:380
class CatalogView:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:387
    def datasources(self) -> list[BaseModel]:  # verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:509
class CallerScope:  # verified: packages/ai-parrot/src/parrot/datacatalog/caller.py:27
    def anonymous_caller(cls, tenants: Iterable[str] = ()) -> CallerScope:  # verified: packages/ai-parrot/src/parrot/datacatalog/caller.py:114
class DatasetManager(AbstractToolkit):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2871
    def bind_catalog_source(self, name: str, metadata: Optional[Dict[str, Any]]) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2892
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909
class QuerySlugSource(DataSource):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:56
    def cache_key(self) -> str:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:143
    async def fetch(self, **params) -> pd.DataFrame:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py:216
class DatasetRefreshService:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:810
    def _validate_source(manager: DatasetManager, entry: DatasetEntry, config: DatasetRefreshConfig) -> dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:891
    async def bind(self, manager: DatasetManager, name: str, config: DatasetRefreshConfig) -> None:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py:1057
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
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_catalog.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#CatalogView",
    "sym:packages/ai-parrot/src/parrot/datacatalog/caller.py#CallerScope",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py#QuerySlugSource",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py#DatasetRefreshService"
  ]
}
```

## Implementation Notes

Use a canonical fingerprint over application namespace, grant, entry ID, exposed name, catalog and source tenants, slug, revision, effective permanent filters, column restrictions and computation policy. Unrepresentable keys bypass sharing.  Preserve disabled behavior and the existing catalog authorization boundary. Follow §2 and §8.

## Implementation Blueprint

### Steps (in order)

1. Validate the frozen policy with extra fields forbidden, nonnegative refresh/stale seconds, positive retry and nonblank revisions. Snapshot the trusted mapping to prevent mutation after validation.
2. Partition neutral rows and slug metadata by store identity, grant fingerprint, TTL and effective tenants. Share only compatible owners. Bound the LRU to 128 keys with existing TTL. Keep clearance and tenant shadowing inside every resolve. Invalidate shared and dependent generations before cancelling reads to fence late writes.
3. Resolve anonymously in a clean context with only the grant-pinned tenant if present. Stage allowlisted public query_slug descriptors through a private manager replay. Reject dynamic guards or unrepresentable identities. Keep existing refresh service exclusions intact.
4. Shield one load per key from waiter cancellation. Check generation before swapping a complete immutable map of frames, independent column metadata, generation and load time. Keep only current versions and outstanding pins. Drop withdrawn or changed keys immediately. On transient fetch failure only, retain identical verified descriptors while stale_if_error and age from due time is below the limit. Retry failed entries separately. Block adoption on resolution failure. Drain jobs and release state on close.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` (CREATE)

Create the module. Use local runtime imports for staging to avoid a tool import cycle. Keep publication worker-local and independent of the live manager.

```python
from __future__ import annotations
from typing import TYPE_CHECKING, Literal
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from parrot.tools.dataset_manager.tool import DatasetManager

class DatasetCachePolicy(BaseModel):
    """Validate the trusted §2 policy. Reject extra fields and invalid intervals at configuration."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    enabled: bool = False
    scope: Literal["application"] = "application"
    preload: bool = True
    refresh_interval: int = Field(default=3600, ge=0)
    retry_interval: int = Field(default=300, gt=0)
    copy_on_write: bool = True
    stale_if_error: bool = True
    max_stale_seconds: int = Field(default=3600, ge=0)
    source_revisions: dict[str, str] = Field(default_factory=dict)

class CatalogSnapshotCache:
    """Own public data within one application worker. # shortcut: process-local, revisit for cross-worker sharing."""
    def __init__(self, policy: DatasetCachePolicy) -> None:
        """Start empty. Bind one trusted owner on the first refresh and reject mismatched publishers."""
        # FILL IN: implement the preceding contract using the ordered steps.

    async def refresh(self, manager: DatasetManager) -> frozenset[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
        """Publish verified public entries only. Retain eligible stale rows on fetch failure and fence revocations."""
        # FILL IN: implement the preceding contract using the ordered steps.

    async def run_due(self) -> None:
        """Coalesce due loads. Report failures without exposing descriptors or caller data."""
        # FILL IN: implement the preceding contract using the ordered steps.

    async def close(self) -> None:
        """Cancel owned jobs, drain pending publication and invalidate remaining generations."""

        # FILL IN: drain and fence publication.
```

### `packages/ai-parrot/src/parrot/datacatalog/catalog.py` (MODIFY)

Anchor at `packages/ai-parrot/src/parrot/datacatalog/catalog.py:323` (occurrences: 1, grep -Fc)

```text
    async def resolve(self, caller: CallerScope) -> CatalogView:
```

Place imports at module level and declarations at class scope before the anchored method and its decorators. Share neutral reads only and fence invalidate across borrowers.

```python
def share_metadata_from(self, owner: DataCatalog) -> bool:
    """Borrow compatible neutral caches only. On mismatch keep isolated caches and resolve normally."""
    # FILL IN: Share neutral reads only and fence invalidate across borrowers.
```

### `packages/ai-parrot/tests/datacatalog/test_catalog.py` (MODIFY)

Anchor at `packages/ai-parrot/tests/datacatalog/test_catalog.py:83` (occurrences: 1, grep -Fc)

```text
async def test_view_grant_tenant_clearance_intersection() -> None:
```

Append module-level tests after the anchored definition. Count reads separately from authorization decisions.

```python
@pytest.mark.asyncio
async def test_coalesced_refresh() -> None:
    """Test coalesced refresh."""
    # FILL IN: arrange and assert the named §4 case below.

@pytest.mark.asyncio
async def test_metadata_partition() -> None:
    """Test metadata partition."""
    # FILL IN: arrange and assert the named §4 case below.

@pytest.mark.asyncio
async def test_policy_and_stale_limits() -> None:
    """Test policy and stale limits."""
    # FILL IN: arrange and assert the named §4 case below.
```

### FILL IN checklist

- [ ] Keep publication worker-local and independent of the live manager.
- [ ] Share neutral reads only and fence invalidate across borrowers.
- [ ] Count reads separately from authorization decisions.
- [ ] Complete all marked decisions and validation cases. Leave no placeholders.

## Acceptance Criteria

- [ ] Validate the frozen policy with extra fields forbidden, nonnegative refresh/stale seconds, positive retry and nonblank revisions. Snapshot the trusted mapping to prevent mutation after validation.
- [ ] Partition neutral rows and slug metadata by store identity, grant fingerprint, TTL and effective tenants. Share only compatible owners. Bound the LRU to 128 keys with existing TTL. Keep clearance and tenant shadowing inside every resolve. Invalidate shared and dependent generations before cancelling reads to fence late writes.
- [ ] Resolve anonymously in a clean context with only the grant-pinned tenant if present. Stage allowlisted public query_slug descriptors through a private manager replay. Reject dynamic guards or unrepresentable identities. Keep existing refresh service exclusions intact.
- [ ] Shield one load per key from waiter cancellation. Check generation before swapping a complete immutable map of frames, independent column metadata, generation and load time. Keep only current versions and outstanding pins. Drop withdrawn or changed keys immediately. On transient fetch failure only, retain identical verified descriptors while stale_if_error and age from due time is below the limit. Retry failed entries separately. Block adoption on resolution failure. Drain jobs and release state on close.
- [ ] All cases below pass offline and changes stay within the declared files.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_catalog.py -q`

## Test Specification

- `test_coalesced_refresh` — Race 20 loads. One query per eligible entry, even with one waiter cancelled. Fence a late obsolete completion.
- `test_metadata_partition` — Vary grant, store, caller clearance and tenant. Invalidate during a read. Confirm bounded TTL, eviction and independent decisions.
- `test_policy_and_stale_limits` — Reject invalid policy, expire stale data, remove changed filters on fetch error and retry after partial success.

Use a recording store, synthetic sales and visits, two tenants, fake time and barriers. Compare with uncached aggregates. Count source fetches and metadata reads separately.

## Agent Instructions

Read the spec and project conventions, check dependencies in `sdd/tasks/index/shared-catalog-dataset-snapshots.json` and reverify anchors before editing. Follow $sdd-start, run scoped validation and commit only declared targets. Use parrot sdd task finalize with completion evidence and implementation HEAD.

## Completion Note


- Task: TASK-6521
- Feature: shared-catalog-dataset-snapshots
- Implementation SHA: 89357e8f4a73c978e682aac20df689aa0139fb2b
- Closed at (UTC): 2026-12-16T03:03:32+00:00
- Fix commits: 89357e8f4a73c978e682aac20df689aa0139fb2b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:f692419bd0a9e39494fe30bb — inflight-key-by-object-id: key in-flight dicts on the hashable value, never id() of a transient; verified by test_concurrent_row_reads_coalesce |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 692s · Tokens: 7608845 in / 32001 out |
