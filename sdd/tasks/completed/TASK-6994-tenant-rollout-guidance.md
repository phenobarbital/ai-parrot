# TASK-6994: Documentation — wiki/server/handlers-and-manager.md

**Feature**: FEAT-1110 — Navigator tenant selection and crew scope guarantees
**Spec**: `sdd/specs/handlers-scope-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0c17fd78ba82`
**Discovered-from**: `issue:c579c02ee342`
**Discovered-from**: `issue:d0fa9e58c936`

## Context

Module 7 covers host rollout. Edits the existing wiki page for already shipped installation, replacement and partition behavior. No new API dependency.
There is no automatic hook on late assignment, built-in partition migration command or cross-partition lookup.

## Scope

**Ladder**: R6 · reuses `Tenant and session handling` (verified: `wiki/server/handlers-and-manager.md:166`) · est. 32 LOC

- Expand the existing section in place.

**Out of scope** — Changes to authorization policy, migrations, public APIs and files outside the table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/handlers-and-manager.md` | MODIFY | Expand the existing section in place |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Documentation only. The snippets use dataclasses.replace and parrot.handlers.scope.NAVIGATOR_ACTIVE_PROGRAM_SELECTOR already exported in scope.py.

### Existing Signatures to Use

app.py:303–304 invokes install_navigator_tenant_resolver(self.app) after auth.setup. The selector takes (user_id: str, session_id: str) and asynchronously returns str | None. The installer preserves both current and legacy resolvers. RequestScope.__post_init__ merges a nonempty tenant.

### Does NOT Exist

There is no automatic hook on late assignment, built-in partition migration command or cross-partition lookup.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/server/handlers-and-manager.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Complete these paragraphs with AC9 and AC10. Preserve the page frontmatter and navigation because the existing page is already indexed.

## Implementation Blueprint

### Steps (in order)

1. Expand the existing tenant section using the techwiki template conventions so deployment guidance stays discoverable.
2. Show switch and clear examples and describe host setup before auth because membership persistence and one-time installation are easy to miss.
3. Document inventory, verified ownership mapping and rollback before enabling either resolver key because existing records remain under their original partition.

### `wiki/server/handlers-and-manager.md` (MODIFY)

Expand the existing section in place. Match the verified anchor again after any earlier edits.

```markdown
# occurrences: 1 (verified: grep -Fxc '### Tenant and session handling' wiki/server/handlers-and-manager.md)
# Anchor: `### Tenant and session handling` (verified: wiki/server/handlers-and-manager.md:166)
#### Narrowing a request scope
Changing only the active tenant preserves read memberships. Pass an explicit
empty membership set when switching to a single tenant or clearing access.

#### Installing the Navigator selector
Register the server-side selector before authentication setup in Main.configure.
The installer runs immediately after auth.setup.

#### Checking existing crew data
Inventory crews, jobs and execution history by their original tenant before rollout.
```

**Why** — Complete these paragraphs with AC9 and AC10. Preserve the page frontmatter and navigation because the existing page is already indexed.

### FILL IN checklist

- [ ] Expand the existing tenant section using the techwiki template conventions so deployment guidance stays discoverable.
- [ ] Show switch and clear examples and describe host setup before auth because membership persistence and one-time installation are easy to miss.
- [ ] Document inventory, verified ownership mapping and rollback before enabling either resolver key because existing records remain under their original partition.

## Acceptance Criteria

Covers: AC9, AC10

- [ ] The handler wiki shows explicit membership narrowing and the selector installation order in Main.configure, explains late configuration, resolver priority and arranging a restricted authoring gate.
- [ ] The wiki explains the visibility change for crews, jobs and execution history on both resolver keys and gives operators a safe inventory, mapping, verification and rollback procedure without automatic migration or cross-tenant fallback.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/handlers-scope-tech-debt.spec.md --root .`

## Test Specification

Run the techwiki check. Read the resulting section against app.py and the two resolver paths. Include both resolver keys, tenant_id, programs[0], global, no implicit moves, ownership review, backup, isolation verification and rollback. Explain that late assignment needs an explicit pre-freeze installation or corrected startup and that restricted authoring requires a custom resolver.

## Agent Instructions

Work in the FEAT-1110 worktree. Check dependencies and verify each edit site before implementing.
Limit the diff to the declared files. Run the validation command using the worktree sources.
Finalize with the tested implementation commit and record resolution evidence across all linked tasks.
Do not close issues before integration.

## Completion Note

- Task: TASK-6994
- Feature: handlers-scope-tech-debt
- Implementation SHA: 75d9824079364dbb5bc13d959e72081cfb4b6151
- Closed at (UTC): 2027-01-01T02:11:35+00:00
- Fix commits: e36ce8590de7e3234fe70530c0d4a2e03f1e5806

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 118s · Tokens: 103008 |
