# TASK-6616: Reconcile semantic aliases after per-session catalog sync

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6608, TASK-6613
**Assigned-to**: unassigned

## Context

Session catalog replay alone cannot detect model or policy reloads. Reconcile after ordinary session catalog synchronization and in direct mirror operations, independently of snapshot policy. Share no bound entry or frame across callers. Recheck before publication, every row-bearing read and every worker operation.

## Scope

**Ladder**: M5 Isolation | R7 | _catalog_snapshot_operation, verified: `packages/ai-parrot/src/parrot/bots/data.py:938`. Gap N5, search `invalidate_semantic_frames` | Goal 4, AC5 | Private scope and invalidation | 110

Use the existing session manager returned by the handler. Synchronize physical descriptors first, copy immutable host configuration and requirements, then bind using the request caller. Reevaluate even when descriptor fingerprints are unchanged.

**NOT in scope**: Other edit sites, new public APIs beyond the specified skeleton, test file edits and documentation. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | Reconcile semantic aliases after per-session catalog sync |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.datacatalog.catalog import DataCatalog
```

Use the file’s existing imports and local names. Avoid duplicate imports and importing a module from itself.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:700` — UserObjectsHandler._configure_catalog_dataset_manager — `async def _configure_catalog_dataset_manager( self, request_session: Any, agent: "PandasAgent", agent_name: Optional[str], context: Optional[str], catalog: DataCatalog, *, request: Optional[Any] = None, scope: Optional[RequestScope] = None, permission_context: Optional[Any] = None, ) -> DatasetManager:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450` — DataCatalog.resolve — `async def resolve(self, caller: CallerScope) -> CatalogView:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167` — DatasetManager.load_catalog — `async def load_catalog(self, caller: CallerScope | None = None) -> list[str]:`

### Does NOT Exist

N5 | `rg -n 'invalidate_semantic_frames' packages -g '*.py'` | Revision-aware eviction across worker and manager (baseline before dependency changes). Verify prerequisite outputs before using new names.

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
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.resolve",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.load_catalog"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes file and inline intake from TASK-6608 (tools.py). Consumes frame validation and invalidation helpers from TASK-6613 (tool.py).

### Key Constraints

Follow §3 M5 and AC5. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Revalidate against the actual dependency revision before editing.

## Implementation Blueprint

### Steps (in order)

1. In the catalog session handler copy the trusted host references and validated declarations into the private manager after ordinary synchronization, including on reuse.
2. Rebind with the current request context. Clear revoked aliases and revalidate old frames before the session is exposed. Reject conflicting identities and preserve user-added names and slug provenance.
3. Reuse a session after a grant change and a model reload with the same alias. A hidden model must disappear even if the physical descriptor fingerprint is unchanged.

### `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def _configure_catalog_dataset_manager(' packages/ai-parrot-server/src/parrot/handlers/user_objects.py)
# Attachment context: `    async def _configure_catalog_dataset_manager(` (verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:700)
# UserObjectsHandler._configure_catalog_dataset_manager — preserve unrelated members. Use the exact method sites in the contract.
async def _configure_catalog_dataset_manager( self, request_session: Any, agent: "PandasAgent", agent_name: Optional[str], context: Optional[str], catalog: DataCatalog, *, request: Optional[Any] = None, scope: Optional[RequestScope] = None, permission_context: Optional[Any] = None, ) -> DatasetManager:
    """Session catalog replay alone cannot detect model or policy reloads."""
# FILL IN: Rebind with the current request context. Clear revoked aliases and revalidate old frames before the session is exposed. Reject conflicting identities and preserve user-added names and slug provenance. [AC5]
```

**Why**: Do not serialize the toolkit, caller or privileged catalog view into session-facing descriptors.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] Do not serialize the toolkit, caller or privileged catalog view into session-facing descriptors.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC5. After revocation, every subsequent read boundary rejects stale results, including delayed writes, REPL copies and direct calls with caching disabled.

- [ ] Do not serialize the toolkit, caller or privileged catalog view into session-facing descriptors.
- [ ] Reuse a session after a grant change and a model reload with the same alias. A hidden model must disappear even if the physical descriptor fingerprint is unchanged.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`

## Test Specification

Session catalog replay alone cannot detect model or policy reloads. Use existing focused regressions here. M6 owns the new cross-component tests.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6616
- Feature: semantic-data-access-integration
- Implementation SHA: e1f8cff5d0a68793674055ad2acdc3ecfffaef81
- Closed at (UTC): 2026-12-19T09:07:14+00:00
- Fix commits: e1f8cff5d0a68793674055ad2acdc3ecfffaef81

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:b421ee3bc64ca4f9bf0bf2e9 |
| review | Deleted def line restored; session now mirrors agent declarations. Handler probe: revocation, unpublish, undeclare, user-named dataset pass. 112 server tests pass; test_session_catalog_from_data_catalog fails on the missing DataCatalog._row_cache, also absent on dev. Frames are revalidated at read boundaries, not by an extra pass in the handler. Ledger issue:b3136d2e63e1 stays open. |
| seat_summary | Seat: glm5 · Backend: nova · Model: zai.glm-5 · Attempts: 1 · Duration: 446.683s · Tokens: 1948771 in / 6194 out · finished by sdd-worker with owner approval |
## Blocked (worker note, execution 90488c88-fa53-4c04-9bf8-2ed817b3ebd3)

Attempt 5f9f0e5796ba45d9990220155f261f7f (glm5) is reviewed with decision `repair`; its candidate is
transferred and verified but cannot be dispatched (`seat_busy`: the repair needs glm5, a plain seat,
while retries are limited to strong seats). The only defect found: the edit removed the line
`async def _configure_context_dataset_manager(` after `_reconcile_semantic_aliases`. Restoring it makes
the module parse. Behaviour has not been tested. Candidate:
`artifacts/logs/sdd-coder-usage/recovery/5f9f0e5796ba45d9990220155f261f7f/candidate-7351131a5610d183`
(in the main checkout). Waiting for an owner decision.

Resolved: the owner approved sdd-worker finishing the task from this candidate (see the Completion Note).
