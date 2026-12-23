# TASK-6754: Version the private association table and migration inventory

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Create the additive relation and a read-only structural check. Keep the existing ledger target identity for databases already stamped at 001.

## Scope

**Ladder**: M2: Association persistence · R7 · `PgCatalogStore._connection`, verified: `packages/ai-parrot/src/parrot/datacatalog/pg.py:331`. Does NOT Exist: private relation (query: `rg -n 'agent_catalog_query_slugs' packages`). · AC1, AC4–6 · Migration/check, batch write and scoped read · ~135

Exclusive migration-set DDL and upgrade verification against a stamped PostgreSQL database.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` | MODIFY | Keep data_catalog_set() -> MigrationSet returning the historical identity. Explain that 002 introduces an agent-private relation in the same versioned resource directory. |
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.sql` | CREATE | CREATE TABLE navigator.agent_catalog_query_slugs |
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.check.sql` | CREATE | Read pg_catalog for the relation and its attributes, constraints, index columns and foreign-key delete action. Follow 001_baseline.check.sql result shape. Return success only when every required invariant holds. |
| `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` | MODIFY | assert [item.filename for item in migrations] == ["001_baseline.sql", "002_agent_query_slugs.sql"] |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Reuse MigrationSet from parrot.migrations.models in providers.py.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/server/migrations/providers.py:36` — `def data_catalog_set() -> MigrationSet:`
- `packages/ai-parrot/src/parrot/migrations/runner.py:161` — `if _recorded_identity(row.get("target_identity")) != identities[migration_set]:`
- `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql:3` — `CREATE TABLE IF NOT EXISTS navigator.data_catalog (`
- `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.check.sql:1` — `-- FEAT-988 postcondition: data catalog rows, tenant/global uniqueness, confidentiality bounds, defaults, and indexes.`
- `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py:23` — `async def test_migration_set_baseline() -> None:`

### Does NOT Exist

the 002 agent association migration pair is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/server/migrations/providers.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.sql",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.check.sql",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/server/migrations/providers.py#data_catalog_set",
    "sym:packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py#test_migration_set_baseline"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Register the additive resources under the existing data_catalog set. Keep its name, resource directory, tables tuple and historical checksum unchanged; update the provider docstring to explain the stable identity.
2. Declare non-null tenant, agent_id, origin_kind, origin_store, slug and dataset_name. Enforce the composite source primary key and separate destination/name uniqueness. Generate association UUID and timestamp, persist actor, and enforce exactly one shared UUID reference (ON DELETE CASCADE) or private JSONB descriptor.
3. Check relation, column types/nullability, keys, reference action and exclusive payload constraint through pg_catalog. A malformed existing relation fails verification.
4. Replace the one-migration count with the exact ordered filenames. Verify both pairs load with checksums, retaining all 001 assertions. Exercise upgrade from a stamped 001 in the integration suite.

### `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` (MODIFY)

Anchor (1 occurrence): `def data_catalog_set() -> MigrationSet:`.

```text
Keep data_catalog_set() -> MigrationSet returning the historical identity. Explain that 002 introduces an agent-private relation in the same versioned resource directory.
```

### `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.sql` (CREATE)

Create the file at the declared path.

```text
Design the versioned CREATE TABLE body with these constraints:
  primary key (tenant, agent_id, origin_kind, origin_store, slug)
  unique (tenant, agent_id, dataset_name)
  unique association_id UUID, created_at timestamptz, actor text
  shared_entry_id UUID references navigator.data_catalog(entry_id) on delete cascade
  private_descriptor JSONB
  check exactly one descriptor representation is populated
```

### `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.check.sql` (CREATE)

Create the file at the declared path.

```text
Read pg_catalog for the relation and its attributes, constraints, index columns and foreign-key delete action. Follow 001_baseline.check.sql result shape. Return success only when every required invariant holds.
```

### `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` (MODIFY)

Anchor (1 occurrence): `assert len(migrations) == 1`.

```text
assert [item.filename for item in migrations] == ["001_baseline.sql", "002_agent_query_slugs.sql"]
Retain migration = migrations[0] and all baseline assertions. Verify the second migration’s packaged check/body and their checksums.
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] Both SQL resources load in sequence after 001.
- [ ] Checksums and the ledger identity of 001 remain stable.
- [ ] An incorrectly shaped 002 table fails the read-only postcondition.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py::test_migration_set_baseline`

## Test Specification

Create the additive relation and a read-only structural check. Keep the existing ledger target identity for databases already stamped at 001. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6754
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: cf55b393244de78f72a549d021d5e5bd482b99fe
- Closed at (UTC): 2026-12-23T00:40:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 175s · Tokens: 108556 total |
