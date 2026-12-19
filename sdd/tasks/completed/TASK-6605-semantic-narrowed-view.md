# TASK-6605: Resolve the full graph against a narrowed catalog view

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6603, TASK-6604
**Assigned-to**: unassigned

## Context

Authorization must cover all mapped tables even for a query that touches one. Share the existing tenant, grant, shadow and clearance algorithm. Add an uncached read mode for semantic checks that bypasses shared row and guard caches, including in-flight cache joins. Keep ordinary resolution unchanged. Omit publications in ordinary datasource conversion before looking up credentials. A trusted host validates the full graph against the publication before saving it, and repeats validation at every binding to cover imports or stale records.

## Scope

**Ladder**: M2 Catalog | R7 | resolve, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450`. Gap N2, search `resolve_semantic_binding` | Goal 2, AC2 | Fresh narrow view and dependency validation | 115

Match one visible exposed_name to catalog_ref. Return the publication plus a restricted view whose entries contain only mapped tables. Preserve the full opaque shared key sets. Deny missing or conflicting permission contexts before evaluating table grants.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | Resolve the full graph against a narrowed catalog view |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.models import CatalogAccessDenied, ResolvedEntry
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:281` — DataCatalog — `class DataCatalog:`
- `packages/ai-parrot/src/parrot/datacatalog/models.py:131` — ResolvedEntry — `class ResolvedEntry(BaseModel):`

### Does NOT Exist

N2 | `rg -n 'resolve_semantic_binding' packages -g '*.py'` | Full visible dependency intersection (baseline before dependency changes). Verify prerequisite outputs before using new names.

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
    "sym:packages/ai-parrot/src/parrot/datacatalog/models.py#ResolvedEntry"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes validated requirement and publication types from TASK-6603 (config.py). Consumes fresh resolution branch from TASK-6604 (catalog.py).

### Key Constraints

Follow §3 M2 and AC2. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Implement the new resolver on DataCatalog using the fresh branch. Require authenticated matching permission and tenant context, one visible publication and one row per mapped stable ID.
2. Preserve hidden guard sets while narrowing the view. Reject ambiguous identities, conflicting pins, mismatched connections or drivers, unsupported filters, column restrictions and non-table dependencies.
3. Remove an unused join grant, inject a curated slug and try a second tenant. Each denial raises CatalogAccessDenied without exposing hidden names.

### `packages/ai-parrot/src/parrot/datacatalog/catalog.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def resolve(self, caller: CallerScope) -> CatalogView:' packages/ai-parrot/src/parrot/datacatalog/catalog.py)
# Attachment context: `    async def resolve(self, caller: CallerScope) -> CatalogView:` (verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:450)
# DataCatalog — preserve unrelated members. Use the exact method sites in the contract.
# DataCatalog, verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:450
async def resolve_semantic_binding(self, caller: CallerScope, catalog_ref: str) -> tuple[ResolvedEntry, CatalogView]:
    """Return one publication and only its mapped tables. Raise CatalogAccessDenied on incomplete or ambiguous scope."""
# FILL IN: Preserve hidden guard sets while narrowing the view. Reject ambiguous identities, conflicting pins, mismatched connections or drivers, unsupported filters, column restrictions and non-table dependencies. [AC2]
```

**Why**: A model whose unused dependency is hidden cannot be selected.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] A model whose unused dependency is hidden cannot be selected.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC2. A publication and all mapped physical tables must be visible to the same caller and match the actual graph, driver and target. Missing or conflicting grants yield zero driver calls.

- [ ] A model whose unused dependency is hidden cannot be selected.
- [ ] Remove an unused join grant, inject a curated slug and try a second tenant. Each denial raises CatalogAccessDenied without exposing hidden names.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

Authorization must cover all mapped tables even for a query that touches one. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6605
- Feature: semantic-data-access-integration
- Implementation SHA: 5ce7b4f45cb6f05a8e8aadc3c55c77a5cb17154c
- Closed at (UTC): 2026-12-19T02:04:40+00:00
- Fix commits: 5ce7b4f45cb6f05a8e8aadc3c55c77a5cb17154c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:3fe59d69c31332270dbb2be2 |
| review | Added ambiguity, repeated-id and caller/context denials. |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 229.57s · Tokens: 4065332/10950 |
