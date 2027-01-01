---
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [navigator, tenancy, crew]
docs:
  policy: required
  pages: [wiki/server/handlers-and-manager.md]
  api_modules: [parrot.handlers.scope]
---

# Feature Specification: Navigator tenant selection and crew scope guarantees

**Feature ID**: FEAT-1110
**Date**: 2027-01-01
**Author**: Codex via sdd-fix
**Status**: approved

## 1. Motivation & Business Requirements

The delegated group `fixgroup:997415f582b8` covers seven findings from FEAT-989 and BRIEF-07d89a5ca3bb.
A selector can hang or turn a deliberate HTTP denial into a service outage. Operators also need to know
when their selector takes effect and which stored records remain visible when tenant selection changes.

### Goals

- Preserve the difference between the active write partition and opt-in read memberships.
- Bound provider latency and retain the original HTTP outcome without disclosing session data.
- Exercise the installed adapter through real consumers and explain deployment consequences.

### Non-Goals

No changes to default grants, group privilege rules, identity extraction, startup hooks, tenant storage
or schema. No automatic data movement, fallback across tenants or new host API.

## 2. Architectural Design

Keep the existing aiohttp resolver seam. A request with an authenticated subject and memberships consults
the server selector on a cache miss. Apply `asyncio.timeout` only around that await. Use a private
module constant of 5.0 seconds so tests can substitute a shorter deadline. This is a local default for
a session lookup. A timeout is a failed lookup, distinct from a successful return of None.
Preserve the HTTP cache key and WebSocket bypass. Recheck the selected program against current memberships.

Handle `web.HTTPException` before ordinary exceptions. Chain the original cause of a 503 for diagnosis
and log the stage and exception type with the existing logger. Exclude raw error text, stack traces,
identifiers, credentials and membership data. Keep cancellations outside the ordinary exception handler.
Use the existing authoring default. Hosts requiring a stricter policy install their own resolver.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Scope replacement | R6 | `RequestScope` — verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:51` | AC1 | update existing documentation and verify | ~5 |
| M2: Grant contracts | R6 | `scope_grants` — verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:346` | AC2 | update existing documentation and verify | ~14 |
| M3: Selector failure handling | R4 | `NavigatorTenantResolver.resolve` — verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:210` | AC3, AC4, AC5 | stdlib asyncio.timeout and typed exception handling | ~22 |
| M4: Crew tenant precedence | R6 | `resolve_session_tenant` — verified: `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:44` | AC6 | update existing documentation and verify | ~10 |
| M5: Crew routes | R6 | `CrewExecutionHistoryHandler._get_tenant_user` — verified: `packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py:130` | AC7 | update existing documentation and verify | ~8 |
| M6: Non-Studio privileges | R6 | `_app` — verified: `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py:35` | AC8 | consumer regression test | ~0 |
| M7: Host rollout | R6 | `Tenant and session handling` — verified: `wiki/server/handlers-and-manager.md:166` | AC9, AC10 | update existing documentation and verify | ~32 |

Totals: 7 modules — reuse 0 · stdlib/platform 1 · dependency 0 · single change 6 · new 0 · deferred 0 · est. new LOC 91

#### Interface Skeletons


### Module 1: Scope replacement

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/scope.py`
- **Responsibility**: (`issue:0c17fd78ba82`) edits only the class docstring. Show `replace(scope, tenant="B", tenants=frozenset())`
   and clearing both fields. The active nonempty tenant is automatically included.

### Module 2: Grant contracts

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/scope.py`
- **Responsibility**: (`issue:bca5f67cbbfd`, `issue:0c17fd78ba82`) preserves both keyword-only grant signatures. Add
   `test_replace_scope_memberships() -> None` to the request scope suite.

### Module 3: Selector failure handling

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/scope.py`
- **Responsibility**: (`issue:5f4de2dff2f8`, `issue:0bcbc0b4e6c1`) keeps `async def resolve(self, request: web.Request) -> RequestScope`
   and the constructor unchanged. Add `_SELECTOR_TIMEOUT_SECONDS = 5.0` and resolver regressions.

### Module 4: Crew tenant precedence

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py`
- **Responsibility**: (`issue:77f74e49f031`) updates crew module and function documentation only.

### Module 5: Crew routes

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py`
- **Responsibility**: (`issue:77f74e49f031`) corrects the history helper docstring and exercises three handlers in the
   existing crew tenancy suite, with real tenant resolution and isolated downstream operations.

### Module 6: Non-Studio privileges

- **Path**: `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py`
- **Responsibility**: (`issue:77f74e49f031`) adds a DataCatalogHandler regression using the adapter effects fixtures.

### Module 7: Host rollout

- **Path**: `wiki/server/handlers-and-manager.md`
- **Responsibility**: (`issue:0c17fd78ba82`, `issue:c579c02ee342`, `issue:d0fa9e58c936`) updates the existing handler wiki.

## 4. Test Specification

### Unit Tests

Cover clear, switch and implicit membership retention. Use both grant helpers. Simulate session and
selector HTTP failures, outage, cancellation and a suspended selector. Check the original HTTP exception
and headers, redaction, chained cause and retry on the same request after failure. Use a test-only short
deadline and an outer safety timeout. Keep success, revocation and no-program cases.

### Integration Tests

Use mocked aiohttp requests, real resolver installation and isolated manager methods. Confirm selected
program B reaches storage while the session claim and first program point elsewhere. Verify client mismatch
400 and unresolved 403 without storage calls. Test strict Boolean superuser against aliases and group
membership in the catalog. Keep the existing subprotocol preauth case that verifies 404 and bot lookup.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_request_scope.py
- packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py
- packages/ai-parrot-server/tests/unit/test_crew_tenancy.py
- packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py
- packages/ai-parrot-server/tests/integration/test_navigator_tenant_scope.py
- packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py::TestWsSubprotocolPreauth::test_valid_subprotocol_token_no_longer_401
markers: none

