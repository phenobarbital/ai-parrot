# TASK-6604: Extract uncached caller resolution without changing ordinary reads

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

A valid cached view can outlive a permission change. Share the existing tenant, grant, shadow and clearance algorithm. Add an uncached read mode for semantic checks that bypasses shared row and guard caches, including in-flight cache joins. Keep ordinary resolution unchanged. Omit publications in ordinary datasource conversion before looking up credentials. A trusted host validates the full graph against the publication before saving it, and repeats validation at every binding to cover imports or stale records.

## Scope

**Ladder**: M2 Catalog | R7 | resolve, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450`. Gap N2, search `resolve_semantic_binding` | Goal 2, AC2 | Fresh narrow view and dependency validation | 115

Keep the public async resolve(self, caller) API. Select the fresh source of guard keys and rows before sharing the existing tenant and clearance predicate. Ordinary calls continue to use their existing cache. Never emulate freshness by clearing process-wide caches.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | Extract uncached caller resolution without changing ordinary reads |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.datacatalog.caller import CallerScope
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450` — DataCatalog.resolve — `async def resolve(self, caller: CallerScope) -> CatalogView:`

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
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.resolve"
  ]
}
```

## Implementation Notes

**Parallelism**: Only extracts the existing DataCatalog.resolve selection path, independent of new schema names.

### Key Constraints

Follow §3 M2 and AC2. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. Factor the selection logic of resolve into a private path accepting freshly supplied rows and guard keys. Retain the exact public method and ordinary cached behavior.
2. Offer an internal fresh branch using the existing uncached store readers, including guard keys, without joining inflight cache fills. Keep tenant pinning, shadowing and per-call clearance identical.
3. Compare ordinary and fresh resolution before a grant change, then change a row under a warm cache. Store failure must grant nothing.

### `packages/ai-parrot/src/parrot/datacatalog/catalog.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def resolve(self, caller: CallerScope) -> CatalogView:' packages/ai-parrot/src/parrot/datacatalog/catalog.py)
# Attachment context: `    async def resolve(self, caller: CallerScope) -> CatalogView:` (verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:450)
# DataCatalog.resolve — preserve unrelated members. Use the exact method sites in the contract.
async def resolve(self, caller: CallerScope) -> CatalogView:
    """A valid cached view can outlive a permission change."""
# FILL IN: Offer an internal fresh branch using the existing uncached store readers, including guard keys, without joining inflight cache fills. Keep tenant pinning, shadowing and per-call clearance identical. [AC2]
```

**Why**: A fresh read on one request must not evict other callers’ warm state.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] A fresh read on one request must not evict other callers’ warm state.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC2. A publication and all mapped physical tables must be visible to the same caller and match the actual graph, driver and target. Missing or conflicting grants yield zero driver calls.

- [ ] A fresh read on one request must not evict other callers’ warm state.
- [ ] Compare ordinary and fresh resolution before a grant change, then change a row under a warm cache. Store failure must grant nothing.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

A valid cached view can outlive a permission change. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note

- Implementation: d7266e79df, merged as cb6435d5a4. Review: faithful to the blueprint, no corrections.
- Validation: merge tier green on eb9aba9c0e.
- Closed with `scripts/sdd/close_task.sh`, not `parrot sdd task finalize`: the review was recorded after the
  TASK-6603 review-fix commit, so its `head_sha` is not an ancestor of this task's commit and `finalize` refuses it.
  Review record: coder-review:2b73b278a3256e6c8f04ffd5.
- Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 192.298s · Tokens: 1728660/7841
