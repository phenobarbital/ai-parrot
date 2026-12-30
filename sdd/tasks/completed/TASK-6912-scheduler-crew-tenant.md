# TASK-6912: Tenant-aware crew resolution in the scheduler

**Feature**: FEAT-1099 — Scheduler Manager Fixes
**Spec**: `sdd/specs/scheduler-manager-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:93db42a9e418`

---

## Context

Implements spec §3 Module 1. `CrewResolver.resolve()` ignores the schedule's tenant, so tenant crews are looked up as `global`.

## Scope

**Ladder**: R6 · reuses `BotManager.get_crew(tenant=)` (manager/manager.py:4010), `JobDefinition.tenant` (scheduler/models.py:177) · est. 15 LOC

- Add the optional keyword `tenant` to `resolve()` in the `TargetResolver` protocol, `RegistryResolver`, `AgentResolver` and `CrewResolver`.
- `CrewResolver` passes it to `bot_manager.get_crew(name, tenant=tenant)`.
- `add_schedule` and `_execute_job` pass the schedule's tenant to the resolver, only when it is set.
- `SavedExecutionService.schedule_execution` passes `tenant=tenant` to `add_schedule`.
- Correct the DDL comment of the `tenant` column.
- Tests.

**NOT in scope**: the HTTP API check (TASK-6913), report variables (TASK-6914), wiki pages (TASK-6915).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | protocol, registry resolver, two call sites |
| `packages/ai-parrot-server/src/parrot/scheduler/manager.py` | MODIFY | agent and crew resolvers |
| `packages/ai-parrot-server/src/parrot/scheduler/models.py` | MODIFY | DDL comment |
| `packages/ai-parrot-server/src/parrot/handlers/crew/saved_execution_service.py` | MODIFY | pass the tenant |
| `packages/ai-parrot-server/tests/scheduler/test_resolvers.py` | MODIFY | resolver tests |
| `packages/ai-parrot-server/tests/scheduler/test_base_fire.py` | MODIFY | tenant at creation and fire; old-signature resolver |
| `tests/unit/test_saved_execution_service.py` | MODIFY | stored tenant |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.scheduler.manager import AgentResolver, AgentSchedulerManager, CrewResolver  # verified: packages/ai-parrot-server/tests/scheduler/test_resolvers.py:12
from parrot.scheduler.base import SchedulerManager, TargetRegistry  # verified: packages/ai-parrot-server/tests/scheduler/test_resolvers.py:11
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/manager/manager.py:4010
async def get_crew(self, identifier: str, as_new: bool = False, tenant: Optional[str] = None)  # None -> "global"
# packages/ai-parrot-server/src/parrot/scheduler/models.py:177
JobDefinition.tenant: Optional[str] = None
```

### Does NOT Exist
- `resolve(..., tenant=...)` — no resolver takes a tenant before this task
- `metadata["tenant"]` — `metadata` is spread into the target call; never store the tenant there

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/scheduler/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/saved_execution_service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_resolvers.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/scheduler/test_base_fire.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/unit/test_saved_execution_service.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#TargetResolver.resolve",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#RegistryResolver.resolve",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager.add_schedule",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/base.py#SchedulerManager._execute_job",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/manager.py#AgentResolver.resolve",
    "sym:packages/ai-parrot-server/src/parrot/scheduler/manager.py#CrewResolver.resolve",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/saved_execution_service.py#SavedExecutionService.schedule_execution"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Extend the four signatures — *why*: one contract for every resolver.
2. Pass the tenant at both call sites only when set — *why*: a host resolver with the old signature must keep working (AC4).
3. Store the tenant from the execution history — *why*: otherwise the row has none to use.

### `packages/ai-parrot-server/src/parrot/scheduler/base.py` (MODIFY)
```python
# occurrences: 2 (base.py:127 in `TargetResolver`, base.py:226 in `RegistryResolver`) — edit both
async def resolve(self, name: str, *, target_id: str | None = None, tenant: str | None = None) -> Any | None:

# occurrences: 1 — REPLACE `target = await resolver.resolve(target_name, target_id=target_id)` (base.py:478)
scope = {"tenant": tenant} if tenant else {}
target = await resolver.resolve(target_name, target_id=target_id, **scope)

# occurrences: 1 — REPLACE `target = await resolver.resolve(definition.target_name, target_id=definition.target_id)` (base.py:1003)
# same shape, with definition.tenant
```
**Why**: The conditional keyword keeps old resolvers working for schedules without a tenant.

### `packages/ai-parrot-server/src/parrot/scheduler/manager.py` (MODIFY)
```python
# occurrences: 2 (manager.py:296 `AgentResolver`, manager.py:352 `CrewResolver`) — add `tenant` to both
# occurrences: 1 — REPLACE `entry = await bot_manager.get_crew(name)` (manager.py:360)
entry = await bot_manager.get_crew(name, tenant=tenant)
```
**Why**: `get_crew` normalizes None, so no default is needed here.

### `packages/ai-parrot-server/src/parrot/handlers/crew/saved_execution_service.py` (MODIFY)
```python
# occurrences: 1 — AFTER `target_name=crew_name,` in the `add_schedule` call (saved_execution_service.py:279)
tenant=tenant,
```
**Why**: The handler already derives this tenant from the session.

### FILL IN checklist
- [ ] tests — two tenants with a same-named crew; tenant seen at creation and at fire; bounded by AC1–AC4

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4, AC10

- [ ] Scope implemented; no file outside the table changed
- [ ] Validation Commands pass and `ruff check` is clean on the changed files

## Validation Commands

- `pytest packages/ai-parrot-server/tests/scheduler/test_resolvers.py packages/ai-parrot-server/tests/scheduler/test_base_fire.py packages/ai-parrot-server/tests/scheduler/test_base_crud.py -q`
- `pytest tests/unit/test_saved_execution_service.py tests/integration/test_saved_executions_flow.py -q`

## Completion Note

**Completed by**: /sdd-fix inline session
**Date**: 2026-12-30
**Notes**: resolve() takes an optional tenant; add_schedule and _execute_job pass it when set; saved executions store it. Server scheduler suite: 397 passed, 2 failed (test_models.py address_their_own_row; same two fail on origin/dev code).

**Deviations from spec**: also updated the `get_crew` stub in `packages/ai-parrot/tests/test_schedules.py`, which lacked the real method's `tenant` parameter.
