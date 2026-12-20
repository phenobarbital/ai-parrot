# TASK-6614: Compare generations before frame installation and output

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6613
**Assigned-to**: unassigned

## Context

A slow result can otherwise reinstall revoked rows. Reconcile after ordinary session catalog synchronization and in direct mirror operations, independently of snapshot policy. Share no bound entry or frame across callers. Recheck before publication, every row-bearing read and every worker operation.

## Scope

**Ladder**: M5 Isolation | R7 | _catalog_snapshot_operation, verified: `packages/ai-parrot/src/parrot/bots/data.py:938`. Gap N5, search `invalidate_semantic_frames` | Goal 4, AC5 | Private scope and invalidation | 110

Use the private scope for generation and query identity, preserving the existing _finish_fetch signature. Compare after each await and again immediately before writing the frame. Never remove a slot installed by a newer generation during cleanup.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Compare generations before frame installation and output |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import pandas as pd
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:5000` — DatasetManager._finish_fetch — `async def _finish_fetch( self, resolved: str, entry: DatasetEntry, df: pd.DataFrame, semantic_meta: Dict[str, Any], refresh: Optional[DatasetRefreshStatus], ) -> Dict[str, Any]:`
- `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:105` — SemanticDataSource.fetch — `async def fetch(self, **params: Any) -> pd.DataFrame:`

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
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._finish_fetch",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py#SemanticDataSource.fetch"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes frame validation and invalidation helpers from TASK-6613 (tool.py).

### Key Constraints

Follow §3 M5 and AC5. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Restrict this change to _finish_fetch. Receive the captured private operation state from the validated scope and reject an absent or obsolete generation on bound results.
2. After every yielding publication step revalidate authority and compare generation immediately before installation and response. Discard only this operation’s stale writes. Preserve audit ID and truncation and forbid shared cache or snapshot adoption.
3. Delay a first fetch behind a newer one. A stale completion must neither return its rows nor evict the newer result.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# Attachment context: `    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:` (verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167)
# DatasetManager._finish_fetch — preserve unrelated members. Use the exact method sites in the contract.
async def _finish_fetch( self, resolved: str, entry: DatasetEntry, df: pd.DataFrame, semantic_meta: Dict[str, Any], refresh: Optional[DatasetRefreshStatus], ) -> Dict[str, Any]:
    """A slow result can otherwise reinstall revoked rows."""
# FILL IN: After every yielding publication step revalidate authority and compare generation immediately before installation and response. Discard only this operation’s stale writes. Preserve audit ID and truncation and forbid shared cache or snapshot adoption. [AC5]
```

**Why**: Do not publish to shared summaries, public snapshots or unguarded derived stores.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Do not publish to shared summaries, public snapshots or unguarded derived stores.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC5. After revocation, every subsequent read boundary rejects stale results, including delayed writes, REPL copies and direct calls with caching disabled.

- [ ] Do not publish to shared summaries, public snapshots or unguarded derived stores.
- [ ] Delay a first fetch behind a newer one. A stale completion must neither return its rows nor evict the newer result.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py -q`

## Test Specification

A slow result can otherwise reinstall revoked rows. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6614
- Feature: semantic-data-access-integration
- Implementation SHA: 82ee5498b7a289864bd5a66309f0d15fb57afa1a
- Closed at (UTC): 2026-12-19T04:02:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | No corrections. |
| seat_summary | Seat: sonnet · Backend: native · Attempts: 1 · Duration: 124s · Tokens: 122114 total |
