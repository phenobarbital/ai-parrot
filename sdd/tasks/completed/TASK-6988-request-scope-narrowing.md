# TASK-6988: Document explicit membership narrowing on RequestScope

**Feature**: FEAT-1110 — Navigator tenant selection and crew scope guarantees
**Spec**: `sdd/specs/handlers-scope-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0c17fd78ba82`

## Context

Module 1 covers scope replacement. Only the RequestScope docstring changes. The other scope.py writers follow this edit.
No reset of tenants on a tenant-only replacement and no separate narrowing method.

## Scope

**Ladder**: R6 · reuses `RequestScope` (verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:51`) · est. 5 LOC

- Edit the class documentation only.

**Out of scope** — Changes to authorization policy, migrations, public APIs and files outside the table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | Edit the class documentation only |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No imports to add. The example uses dataclasses.replace from the standard library.

### Existing Signatures to Use

Frozen RequestScope(user_id, tenant, groups, ..., tenants=frozenset()) normalizes memberships in __post_init__ at scope.py:78. A nonempty active tenant is added.

### Does NOT Exist

No reset of tenants on a tenant-only replacement and no separate narrowing method.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/scope.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope"
  ]
}
```

## Implementation Notes

The original active tenant can still be a legitimate membership. Preserve normalization and all field defaults.

## Implementation Blueprint

### Steps (in order)

1. Explain why replacing only tenant carries the populated set forward so callers can distinguish activation from narrowing.
2. Give both switch and clear examples because tenant=None alone still allows membership reads.

### `packages/ai-parrot-server/src/parrot/handlers/scope.py` (MODIFY)

Edit the class documentation only. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc 'class RequestScope:' packages/ai-parrot-server/src/parrot/handlers/scope.py)
# Anchor: `class RequestScope:` (verified: packages/ai-parrot-server/src/parrot/handlers/scope.py:51)
# Within the class docstring before Attributes, explain both examples.
# replace(scope, tenant="B", tenants=frozenset())  -> only B
# replace(scope, tenant=None, tenants=frozenset()) -> no memberships
```

**Why** — The original active tenant can still be a legitimate membership. Preserve normalization and all field defaults.

### FILL IN checklist

- [ ] Explain why replacing only tenant carries the populated set forward so callers can distinguish activation from narrowing.
- [ ] Give both switch and clear examples because tenant=None alone still allows membership reads.

## Acceptance Criteria

Covers: AC1

- [ ] RequestScope explains that dataclasses.replace retains memberships and shows how to narrow them explicitly on switch and clear. The dataclass and normalization behavior stay intact.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_request_scope.py -q`

## Test Specification

Run the request scope matrix and compare the examples with the membership normalization rules. No executable lines change.

## Agent Instructions

Work in the FEAT-1110 worktree. Check dependencies and verify each edit site before implementing.
Limit the diff to the declared files. Run the validation command using the worktree sources.
Finalize with the tested implementation commit and record resolution evidence across all linked tasks.
Do not close issues before integration.

## Completion Note

- Task: TASK-6988
- Feature: handlers-scope-tech-debt
- Implementation SHA: 7d62de231d90766094b04ec7773542a3c4abc872
- Closed at (UTC): 2027-01-01T02:02:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 97s · Tokens: n/a |
