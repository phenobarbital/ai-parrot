# TASK-6990: Bound Navigator selection and preserve HTTP failures

**Feature**: FEAT-1110 — Navigator tenant selection and crew scope guarantees
**Spec**: `sdd/specs/handlers-scope-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6989
**Assigned-to**: unassigned
**Discovered-from**: `issue:5f4de2dff2f8`
**Discovered-from**: `issue:0bcbc0b4e6c1`

## Context

Module 3 covers selector failure handling. Serializes edits in scope.py after TASK-6989. Writes only the resolver and its private timeout plus its own tests.
No selector deadline or authoring option exists in the constructor. The resolver has no per-instance logger. Use the existing module logger.

## Scope

**Ladder**: R4 · reuses `NavigatorTenantResolver.resolve` (verified: `packages/ai-parrot-server/src/parrot/handlers/scope.py:210`) · est. 22 LOC

- Bound uncached provider work.
- Exercise deadlines, denials, retry and defaults.

**Out of scope** — Changes to authorization policy, migrations, public APIs and files outside the table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | Bound uncached provider work |
| `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py` | MODIFY | Exercise deadlines, denials, retry and defaults |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Add import asyncio in scope.py. Reuse its logger, aiohttp.web, get_session, resolve_user_id and RequestScope. Tests already import asyncio, pytest, patch, AsyncMock, web, NavigatorTenantResolver and _request is local.

### Existing Signatures to Use

NavigatorTenantResolver(selector: ActiveProgramSelector).resolve(request: web.Request) -> RequestScope is async. The selector awaits (user_id, session_id) and returns str | None. The test helper _request(programs, user_id='alice') supplies a session.

### Does NOT Exist

No selector deadline or authoring option exists in the constructor. The resolver has no per-instance logger. Use the existing module logger.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/scope.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#NavigatorTenantResolver.resolve",
    "sym:packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py#test_dependency_outages",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#_session_memberships"
  ]
}
```

## Implementation Notes

A provider failure cannot become a successful empty choice. Keep the existing singleton fallback strictly after a successful lookup. Do not catch BaseException. Use a secret sentinel in ordinary error text and check it is absent from both response and logs. Existing successful scope comparisons already check the default gate.

## Implementation Blueprint

### Steps (in order)

1. Add the private deadline and bound only the awaited selector on cache misses so session handling and cached decisions keep their original behavior.
2. Let HTTP exceptions escape unchanged and log only the failed stage and exception class for an unexpected failure. Preserve causality and avoid leaking user data.
3. Remove the explicit may_author=True keyword because RequestScope already provides it. Keep custom resolver precedence.
4. Exercise failure paths with deterministic suspended coroutines and assert the resulting cache and logging behavior.

### `packages/ai-parrot-server/src/parrot/handlers/scope.py` (MODIFY)

Bound uncached provider work. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc '                    proposed = await self._selector(*key) if tenants else None' packages/ai-parrot-server/src/parrot/handlers/scope.py)
# Anchor: `                    proposed = await self._selector(*key) if tenants else None` (verified: packages/ai-parrot-server/src/parrot/handlers/scope.py:233)
import asyncio

_SELECTOR_TIMEOUT_SECONDS = 5.0

# At the proposed assignment inside the cache miss, preserve the surrounding branch.
proposed = None
if tenants:
    async with asyncio.timeout(_SELECTOR_TIMEOUT_SECONDS):
        proposed = await self._selector(*key)

# Before the existing broad handler, add except web.HTTPException: raise.
# FILL IN: track the lookup stage inside resolve for AC3.
# In the ordinary exception handler use the existing module logger.
logger.error("Navigator tenant lookup failed during %s (%s)", stage, type(error).__name__)
# Keep the chained generic 503. Omit only the redundant authoring keyword at return.
```

**Why** — A provider failure cannot become a successful empty choice. Keep the existing singleton fallback strictly after a successful lookup. Do not catch BaseException.

### `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py` (MODIFY)

Exercise deadlines, denials, retry and defaults. Match the verified anchor again after any earlier edits.

```python
# occurrences: 1 (verified: grep -Fxc 'async def test_dependency_outages() -> None:' packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py)
# Anchor: `async def test_dependency_outages() -> None:` (verified: packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py:161)
async def test_selector_deadline(caplog: pytest.LogCaptureFixture) -> None:
    """A suspended selection fails closed and leaves the request retryable."""
    request = _request(["A"])
    # FILL IN: patch the module deadline and await an unset Event under an outer timeout.
    # Check 503, TimeoutError cause, redacted log and successful same-request retry.

async def test_lookup_http_errors() -> None:
    """Session and selector HTTP responses reach the caller unmodified."""
    # FILL IN: use patch and AsyncMock to inject distinct HTTP errors per AC3.

async def test_selector_cancellation() -> None:
    """Caller cancellation does not trigger provider recovery."""
    # FILL IN: assert propagation, no 503 and no cached fallback.
```

**Why** — Use a secret sentinel in ordinary error text and check it is absent from both response and logs. Existing successful scope comparisons already check the default gate.

### FILL IN checklist

- [ ] Add the private deadline and bound only the awaited selector on cache misses so session handling and cached decisions keep their original behavior.
- [ ] Let HTTP exceptions escape unchanged and log only the failed stage and exception class for an unexpected failure. Preserve causality and avoid leaking user data.
- [ ] Remove the explicit may_author=True keyword because RequestScope already provides it. Keep custom resolver precedence.
- [ ] Exercise failure paths with deterministic suspended coroutines and assert the resulting cache and logging behavior.

## Acceptance Criteria

Covers: AC3, AC4, AC5

- [ ] HTTP exceptions from session retrieval or selection propagate unchanged, including status and headers. Other provider errors and selector deadline expiry log the failed stage and exception class once without sensitive data and raise the existing generic chained 503. Caller cancellation propagates.
- [ ] The selector has a five-second deadline on cache misses with memberships. Failures never populate the cache or trigger a fallback. Normal single-program fallback, stale selection denial, HTTP pinning, membership rechecks and per-turn WebSocket selection still pass.
- [ ] NavigatorTenantResolver omits the redundant may_author argument and retains the RequestScope default. Existing custom resolvers under either key take precedence and can still deny authoring.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py packages/ai-parrot-server/tests/integration/test_navigator_tenant_scope.py -q`

## Test Specification

Extend test_dependency_outages for redacted log, cause, and exact 503 reason. Assert HTTP exception identity and headers, same-request retry, no cache poisoning, cancellation, and default may_author. Keep revocation, pinning, WebSocket refresh and installation tests green.

## Agent Instructions

Work in the FEAT-1110 worktree. Check dependencies and verify each edit site before implementing.
Limit the diff to the declared files. Run the validation command using the worktree sources.
Finalize with the tested implementation commit and record resolution evidence across all linked tasks.
Do not close issues before integration.

## Completion Note

- Task: TASK-6990
- Feature: handlers-scope-tech-debt
- Implementation SHA: 86f6cb38a98b05577e26f358413e1e2418a1efdf
- Closed at (UTC): 2027-01-01T02:16:31+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 80s · Tokens: 85611 |
