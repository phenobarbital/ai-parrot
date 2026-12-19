# TASK-6603: Separate agent requirements and catalog publications

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

A local alias can request data but cannot confer trust. Keep the physical datasource union unchanged. Extend only the top-level manager datasource list with the requirement and only the catalog payload union with the publication. Preserve the existing import order around the catalog grant. Neither semantic shape belongs in contexts. Reject extras, empty or duplicate names, invalid identifiers, nested publications, inline secrets, source tenant, tenant key and connection overrides on publications. Retain the catalog secret scan. Reuse the catalog name grammar for aliases and references. Reject empty dependency maps and duplicate physical identities after driver normalization.

## Scope

**Ladder**: M1 Declarations | R7 | DatasourceSpec, verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118`. Gap N1, search `SemanticRequirement` | Goal 1, AC1 | Two separate typed inputs | 55

Use ConfigDict(extra="forbid") on both new models. Keep DatasourceSpec physical-only and retain its discriminator. Apply the semantic requirement alternative at DatasetManagerConfig.datasources and the publication alternative at CatalogEntry.payload. Avoid runtime semantic imports.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | MODIFY | Add the strict request model beside the existing physical union. Extend only the top-level manager list so contexts and the physical replay adapter stay closed. |
| `packages/ai-parrot/src/parrot/datacatalog/models.py` | MODIFY | Add the publication beside CatalogEntry and widen only its payload. Keep the existing delayed import, secret scan and name validation to preserve import order and protect stored records. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:137` — DatasetManagerConfig — `class DatasetManagerConfig(BaseModel):`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:153` — DatasetManagerConfig._validate_unique_names — `def _validate_unique_names(self) -> "DatasetManagerConfig":`
- `packages/ai-parrot/src/parrot/datacatalog/models.py:73` — CatalogEntry — `class CatalogEntry(BaseModel):`
- `packages/ai-parrot/src/parrot/datacatalog/models.py:97` — CatalogEntry._validate_catalog_fields — `def _validate_catalog_fields(self) -> CatalogEntry:`

### Does NOT Exist

N1 | `rg -n 'SemanticRequirement' packages -g '*.py'` and `rg -n 'SemanticPublication' packages -g '*.py'` | Distinct publication and request types (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/config.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasetManagerConfig",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasetManagerConfig._validate_unique_names",
    "sym:packages/ai-parrot/src/parrot/datacatalog/models.py#CatalogEntry",
    "sym:packages/ai-parrot/src/parrot/datacatalog/models.py#CatalogEntry._validate_catalog_fields"
  ]
}
```

## Implementation Notes

**Parallelism**: Independent declaration schemas in config.py and models.py use existing Pydantic definitions.

### Key Constraints

Follow §3 M1 and AC1. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Add the strict request model beside the existing physical union. Extend only the top-level manager list so contexts and the physical replay adapter stay closed.
2. Add the publication beside CatalogEntry and widen only its payload. Keep the existing delayed import, secret scan and name validation to preserve import order and protect stored records.
3. Reject empty maps, duplicate aliases, injected metadata, publication tenant keys, source tenant and connection overrides. Exercise both fresh-process import orders.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'DatasourceSpec = Annotated[' packages/ai-parrot/src/parrot/tools/dataset_manager/config.py)
# Attachment context: `DatasourceSpec = Annotated[` (verified: packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118)
# DatasetManagerConfig DatasetManagerConfig._validate_unique_names — preserve unrelated members. Use the exact method sites in the contract.
class SemanticRequirement(BaseModel):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118
    """Agent request. Forbid extras and unsupported query keys. Raise ValueError on malformed input."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["semantic"]
    name: str
    catalog_ref: str
    default_query: dict[str, Any] | None = None
# FILL IN: Add the strict request model beside the existing physical union. Extend only the top-level manager list so contexts and the physical replay adapter stay closed. [AC1]
```

**Why**: A publication must never validate as an agent request, and the reverse must fail too.

### `packages/ai-parrot/src/parrot/datacatalog/models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'class CatalogEntry(BaseModel):' packages/ai-parrot/src/parrot/datacatalog/models.py)
# Attachment context: `class CatalogEntry(BaseModel):` (verified: packages/ai-parrot/src/parrot/datacatalog/models.py:73)
# CatalogEntry CatalogEntry._validate_catalog_fields — preserve unrelated members. Use the exact method sites in the contract.
class SemanticPublication(BaseModel):  # verified: packages/ai-parrot/src/parrot/datacatalog/models.py:73
    """Trusted payload. Validate a nonempty exact table-to-entry mapping or raise ValueError."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["semantic_model"]
    model: str
    tables: dict[str, str]
# FILL IN: Add the publication beside CatalogEntry and widen only its payload. Keep the existing delayed import, secret scan and name validation to preserve import order and protect stored records. [AC1]
```

**Why**: A publication must never validate as an agent request, and the reverse must fail too.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] A publication must never validate as an agent request, and the reverse must fail too.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC1. Both configuration paths produce identical validated requirements without reading data at startup. Invalid inputs in M1 are rejected.

- [ ] A publication must never validate as an agent request, and the reverse must fail too.
- [ ] Reject empty maps, duplicate aliases, injected metadata, publication tenant keys, source tenant and connection overrides. Exercise both fresh-process import orders.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

A local alias can request data but cannot confer trust. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6603
- Feature: semantic-data-access-integration
- Implementation SHA: eb9aba9c0efb870fca3817d491c4defc4cac9c8c
- Closed at (UTC): 2026-12-19T01:44:05+00:00
- Fix commits: eb9aba9c0efb870fca3817d491c4defc4cac9c8c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:5c2f74809d003acb9430fc1f |
| review | Delivery widened DatasourceSpec and omitted M1 validation; fixed by reviewer. default_query member/type checks are deferred to semantic attachment (spec M1). |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 114.52s · Tokens: 1128583/3821 |
