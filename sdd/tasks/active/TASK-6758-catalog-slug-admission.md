# TASK-6758: Authorize and process the agent catalog PATCH

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6755, TASK-6756, TASK-6757
**Assigned-to**: unassigned

## Context

Implement AgentCatalogHandler.patch and the request-scoped source_allowed decision shared by readers.

## Scope

**Ladder**: M1: HTTP and source admission · R7 · `SlugCatalog.get`, verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207`. Does NOT Exist: destination-bound attach action (query: `rg -n 'source:catalog:attach' packages policies`). · AC1–4 · Strict request models, view, scoped policy rules and shared authorization check · ~185

Consumes TASK-6755 default_category, TASK-6756 resource tuples and TASK-6757 attach_query_slugs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py` | CREATE | from aiohttp import web |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the imports in the handler skeleton, verified in parrot/handlers/datacatalog.py:10–15. Resolve optional QuerySource components lazily inside the request path.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py:10` — `from aiohttp import web`
- `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py:11` — `from navigator.views import BaseView`
- `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py:12` — `from navigator_auth.decorators import is_authenticated, user_session`
- `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py:15` — `from parrot.datacatalog.caller import CallerScope, PbacClearanceResolver`
- `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29` — `async def permission_context_for(request: web.Request, scope: RequestScope) -> PermissionContext | None:`
- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207` — `async def get(self, slug: str, *, tenant: str | None = None) -> SlugRecord:`

### Does NOT Exist

AgentCatalogHandler and source_allowed in the new server module is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Validate media type and strict JSON with 1–64 inputs before deduplication. Use the exact slug grammar and explicit selector object of spec §2. Derive agent and active member tenant from authenticated server state.
2. Check agent:catalog:write before configuration or source lookup. For each requested namespace require current visibility, ownership/confinement, source:read and explicit destination-bound source:catalog:attach. Use a request-bound evaluator, sanitize resource components, lazy-load QuerySource and fail closed on missing dependencies, context or evaluator errors.
3. Resolve tenant and public independently. Zero eligible sources returns opaque 404, two return 409, infrastructure failure returns 503. Recheck even on retry. Enforce all §2 status codes, catalog grant predicates and exact-identity name exception. Reuse an eligible shared UUID; multiple eligible entries conflict, hidden entries never become private descriptors.
4. Build new private descriptors only with valid dataset name, default category, INTERNAL minimum, enforceable filters and verified program ownership. Validate the complete batch, call store once, invalidate only after commit, audit sanitized outcome and return ordered added/already_present lists.

### `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py` (CREATE)

Create the file at the declared path.

```text
from aiohttp import web
from navigator.views import BaseView
from navigator_auth.decorators import is_authenticated, user_session
from parrot.datacatalog.caller import CallerScope

async def source_allowed(caller: CallerScope, origin: str, slug: str, *, agent_id: str, attach: bool) -> bool:
    """Check current source access and optional attachment, raising on evaluator failure."""

@is_authenticated()
@user_session()
class AgentCatalogHandler(BaseView):
    """Authenticated agent-scoped catalog mutation."""
    async def patch(self) -> web.Response:
        """Authorize, resolve, atomically attach and report ordered source identities."""
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] An authorized SDK array returns ordered partitions after commit.
- [ ] Every status and opaque error matches §2.
- [ ] Repeating an attach after revocation fails before the store write or invalidation.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py::test_startup_hook_runs_and_handler_stays_authenticated`

## Test Specification

Implement AgentCatalogHandler.patch and the request-scoped source_allowed decision shared by readers. Verify the behavior at the entry points and boundaries named above.

## Completion Note

Record the changed files, validation outcome and any deviations when completing this task.
