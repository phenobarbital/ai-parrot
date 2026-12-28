# TASK-6618: Suppress revoked worker output and reset derived state

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6613
**Assigned-to**: unassigned

## Context

A derived variable can survive removal of its source from the manager. Reconcile after ordinary session catalog synchronization and in direct mirror operations, independently of snapshot policy. Share no bound entry or frame across callers. Recheck before publication, every row-bearing read and every worker operation.

## Scope

**Ladder**: M5 Isolation | R7 | _catalog_snapshot_operation, verified: `packages/ai-parrot/src/parrot/bots/data.py:938`. Gap N5, search `invalidate_semantic_frames` | Goal 4, AC5 | Private scope and invalidation | 110

Verify after the worker finishes and before returning output. Refuse execution when reset is pending until the correct private worker has been replaced and clean inputs are seeded. On failure discard worker references and suppress stale output.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | MODIFY | Suppress revoked worker output and reset derived state |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/pythonpandas.py:990` — PythonPandasTool._execute — `async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:`
- `packages/ai-parrot/src/parrot/tools/pythonpandas.py:210` — PythonPandasTool.reset_environment — `def reset_environment(self) -> None:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3570` — DatasetManager.get_active_dataframes — `def get_active_dataframes(self) -> Dict[str, pd.DataFrame]:`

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
      "path": "packages/ai-parrot/src/parrot/tools/pythonpandas.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool._execute",
    "sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.reset_environment",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes frame validation and invalidation helpers from TASK-6613 (tool.py).

### Key Constraints

Follow §3 M5 and AC5. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. For the active private worker check live permissions before seeding and after execution. Mark the worker dirty when any bound frame enters it. Suppress the result if a revision changed while the worker ran.
2. Remove host copies and derived locals, reset the affected worker and seed only reauthorized inputs. Drop it on reset failure. Do not reset another session or persist bound data in worker history.
3. Create a second variable from a governed frame, revoke access and read it again. Assert no output on denial, reset failure and cancellation.

### `packages/ai-parrot/src/parrot/tools/pythonpandas.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:' packages/ai-parrot/src/parrot/tools/pythonpandas.py)
# Attachment context: `    async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:` (verified: packages/ai-parrot/src/parrot/tools/pythonpandas.py:990)
# PythonPandasTool._execute PythonPandasTool.reset_environment — preserve unrelated members. Use the exact method sites in the contract.
async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:
    """Revalidate before seeding and after execution. Reset stale workers and suppress stale output."""
# FILL IN: Remove host copies and derived locals, reset the affected worker and seed only reauthorized inputs. Drop it on reset failure. Do not reset another session or persist bound data in worker history. [AC5]
```

**Why**: A Python variable created from a frame can survive deletion of the original name.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] A Python variable created from a frame can survive deletion of the original name.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC5. After revocation, every subsequent read boundary rejects stale results, including delayed writes, REPL copies and direct calls with caching disabled.

- [ ] A Python variable created from a frame can survive deletion of the original name.
- [ ] Create a second variable from a governed frame, revoke access and read it again. Assert no output on denial, reset failure and cancellation.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py -q`

## Test Specification

A derived variable can survive removal of its source from the manager. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6618
- Feature: semantic-data-access-integration
- Implementation SHA: 19d6a98992d87bae353a238028421706c37bf1cb
- Closed at (UTC): 2026-12-19T04:02:05+00:00
- Fix commits: 19d6a98992d87bae353a238028421706c37bf1cb

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:950558a2b8df02d9c82dc568 |
| review | Guarded path now also runs while a worker reset is pending. Semantic and REPL tests: 291 passed, 1 skipped. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 325.301s · Tokens: n/a |
