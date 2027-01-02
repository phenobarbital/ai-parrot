# TASK-6757: Persist and resolve atomic association batches

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6754
**Assigned-to**: unassigned

## Context

Extend PgCatalogStore with the two batch operations from the specification.

## Scope

**Ladder**: M2: Association persistence · R7 · `PgCatalogStore._connection`, verified: `packages/ai-parrot/src/parrot/datacatalog/pg.py:331`. Does NOT Exist: private relation (query: `rg -n 'agent_catalog_query_slugs' packages`). · AC1, AC4–6 · Migration/check, batch write and scoped read · ~135

TASK-6754 supplies the composite source key, name constraint and reference lifecycle.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/pg.py` | MODIFY | async def attach_query_slugs(self, tenant: str, agent_id: str, actor: str, entries: list[CatalogEntry]) -> tuple[list[str], list[str]]: |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Reuse CatalogEntry and CatalogVersionConflict from the current module imports.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/datacatalog/pg.py:331` — `async def _connection(self):`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:401` — `async def get(self, entry_id: str) -> CatalogEntry | None:`

### Does NOT Exist

PgCatalogStore.attach_query_slugs and list_query_slugs is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/pg.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore._connection",
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. On the store’s existing asynchronous connection, lock the destination within the transaction. Recheck shared references, versions and base name occupancy within a consistent snapshot. Preserve first-input order independently of lock order.
2. Use bound values and both unique keys. Classify exact duplicates as existing only after identity verification, and roll back the entire batch on a different-source collision. Bound serialization retries and distinguish a conflict from storage failure.
3. Read associations only for the exact tenant/agent. Resolve shared entries against their live rows. Validate private descriptors, attach stable provenance and preserve the source tenant. Suppress stale, renamed or colliding references. Never insert into the shared catalog.

### `packages/ai-parrot/src/parrot/datacatalog/pg.py` (MODIFY)

Anchor (1 occurrence): `async def get(self, entry_id: str) -> CatalogEntry | None:`.

```text
async def attach_query_slugs(self, tenant: str, agent_id: str, actor: str, entries: list[CatalogEntry]) -> tuple[list[str], list[str]]:
    """Commit validated entries atomically and return added and existing slugs in input order."""
async def list_query_slugs(self, tenant: str, agent_id: str) -> list[CatalogEntry]:
    """Resolve private descriptors and live shared references for one destination."""
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] On two connections competing for the same key, exactly one insert commits.
- [ ] A name conflict or failure mid-batch rolls back every new row.
- [ ] Reopening the store resolves the persisted origin and live descriptor.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py::test_datacatalog_handler_crud`

## Test Specification

Extend PgCatalogStore with the two batch operations from the specification. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6757
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: cb8c5dc6e9bafbedb3a8c6ab50c9796b2293a534
- Closed at (UTC): 2026-12-23T00:52:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | PostgreSQL persistence, competition and rollback :: command=pytest packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py :: prerequisite=ephemeral PostgreSQL |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 187s · Tokens: 144409 total |

Host verification (/sdd-done, 2026-12-23): the deferred PostgreSQL check ran on the host at dd1e6b6c92 against the local dev database (PARROT_TEST_PG_DSN = querysource default_dsn), after applying data_catalog/002_agent_query_slugs.sql. test_agent_catalog_query_slugs.py: 3 passed, 0 skipped.
