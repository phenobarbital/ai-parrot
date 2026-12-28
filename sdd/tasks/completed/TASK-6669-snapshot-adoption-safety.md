# TASK-6669: Bound catalog loading and isolate adopted frames

**Feature**: FEAT-1057 — Dataset refresh isolation and turn measurements
**Spec**: `sdd/specs/bots-data-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6668
**Assigned-to**: unassigned
**Discovered-from**: `issue:cd697c4c8cb5`

## Context

- FEAT-1034 review suggestions: owner-load timeout, sessionless stream, adoption cost, CoW check, fingerprint duplication

## Scope

Bound catalog loading and isolate adopted frames. TASK-6668 also changes data.py and tool.py. Serialize the edits. Restrict the work to the acceptance cases here. Keep catalog authorization, lazy fallback,
provider APIs and existing event keys unchanged. No external data or live clients.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | PandasAgent._owner_load, PandasAgent._publish_catalog_snapshots, PandasAgent._adopt_catalog_snapshots, PandasAgent.ask_stream |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` | MODIFY | DatasetCachePolicy, _SnapshotVersion, CatalogSnapshotCache._eligible_descriptors, CatalogSnapshotCache._load_key, _canonical_fingerprint |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | DatasetManager._snapshot_frame_is_safe, DatasetManager._snapshot_frame_for_adoption, DatasetManager._snapshot_binding_fingerprint, DatasetManager.seed_public_snapshot |
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | test_copy_isolation, test_session_provenance |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | TestCatalogSessionSnapshotAdoption.test_catalog_session_slugs_adopt_public_snapshots |

## Codebase Contract

### Verified Imports

Use asyncio.wait_for and asyncio.shield in data.py and pandas as pd in tool.py. Keep runtime tool imports local in catalog_snapshots.py to avoid cycles. No new dependencies.

### Existing Signatures to Use

The blocks below quote verified definition lines. Keep their parameter lists unless a change is specified.
Line numbers refer to the planning checkout. Locate repeated anchors within the named class.

### Does NOT Exist

No automatic guarantee of copy isolation follows from the policy flag alone.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py",
      "action": "MODIFY"
    },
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
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._owner_load",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._publish_catalog_snapshots",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._adopt_catalog_snapshots",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask_stream",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#DatasetCachePolicy",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#_SnapshotVersion",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache._eligible_descriptors",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#CatalogSnapshotCache._load_key",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py#_canonical_fingerprint",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._snapshot_frame_is_safe",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._snapshot_frame_for_adoption",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._snapshot_binding_fingerprint",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.seed_public_snapshot",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#test_copy_isolation",
    "sym:packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py#test_session_provenance",
    "sym:packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py#TestCatalogSessionSnapshotAdoption.test_catalog_session_slugs_adopt_public_snapshots"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the indicated offline test fixtures to expose the regression.
2. Apply the source changes in the listed order and update all listed callers so the contract stays consistent.
3. Run focused tests and check the diff for changes outside this task.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

```python
# PandasAgent._owner_load L945, 1 occurrence(s)
async def _owner_load(self, cache: CatalogSnapshotCache) -> None:
# PandasAgent._publish_catalog_snapshots L955, 1 occurrence(s)
async def _publish_catalog_snapshots(self) -> None:
# PandasAgent._adopt_catalog_snapshots L1024, 1 occurrence(s)
async def _adopt_catalog_snapshots(self, manager: DatasetManager) -> None:
# PandasAgent.ask_stream L2333, 1 occurrence(s)
async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
```

Bound the shared cold load inside the owner task with asyncio.wait_for and a positive policy timeout. Keep shielded waiters, propagate cancellation, leave failed loads retryable and unprimed. Guard a missing owner. Document the sessionless streaming fallback.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/catalog_snapshots.py` (MODIFY)

```python
# DatasetCachePolicy L30, 1 occurrence(s)
class DatasetCachePolicy(BaseModel):
# _SnapshotVersion L58, 1 occurrence(s)
class _SnapshotVersion:
# CatalogSnapshotCache._eligible_descriptors L135, 1 occurrence(s)
def _eligible_descriptors(self, view: Any, grant: Any) -> dict[str, tuple[dict[str, Any], str, str | None]]:
# CatalogSnapshotCache._load_key L197, 1 occurrence(s)
async def _load_key(self, key: str, generation: int) -> None:
# _canonical_fingerprint L92, 1 occurrence(s)
def _canonical_fingerprint(parts: dict[str, Any]) -> str | None:
```

Add load_timeout_seconds with positive validation and a 30s default. Factor a shared fingerprint builder using the exact current canonical fields. Compute immutable frame safety once before publishing each version.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# DatasetManager._snapshot_frame_is_safe L2904, 1 occurrence(s)
def _snapshot_frame_is_safe(frame: pd.DataFrame) -> bool:
# DatasetManager._snapshot_frame_for_adoption L2919, 1 occurrence(s)
def _snapshot_frame_for_adoption(self, frame: pd.DataFrame, policy: DatasetCachePolicy) -> Optional[pd.DataFrame]:
# DatasetManager._snapshot_binding_fingerprint L3011, 1 occurrence(s)
def _snapshot_binding_fingerprint(
# DatasetManager.seed_public_snapshot L3113, 1 occurrence(s)
async def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]:
```

Reuse the shared builder after authorization. Skip unsafe versions, prune stale seed names, preserve replacements. Permit shallow copies only with verified pandas CoW, otherwise deep-copy. Avoid scanning every object column per adoption.

### `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` (MODIFY)

```python
# test_copy_isolation L684, 1 occurrence(s)
async def test_copy_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
# test_session_provenance L596, 1 occurrence(s)
async def test_session_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
```

Extend isolation cases with disabled CoW, unsafe object cells, stale seeds, exact and mismatched fingerprints and a safety scan counter.

### `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` (MODIFY)

```python
# TestCatalogSessionSnapshotAdoption.test_catalog_session_slugs_adopt_public_snapshots L465, 1 occurrence(s)
async def test_catalog_session_slugs_adopt_public_snapshots(self, monkeypatch: pytest.MonkeyPatch) -> None:
```

Simulate blocked and failed owner loads with events. Verify lazy fallback, retry, missing owner and sessionless behavior.

### FILL IN checklist

- [ ] Complete each behavior above with typed signatures and documented helpers.
- [ ] Check error, cleanup and disabled paths alongside success.

## Acceptance Criteria

- [ ] Timeout leaves a retryable lazy manager. Cancelling one waiter does not cancel shared work.
- [ ] Sibling mutations stay isolated with CoW off. Unauthorized or unsafe frames never adopt.
- [ ] One safety scan per publication and identical canonical fingerprints for matching trusted bindings.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py -q`

## Test Specification

Use existing fixtures in the declared tests for each acceptance criterion. Control concurrency with events and
clock doubles. Preserve cleanup on failure and cancellation and avoid wall-clock sleeps.

## Completion Note

- Task: TASK-6669
- Feature: bots-data-tech-debt
- Implementation SHA: 3f06e2dcda073e72d21052ea9922ab87a3311fc3
- Closed at (UTC): 2026-12-19T23:04:22+00:00
- Fix commits: 497e3b0b6de7fe58da8ceaaf49b6e159c26824e7

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fix | coder-feedback:d920449c1fb160159e410a76 - single load timeout, priming inside the owner load, no fail-open frame_safe default, strict CoW check, unsafe-frame test made falsifiable. |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 635s · Tokens: 5314125 in / 26173 out |
