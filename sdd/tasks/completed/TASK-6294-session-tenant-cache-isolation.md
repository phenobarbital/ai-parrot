# TASK-6294: Correct HTTP tenant evaluation and explicit-identity cache isolation

**Feature**: FEAT-1001 — AbstractBot tenant isolation and resilience corrections
**Spec**: `sdd/specs/bots-abstract-tech-debt-3.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:98645ecb578c`
**Discovered-from**: `issue:e47f40cdbbd1`
**Claim actor**: `agent:sdd-fix:c96cfeed`

## Context

Implements M1 of FEAT-1001. The default HTTP PDP call silently uses tenant 1/1.
The explicit branch invalidates before checking but leaves a decision cached afterwards,
so a later HTTP check with the same username/groups can reuse a different role's result.
Falsy explicit usernames also trigger the evaluator's whole-cache invalidation behavior.

## Scope

**Ladder**: R6 · reuses AbstractBot.session (abstract.py:5708) and the existing real-PDP harness · est. 20 LOC.

- Forward the HTTP EvalContext's resolved tenant pair without truthiness defaults.
- Validate explicit usernames before cache access; invalidate only that user before and after evaluation.
- Preserve existing explicit failure handling and HTTP unexpected-error compatibility.
- Add real-PDP regressions and update the session docstring.

Not in scope: upstream evaluator edits, MFA enforcement, or ordinary HTTP role-cache redesign.
Do not resolve or expand into unclaimed `issue:589d68ffdf5c`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Existing session PDP branches and docstring |
| `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py` | MODIFY | Tenant and cross-branch authorization regressions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import pytest
from aiohttp import web
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT
from parrot.auth.permission import PermissionContext, UserSession, identity_eval_context
```

These already appear in the modified modules. Existing test helpers:
`_app(tmp_path, monkeypatch, policy: str = ALLOW_RB) -> web.Application`,
`_request(app, groups=None, headers=None)`, `_identity(groups=("rb_editors",),
roles=frozenset(), user_id="42", **metadata)`, `_enter(bot, **kwargs) -> bool`,
`_tenant_deny(app, org: int, client: int) -> None`.

Verified symbols:
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session` (:5708).
- `sym:packages/ai-parrot/src/parrot/auth/permission.py#identity_eval_context` (:280),
  returns `(ctx, org_id, client_id)`.
- `sym:packages/ai-parrot/src/parrot/auth/permission.py#permission_userinfo` (:219),
  assigns session.user_id to username.

Installed navigator_auth/abac/context.py: `_resolve_tenant` (:33), resolved tenant stored on
EvalContext (:148). It applies configured header trust and preserves zero IDs.
Installed evaluator.py: `invalidate_cache(self, user_id: str = None)` (:396) clears all when
user_id is falsy; `check_access(..., org_id: int = 1, client_id: int = 1)` (:411).

### Does NOT Exist

- `check_access(..., bypass_cache=True)` and `use_cache=False` are not supported.
- The evaluator's cache key does not include roles; do not assume it does.
- This dependency's evaluator does not enforce MFA/context assurance conditions.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#identity_eval_context",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#permission_userinfo"
  ]
}
```

## Implementation Blueprint

1. Change only the two PDP branches within session — preserve the existing public interface and context lifetime.
2. Require an explicit username that is a string with non-whitespace content — a falsy key globally clears cache.
3. Wrap explicit evaluation in username-scoped cleanup — prevent result leakage on both success and failure.
4. Forward resolved HTTP tenant IDs — the dependency already owns trusted tenant resolution.
5. Add real evaluator regressions — spies alone cannot demonstrate tenant denial or cache isolation.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)

Anchor `    async def session(` occurs once, verified at :5708. Within its explicit branch,
replace the existing `userinfo = eval_ctx.userinfo` through `check_access` block with:

```python
                        userinfo = eval_ctx.userinfo
                        username = userinfo.get("username")
                        if not isinstance(username, str) or not username.strip():
                            raise web.HTTPUnauthorized(reason="Invalid authorized identity username")
                        evaluator.invalidate_cache(username)
                        try:
                            result = evaluator.check_access(
                                eval_ctx,
                                _ResourceType.AGENT,
                                self.name,
                                "agent:chat",
                                org_id=org_id,
                                client_id=client_id,
                            )
                        finally:
                            evaluator.invalidate_cache(username)
```

Within the default branch's existing `check_access` call, append:

```python
                            org_id=eval_ctx.org_id,
                            client_id=eval_ctx.client_id,
```

The existing `_ResourceType`, `_EvalContext`, and `web` imports remain unchanged. No await belongs
between invalidation, evaluation and cleanup. Update the session docstring to explain the tenant
and explicit cache behavior; retain the current absence-of-PDP and error compatibility descriptions.

### `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py` (MODIFY)

Anchor `async def test_explicit_identity_role_revocation_not_cached(bot, tmp_path, monkeypatch):`
occurs once, verified at :268. Add tests alongside this existing cache/tenant section, preserving it.

```python
async def test_http_session_resolved_tenant_denial(bot, pdp_app) -> None:
    """HTTP userinfo tenant scopes the real evaluator decision."""
    _tenant_deny(pdp_app, 2, 2)
    request = _request(pdp_app, ["rb_editors"])
    request[SESSION_OBJECT][AUTH_SESSION_OBJECT].update(org_id=2, client_id=2)
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=request, app=pdp_app)
```

FILL IN checklist, bounded by the spec test matrix:
- [ ] Parameterize tenant cases for 0/0, 3/3, and missing pair; test trusted/untrusted header precedence.
- [ ] Reuse ALLOW_ROLE_ADMIN and the same user ID/groups/tenant across explicit and HTTP calls.
      Assert explicit-admin → HTTP-no-role denies, and explicit-no-role → HTTP-admin allows.
- [ ] Assert malformed explicit usernames (`""`, whitespace, None, non-string) deny before any
      invalidation or check_access call; keep an unrelated cache entry intact.
- [ ] Force check_access to raise; assert cleanup uses the same nonempty username and the session denies.
- [ ] Add types/docstrings to new test functions and verify all existing compatibility cases.

## Acceptance Criteria

- [ ] Spec AC1–AC5 pass with real policy decisions and no live service calls.
- [ ] Tenant zero is preserved and trusted-header logic is not reimplemented in AbstractBot.
- [ ] No explicit decision remains cached for later HTTP calls; errors also clean up.
- [ ] No empty username can trigger global cache invalidation.
- [ ] Black and ruff checks pass for changed files; no upstream dependency is edited.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py -q`

## Implementation Notes

Work only in `feat-FEAT-1001-bots-abstract-tech-debt-3`. Use the shared venv with
`PYTHONPATH=packages/ai-parrot/src`. Save logs under the main checkout's
`artifacts/logs/FEAT-1001/`. Do not modify the main checkout or install dependencies.
Finalize through `parrot sdd task finalize` with real evidence and implementation HEAD.
Leave issue closure to `$sdd-done FEAT-1001` using actor `agent:sdd-fix:c96cfeed`.

## Completion Note

- Task: TASK-6294
- Feature: bots-abstract-tech-debt-3
- Implementation SHA: a237e5aba7cf8f2488a564f0670318cce95b1cd0
- Closed at (UTC): 2026-12-09T17:36:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 287.49s · Tokens: 1885362 in / 8198 out |
