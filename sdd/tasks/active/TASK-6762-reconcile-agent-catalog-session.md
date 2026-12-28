# TASK-6762: Bind the effective catalog to each session reader

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6758, TASK-6760, TASK-6761
**Assigned-to**: unassigned

## Context

Build each catalog session from the canonical agent, fresh caller scope and current read decisions.

## Scope

**Ladder**: M3: Effective reader view · R7 · `DataCatalog.resolve`, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451`. Does NOT Exist: association-aware materialization (query: `rg -n 'AgentCatalog' packages`). · AC2, AC5–6 · Scoped resolution, protected session replay and use-time checks · ~155

Consumes TASK-6758 source_allowed, TASK-6760 resolve_for_agent and TASK-6761 guarded-frame access.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | view = await catalog.resolve_for_agent(caller, canonical_agent_id, can_read) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Reuse CallerScope, CatalogView and DataCatalog from the existing imports. Bind source_allowed from TASK-6758.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:700` — `async def _configure_catalog_dataset_manager(`
- `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:743` — `view = await catalog.resolve(caller)`
- `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:955` — `elif descriptor.kind == "query_slug":`

### Does NOT Exist

association-aware reconciliation in the existing catalog session path is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/user_objects.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler._configure_catalog_dataset_manager",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler._trusted_catalog_slugs",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler._sync_catalog_datasources"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Resolve caller and canonical registry agent ID, bind strict source_allowed with attach=False and invoke resolve_for_agent for the active tenant. Never infer the destination from the editor or another tenant membership.
2. Convert the view through datasources(), preserving forced predicates and catalog_source_tenant. On replay bind the associated-entry check from TASK-6761 to session-owned entries and exclude associated sources from trusted snapshot slugs.
3. Evict stale associations and frames before returning a reused session manager, including on changed filters, revoked permissions or evaluation failure. Keep the original noncatalog and chat-profile paths intact.

### `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` (MODIFY)

Anchor (1 occurrence): `view = await catalog.resolve(caller)`.

```text
view = await catalog.resolve_for_agent(caller, canonical_agent_id, can_read)
Convert via view.datasources(), bind the current reader to each protected entry and reconcile stale frames before returning the manager.
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] Two active tenants or two users with distinct grants obtain independently scoped managers.
- [ ] A reused session drops revoked or reclassified associations and stale frames before exposure.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py::test_session_catalog_independent_callers_and_active_tenant_narrowing`

## Test Specification

Build each catalog session from the canonical agent, fresh caller scope and current read decisions. Verify the behavior at the entry points and boundaries named above.

## Completion Note

Record the changed files, validation outcome and any deviations when completing this task.
