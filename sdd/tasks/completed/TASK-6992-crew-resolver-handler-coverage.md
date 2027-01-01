# TASK-6992: Exercise tenant selection through crew handlers

**Feature**: FEAT-1110 — Navigator tenant selection and crew scope guarantees
**Spec**: `sdd/specs/handlers-scope-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:77f74e49f031`

## Context

Module 5 covers crew routes. Uses the existing TestInstalledResolver request helper and history view. No shared edit with the resolver documentation.
No automatic tenant assignment from request JSON. The autouse resolver replacement from test_crew_storage_errors.py is local to that module and must stay out of these tests.

## Scope

**Ladder**: R6 · reuses `CrewExecutionHistoryHandler._get_tenant_user` (verified: `packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py:130`) · est. 8 LOC

- Update the history documentation.
- Add tests to the installed resolver suite.

**Out of scope** — Changes to authorization policy, migrations, public APIs and files outside the table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py` | MODIFY | Update the history documentation |
| `packages/ai-parrot-server/tests/unit/test_crew_tenancy.py` | MODIFY | Add tests to the installed resolver suite |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use unittest.mock.AsyncMock and MagicMock, pytest and aiohttp.web. Import CrewHandler from parrot.handlers.crew.handler, CrewExecutionHandler from parrot.handlers.crew.execution_handler and CrewExecutionHistoryHandler from parrot.handlers.crew.execution_history_handler.

### Existing Signatures to Use

CrewHandler.get(self) calls get_crew(identifier, tenant=tenant). CrewExecutionHandler.execute_crew(self, data) requires crew_id and query and adds as_new=True. CrewExecutionHistoryHandler.get(self) awaits self._get_tenant_user(qs) before _list(tenant, user_id, qs). TestInstalledResolver._request(result) supplies a conflicting claim and first program.

### Does NOT Exist

No automatic tenant assignment from request JSON. The autouse resolver replacement from test_crew_storage_errors.py is local to that module and must stay out of these tests.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_crew_tenancy.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py#CrewExecutionHistoryHandler._get_tenant_user",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py#CrewExecutionHistoryHandler.get",
    "sym:packages/ai-parrot-server/tests/unit/test_crew_tenancy.py#TestInstalledResolver._request",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/handler.py#CrewHandler.get",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py#CrewExecutionHandler.execute_crew"
  ]
}
```

## Implementation Notes

The user ID fallback is separate from the tenant selection contract. A simulated miss isolates the tenant argument from the rest of each operation. Never patch resolve_session_tenant or the history tenant helper.

## Implementation Blueprint

### Steps (in order)

1. Correct the history class and helper descriptions because an installed resolver bypasses claim-based fallback.
2. Use the existing test request with an installed resolver and exercise real handler methods. Mock downstream lookups only to avoid persistence and job execution.
3. Verify the exact tenant and check that missing or conflicting tenants prevent calls before storage.

### `packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py` (MODIFY)

Update the history documentation. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc '    async def _get_tenant_user(' packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py)
# Anchor: `    async def _get_tenant_user(` (verified: packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py:130)
# Inside CrewExecutionHistoryHandler._get_tenant_user and its class docstring:
# FILL IN: document authoritative installed scope, 403 on no tenant,
# legacy resolution only without a resolver, and declared= mismatch (AC7).
# Retain the distinct authenticated user ID and require_tenant explanations.
```

**Why** — The user ID fallback is separate from the tenant selection contract.

### `packages/ai-parrot-server/tests/unit/test_crew_tenancy.py` (MODIFY)

Add tests to the installed resolver suite. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc 'class TestInstalledResolver:' packages/ai-parrot-server/tests/unit/test_crew_tenancy.py)
# Anchor: `class TestInstalledResolver:` (verified: packages/ai-parrot-server/tests/unit/test_crew_tenancy.py:100)
from unittest.mock import AsyncMock, MagicMock

from parrot.handlers.crew.handler import CrewHandler
from parrot.handlers.crew.execution_handler import CrewExecutionHandler
from parrot.handlers.crew.execution_history_handler import CrewExecutionHistoryHandler

# Inside TestInstalledResolver:
async def test_handlers_use_active_tenant(self) -> None:
    """The selected partition reaches each handler's downstream operation."""
    view = MagicMock()
    view.request = self._request("active")
    view.match_parameters.return_value = {}
    view.get_arguments.return_value = {"name": "crew"}
    view.bot_manager.get_crew = AsyncMock(return_value=(None, None))
    # FILL IN: assert actual awaited arguments and isolated miss responses for AC7.
    # Bind the real history helper on the view using its descriptor.
    # Stub _get_authenticated_user_id and _list to inspect the history boundary.

async def test_handlers_reject_invalid_tenant(self) -> None:
    """A missing selection or conflicting declaration stops dispatch."""
    # FILL IN: exercise 400 and 403 with no downstream calls for AC7.
```

**Why** — A simulated miss isolates the tenant argument from the rest of each operation. Never patch resolve_session_tenant or the history tenant helper.

### FILL IN checklist

- [ ] Correct the history class and helper descriptions because an installed resolver bypasses claim-based fallback.
- [ ] Use the existing test request with an installed resolver and exercise real handler methods. Mock downstream lookups only to avoid persistence and job execution.
- [ ] Verify the exact tenant and check that missing or conflicting tenants prevent calls before storage.

## Acceptance Criteria

Covers: AC7

- [ ] Execution history documentation and tests through the actual crew lookup, execution and history handlers establish that the selected tenant wins over legacy hints. Conflicting declarations and missing selections stop downstream calls.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_crew_tenancy.py -q`

## Test Specification

Drive crew GET and execute_crew with a valid query, then history GET through the real bound helper. Use self._request('active') and self._request(None), plus a mismatching declared value. Assert the exact statuses or raised HTTP errors as appropriate.

## Agent Instructions

Work in the FEAT-1110 worktree. Check dependencies and verify each edit site before implementing.
Limit the diff to the declared files. Run the validation command using the worktree sources.
Finalize with the tested implementation commit and record resolution evidence across all linked tasks.
Do not close issues before integration.

## Completion Note

- Task: TASK-6992
- Feature: handlers-scope-tech-debt
- Implementation SHA: 26b510fa452d207250161d21754ce62867432188
- Closed at (UTC): 2027-01-01T02:11:30+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 247s · Tokens: n/a |
