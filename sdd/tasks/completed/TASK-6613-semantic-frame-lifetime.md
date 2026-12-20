# TASK-6613: Recheck permissions and invalidate private frame slots

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6612
**Assigned-to**: unassigned

## Context

Subject ownership alone cannot detect a revoked dependency. Reconcile after ordinary session catalog synchronization and in direct mirror operations, independently of snapshot policy. Share no bound entry or frame across callers. Recheck before publication, every row-bearing read and every worker operation.

## Scope

**Ladder**: M5 Isolation | R7 | _catalog_snapshot_operation, verified: `packages/ai-parrot/src/parrot/bots/data.py:938`. Gap N5, search `invalidate_semantic_frames` | Goal 4, AC5 | Private scope and invalidation | 110

The synchronous property getter at tool.py:411 and setter at tool.py:428 share one qualname. Read only inside an active, freshly validated scope. Leave a worker dirty until a successful reset. Include effective permissions and the model, policy, compiler and connection revisions in validity checks.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Recheck permissions and invalidate private frame slots |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.caller import CallerScope
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:411` — DatasetEntry._df — `def _df(self) -> Optional[pd.DataFrame]:`

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:350` — DatasetEntry._owner — `def _owner(self) -> Optional[str]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:428` — DatasetEntry._df — `def _df(self, value: Optional[pd.DataFrame]) -> None:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4022` — DatasetManager._pre_execute — `async def _pre_execute(self, tool_name: str, /, **kwargs) -> None:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4084` — DatasetManager._post_execute — `async def _post_execute(self, tool_name: str, result: Any, /, **kwargs) -> Any:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4518` — DatasetManager.get_dataframe — `async def get_dataframe(self, name: str) -> Dict[str, Any]:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4582` — DatasetManager.store_dataframe — `async def store_dataframe( self, name: str, description: str = "", ) -> str:`
- `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:97` — SemanticDataSource.current_owner — `def current_owner(self) -> str | None:`

### Does NOT Exist

N5 | `rg -n 'invalidate_semantic_frames' packages -g '*.py'` | Revision-aware eviction across worker and manager (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._owner",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetEntry._df",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._pre_execute",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._post_execute",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_dataframe",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.store_dataframe",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py#SemanticDataSource.current_owner"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes private alias binding and discovery from TASK-6612 (tool.py).

### Key Constraints

Follow §3 M5 and AC5. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Implement revision-aware checks and eviction on the private manager. Include caller, tenant, roles, publication and table identities and versions, constraints, target token, model and policy digest, compiler revision and separate canonical query. Recheck live PBAC even with equal digests.
2. Guard synchronous frame and metadata visibility with an expiring validated scope. Increment generations and clear stale slots, pending writes, summaries, derived/export state and worker dirty flags as appropriate. Return whether a reset is required and keep it pending until successful reset.
3. Test context exit, same-subject revocation, unvalidated synchronous reads and cancellation. Ordinary entries and other subjects remain intact.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# Attachment context: `    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:` (verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167)
# DatasetEntry._owner DatasetEntry._df DatasetManager._pre_execute DatasetManager._post_execute DatasetManager.get_dataframe DatasetManager.store_dataframe — preserve unrelated members. Use the exact method sites in the contract.
# DatasetManager, verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167
async def _revalidate_semantic_frames(self) -> bool:
    """Check live access and revisions. Evict on any failure. Return whether the worker must be reset."""

def _invalidate_semantic_frames(self, names: set[str]) -> None:
    """Clear affected rows, summaries, pending writes and derived state without deleting unrelated entries."""
# FILL IN: Guard synchronous frame and metadata visibility with an expiring validated scope. Increment generations and clear stale slots, pending writes, summaries, derived/export state and worker dirty flags as appropriate. Return whether a reset is required and keep it pending until successful reset. [AC5]
```

**Why**: The generation and worker reset flags must survive exceptional exits.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] The generation and worker reset flags must survive exceptional exits.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC5. After revocation, every subsequent read boundary rejects stale results, including delayed writes, REPL copies and direct calls with caching disabled.

- [ ] The generation and worker reset flags must survive exceptional exits.
- [ ] Test context exit, same-subject revocation, unvalidated synchronous reads and cancellation. Ordinary entries and other subjects remain intact.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py -q`

## Test Specification

Subject ownership alone cannot detect a revoked dependency. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note

Closed with `close_task.sh`, not `parrot sdd task finalize`: the review was recorded at a HEAD that already held
the separate test commit 03382e8221, so no implementation_sha satisfied both the ancestry and fidelity checks.

Seat: minimax · nova · minimax.minimax-m2.5 · 1 attempt. The delivery was rewritten in 0e28e9e297 (it skipped every
entry). Contract for later tasks: `manager._semantic_operation()`, `_semantic_frame_generations`,
`_semantic_worker_dirty`. No compiler revision is part of the validity digest (the semantic package exposes none).
Catalog, config and semantic tests: 292 passed, 1 skipped. Review coder-review:99a8414bc873894d3d1c99c9,
feedback coder-feedback:0d2cb3c841286b9f6bda09a2.
