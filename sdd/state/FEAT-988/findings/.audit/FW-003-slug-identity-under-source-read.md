---
id: FW-003
query_id: Q034
type: wiki_query
intent: "FEAT-598 slug authorization and issue 176ec55ba7c3."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-003 — The slug authorization identity is already fixed: `source:read` on `query_slug:<tenant|public>:<slug>` (FEAT-598 rev 0.3, FEAT-667)

## Summary

FEAT-598 rev 0.3 resolved slug authorization as the existing `source:read` gate on resource
`query_slug:<tenant|public>:<slug>`, and rejected a new `slug:execute` action. FEAT-667 (spec
`fixgroup-04e6aabc0d26`, status approved) extended that identity to the fetch path:
`resolve_physical_resources(QuerySlugSource)` returns `PhysicalResources(source_type="query_slug",
source_id=f"{tenant or 'public'}:{slug}")`, so `AuthorizingDataSource` checks every fetch. The parent read the
resolver and saw that branch in place. `ctx is None` keeps its fail-open semantics in that spec.

## Citations

- wiki: `file:sdd/specs/fixgroup-04e6aabc0d26.spec.md` (Q034 score=44.03), `ledger::issue:176ec55ba7c3` (Q040 score=1.00), `file:sdd/tasks/completed/TASK-4288-queryslug-fetch-path-authorization.md` (score=35.50)

- path: `sdd/specs/fixgroup-04e6aabc0d26.spec.md`
  symbol: `Non-Goals`
  excerpt: |
    - No new `slug:execute` action (spec rev 0.3 resolved the naming:
      `source:read` on `query_slug:*` is the contract).
    - `ctx is None` keeps its documented fail-open semantics (adapter step 1).

- path: `sdd/specs/fixgroup-04e6aabc0d26.spec.md`
  symbol: `Known Risks / Gotchas`
  excerpt: |
    environments wrapping `QuerySlugSource` in `AuthorizingDataSource` without `query_slug:*` policies now
    enforce `source:read` on the fetch path ... Internal consumers only; hard cuts are the project norm.

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py`
  symbol: `resolve_physical_resources`
  excerpt: |
    return PhysicalResources(
        source_type="query_slug",
        source_id=f"{source.tenant or 'public'}:{source.slug}",
    )

## Notes

- **Meaning for the data catalog — constraint.** There is one owner-confirmed identity for a slug in PBAC. A
  catalog entry of kind `query_slug` should map to that same resource string, or the proposal must state that it
  replaces it. Two names for one slug (`query_slug:epson:x` and `dataset:epson/finance/x`) would need two policies.
- **Gap the catalog closes.** This gate exists only where a `QuerySlugSource` is wrapped (DatasetManager, linked
  surfaces). `QuerysourceToolkit.execute_slug` calls `QS(...)` directly and never passes through
  `AuthorizingDataSource`, so the slug identity is not checked there today.
- navigator-auth does define `slug:execute` and `slug:list` actions and a `SLUG` resource type (FW-010); ai-parrot
  chose not to use them. QuerySource's own handlers do (FW-009).
- `issue:176ec55ba7c3` is the ledger issue FEAT-667 resolved the second half of.
