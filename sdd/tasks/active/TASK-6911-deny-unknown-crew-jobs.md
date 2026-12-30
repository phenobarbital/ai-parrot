# TASK-6911: Deny crew access when the job is unknown

**Feature**: FEAT-1098 — Crew Execution Handler Fixes
**Spec**: `sdd/specs/crew-execution-handler-fixes.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:e98226daa7d1`

---

## Context

`put` and the per-job branch of `get` skip the tenant check when `JobManager.get_job` returns `None`, while the
crew stays cached in `_active_crews`. Another tenant can then use the crew. Implements spec §3 Module 1.

---

## Scope

**Ladder**: R6 · reuses the `CrewExecutionHandler.patch` condition (`packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py:307`) · est. 2 LOC

- Change the two conditions so that an unknown job is denied like a foreign one.
- Add regression tests to `TestExecutionHandlerTenantIsolation`.

**NOT in scope**: `_tenancy.py`, eviction of `_active_crews`, reading jobs back from Redis.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py` | MODIFY | Deny unknown jobs in `get` and `put` |
| `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` | MODIFY | Regression tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.handlers.crew.execution_handler import CrewExecutionHandler  # verified: packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:51
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py
def _job_tenant(job: Any) -> str:  # line 99 (staticmethod)
async def get(self):  # line 116
async def put(self):  # line 559
# packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py
def _set_session(app: web.Application, userinfo: dict) -> None:  # line 143
def _plant_job(app: web.Application, *, job_id: str, tenant: str, status=None):  # line 492
```

### Does NOT Exist
- ~~`CrewExecutionHandler._evict_crew()`~~ — nothing evicts `_active_crews`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py#CrewExecutionHandler.get",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py#CrewExecutionHandler.put"
  ]
}
```

---

## Implementation Notes

- Keep both 404 bodies unchanged, so that an unknown job and a foreign job look the same to the caller.

---

## Implementation Blueprint

### Steps (in order)
1. Add the tests and see the unknown-job ones fail — *why*: it proves they cover the hole.
2. Change the two conditions — *why*: a missing job carries no owner, so access must fail closed.

### `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py` (MODIFY)
```python
# occurrences: 1 — REPLACE `if not crew or (job is not None and self._job_tenant(job) != tenant):` (line 139)
            if not crew or not job or self._job_tenant(job) != tenant:
# occurrences: 1 — REPLACE `if job is not None and self._job_tenant(job) != tenant:` (line 586)
            if not job or self._job_tenant(job) != tenant:
```
**Why**: it is the condition `patch` already uses.

### `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` (MODIFY)
```python
# occurrences: 1 — append after `async def test_put_interact_cross_tenant_hidden(` (line 599)
# FILL IN: the three tests of spec §4 — bounded by AC1, AC2, AC3
```
**Why**: the fixtures of this class already plant a job and its cached crew.

### FILL IN checklist
- [ ] the three tests of spec §4; bounded by AC1, AC2, AC3

---

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4

- [ ] The unknown-job tests fail before the change and pass after it
- [ ] The existing tests of both files still pass

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py -q`

---

## Test Specification

See spec §4 Integration Tests.

---

## Agent Instructions

Work in the feature worktree, follow the blueprint, run the Validation Commands, commit the code, then close the
task with the close script and fill in the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*
