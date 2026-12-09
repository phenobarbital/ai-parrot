---
type: feature
base_branch: dev
projects: []
tags: [bots, authorization, resilience, ledger-fix]
docs:
  policy: none
  pages: []
claim_actor: agent:sdd-fix:c96cfeed
ledger_issues:
  - issue:98645ecb578c
  - issue:e47f40cdbbd1
  - issue:1958245eeb41
---

# Feature Specification: AbstractBot tenant isolation and resilience corrections

**Feature ID**: FEAT-1001
**Date**: 2026-12-09
**Author**: Codex
**Status**: approved

Approval basis: explicit `$sdd-fix fixgroup:1ad9539cb5b1` invocation authorizes
the planner-selected SDD repair scope. This is a bounded corrective specification.

## 1. Motivation & Business Requirements

The selected ledger group reports authorization and fallback defects in
`packages/ai-parrot/src/parrot/bots/abstract.py`. Resolve these claimed issues:

- `issue:98645ecb578c`: HTTP-session PDP calls omit the tenant pair already resolved by EvalContext.
- `issue:e47f40cdbbd1`: explicit-identity results remain cached for a subsequent HTTP request
  with the same username/groups but different roles; an empty username causes global invalidation.
- `issue:1958245eeb41`: a secondary BudgetError is masked by the primary error, and invalid
  non-dict resilience values survive construction.

Out of scope: upstream evaluator cache-key redesign (`issue:589d68ffdf5c`, not claimed),
MFA enforcement (`issue:e4a30c5d889b`, released with upstream evidence), stream fallback redesign,
dependency installation/upgrades, and changing the default branch's unexpected-error fail-open policy.

## 2. Architectural Design

Keep the existing public interfaces and modify their call sites in AbstractBot.
Use the HTTP EvalContext's `org_id` and `client_id` directly in `check_access`, preserving
zero as a valid identifier. Tenant resolution and trusted-header policy stay in navigator_auth.

For explicit identities, require a nonempty, non-whitespace string username before invalidating.
Invalidate that username immediately before evaluation and again in a `finally` block immediately
after it. Both calls and evaluation are synchronous: introduce no await between them. This bounds
the explicit branch's cache lifetime and prevents both cached allows and cached denies leaking to
later HTTP checks. Evaluation/cleanup errors on this branch continue to deny access.
Do not invalidate ordinary HTTP decisions globally or redesign the upstream key.

Validate explicit non-None resilience inputs with `ResiliencePolicy.model_validate`; None remains
the opt-out, an omitted argument preserves the class declaration, and a model instance retains identity.
Catch `BudgetError` and `asyncio.CancelledError` before the secondary's generic Exception handler,
re-raising the original exception. Ordinary secondary failures retain primary-error chaining.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 session isolation | R6 | AbstractBot.session, abstract.py:5708; existing identity PDP harness | AC1–AC5 | existing branch edits and docstring | 20 |
| M2 resilience boundaries | R6 | ResiliencePolicy, clients/models.py:26; existing FakeClient harness | AC6–AC9 | validation and exception clauses | 8 |

Only three implementation files are declared:
`packages/ai-parrot/src/parrot/bots/abstract.py`,
`packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py`, and
`packages/ai-parrot/tests/bots/test_resilience_policy.py`.
Both modules modify abstract.py, so M2 follows M1. No new public interfaces or files.
Neither module carries a mechanical targeted-writer Delegation Contract; the detached SDD worker
implements the bounded branches and regression cases from the task blueprints.

### M1: session isolation

Keep the existing `async def session(self, ctx=None, *, request=None, app=None, llm=None,
user_id=None, session_id=None, authorized_identity=None, **ctx_kwargs)` interface and annotations.
Add tenant kwargs to the default PDP call; guard and bound the explicit branch's cache lifetime.
Update its docstring to describe the corrections without claiming MFA enforcement.

### M2: resilience boundaries

Keep `AbstractBot.__init__`'s kwargs interface and
`async def _switch_to_secondary(self, secondary: AbstractClient, client: AbstractClient,
method: str, primary_err: Exception, **llm_kwargs: Any) -> Any`.
Document that secondary budget/cancellation errors propagate, while other secondary errors chain.

## 4. Test Specification

Use the real installed PDP through the existing `_app`, `_request`, `_identity`, `_enter`,
and `_tenant_deny` helpers. Audit I/O stays mocked as in the existing tests.

| Behavior | Required regression |
|---|---|
| HTTP tenant deny | Global group allow + tenant 2/2 deny rejects HTTP userinfo tenant 2/2; 3/3 allows |
| Zero/default tenants | 0/0 deny is enforced; missing pair retains 1/1 semantics |
| Header trust | Trusted configured headers affect tenant; untrusted headers cannot override userinfo |
| Cache crossover | Same username/groups/tenant: explicit privileged allow then HTTP unprivileged deny; explicit deny then HTTP privileged allow |
| Cleanup | Explicit evaluator failure still performs username-scoped cleanup and fails closed |
| Empty username | Empty/whitespace/non-string explicit username fails closed before any invalidation/evaluation; no global clear |
| Resilience types | None, omission, valid dict/model accepted; string/list/number/object and invalid dict rejected at construction |
| Secondary budgets | BudgetExhausted and another BudgetError subclass from secondary invocation/entry propagate unchanged |
| Cancellation/chaining | Secondary cancellation propagates; ordinary failure keeps primary error with secondary cause |

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py
- packages/ai-parrot/tests/bots/test_resilience_policy.py
- packages/ai-parrot/tests/bots/test_resilience_stream.py
markers: none

