# TASK-6989: Document grant rules and test scope replacement

**Feature**: FEAT-1110 — Navigator tenant selection and crew scope guarantees
**Spec**: `sdd/specs/handlers-scope-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6988
**Assigned-to**: unassigned
**Discovered-from**: `issue:bca5f67cbbfd`
**Discovered-from**: `issue:0c17fd78ba82`

## Context

Module 2 covers grant contracts. Shares scope.py with TASK-6988. This task owns only the two grant docstrings and the request scope regression.
Neither helper checks ownership. scope_grants_read never provides a write grant.

## Scope

**Ladder**: R6 · reuses `scope_grants` (verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:346`) · est. 14 LOC

- Describe both grant functions.
- Add a replacement regression.

**Out of scope** — Changes to authorization policy, migrations, public APIs and files outside the table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | Describe both grant functions |
| `packages/ai-parrot-server/tests/handlers/test_request_scope.py` | MODIFY | Add a replacement regression |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Add from dataclasses import replace in the test. Reuse RequestScope, scope_grants and scope_grants_read already imported from parrot.handlers.scope.

### Existing Signatures to Use

Both helpers take keyword-only tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope and return bool. RequestScope accepts positional user_id, tenant, groups.

### Does NOT Exist

Neither helper checks ownership. scope_grants_read never provides a write grant.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/scope.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_request_scope.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#scope_grants",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#scope_grants_read",
    "sym:packages/ai-parrot-server/tests/handlers/test_request_scope.py#test_scope_grants_read_matrix"
  ]
}
```

## Implementation Notes

Keep all behavior and signatures intact. Membership reads limit administrators to bypassing visibility for their active tenant. Use tenant visibility and empty groups to isolate membership from unrelated rules.

## Implementation Blueprint

### Steps (in order)

1. Add Google-style Args and Returns sections to both helpers because the read-only membership rule differs from single-tenant authorization.
2. Exercise tenant-only replacement beside explicit narrowing because the old tenant survives a plain dataclass copy.

### `packages/ai-parrot-server/src/parrot/handlers/scope.py` (MODIFY)

Describe both grant functions. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc 'def scope_grants(*, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool:' packages/ai-parrot-server/src/parrot/handlers/scope.py)
# Anchor: `def scope_grants(*, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool:` (verified: packages/ai-parrot-server/src/parrot/handlers/scope.py:346)
# Update both docstrings, including the one following def scope_grants_read(.
# Args: tenant (record), visibility, allowed_groups, scope (caller).
# Returns: bool. Explain the tenant gate before any privilege bypass.
# FILL IN: distinguish administrator and superuser boundaries for AC2.
```

**Why** — Keep all behavior and signatures intact. Membership reads limit administrators to bypassing visibility for their active tenant.

### `packages/ai-parrot-server/tests/handlers/test_request_scope.py` (MODIFY)

Add a replacement regression. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc 'def test_scope_grants_read_matrix() -> None:' packages/ai-parrot-server/tests/handlers/test_request_scope.py)
# Anchor: `def test_scope_grants_read_matrix() -> None:` (verified: packages/ai-parrot-server/tests/handlers/test_request_scope.py:161)
from dataclasses import replace

def test_replace_scope_memberships() -> None:
    """Distinguish a changed active tenant from narrowed read membership."""
    original = RequestScope("user", "A", frozenset())
    for active in (None, "B"):
        retained = replace(original, tenant=active)
        narrowed = replace(original, tenant=active, tenants=frozenset())
        # FILL IN: compare exact sets and both helpers for A and B per AC2.
```

**Why** — Use tenant visibility and empty groups to isolate membership from unrelated rules.

### FILL IN checklist

- [ ] Add Google-style Args and Returns sections to both helpers because the read-only membership rule differs from single-tenant authorization.
- [ ] Exercise tenant-only replacement beside explicit narrowing because the old tenant survives a plain dataclass copy.

## Acceptance Criteria

Covers: AC2

- [ ] Both grant helpers document all four keyword arguments and their Boolean returns, including the administrator boundary. Tests prove that explicit narrowing drops old read access while a tenant-only replacement preserves memberships.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_request_scope.py -q`

## Test Specification

Check that retained still grants reads of A, narrowed denies A, and neither grants a single-tenant operation on A. Only B is present on a narrowed switch and clearing leaves no members.

## Agent Instructions

Work in the FEAT-1110 worktree. Check dependencies and verify each edit site before implementing.
Limit the diff to the declared files. Run the validation command using the worktree sources.
Finalize with the tested implementation commit and record resolution evidence across all linked tasks.
Do not close issues before integration.

## Completion Note

- Task: TASK-6989
- Feature: handlers-scope-tech-debt
- Implementation SHA: ef0bd51b517ecca41194ee6d3fd907a57bd741e4
- Closed at (UTC): 2027-01-01T02:11:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 92s · Tokens: n/a |