## 5. Acceptance Criteria

- [ ] **AC1** RequestScope explains that dataclasses.replace retains memberships and shows how to narrow them explicitly on switch and clear. The dataclass and normalization behavior stay intact.
- [ ] **AC2** Both grant helpers document all four keyword arguments and their Boolean returns, including the administrator boundary. Tests prove that explicit narrowing drops old read access while a tenant-only replacement preserves memberships.
- [ ] **AC3** HTTP exceptions from session retrieval or selection propagate unchanged, including status and headers. Other provider errors and selector deadline expiry log the failed stage and exception class once without sensitive data and raise the existing generic chained 503. Caller cancellation propagates.
- [ ] **AC4** The selector has a five-second deadline on cache misses with memberships. Failures never populate the cache or trigger a fallback. Normal single-program fallback, stale selection denial, HTTP pinning, membership rechecks and per-turn WebSocket selection still pass.
- [ ] **AC5** NavigatorTenantResolver omits the redundant may_author argument and retains the RequestScope default. Existing custom resolvers under either key take precedence and can still deny authoring.
- [ ] **AC6** The crew tenancy module and resolve_session_tenant describe installed resolver precedence, fail-closed behavior and the legacy fallback accurately. Their runtime behavior stays unchanged.
- [ ] **AC7** Execution history documentation and tests through the actual crew lookup, execution and history handlers establish that the selected tenant wins over legacy hints. Conflicting declarations and missing selections stop downstream calls.
- [ ] **AC8** A non-Studio handler using the installed adapter grants admin for the strict superuser flag, and denies Studio-only sources. Existing Studio decode and WebSocket authentication regressions remain intact.
- [ ] **AC9** The handler wiki shows explicit membership narrowing and the selector installation order in Main.configure, explains late configuration, resolver priority and arranging a restricted authoring gate.
- [ ] **AC10** The wiki explains the visibility change for crews, jobs and execution history on both resolver keys and gives operators a safe inventory, mapping, verification and rollback procedure without automatic migration or cross-tenant fallback.

## 6. Codebase Contract

### Verified Imports and Existing Signatures

- `asyncio.timeout` is available on Python 3.11+. The server requires Python >=3.11.5.
- `parrot.handlers.scope` exports RequestScope, both grant helpers and the Navigator resolver and installer.
  Both grants accept keyword-only tenant, visibility, allowed_groups and scope. The selector takes
  user and session IDs and returns an awaitable of str or None.
- `resolve_session_tenant(request, *, declared=None)` returns a tenant or raises an aiohttp error.
  `CrewHandler.get`, `CrewExecutionHandler.execute_crew` and `CrewExecutionHistoryHandler.get` call this
  path directly or through `_get_tenant_user`. DataCatalogHandler uses `_scope` then `_is_admin`.

### Does NOT Exist

There is no automatic re-installation on late AppKey assignment, no migration on tenant change and no
read-membership reset when replacing only tenant. There is no second session user decode in scope.py on dev.

### Edit Sites (Blueprint Anchors)

Verified against a4dd869561. Only these files may change.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `class RequestScope:` | `scope.py:51` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `def scope_grants(*, tenant: str \| None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope) -> bool:` | `scope.py:346` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `def scope_grants_read(` | `scope.py:365` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | `                    proposed = await self._selector(*key) if tenants else None` | `scope.py:233` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py` | MODIFY | `"""Session-derived tenant resolver for the crew handler surface (FEAT-446).` | `_tenancy.py:1` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/execution_history_handler.py` | MODIFY | `    async def _get_tenant_user(` | `execution_history_handler.py:130` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_request_scope.py` | MODIFY | `def test_scope_grants_read_matrix() -> None:` | `test_request_scope.py:161` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py` | MODIFY | `async def test_dependency_outages() -> None:` | `test_navigator_tenant_resolver.py:161` | 1 |
| `packages/ai-parrot-server/tests/unit/test_crew_tenancy.py` | MODIFY | `class TestInstalledResolver:` | `test_crew_tenancy.py:100` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_adapter_effects.py` | MODIFY | `async def test_studio_stays_global_without_a_selector() -> None:` | `test_navigator_tenant_adapter_effects.py:72` | 1 |
| `wiki/server/handlers-and-manager.md` | MODIFY | `### Tenant and session handling` | `handlers-and-manager.md:166` | 1 |

## 7. Implementation Notes & Constraints

Keep source changes local. Use existing async fixtures, pytest and aiohttp. Add no dependencies or public
symbols. For issues spanning tasks, record one resolution after all linked tasks finish, with all their
IDs and commits. Explain how each test and documentation path outside the reported file supports the issue.

## 8. Open Questions

None blocking. The five-second selector timeout is an implementation default, separate from session retrieval.

## 9. Design Research Cross-Check

Studio alone decodes the user in `studio/_base/__init__.py:102`. The current WebSocket test already
asserts HTTP 404 and the exact bot lookup in `test_saas_auth_hardening.py:226`. Preserve these checks.
The installer at `app.py:304` runs immediately after auth setup. Setting the key later has no automatic effect.

## 10. Documentation

Update the existing server handler wiki in place. Explain how to audit records under tenant_id, programs[0]
or global, validate ownership before an operator-led transfer and verify isolation before rollout.

## Worktree Strategy

One feature worktree `feat-FEAT-1110-handlers-scope-tech-debt` from origin/dev. Serialize M1 → M2 → M3
because they edit scope.py. Other modules use separate files and existing symbols. No exclusive resources.
