# TASK-6762: Bind the effective catalog to each session reader

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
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

### Facts verified during orchestration (from merged tasks)

- **Canonical agent id** is the route agent id (the name passed to `get_bot`), not `agent.name`;
  `AgentCatalogHandler` stores associations under it.
- **Source check**: `from parrot.handlers.agent_catalog import bind_source_evaluator, source_allowed`. Bind the
  evaluator (`app.get("abac")` then `_evaluator` or `evaluator`) with the context manager around every check,
  including checks that run later from the dataset manager. `source_allowed(caller, origin, slug, agent_id=...,
  attach=False)` raises unless the caller is narrowed to exactly one tenant (pass a `CallerScope` with
  `active_tenant` set and only that membership effective), and `origin` is `"public"` when
  `entry.source_tenant is None`, else the store id `entry.source_tenant`.
- **Confinement belongs to `can_read`** (TASK-6760): `DataCatalog.resolve_for_agent` cannot see the stored query
  definition. Load it fresh (`agent_catalog._load_source(slug, "public"|"tenant", tenant)` returns
  `(record, failed)`; failed or missing denies). For a private association
  (`metadata["catalog_association"]["reference"] == "private"`) require `record.program_slug == tenant`. For a
  shared entry require `entry.tenant in (None, record.program_slug)`, and when the entry has a `tenant_key` or a
  global template covers the slug require `record.is_multiquery or applies_filters(record)`
  (`parrot.datacatalog.confine`).
- **Guarded entries (TASK-6761)**: `DatasetManager.bind_associated_dataset(name, binding, checker)` needs a
  registered *protected* entry. `get_dataset_entry(name)` returns `None` for guarded entries, so name-occupancy
  checks in `user_objects.py` (`restore_query_slugs` and the query-slug add loop) must also treat a registered
  associated name as taken (check `name in dataset_manager._datasets`), never overwrite it.
- Associated slugs must not enter the trusted snapshot slugs (`_trusted_catalog_slugs`).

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


- Task: TASK-6762
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: b308db618864230345c88e2cd0db9a23f75052bd
- Closed at (UTC): 2026-12-23T01:30:06+00:00
- Fix commits: 8c36a150d6bee1a170f0c21da3c2690fdf3397c4

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 456s · Tokens: n/a |
