# TASK-6760: Resolve authorized sources for one agent and active tenant

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6757
**Assigned-to**: unassigned

## Context

Add DataCatalog.resolve_for_agent while keeping the ordinary resolve API compatible.

## Scope

**Ladder**: M3: Effective reader view · R7 · `DataCatalog.resolve`, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451`. Does NOT Exist: association-aware materialization (query: `rg -n 'AgentCatalog' packages`). · AC2, AC5–6 · Scoped resolution, protected session replay and use-time checks · ~155

TASK-6757 supplies list_query_slugs and live reference provenance.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | from collections.abc import Awaitable, Callable |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Callable and Awaitable come from collections.abc. CallerScope and CatalogEntry already exist in the module namespace.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451` — `async def resolve(self, caller: CallerScope) -> CatalogView:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:483` — `async def _select_view(`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:778` — `def datasources(self) -> list[BaseModel]:`

### Does NOT Exist

DataCatalog.resolve_for_agent is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/catalog.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog._select_view",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#CatalogView.datasources"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Resolve base entitlements first. On supported stores read private associations scoped to canonical agent and active member tenant. Require current source check, classification, grant, active status, program ownership and confinement before merging.
2. Apply the identity-specific name allowance only to its authorized association. Preserve source/execution tenant and template keys when converting through CatalogView.datasources. Deduplicate identical shared references and suppress collisions safely.
3. Keep private sources outside shared cache keys, global guard lookup and snapshot inventory. On a legacy store return the base view. On policy or storage failure prevent reuse of previously authorized association data.

### `packages/ai-parrot/src/parrot/datacatalog/catalog.py` (MODIFY)

Anchor (1 occurrence): `async def resolve(self, caller: CallerScope) -> CatalogView:`.

```text
from collections.abc import Awaitable, Callable

async def resolve_for_agent(self, caller: CallerScope, agent_id: str, can_read: Callable[[CatalogEntry], Awaitable[bool]]) -> CatalogView:
    """Resolve base plus currently permitted scoped sources for the active tenant."""
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] An association can extend names only for its own identity.
- [ ] Changed clearance, source policy or confinement is effective on the next access.
- [ ] Private sources do not appear in another agent’s base view or guard inventory.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_catalog.py`

## Test Specification

Add DataCatalog.resolve_for_agent while keeping the ordinary resolve API compatible. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6760
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: 759fa98486bd1a88c2e76483d4e3741ec5b5ca11
- Closed at (UTC): 2026-12-23T01:03:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 126s · Tokens: 153835 total |
