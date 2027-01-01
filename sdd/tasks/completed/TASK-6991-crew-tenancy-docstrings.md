# TASK-6991: Clarify crew resolver precedence and denials

**Feature**: FEAT-1110 — Navigator tenant selection and crew scope guarantees
**Spec**: `sdd/specs/handlers-scope-tech-debt.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:77f74e49f031`

## Context

Module 4 covers crew tenant precedence. Owns only crew/_tenancy.py documentation. The handler tests already have the resolver implementation.
No legacy fallback occurs after an installed resolver returns an empty tenant, even in non-SaaS mode.

## Scope

**Ladder**: R6 · reuses `resolve_session_tenant` (verified: `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:44`) · est. 10 LOC

- Correct the module and function documentation.

**Out of scope** — Changes to authorization policy, migrations, public APIs and files outside the table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py` | MODIFY | Correct the module and function documentation |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. The module uses aiohttp.web and get_scope_resolver and has_installed_resolver from parrot.handlers.scope.

### Existing Signatures to Use

async def resolve_session_tenant(request: web.Request, *, declared: str | None = None) -> str delegates to _resolver_tenant or _session_tenant.

### Does NOT Exist

No legacy fallback occurs after an installed resolver returns an empty tenant, even in non-SaaS mode.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py#resolve_session_tenant",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py#_resolver_tenant",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py#_session_tenant"
  ]
}
```

## Implementation Notes

Keep this widely used helper executable-identical. Client declarations are only checked for conflicts.

## Implementation Blueprint

### Steps (in order)

1. Update the module description to put installed host resolution first because it bypasses session heuristics.
2. Align the function summary and Raises section with both paths so operators can distinguish 400, 403 and 503.

### `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py` (MODIFY)

Correct the module and function documentation. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc '"""Session-derived tenant resolver for the crew handler surface (FEAT-446).' packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py)
# Anchor: `"""Session-derived tenant resolver for the crew handler surface (FEAT-446).` (verified: packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:1)
# Replace the module summary and the summary at resolve_session_tenant.
# FILL IN: describe resolver priority and missing-tenant denial for AC6.
# Preserve the legacy tenant_id, programs[0], SaaS and global rules.
# Document propagation of HTTP errors and 503 for unexpected resolver failures.
```

**Why** — Keep this widely used helper executable-identical. Client declarations are only checked for conflicts.

### FILL IN checklist

- [ ] Update the module description to put installed host resolution first because it bypasses session heuristics.
- [ ] Align the function summary and Raises section with both paths so operators can distinguish 400, 403 and 503.

## Acceptance Criteria

Covers: AC6

- [ ] The crew tenancy module and resolve_session_tenant describe installed resolver precedence, fail-closed behavior and the legacy fallback accurately. Their runtime behavior stays unchanged.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_crew_tenancy.py -q`

## Test Specification

Run the legacy and installed resolver tests. Review the diff for docstring-only edits, including the 403 rule with SaaS disabled.

## Agent Instructions

Work in the FEAT-1110 worktree. Check dependencies and verify each edit site before implementing.
Limit the diff to the declared files. Run the validation command using the worktree sources.
Finalize with the tested implementation commit and record resolution evidence across all linked tasks.
Do not close issues before integration.

## Completion Note

- Task: TASK-6991
- Feature: handlers-scope-tech-debt
- Implementation SHA: a345ada7d4297492162982e0db1959175dbf1844
- Closed at (UTC): 2027-01-01T02:02:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 42s · Tokens: 78042 |
