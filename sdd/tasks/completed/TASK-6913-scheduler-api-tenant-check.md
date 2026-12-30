# TASK-6913: Reject foreign tenants on the scheduler API

**Feature**: FEAT-1099 — Scheduler Manager Fixes
**Spec**: `sdd/specs/scheduler-manager-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:93db42a9e418`

---

## Context

Implements spec §3 Module 2. The API accepts `tenant` from the body; once the crew lookup uses it, an unchecked value would reach another tenant's crew.

## Scope

**Ladder**: R2 · reuses `resolve_session_tenant` (handlers/crew/_tenancy.py:41) · est. 20 LOC

- Add `SchedulerJobsHandler._check_tenant()` over `resolve_session_tenant`.
- `POST`: check the declared tenant before `add_schedule`.
- `PATCH` update: when the body has `tenant` or a `target_*` field, check the resulting tenant (declared, else stored) before `update_schedule`.
- Allow this importer in the helper's module docstring.
- Tests.

**NOT in scope**: authorization of list, read, pause, delete and run-now (`scheduler-manager-base` §8 Q1).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scheduler.py` | MODIFY | tenant check on POST and PATCH |
| `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py` | MODIFY | module docstring |
| `packages/ai-parrot-server/tests/handlers/test_scheduler_handlers.py` | MODIFY | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.handlers.crew._tenancy import resolve_session_tenant  # verified: packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:41
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:41
async def resolve_session_tenant(request: web.Request, *, declared: str | None = None) -> str  # raises web.HTTPBadRequest / web.HTTPForbidden
# packages/ai-parrot-server/src/parrot/scheduler/base.py:588
async def get_schedule(self, schedule_id: str) -> JobDefinition  # raises NoDataFound
```

### Does NOT Exist
- a tenant check anywhere in `handlers/scheduler.py` before this task
- `_map_error` support for `web.HTTPException` — it would answer 500

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/scheduler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_scheduler_handlers.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scheduler.py#SchedulerJobsHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scheduler.py#SchedulerJobsHandler.patch",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py#resolve_session_tenant"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Add `_check_tenant` — *why*: both verbs need the same rule.
2. Let `web.HTTPException` out of the handlers' `except Exception` — *why*: `_map_error` would turn it into a 500.

### `packages/ai-parrot-server/src/parrot/handlers/scheduler.py` (MODIFY)
```python
async def _check_tenant(self, tenant: str | None) -> None:
    """Raise unless ``tenant`` is unset or the caller's own."""
    if tenant:
        await resolve_session_tenant(self.request, declared=tenant)

# occurrences: 1 — BEFORE `schedule = await self.manager.add_schedule(` (scheduler.py:141)
await self._check_tenant(data.get("tenant"))

# occurrences: 1 — in the update branch of patch(), before `update_schedule(schedule_id, payload)`
# FILL IN: when payload touches tenant/target_*, check payload["tenant"] or the stored one — bounded by AC6

# both methods: `except web.HTTPException: raise` ahead of `except Exception`
```
**Why**: The helper is the identity crews are saved under, so the two cannot disagree.

### FILL IN checklist
- [ ] `patch` — which tenant is in force; bounded by AC6
- [ ] tests — bounded by AC5, AC6

## Acceptance Criteria

Covers: AC5, AC6, AC10

- [ ] Scope implemented; no file outside the table changed
- [ ] Validation Commands pass and `ruff check` is clean on the changed files

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_scheduler_handlers.py -q`

## Completion Note

**Completed by**: /sdd-fix inline session
**Date**: 2026-12-30
**Notes**: POST checks the declared tenant; every update PATCH checks both the declared and the stored tenant. Stored is checked too, so clearing another tenant's tenant is also rejected.

**Deviations from spec**: also gave the manager double in `packages/ai-parrot-server/tests/scheduler/test_run_now.py` a `get_schedule`, which PATCH now calls.