## 5. Acceptance Criteria

- [ ] AC1: HTTP PDP receives the resolved tenant pair, including zeros; tenant-specific denies apply.
- [ ] AC2: Existing navigator_auth tenant precedence and header-trust settings remain authoritative.
- [ ] AC3: Explicit-identity cache results cannot influence a later HTTP check for the same cache key.
- [ ] AC4: Invalid explicit usernames fail closed without global invalidation; cleanup runs on success/error.
- [ ] AC5: Existing explicit identity validation, no-PDP behavior, and default evaluator-error compatibility pass.
- [ ] AC6: Explicit resilience inputs validate during construction; omitted class policy and explicit None retain semantics.
- [ ] AC7: Secondary BudgetError subclasses and cancellation propagate unchanged without another provider attempt.
- [ ] AC8: Ordinary secondary failures still raise the primary exception chained from the secondary.
- [ ] AC9: Focused policy/stream/session tests and changed-file black/ruff checks pass.
- [ ] AC10: No installed dependency changes, new public API, general role-cache fix, or MFA enforcement claim.

## 6. Codebase Contract

Verified on base `8cb7323ff08034c882f37a46f7928ca70d372095`; anchors were rechecked after ID allocation.

### Verified Imports

```python
import asyncio
import pytest
from aiohttp import web
from parrot.clients.models import ResiliencePolicy
from parrot.core.exceptions import BudgetError, BudgetExhausted, BudgetUnsupported
from parrot.auth.permission import PermissionContext, UserSession, identity_eval_context
from parrot.bots.basic import BasicBot
```

`abstract.py` already imports asyncio, BudgetError, ResiliencePolicy and identity_eval_context.
`identity_eval_context` at auth/permission.py:280 returns `(ctx, org_id, client_id)`.
`permission_userinfo` at :219 uses session.user_id as username.
The installed navigator_auth EvalContext stores resolved tenant values in `org_id`/`client_id`.
PolicyEvaluator.check_access accepts `org_id=1, client_id=1`; invalidate_cache(user_id=None)
clears the whole cache for a falsy argument. These are dependency contracts to verify, not edit targets.

### Does NOT Exist

- No per-call `bypass_cache` or `use_cache` parameter on installed PolicyEvaluator.check_access.
- No MFA/assurance forwarding or context-condition serialization in that evaluator.
- No separate resilience model under `parrot.models.resilience`; it lives in `parrot.clients.models`.

### Edit Sites

| File | Action | Verbatim anchor | Line | Occurrences |
|---|---|---|---|---|
| packages/ai-parrot/src/parrot/bots/abstract.py | MODIFY | `    async def session(` | 5708 | 1 |
| packages/ai-parrot/src/parrot/bots/abstract.py | MODIFY | `        if "resilience" in kwargs:` | 716 | 1 |
| packages/ai-parrot/src/parrot/bots/abstract.py | MODIFY | `    async def _switch_to_secondary(` | 1560 | 1 |
| packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py | MODIFY | `async def test_explicit_identity_role_revocation_not_cached(bot, tmp_path, monkeypatch):` | 268 | 1 |
| packages/ai-parrot/tests/bots/test_resilience_policy.py | MODIFY | `def test_resilience_kwarg_overrides_class_attr():` | 87 | 1 |
| packages/ai-parrot/tests/bots/test_resilience_policy.py | MODIFY | `async def test_secondary_failure_raises_primary_error():` | 157 | 1 |

## 7. Implementation Notes & Constraints

Preserve async behavior and avoid new awaits within explicit cache invalidation/evaluation/cleanup.
Use the shared venv with worktree `PYTHONPATH=packages/ai-parrot/src`; never sync or modify it.
Use existing installed dependencies only. Tests exercise a real evaluator and fake LLM clients.
Logs go under the main checkout's `artifacts/logs/FEAT-1001/`.

The intentional behavior change is denial under the actual HTTP tenant instead of default 1/1.
Default HTTP role-revocation caching still requires the separate upstream cache-key fix.
Explicit-cache cleanup trades cache reuse for authorization isolation without modifying dependency state globally.

## 8. Open Questions

None for this bounded scope. Upstream MFA work is released, not silently included.

## 9. Design Research Cross-Check

Skipped: corrective ledger specification with verified call sites; independent implementation review
remains required in the worker workflow. No design review is claimed as passed.

## 10. Documentation

Policy: none. Update the modified method docstrings within their tasks; no new public interface.

## Worktree Strategy

Provision `feat-FEAT-1001-bots-abstract-tech-debt-3` using `parrot sdd worktree ensure`
after publishing the spec/tasks to origin/dev. Implement only in that worktree.
The three issue claims stay with `agent:sdd-fix:c96cfeed` for `$sdd-done FEAT-1001`.
Never close an issue merely because its task has been filed.
