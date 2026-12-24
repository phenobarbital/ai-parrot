# TASK-6764: Documentation — wiki/tools/data-catalog.md

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6754, TASK-6755, TASK-6756, TASK-6757, TASK-6758, TASK-6759, TASK-6760, TASK-6761, TASK-6762, TASK-6763
**Assigned-to**: unassigned

## Context

Update the existing operator guide following sdd/templates/techwiki-page.md.

## Scope

Document the schema and upgrade from TASK-6754, default from TASK-6755, grants from TASK-6756, persistence from TASK-6757, HTTP from TASK-6758/TASK-6759, reads from TASK-6760/TASK-6761/TASK-6762 and tested examples from TASK-6763.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/data-catalog.md` | MODIFY | ### Add QuerySource slugs to an agent catalog |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing module imports. No new import is required by this blueprint.

### Existing Signatures to Use

- `wiki/tools/data-catalog.md:20` — `## Public API`
- `sdd/templates/techwiki-page.md:8` — `## Purpose`

### Facts verified during orchestration (read the merged code before writing)

- Endpoint, models, status codes: `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py`. A grant needs
  a named policy match (default-allow grants nothing); tenant-store sources are authorized as
  `source:query_slug:<tenant>:<slug>`, public ones as `...:public:<slug>`. One eligible shared entry is reused,
  two give 409 `ambiguous_entry`. Every outcome is audit-logged.
- Policies shipped: `policies/agent_catalog.yaml`. A deployment that loads `policies/*.yaml` picks it up, so the
  owner must verify the live agent, category, tenant, program and editor group first (spec section 8, open).
- Migration `002_agent_query_slugs.sql` has not been run against PostgreSQL; say to run its `.check.sql`.
- Tests and examples: `packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py`.

### Does NOT Exist

operator procedure for the agent-scoped PATCH is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/tools/data-catalog.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Document the authenticated endpoint, accepted SDK payload, namespace retry after 409, response partitions and opaque errors. Include the default category, INTERNAL floor and target-specific policy setup.
2. Explain migration ordering, per-worker visibility, fresh reader enforcement, source revocation and isolation. Include the deployment owner’s verification of live Verizon agent configuration before enabling narrowly scoped grants.
3. Keep existing frontmatter, public API reference links and base-catalog guidance. Base examples on the integration fixtures and distinguish session-only chat PATCH and persistent catalog writes.

### `wiki/tools/data-catalog.md` (MODIFY)

Anchor (1 occurrence): `## Usage Examples`.

```text
### Add QuerySource slugs to an agent catalog
Prerequisites and explicit editor grants
PATCH examples, ordered outcomes and namespace disambiguation
Reader confinement, revocation and worker visibility
Deployment verification and additive migration
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] The operator guide shows a working request and retry, lists required scoped permissions and rollout checks, and passes the spec-scoped techwiki check.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/agenttalk-catalog-query-slugs.spec.md --root .`

## Test Specification

Update the existing operator guide following sdd/templates/techwiki-page.md. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6764
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: 69673f1fc1e237c2becc7705c690d670d4aa0c05
- Closed at (UTC): 2026-12-23T01:57:46+00:00
- Fix commits: 2d29e871e706f09c59fc46001192386285ac9154

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 166s · Tokens: 127578 |
