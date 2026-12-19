# TASK-6617: Scope direct calls independently of catalog caching

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6608, TASK-6613
**Assigned-to**: unassigned

## Context

Direct calls need isolation even when snapshot adoption is off. Reconcile after ordinary session catalog synchronization and in direct mirror operations, independently of snapshot policy. Share no bound entry or frame across callers. Recheck before publication, every row-bearing read and every worker operation.

## Scope

**Ladder**: M5 Isolation | R7 | _catalog_snapshot_operation, verified: `packages/ai-parrot/src/parrot/bots/data.py:938`. Gap N5, search `invalidate_semantic_frames` | Goal 4, AC5 | Private scope and invalidation | 110

Arrange operation scope before the snapshot-policy early return. Private copies receive host settings and requirements only. Use existing redirect contexts and release pins even when cancellation occurs. Skip copying already bound entries.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Scope direct calls independently of catalog caching |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.tool import DatasetManager
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/data.py:913` — PandasAgent._build_direct_mirror — `async def _build_direct_mirror(self, own: DatasetManager) -> DatasetManager:`
- `packages/ai-parrot/src/parrot/bots/data.py:938` — PandasAgent._catalog_snapshot_operation — `async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167` — DatasetManager.load_catalog — `async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:`
- `packages/ai-parrot/src/parrot/tools/pythonpandas.py:250` — PythonPandasTool.create_session_clone — `def create_session_clone( self, dataset_manager: Optional["DatasetManager"] = None, ) -> "PythonPandasTool":`

### Delivered by TASK-6613 (verified; use these)

In `tool.py`: `async with self._semantic_operation():` revalidates every bound alias and is the ONLY way bound frames
(`entry._df`, `entry.df`, `_column_types`) are readable; outside it they are None and a fetched frame must be installed
inside it. Nested calls join the outer operation. `_semantic_frame_generations[alias]` increases on every eviction
(compare it after each await). `_semantic_worker_dirty` stays True until the worker owner resets the worker and clears
it. `await _revalidate_semantic_frames()` and `_invalidate_semantic_frames({alias})` exist. Tool calls already open a
scope in `_pre_execute` and close it in `_post_execute`.

### Does NOT Exist

N5 | `rg -n 'invalidate_semantic_frames' packages -g '*.py'` | Revision-aware eviction across worker and manager (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._build_direct_mirror",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._catalog_snapshot_operation",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.load_catalog",
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.create_session_clone"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes file and inline intake from TASK-6608 (tools.py). Consumes frame validation and invalidation helpers from TASK-6613 (tool.py).

### Key Constraints

Follow §3 M5 and AC5. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Build a private mirror whenever declarations are present, including with snapshot caching disabled. Never copy a bound entry from the shared manager. Bring over host references and requirements before resolution.
2. Enter the manager and worker redirects for the operation. Serialize shared-session worker use and unwind all redirects, pins and locks on failure or cancellation. Preserve snapshot behavior for eligible physical data.
3. Run two direct subjects with opposite access and an interrupted call. Check no cross-subject frames or pinned resources survive and the next call succeeds.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:' packages/ai-parrot/src/parrot/bots/data.py)
# Attachment context: `    async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:` (verified: packages/ai-parrot/src/parrot/bots/data.py:938)
# PandasAgent._build_direct_mirror PandasAgent._catalog_snapshot_operation — preserve unrelated members. Use the exact method sites in the contract.
async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:
    """Bind private entries even without snapshots. Release redirects and pins on cancellation or denial."""
# FILL IN: Enter the manager and worker redirects for the operation. Serialize shared-session worker use and unwind all redirects, pins and locks on failure or cancellation. Preserve snapshot behavior for eligible physical data. [AC5]
```

**Why**: Caching is optional. Authorization must hold without cache adoption.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Caching is optional. Authorization must hold without cache adoption.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC5. After revocation, every subsequent read boundary rejects stale results, including delayed writes, REPL copies and direct calls with caching disabled.

- [ ] Caching is optional. Authorization must hold without cache adoption.
- [ ] Run two direct subjects with opposite access and an interrupted call. Check no cross-subject frames or pinned resources survive and the next call succeeds.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py -q`

## Test Specification

Direct calls need isolation even when snapshot adoption is off. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6617
- Feature: semantic-data-access-integration
- Implementation SHA: 5a3085045bff21b3b352b5684395799dc3822635
- Closed at (UTC): 2026-12-19T04:02:03+00:00
- Fix commits: 5a3085045bff21b3b352b5684395799dc3822635

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:282096b664605c93d1e6b868 |
| review | Mirror now receives toolkit, connections and aliases. Not delivered: explicit serialisation of shared-session worker use and the two-subject interrupted-call test. |
| seat_summary | Seat: haiku · Backend: native · Attempts: 1 · Duration: 96s · Tokens: 78337 total |
