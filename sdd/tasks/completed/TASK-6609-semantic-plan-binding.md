# TASK-6609: Validate publication coverage and authorize governed plans

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6603, TASK-6605
**Assigned-to**: unassigned

## Context

Only the loaded model graph establishes the complete dependency set. Carry an explicit, immutable, request-local binding from source through the governed pipeline. The existing host-only path has no binding. Bound requests cannot clear it, supply their own connection, fall back to trusted infrastructure, or retain an unguarded result handle.

## Scope

**Ladder**: M4 Execution | R7 | Executor, verified: `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:52`. Gap N4, search `authorize_semantic_plan` | Goals 2, 4, AC4 | Authorization at dispatch and result boundaries | 130

Use the loaded schema table set as the authoritative graph and reject every extra or missing key. Keep resolved views transient. Track the first approved SQL in request-local state scoped to this execution and clear it on exception or cancellation. Never store mutable per-call data on a shared toolkit.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py` | MODIFY | Validate publication coverage and authorize governed plans |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from pydantic import BaseModel, ConfigDict
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogAccessDenied
from parrot.semantic.models import GovernedQuery
from parrot.semantic.toolkit import SemanticLayerToolkit
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:29` — SemanticDataSource.__init__ — `def __init__(self, *, name: str, toolkit: SemanticLayerToolkit, model: str, default_query: dict[str, Any] | None = None, description: str | None = None, routing_meta: dict | None = None) -> None:`
- `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:105` — SemanticDataSource.fetch — `async def fetch(self, **params: Any) -> pd.DataFrame:`
- `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:83` — SemanticDataSource._resolve_context — `def _resolve_context(self) -> tuple[PermissionContext, bool]:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:602` — CatalogView.authorize_sql — `def authorize_sql( self, sql: str, *, driver: str, dialect: str, connection_env: str | None, ) -> str:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450` — DataCatalog.resolve — `async def resolve(self, caller: CallerScope) -> CatalogView:`
- `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:293` — SemanticLayerToolkit._run_governed — `async def _run_governed(self, query: SemanticQuery, *, execute: bool) -> SemanticQueryResult | dict:`

### Does NOT Exist

N4 | `rg -n 'authorize_semantic_plan' packages -g '*.py'` | Catalog-enforced semantic dispatch (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py#SemanticDataSource.__init__",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py#SemanticDataSource.fetch",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py#SemanticDataSource._resolve_context",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#CatalogView.authorize_sql",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.resolve",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py#SemanticLayerToolkit._run_governed"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes validated requirement and publication types from TASK-6603 (config.py). Consumes resolve_semantic_binding from TASK-6605 (catalog.py).

### Key Constraints

Follow §3 M4 and AC4. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Import SemanticPublication from parrot.datacatalog.models only after its schema task lands. Keep the binding frozen, arbitrary types allowed only for the trusted catalog.

## Implementation Blueprint

### Steps (in order)

1. Implement validate_publication and the frozen internal binding. Compare all loaded schema keys, including related models, to canonical physical identities and mapped IDs. Deny missing, additional, duplicate or wrong-driver entries.
2. Resolve the live caller and fresh restricted view on each check. Validate the plan's driver, subject, revision and complete physical lineage. Return a copied plan with only the catalog-authorized SQL. Preserve limits, masks and guard keys and refuse unsafe rewrites.
3. Bind only privately before registration. Keep ordinary fetch working without a binding. A bound fetch must fail closed until the governed path accepts the binding. Exercise reload, mixed tenants and unsupported shared aggregates.

### `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'class SemanticDataSource(DataSource):' packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py)
# Attachment context: `class SemanticDataSource(DataSource):` (verified: packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:26)
# SemanticDataSource.__init__ SemanticDataSource.fetch SemanticDataSource._resolve_context — preserve unrelated members. Use the exact method sites in the contract.
# Host-only helper in dataset_source.py, verified: packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:26
def validate_publication(toolkit: SemanticLayerToolkit, publication: SemanticPublication) -> None:
    """Check exact model graph coverage. Raise ValueError for missing, extra or ambiguous physical names."""

class SemanticBinding(BaseModel):
    """Frozen internal authority. Store no credentials. Resolve the live caller on every operation."""
    catalog: DataCatalog
    catalog_ref: str
    revision: str
    connection_env: str

    async def authorize_semantic_plan(self, plan: GovernedQuery) -> GovernedQuery:
        """Check current scope, revision and physical SQL. Deny unsafe plans with CatalogAccessDenied."""
# FILL IN: Resolve the live caller and fresh restricted view on each check. Validate the plan's driver, subject, revision and complete physical lineage. Return a copied plan with only the catalog-authorized SQL. Preserve limits, masks and guard keys and refuse unsafe rewrites. [AC4]
```

**Why**: Authorize only changes needed for mandatory catalog predicates. Reject unsupported rewrites rather than weakening a mask or limit.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Authorize only changes needed for mandatory catalog predicates. Reject unsupported rewrites rather than weakening a mask or limit.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC4. Governed queries preserve tenant predicates, PBAC, RLS, masks, limits and audit provenance, including on saved queries. Unsafe shapes fail before execution.

- [ ] Authorize only changes needed for mandatory catalog predicates. Reject unsupported rewrites rather than weakening a mask or limit.
- [ ] Bind only privately before registration. Keep ordinary fetch working without a binding. A bound fetch must fail closed until the governed path accepts the binding. Exercise reload, mixed tenants and unsupported shared aggregates.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot-semantic/tests/test_dataset_source.py -q`

## Test Specification

Only the loaded model graph establishes the complete dependency set. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6609
- Feature: semantic-data-access-integration
- Implementation SHA: 5cd3bc6652b1929ce71f302fdab2a66235688c01
- Closed at (UTC): 2026-12-19T02:19:29+00:00
- Fix commits: 5cd3bc6652b1929ce71f302fdab2a66235688c01

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:0831825eac99d1e12a0619d5 |
| review | Critical defects rewritten by reviewer. TASK-6612 must build the binding with SemanticBinding.revision_of and assign source._binding; TASK-6611 must replace the fail-closed bound fetch. Contract tests run directly on 35e4bdffbd: 37 passed. |
| seat_summary | Seat: minimax · Backend: nova · Model: minimax.minimax-m2.5 · Attempts: 1 · Duration: 151.634s · Tokens: 1318108/9604 |
