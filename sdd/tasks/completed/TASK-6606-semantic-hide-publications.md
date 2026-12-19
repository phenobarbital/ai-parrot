# TASK-6606: Exclude publications from generic datasource replay

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6605
**Assigned-to**: unassigned

## Context

Listing a publication must not register an undeclared dataset. Share the existing tenant, grant, shadow and clearance algorithm. Add an uncached read mode for semantic checks that bypasses shared row and guard caches, including in-flight cache joins. Keep ordinary resolution unchanged. Omit publications in ordinary datasource conversion before looking up credentials. A trusted host validates the full graph against the publication before saving it, and repeats validation at every binding to cover imports or stale records.

## Scope

**Ladder**: M2 Catalog | R7 | resolve, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450`. Gap N2, search `resolve_semantic_binding` | Goal 2, AC2 | Fresh narrow view and dependency validation | 115

Branch on payload.kind at the top of the existing entry loop, before resolving environment names. Leave the input view and all ordinary descriptor fields unmodified.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | Exclude publications from generic datasource replay |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.models import CatalogEntry, ResolvedEntry
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:651` — CatalogView.datasources — `def datasources(self) -> list[BaseModel]:`
- `packages/ai-parrot/src/parrot/datacatalog/models.py:73` — CatalogEntry — `class CatalogEntry(BaseModel):`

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
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#CatalogView.datasources",
    "sym:packages/ai-parrot/src/parrot/datacatalog/models.py#CatalogEntry"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes resolve_semantic_binding from TASK-6605 (catalog.py).

### Key Constraints

Follow §3 M2 and AC6. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. In CatalogView.datasources skip semantic_model before payload copying, environment lookup or building provenance. Retain the publication in the view for explicit binding.
2. Preserve current physical descriptor ordering and tenant and slug guards. Never treat a missing semantic package as a reason to skip a physical entry.
3. Mix a publication and a curated query. Only the original slug is replayed with its forced filters.

### `packages/ai-parrot/src/parrot/datacatalog/catalog.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def resolve(self, caller: CallerScope) -> CatalogView:' packages/ai-parrot/src/parrot/datacatalog/catalog.py)
# Attachment context: `    async def resolve(self, caller: CallerScope) -> CatalogView:` (verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:450)
# CatalogView.datasources — preserve unrelated members. Use the exact method sites in the contract.
def datasources(self) -> list[BaseModel]:
    """Listing a publication must not register an undeclared dataset."""
# FILL IN: Preserve current physical descriptor ordering and tenant and slug guards. Never treat a missing semantic package as a reason to skip a physical entry. [AC6]
```

**Why**: Neither environment lookups nor copied metadata can reveal excluded publications.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Neither environment lookups nor copied metadata can reveal excluded publications.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC6. Existing programmatic sources and curated slugs retain their contracts. Slugs cannot satisfy model dependencies. Core imports work without the satellite.

- [ ] Neither environment lookups nor copied metadata can reveal excluded publications.
- [ ] Mix a publication and a curated query. Only the original slug is replayed with its forced filters.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

Listing a publication must not register an undeclared dataset. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6606
- Feature: semantic-data-access-integration
- Implementation SHA: e1c3358dd865107f3d417cebac2d9d425d06aa4e
- Closed at (UTC): 2026-12-19T02:25:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | No corrections. |
| seat_summary | Seats: mistral (mistral.devstral-2-123b, held: undeclared scratch file, salvaged) then glm (nova, zai.glm-4.7-flash) · Attempts: 2 · Duration: 238.77s · Tokens: 1229308/4929 |
