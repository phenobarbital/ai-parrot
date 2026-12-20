# TASK-6611: Audit authorized SQL and suppress unguarded handles

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6609, TASK-6610
**Assigned-to**: unassigned

## Context

The restricted audit record must describe the SQL actually dispatched. Carry an explicit, immutable, request-local binding from source through the governed pipeline. The existing host-only path has no binding. Bound requests cannot clear it, supply their own connection, fall back to trusted infrastructure, or retain an unguarded result handle.

## Scope

**Ladder**: M4 Execution | R7 | Executor, verified: `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:52`. Gap N4, search `authorize_semantic_plan` | Goals 2, 4, AC4 | Authorization at dispatch and result boundaries | 130

For bound requests, open the private expectation scope around run_with_columns. Supply the original plan for its second check. Audit the approved copy, set result_id to None and skip retention. Sanitize failures. For unbound requests call the existing executor signature without the binding keyword.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` | MODIFY | Audit authorized SQL and suppress unguarded handles |
| `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py` | MODIFY | Route bound fetches through `_run_governed` with the binding (spec §3 M4; added during execution, no task declared it) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.semantic.models import SemanticQuery, SemanticQueryResult
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:293` — SemanticLayerToolkit._run_governed — `async def _run_governed(self, query: SemanticQuery, *, execute: bool) -> SemanticQueryResult | dict:`
- `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:60` — Executor.run_with_columns — `async def run_with_columns( self, governed: GovernedQuery, *, connection: str ) -> tuple[list[dict], int, bool, int, list[str]]:`

### Delivered by TASK-6609 / TASK-6610 (verified)

- `from parrot.semantic.execution import expect_authorized_sql`: context manager. Pass the ORIGINAL governed plan and
  `binding=` to `run_with_columns` inside `with expect_authorized_sql(approved.sql):`, where `approved` is the first
  `await binding.authorize_semantic_plan(governed)`. Without it the executor denies the dispatch.
- `SemanticDataSource.fetch` raises `binding_unsupported` while `self._binding` is set; TASK-6611 routes bound
  fetches through `_run_governed(..., binding=self._binding)`. Editing `dataset_source.py` for that routing is in scope.
- `SemanticBinding.revision_of(publication, view)` computes the binding revision.

### Does NOT Exist

N4 | `rg -n 'authorize_semantic_plan' packages -g '*.py'` | Catalog-enforced semantic dispatch (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit._run_governed",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/execution.py#Executor.run_with_columns"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes SemanticBinding and publication validator from TASK-6609 (dataset_source.py). Consumes checked run_with_columns from TASK-6610 (execution.py).

### Key Constraints

Follow §3 M4 and AC4. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Use a type-only reference to SemanticBinding in parrot.semantic.dataset_source after its prerequisite lands. Preserve legacy calls without new keywords on the unbound path.

## Implementation Blueprint

### Steps (in order)

1. Thread the explicit binding through _run_governed. Preserve manifest checks, saved-query expansion, rights, compilation, PBAC, RLS, masks and limits. Check caller and model revision again after awaits.
2. Keep original and authorized plans distinct. Supply the original for dispatch recheck and carry the first authorized SQL as immutable per-call expectation via a private helper. Audit the authorized plan. Never retain a handle on the bound path. Do not add a new public query endpoint.
3. Verify saved filters and sorts cannot reach hidden columns. Compare executed SQL with restricted audit, sanitize denials and confirm unbound tooling still retains its normal results.

### `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def _run_governed(self, query: SemanticQuery, *, execute: bool) -> SemanticQueryResult | dict:' packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py)
# Attachment context: `    async def _run_governed(self, query: SemanticQuery, *, execute: bool) -> SemanticQueryResult | dict:` (verified: packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:293)
# SemanticLayerToolkit._run_governed — preserve unrelated members. Use the exact method sites in the contract.
async def _run_governed(self, query: SemanticQuery, *, execute: bool, binding: SemanticBinding | None = None) -> SemanticQueryResult | dict:
    """Validate members and audit final SQL. Bound queries recheck access and suppress retained handles."""
# FILL IN: Keep original and authorized plans distinct. Supply the original for dispatch recheck and carry the first authorized SQL as immutable per-call expectation via a private helper. Audit the authorized plan. Never retain a handle on the bound path. Do not add a new public query endpoint. [AC4]
```

**Why**: This preserves compatibility with old executors that only know the connection keyword.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] This preserves compatibility with old executors that only know the connection keyword.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC4. Governed queries preserve tenant predicates, PBAC, RLS, masks, limits and audit provenance, including on saved queries. Unsafe shapes fail before execution.

- [ ] This preserves compatibility with old executors that only know the connection keyword.
- [ ] Verify saved filters and sorts cannot reach hidden columns. Compare executed SQL with restricted audit, sanitize denials and confirm unbound tooling still retains its normal results.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_catalog.py -q`

## Test Specification

The restricted audit record must describe the SQL actually dispatched. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6611
- Feature: semantic-data-access-integration
- Implementation SHA: c5786f92fe24efb397590601b5c5cb5a689ed570
- Closed at (UTC): 2026-12-19T02:33:27+00:00
- Fix commits: c5786f92fe24efb397590601b5c5cb5a689ed570

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:ddfd7c0ef51261ee409f4e6b |
| review | Post-query reauthorization, sanitized denial and authorized-plan audit added. Semantic suite on c5786f92fe: 272 passed, 1 skipped. |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 274.45s · Tokens: 867056/4548 |
