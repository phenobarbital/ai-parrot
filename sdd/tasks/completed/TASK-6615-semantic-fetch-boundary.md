# TASK-6615: Reject forged inputs and superseded fetches

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6614
**Assigned-to**: unassigned

## Context

A bound fetch must preserve user intent and enforce mandatory restrictions before it can materialize rows. Reconcile after ordinary session catalog synchronization and in direct mirror operations, independently of snapshot policy. Share no bound entry or frame across callers. Recheck before publication, every row-bearing read and every worker operation.

## Scope

**Ladder**: M5 Isolation | R7 | _catalog_snapshot_operation, verified: `packages/ai-parrot/src/parrot/bots/data.py:938`. Gap N5, search `invalidate_semantic_frames` | Goal 4, AC5 | Private scope and invalidation | 110

For bound data reject SQL and model overrides before source dispatch. A user-supplied query replaces default_query. When absent, validate the default. Keep the per-alias generation in the scope through _finish_fetch and revoke it in finally.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Reject forged inputs and superseded fetches |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any, Dict, Optional
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4646` — DatasetManager.fetch_dataset — `async def fetch_dataset( self, name: str, sql: Optional[str] = None, conditions: Optional[Dict[str, Any]] = None, force_refresh: bool = False, ) -> Dict[str, Any]:`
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
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py#SemanticDataSource.fetch"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes generation-aware _finish_fetch from TASK-6614 (tool.py).

### Key Constraints

Follow §3 M5 and AC4. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Limit edits to fetch_dataset. Allocate an alias generation before dispatch, pass the private operation scope through completion and release it on all exits. Require fresh authorization and reject raw SQL, model switches and unknown fields.
2. Validate effective conditions or the default query, never combine them. Translate malformed authorized input to invalid_semantic_query and inaccessible names to dataset_unavailable. Recheck revision before returning any result. Avoid changes to legacy host calls.
3. Exercise explicit override, no default, malformed conditions, concurrent replacement and denial for a second user. No exception detail reaches the agent.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# Attachment context: `    async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:` (verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167)
# DatasetManager.fetch_dataset — preserve unrelated members. Use the exact method sites in the contract.
async def fetch_dataset( self, name: str, sql: Optional[str] = None, conditions: Optional[Dict[str, Any]] = None, force_refresh: bool = False, ) -> Dict[str, Any]:
    """A bound fetch must preserve user intent and enforce mandatory restrictions before it can materialize rows."""
# FILL IN: Validate effective conditions or the default query, never combine them. Translate malformed authorized input to invalid_semantic_query and inaccessible names to dataset_unavailable. Recheck revision before returning any result. Avoid changes to legacy host calls. [AC4]
```

**Why**: Do not leak raw semantic errors from the legacy self-governed error branch.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Do not leak raw semantic errors from the legacy self-governed error branch.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC4. Governed queries preserve tenant predicates, PBAC, RLS, masks, limits and audit provenance, including on saved queries. Unsafe shapes fail before execution.

- [ ] Do not leak raw semantic errors from the legacy self-governed error branch.
- [ ] Exercise explicit override, no default, malformed conditions, concurrent replacement and denial for a second user. No exception detail reaches the agent.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py -q`

## Test Specification

A bound fetch must preserve user intent and enforce mandatory restrictions before it can materialize rows. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6615
- Feature: semantic-data-access-integration
- Implementation SHA: 9bcecd957e3e742309b55fda7f9322fe9680d712
- Closed at (UTC): 2026-12-19T04:11:27+00:00
- Fix commits: 9bcecd957e3e742309b55fda7f9322fe9680d712

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:7c8d7da31ed81c47b16a15e2 |
| review | Each bound fetch now runs in a private scope; overlapping-fetch probe passes. Validation log predates the review fix; semantic, dataset-manager and catalog tests rerun after it (only known baseline failures). |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 169.548s · Tokens: 2478745 in / 9392 out |
