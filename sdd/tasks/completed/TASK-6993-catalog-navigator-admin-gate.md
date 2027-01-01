# TASK-6993: Verify Navigator privileges outside Studio

**Feature**: FEAT-1110 — Navigator tenant selection and crew scope guarantees
**Spec**: `sdd/specs/handlers-scope-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:77f74e49f031`

## Context

Module 6 covers non-studio privileges. Tests the existing catalog consumer in the adapter effects suite. No edits to Studio or the WebSocket tests.
No session.decode call remains in scope.py. StudioBaseView._session_user is the sole decode helper here. test_valid_subprotocol_token_no_longer_401 already asserts 404 and the awaited bot lookup.

## Scope

**Ladder**: R6 · reuses `_app` (verified: `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py:35`) · est. 0 LOC

- Add a separate catalog test section.

**Out of scope** — Changes to authorization policy, migrations, public APIs and files outside the table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py` | MODIFY | Add a separate catalog test section |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing pytest, AsyncMock and SimpleNamespace. Add from parrot.handlers.datacatalog import DataCatalogHandler.

### Existing Signatures to Use

_app(selector: AsyncMock | None) installs the adapter. _request(app, *, session_info=...) publishes the session. DataCatalogHandler._scope(self) awaits the resolver on self.request. _is_admin(self, scope) returns bool(scope.may_administer or scope.is_superuser).

### Does NOT Exist

No session.decode call remains in scope.py. StudioBaseView._session_user is the sole decode helper here. test_valid_subprotocol_token_no_longer_401 already asserts 404 and the awaited bot lookup.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py#_app",
    "sym:packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py#_request",
    "sym:packages/ai-parrot-server/src/parrot/handlers/datacatalog.py#DataCatalogHandler._scope",
    "sym:packages/ai-parrot-server/src/parrot/handlers/datacatalog.py#DataCatalogHandler._is_admin"
  ]
}
```

## Implementation Notes

The scope must travel through the consumer. Testing the adapter directly would duplicate existing coverage.

## Implementation Blueprint

### Steps (in order)

1. Install the real adapter with the local helpers because directly constructing a scope bypasses session interpretation.
2. Exercise the catalog scope and admin methods without database access because the risk is privilege expansion outside Studio.
3. Run the existing WebSocket regression and verify the source already has a single Studio decode path. Record this evidence so no obsolete cleanup is attempted.

### `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py` (MODIFY)

Add a separate catalog test section. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc 'async def test_studio_stays_global_without_a_selector() -> None:' packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py)
# Anchor: `async def test_studio_stays_global_without_a_selector() -> None:` (verified: packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py:72)
from parrot.handlers.datacatalog import DataCatalogHandler

@pytest.mark.parametrize(
    ("flags", "expected"),
    [({"superuser": True}, True), ({"is_superuser": True}, False),
     ({"groups": ["superuser"]}, False), ({"superuser": "true"}, False)],
)
async def test_catalog_adapter_admin(flags: dict[str, object], expected: bool) -> None:
    """Only the strict session Boolean confers catalog administration."""
    app = _app(AsyncMock(return_value="B"))
    info = {"user_id": "alice", "programs": ["A", "B"], **flags}
    view = SimpleNamespace(request=_request(app, session_info=info))
    # FILL IN: await the real catalog _scope, assert B and _is_admin per AC8.
```

**Why** — The scope must travel through the consumer. Testing the adapter directly would duplicate existing coverage.

### FILL IN checklist

- [ ] Install the real adapter with the local helpers because directly constructing a scope bypasses session interpretation.
- [ ] Exercise the catalog scope and admin methods without database access because the risk is privilege expansion outside Studio.
- [ ] Run the existing WebSocket regression and verify the source already has a single Studio decode path. Record this evidence so no obsolete cleanup is attempted.

## Acceptance Criteria

Covers: AC8

- [ ] A non-Studio handler using the installed adapter grants admin for the strict superuser flag, and denies Studio-only sources. Existing Studio decode and WebSocket authentication regressions remain intact.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py::TestWsSubprotocolPreauth::test_valid_subprotocol_token_no_longer_401 -q`

## Test Specification

Confirm selected tenant B and exact Boolean admin results. Run the existing 404 plus get_bot assertion and preserve all current Studio tests.

## Agent Instructions

Work in the FEAT-1110 worktree. Check dependencies and verify each edit site before implementing.
Limit the diff to the declared files. Run the validation command using the worktree sources.
Finalize with the tested implementation commit and record resolution evidence across all linked tasks.
Do not close issues before integration.

## Completion Note

- Task: TASK-6993
- Feature: handlers-scope-tech-debt
- Implementation SHA: 9a98c95793263c560c5e541ca8be4c6aa922b31c
- Closed at (UTC): 2027-01-01T02:11:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 45s · Tokens: 84124 |
