# TASK-6610: Verify credential targets and final SQL at dispatch

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6609
**Assigned-to**: unassigned

## Context

The driver path currently resolves credentials independently of catalog grants. Carry an explicit, immutable, request-local binding from source through the governed pipeline. The existing host-only path has no binding. Bound requests cannot clear it, supply their own connection, fall back to trusted infrastructure, or retain an unguarded result handle.

## Scope

**Ladder**: M4 Execution | R7 | Executor, verified: `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:52`. Gap N4, search `authorize_semantic_plan` | Goals 2, 4, AC4 | Authorization at dispatch and result boundaries | 130

Accept the original governed plan only with a live expectation from the first check. Reauthorize it and compare the resulting statement byte-for-byte before using it. Resolve the environment name once for dispatch and keep only a process-private target comparison token. Never pass the checked statement through predicate injection twice.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` | MODIFY | Verify credential targets and final SQL at dispatch |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.semantic.models import GovernedQuery
from parrot.datacatalog.models import CatalogAccessDenied
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:60` — Executor.run_with_columns — `async def run_with_columns( self, governed: GovernedQuery, *, connection: str ) -> tuple[list[dict], int, bool, int, list[str]]:`
- `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:105` — SemanticDataSource.fetch — `async def fetch(self, **params: Any) -> pd.DataFrame:`

### Does NOT Exist

N4 | `rg -n 'authorize_semantic_plan' packages -g '*.py'` | Catalog-enforced semantic dispatch (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/execution.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/execution.py#Executor.run_with_columns",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py#SemanticDataSource.fetch"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes SemanticBinding and publication validator from TASK-6609 (dataset_source.py).

### Key Constraints

Follow §3 M4 and AC4. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Use a type-only reference to SemanticBinding in parrot.semantic.dataset_source after its prerequisite lands. Preserve legacy calls without new keywords on the unbound path.

## Implementation Blueprint

### Steps (in order)

1. Accept the optional binding on run_with_columns with a type-only import. For bound execution reauthorize the original governed plan just before dispatch and require equality with the separately checked final SQL. Coordinate the call contract with the toolkit task.
2. Use the verified environment mapping for a single target lookup. Require read-only file DuckDB or one unambiguous supported DSN without overrides. Deny on mismatch or missing target before invoking source.query. Leave the old resolver to unbound calls.
3. Record actual driver arguments without logging secrets. Confirm conflicting defaults, in-memory targets, changed SQL and disappearing grants produce zero driver calls.

### `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'class Executor:' packages/ai-parrot-semantic/src/parrot/semantic/execution.py)
# Attachment context: `class Executor:` (verified: packages/ai-parrot-semantic/src/parrot/semantic/execution.py:52)
# Executor.run_with_columns — preserve unrelated members. Use the exact method sites in the contract.
async def run_with_columns(self, governed: GovernedQuery, *, connection: str, binding: SemanticBinding | None = None) -> tuple[list[dict], int, bool, int, list[str]]:
    """Dispatch only the checked SQL and matching credentials. On mismatch deny before any driver call."""
# FILL IN: Use the verified environment mapping for a single target lookup. Require read-only file DuckDB or one unambiguous supported DSN without overrides. Deny on mismatch or missing target before invoking source.query. Leave the old resolver to unbound calls. [AC4]
```

**Why**: A changed role, mapped target or query between checks must cause zero driver calls.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] A changed role, mapped target or query between checks must cause zero driver calls.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC4. Governed queries preserve tenant predicates, PBAC, RLS, masks, limits and audit provenance, including on saved queries. Unsafe shapes fail before execution.

- [ ] A changed role, mapped target or query between checks must cause zero driver calls.
- [ ] Record actual driver arguments without logging secrets. Confirm conflicting defaults, in-memory targets, changed SQL and disappearing grants produce zero driver calls.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py -q`

## Test Specification

The driver path currently resolves credentials independently of catalog grants. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6610
- Feature: semantic-data-access-integration
- Implementation SHA: b52718b30b7b415fabf259d3117ab1f4adb4069d
- Closed at (UTC): 2026-12-19T02:25:41+00:00
- Fix commits: b52718b30b7b415fabf259d3117ab1f4adb4069d

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:86b760c393e1d139827fcd23 |
| review | Credential source and SQL comparison rewritten. TASK-6611 must use expect_authorized_sql. Execution and e2e tests on b52718b30b: 12 passed. |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 127.484s · Tokens: 721016/3350 |
