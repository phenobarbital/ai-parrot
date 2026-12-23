# TASK-6755: Configure the private descriptor category on an agent grant

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Expose optional default_category on the server-side CatalogGrant.

## Scope

**Ladder**: M3: Effective reader view · R7 · `DataCatalog.resolve`, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451`. Does NOT Exist: association-aware materialization (query: `rg -n 'AgentCatalog' packages`). · AC2, AC5–6 · Scoped resolution, protected session replay and use-time checks · ~155

CatalogGrant is an independent configuration input consumed by the admission handler.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/models.py` | MODIFY |     Optional default category on CatalogGrant |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing module imports. No new import is required by this blueprint.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/datacatalog/models.py:27` — `class CatalogGrant(BaseModel):`
- `packages/ai-parrot/src/parrot/datacatalog/models.py:38` — `def matches(self, entry: CatalogEntry) -> bool:`

### Does NOT Exist

default_category on CatalogGrant is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/models.py#CatalogGrant"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Declare default_category: optional string = None on CatalogGrant, treating a blank category as unusable at admission. Existing serialized grants still validate.
2. Keep the category default outside CatalogGrant.matches and its filtering/cache fingerprint. Existing grant categories, name list and tenant pin retain their conjunctive semantics.

### `packages/ai-parrot/src/parrot/datacatalog/models.py` (MODIFY)

Anchor (1 occurrence): `def matches(self, entry: CatalogEntry) -> bool:`.

```text
    default_category: str | None = None
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] An omitted category defaults to None.
- [ ] A configured category survives validation and serialization.
- [ ] Grant filtering has the same results for equivalent grants with different defaults.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py::test_dataset_manager_config_catalog_grant_and_validators`

## Test Specification

Expose optional default_category on the server-side CatalogGrant. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6755
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: 5eafba39a676bf52448c2f3323b1ee9544e34205
- Closed at (UTC): 2026-12-23T00:55:31+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 190s · Tokens: n/a |
## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6755",
  "spec_path": "sdd/specs/agenttalk-catalog-query-slugs.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/models.py",
      "action": "modify",
      "expected_sha256": "617aa2152c5844ab4c8e440988e2e0a8df5826b6e4d903ec0c2e2ae5e973e3e7",
      "planned_changes": "Insert the optional category field immediately before CatalogGrant.matches.",
      "blocks": [
        "grant-category"
      ]
    }
  ],
  "references": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/models.py",
      "sha256": "617aa2152c5844ab4c8e440988e2e0a8df5826b6e4d903ec0c2e2ae5e973e3e7",
      "start_line": 27,
      "end_line": 39,
      "purpose": "existing grant fields and matches method"
    }
  ],
  "implementation_blocks": [
    "grant-category"
  ],
  "acceptance_criteria": [
    "Legacy grants validate with a None default and retain matching semantics."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py::test_dataset_manager_config_catalog_grant_and_validators"
    ]
  ]
}
```

```python id=grant-category
    # Insert in CatalogGrant immediately before matches.
    default_category: str | None = None
```
