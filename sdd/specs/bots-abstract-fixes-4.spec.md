---
type: feature
base_branch: dev
projects: []
tags: [bots, authorization, pbac, ledger-fix]
docs:
  policy: required
  pages:
    - wiki/security/pbac-guardrails.md
  api_modules:
    - parrot.auth.session_pdp
claim_actor: agent:sdd-fix:76e3f2dd
ledger_issues:
  - issue:589d68ffdf5c
  - issue:e4a30c5d889b
---

# Feature Specification: Fresh and assurance-aware PDP decisions in AbstractBot.session()

**Feature ID**: FEAT-1005
**Date**: 2026-12-10
**Author**: Claude (`/sdd-fix fixgroup:3a504679ad30`)
**Status**: approved
**Target version**: next ai-parrot minor

Approval basis: the owner ran `/sdd-fix fixgroup:3a504679ad30` and then asked for the group to
"run as a SDD lane" after both root causes were shown to live in navigator-auth. That authorizes
an ai-parrot-side correction of `AbstractBot.session()`. The upstream navigator-auth fixes stay
out of scope (§1 Non-Goals).

---

## 1. Motivation & Business Requirements

### Problem Statement

`AbstractBot.session()` asks the shared navigator-auth `PolicyEvaluator` (`app["abac"]._evaluator`)
whether the caller may run `agent:chat` on `agent:<bot.name>`. Two defects in the installed
evaluator (navigator-auth 0.29.0, `uv.lock`; floor `>=0.28.8`) leak through that check. Both
were reproduced on 2026-12-10 against a real `setup_pbac` PDP:

- **`issue:589d68ffdf5c` (vulnerability, major): a revoked role stays authorized.**
  `PolicyEvaluator._make_cache_key` keys a decision on username, groups, resource, action,
  environment, tenant pair, token scopes and OAuth client uid, but **not roles**. A user allowed
  through a role keeps that allow after the role is revoked, until the entry expires
  (`setup_pbac` default TTL: 30 s). Reproduction: role `agent_admin` allowed, then the same
  username and groups with `roles: []` returned `allowed=True, cached=True`, and after
  `invalidate_cache("u1")` returned `allowed=False`. The FEAT-1001 explicit-identity branch already
  invalidates around its check. The default HTTP-session branch does not.
- **`issue:e4a30c5d889b` (feature gap, minor): MFA conditions are not enforced.** The Rust engine's
  `ConditionSpec` only knows `environment` and `is_manager`. `_build_user_context` sends only
  username, groups and roles, and the policy serializer drops `conditions.context`. A policy with
  `conditions: {context: {mfa: true}}` therefore allowed a user without MFA. Reproduction:
  `allowed=True`, `matched_policy="allow_mfa_only"`, and the loaded policy's `conditions`
  was `{"mfa": True}`.

### Goals

- G1: Every PDP decision `session()` takes is evaluated fresh. It is never served from the
  evaluator cache and never left in it, on both the HTTP-session branch and the explicit-identity
  branch.
- G2: An allow decision whose winning policy carries an assurance condition (`mfa`, `amr`,
  `auth_method`) that the evaluation context does not satisfy is turned into a denial.
- G3: The two helpers that do this are plain functions in `parrot.auth`, so the other
  `check_access` callers can adopt them later without copying code.
- G4: `wiki/security/pbac-guardrails.md` describes the new behavior and drops the two "known
  limitations" it replaces.

### Non-Goals (explicitly out of scope)

- Fixing navigator-auth itself: adding roles or assurance to `_make_cache_key`, forwarding
  `mfa`/`amr`/`auth_method` to the engine, adding context conditions to `rs_pep`'s
  `ConditionSpec`, or serializing `conditions.context`. That is a navigator-auth change and
  release.
- Raising the navigator-auth version floor or changing `uv.lock`.
- The other `evaluator.check_access` callers. They share both gaps but are not part of this
  ledger group: `parrot/auth/agent_guard.py`, `auth/resolver.py`, `auth/dataplane_guard.py`,
  `auth/dataset_guard.py`, `bots/guardrails/builtin/pbac.py`, `datacatalog/caller.py`, and the
  ai-parrot-server handlers `agent.py`, `bots.py`, `chat.py`, `stream.py`, `studio/_base/_pbac.py`
  and `services/connection_authorization.py`.
- Context conditions other than the three assurance keys. They stay unenforced, exactly as today.
- Carrying an assurance level on `PermissionContext` / `UserSession`. Explicit identities have
  none, so they never satisfy an assurance condition (§7).
- Changing the HTTP branch's fail-open posture on evaluator errors.
- Deferred: re-evaluating without the winning policy, so that a policy whose assurance condition
  is unmet falls through to a lower-priority allow. Only navigator-auth's engine can do that
  correctly. Worth building once the upstream engine evaluates context conditions itself, at
  which point M2 can be retired.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f925d870fbf252a5bdf0ec1023f699d70bb2419bb4aeab7de680fb7d7dcb73ac evaluation_digest=sha256:4a580fdd302cf2ffe67eb5cba3473181f2b3573db528e10082f20bb7856f45e6 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

A new module, `parrot/auth/session_pdp.py`, holds two duck-typed helpers. It needs no navigator-auth
import, so it loads without the optional dependency. `AbstractBot.session()` calls them on both
branches:

1. **`check_access_fresh(evaluator, eval_ctx, …)`**. It derives the user component the evaluator
   puts in its cache key, exactly as navigator-auth's `check_access` does: `userinfo["username"]`,
   else `userinfo["user_id"]`, else `"anonymous"`, and also `"anonymous"` when `userinfo` is
   missing, empty, or raises `AttributeError`/`TypeError` on `.get`; the result is `str()`-ed. It
   then calls `evaluator.invalidate_cache(<user>)` immediately before `check_access` and again in a
   `finally:` immediately after. With no `await` between the three calls, nothing else on the event
   loop can read or write that user's entries in between. When the user component is the empty
   string, which `invalidate_cache` treats as "clear everything", it clears the whole cache
   (`invalidate_cache()`) instead, before and after. That is the only way to drop the bucket every
   empty-username caller shares.
2. **`unmet_assurance_conditions(evaluator, result, eval_ctx)`**. For an allowed `result` whose
   `matched_policy` is a non-empty `str`, it collects every loaded policy with that name
   (`evaluator._index.all()`). Names can repeat, so every same-named policy counts, whatever its
   effect. It returns the assurance keys whose condition the context does not satisfy, under the
   rules in §2 Data Models. Values are read with `getattr(eval_ctx, key, None)`, **never**
   `eval_ctx[key]` (§6 Does NOT Exist).

`session()` then:

- **explicit branch**: keeps its username validation, so a non-`str` or blank username is still a
  401 before any cache access. It replaces its inline `invalidate → check → invalidate` block with
  `check_access_fresh(...)`, passing the tenant pair from `identity_eval_context`.
- **HTTP-session branch**: builds the `EvalContext` as today and calls `check_access_fresh(...)`
  with `org_id=eval_ctx.org_id, client_id=eval_ctx.client_id`.
- **both branches**: after an allow, call `unmet_assurance_conditions(...)`. A non-empty result
  logs `PBAC: access denied for user=%s agent=%s reason=unmet assurance %s (policy %s)` at INFO and
  raises `web.HTTPUnauthorized(reason=f"Access denied to agent '{self.name}'")`. The reason does
  not name the policy or the keys. Both helper calls stay inside the existing `try:`, so an
  exception from either one (including a missing `_index`) takes the existing per-branch path:
  HTTP warns and fails open, explicit fails closed with a 401.

### Component Diagram
```
AbstractBot.session()
   ├─ explicit identity ─→ identity_eval_context() ─┐
   └─ HTTP session ──────→ EvalContext(...) ────────┤
                                                    ▼
                         session_pdp.check_access_fresh()
                            invalidate_cache(user) → evaluator.check_access() → invalidate_cache(user)
                                                    ▼
                         session_pdp.unmet_assurance_conditions()
                            evaluator._index.all() → policy.conditions vs getattr(eval_ctx, key)
                                                    ▼
                         allow │ 401 (policy deny or unmet assurance)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractBot.session` (`bots/abstract.py:5756`) | modifies | both PDP branches call the two helpers |
| navigator-auth `PolicyEvaluator.check_access` / `.invalidate_cache` | uses (dependency) | unchanged; called through the helper |
| navigator-auth `PolicyIndex.all()` via `evaluator._index` | uses (dependency, private) | read-only policy lookup by name |
| `identity_eval_context` (`auth/permission.py:280`) | uses | unchanged |
| `wiki/security/pbac-guardrails.md` | updates | §"Agent-session check…" and its Fail modes / Known limitations |

### Data Models

No Pydantic model is added. The assurance rules, for one policy's `conditions` mapping (a
non-`Mapping` `conditions` counts as `{}`):

| Key | Condition value | Satisfied when (context value = `getattr(eval_ctx, key, None)`) |
|---|---|---|
| `mfa` | truthy | context value `is True` |
| `mfa` | falsy (`false`, `0`, `null`, `""`) | always: no requirement |
| `auth_method` | `str` | context value `== ` condition |
| `auth_method` | non-empty `list`/`tuple`/`set`/`frozenset` | context value `in` condition |
| `auth_method` | `None` or empty collection | always |
| `auth_method` | any other type | never (malformed fails closed) |
| `amr` | `str` | context value is a `list`/`tuple`/`set`/`frozenset` containing it |
| `amr` | non-empty `list`/`tuple`/`set`/`frozenset` | context value is such a collection and shares at least one element |
| `amr` | `None` or empty collection | always |
| `amr` | any other type | never |

A missing context value (`None`) never satisfies a requirement. This is deliberately stricter than
navigator-auth's Python `ResourcePolicy.evaluate_conditions`, which skips a key whose context value
is `None`. The comparison rules otherwise follow it: equality for a scalar, membership for a list.

**Amendment (TASK-6317, issue:c7ef827ec5ab, issue:5034f4ec9cea).** The context value is
`getattr(eval_ctx, key, None)` with two corrections for navigator-auth 0.29.0's `EvalContext`:

- `amr`: the context has no `amr` attribute, so a `None` attribute falls back to the `amr` entry of
  `eval_ctx.userinfo` (a mapping or an attribute object). An attribute that is set wins.
- `mfa`: the context stores `bool(userinfo["mfa"])`. When the attribute is `True` and the userinfo
  carries an `mfa` entry, that raw entry is the context value, so only a literal `True` satisfies
  the condition. The userinfo never grants what the attribute does not.

`auth_method` gets no fallback: navigator-auth copies it onto the context unchanged.

### New Public Interfaces

```python
# packages/ai-parrot/src/parrot/auth/session_pdp.py  (new)
ASSURANCE_CONDITION_KEYS: tuple[str, ...] = ("mfa", "amr", "auth_method")

def evaluator_cache_user(eval_ctx: Any) -> str: ...
def check_access_fresh(evaluator: Any, eval_ctx: Any, resource_type: Any, resource_name: str,
                       action: str, *, org_id: int, client_id: int) -> Any: ...
def unmet_assurance_conditions(evaluator: Any, result: Any, eval_ctx: Any) -> tuple[str, ...]: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: `session_pdp` helpers | R7 | `PolicyEvaluator.invalidate_cache` / `.check_access` / `._index.all()` — verified in installed navigator-auth 0.29.0 `abac/policies/evaluator.py`. Nothing in ai-parrot derives the evaluator cache user or inspects a matched policy's context conditions: no `evaluator_cache_user` / `unmet_assurance_conditions` (query: `git grep -n "invalidate_cache\|matched_policy" packages/*/src`) | G1, G2, G3, AC1–AC6 | 1 constant, 3 functions | ~90 |
| M2: `session()` wiring | R6 | `AbstractBot.session` — verified: `bots/abstract.py:5756`; existing explicit-branch cache block `abstract.py:5846` | G1, G2, AC1–AC9 | call-site edits + docstring | ~25 |
| M3: wiki update | R6 | `wiki/security/pbac-guardrails.md:103` section "Agent-session check and host-authorized identity (FEAT-975)" | G4, AC10 | prose | — |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 1 · deferred 1 · est. new LOC ~115

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that
  is not here goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | signatures in §2, rules in §2 Data Models, cache-user derivation in §2 Overview | — |
| M2 | no | — | security-sensitive control flow in a 7k-line file; must keep the per-branch error paths intact |
| M3 | yes | §10 lists the exact edits | — |

### Module 1: `session_pdp` helpers
- **Path**: `packages/ai-parrot/src/parrot/auth/session_pdp.py`
- **Responsibility**: fresh (cache-isolated) PDP evaluation and assurance-condition inspection.
  Duck-typed, with no module-level navigator-auth import and no I/O. Logging goes through
  `logging.getLogger("parrot.auth.session_pdp")`, and nothing is logged on the happy path.
- **Depends on**: navigator-auth at runtime (objects passed in only)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/auth/session_pdp.py  (new)
  """Fresh and assurance-aware PDP decisions for AbstractBot.session() (FEAT-1005)."""
  ASSURANCE_CONDITION_KEYS: tuple[str, ...] = ("mfa", "amr", "auth_method")

  def evaluator_cache_user(eval_ctx: Any) -> str:
      """User component navigator-auth's PolicyEvaluator puts in its cache key for ``eval_ctx``.

      Mirrors ``PolicyEvaluator.check_access``: ``userinfo["username"]``, else ``userinfo["user_id"]``,
      else ``"anonymous"`` (also for a missing/empty userinfo or an AttributeError/TypeError), as ``str``.
      """

  def check_access_fresh(
      evaluator: Any, eval_ctx: Any, resource_type: Any, resource_name: str, action: str,
      *, org_id: int, client_id: int,
  ) -> Any:
      """Evaluate one decision that is neither read from nor left in the evaluator's cache.

      Invalidates the user's entries (``evaluator_cache_user``) immediately before ``check_access``
      and, in ``finally``, immediately after; an empty user component clears the whole cache
      instead. No await between the calls. Returns the evaluator's result unchanged and re-raises
      its exceptions after the cleanup.
      """

  def unmet_assurance_conditions(evaluator: Any, result: Any, eval_ctx: Any) -> tuple[str, ...]:
      """Assurance keys of the policy that allowed ``result`` that ``eval_ctx`` does not satisfy.

      Returns ``()`` when ``result.allowed`` is falsy or ``result.matched_policy`` is not a non-empty
      ``str``. Otherwise inspects every policy in ``evaluator._index.all()`` with that name and
      returns the unmet keys in ``ASSURANCE_CONDITION_KEYS`` order, without duplicates.

      Raises:
          AttributeError: ``evaluator`` has no ``_index`` (navigator-auth API drift).
      """
  ```

### Module 2: `session()` wiring
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`
- **Responsibility**: route both PDP branches through M1. Keep the signature
  `async def session(self, ctx=None, *, request=None, app=None, llm=None, user_id=None,
  session_id=None, authorized_identity=None, **ctx_kwargs)` unchanged. Update the docstring: replace
  the "Explicit-identity cache isolation" paragraph with one covering both branches, and add an
  "Assurance conditions" paragraph.
- **Depends on**: Module 1
- **Interface Skeleton**: unchanged signature. The new import line sits next to the existing
  `from ..auth.permission import PermissionContext, identity_eval_context`:
  ```python
  from ..auth.session_pdp import check_access_fresh, unmet_assurance_conditions
  ```

### Module 3: wiki update
- **Path**: `wiki/security/pbac-guardrails.md`
- **Responsibility**: see §10.
- **Depends on**: Module 2 behaviour

---

## 4. Test Specification

The session-level tests use the real installed PDP through `setup_pbac`, as
`test_session_authorized_identity.py` does: audit I/O replaced with `MagicMock`, a real `BaseBot`,
a real aiohttp request carrying the HTTP session. Reuse that file's `_app`, `_identity`, `_enter`
and `bot` helpers by import. Write a local request helper that puts `roles`, `mfa`, `auth_method`
and `amr` into the session userinfo. Cache state is observed through the public
`evaluator.get_stats()` (`cache_size`, `cache_hits`) or by recording `invalidate_cache` calls.

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_cache_user_mirrors_evaluator` | M1 | username, then user_id, then "anonymous"; empty / missing / non-mapping userinfo → "anonymous"; `username: None` → "None"; result always `str` |
| `test_fresh_check_invalidates_before_and_after` | M1 | records `invalidate_cache(<user>)` → `check_access` → `invalidate_cache(<user>)` in that order |
| `test_fresh_check_cleans_up_on_error` | M1 | `check_access` raises → second invalidate still runs, original exception propagates |
| `test_fresh_check_empty_user_clears_all` | M1 | user component `""` → `invalidate_cache()` with no argument, before and after |
| `test_fresh_check_keeps_other_users_entries` | M1 | real evaluator: user B's cached decision still hits after a fresh check for user A |
| `test_assurance_not_allowed_or_unnamed` | M1 | denied result, `matched_policy` `None` / `""` / non-`str` → `()` and `_index` not touched |
| `test_assurance_mfa_rules` | M1 | `mfa: true` vs context `True` / `False` / missing; `mfa: false` imposes nothing |
| `test_assurance_auth_method_rules` | M1 | str equality, collection membership, `None`/empty = no requirement, malformed type = unmet, missing context value = unmet |
| `test_assurance_amr_rules` | M1 | str containment, collection overlap, non-collection context value = unmet, empty = no requirement |
| `test_assurance_same_named_policies` | M1 | two policies share the matched name → union of unmet keys, `ASSURANCE_CONDITION_KEYS` order, no duplicates |
| `test_assurance_non_assurance_conditions_ignored` | M1 | a policy with only `ip_addr` / custom context conditions → `()` |
| `test_assurance_missing_index_raises` | M1 | evaluator without `_index` → `AttributeError` |
| `test_assurance_reads_attribute_not_item` | M1 | real `EvalContext` with userinfo `mfa: True` satisfies `mfa: true` (guards the `eval_ctx["mfa"]` trap) |

### Integration Tests

| Test | Description |
|---|---|
| `test_http_role_revocation_not_cached` | HTTP session: role-granted allow, then same username/groups without the role → 401 within the TTL |
| `test_http_role_grant_not_cached` | HTTP session: deny, then the role is granted → allowed within the TTL |
| `test_http_session_leaves_no_cache_entry` | after `session()` (allow, deny and evaluator error) the evaluator holds no entry for that user (`get_stats()["cache_size"]` back to the pre-call value for a fresh cache) |
| `test_http_mfa_required_denied_without_mfa` | policy `conditions.context.mfa: true`, session userinfo without `mfa` → 401; the reason names the agent and not the policy |
| `test_http_mfa_required_allowed_with_mfa` | same policy, session userinfo `mfa: True` → allowed |
| `test_http_auth_method_condition` | `auth_method: [totp, webauthn]`: `totp` allowed, `password` / missing → 401 |
| `test_explicit_identity_never_satisfies_assurance` | explicit `PermissionContext` against an `mfa: true` policy → 401, with and without a request |
| `test_deny_policy_with_assurance_unchanged` | a deny-effect policy with `mfa: true` still denies a user with MFA (no change) |
| `test_inspection_error_follows_branch_fail_mode` | an `_index` lookup that raises: HTTP branch warns and allows (today's fail-open), explicit branch → 401 |
| `test_no_pdp_still_fail_open` | no `app["abac"]` → no check, unchanged |

Existing regressions that must stay green: all of `test_session_authorized_identity.py`
(explicit-branch username validation before any cache access, cleanup on evaluator error, tenant
pair forwarding) and `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py`.

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/auth/test_session_pdp.py
- packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py
- packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py
- packages/ai-parrot/tests/docs/test_session_pdp_docs.py
markers: none

### Validation Notes

> Run from the feature worktree with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`
> (the shared venv is editable-installed against the main checkout). Never `uv sync` there.

### Test Data / Fixtures

```python
ALLOW_ROLE_ADMIN = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_role_admin
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      roles: ["agent_admin"]
    priority: 1
"""

ALLOW_MFA_ONLY = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_mfa_only
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    conditions:
      context:
        mfa: true
    priority: 1
"""
```

---

## 5. Acceptance Criteria

- [ ] AC1: On the HTTP-session branch, a revoked role is denied and a granted role is allowed on the
      very next `session()` call, with no wait for the cache TTL.
- [ ] AC2: After `session()` returns or raises, on either branch, the evaluator holds no cache entry
      for that user. Other users' entries are untouched, except when the user component is empty
      (whole-cache clear, documented).
- [ ] AC3: The explicit branch still rejects a non-`str` / blank username with a 401 before any
      `invalidate_cache` or `check_access` call.
- [ ] AC4: An allowed decision whose winning policy has an unmet `mfa`, `amr` or `auth_method`
      condition (rules in §2 Data Models) becomes `web.HTTPUnauthorized` on both branches. The reason
      is `Access denied to agent '<name>'`, and the policy and keys are logged at INFO only.
- [ ] AC5: The context value is read with `getattr(eval_ctx, key, None)`. A real `EvalContext` whose
      userinfo has `mfa: True` satisfies `mfa: true`. Amended by TASK-6317: a real `EvalContext`
      whose userinfo has an `amr` collection sharing a method with the condition satisfies `amr`,
      and a userinfo `mfa` that is not the boolean `True` (`"false"`, `"true"`, `1`) does not
      satisfy `mfa: true` (§2 Data Models, Amendment).
- [ ] AC6: Policies without assurance conditions, deny decisions, default-effect decisions
      (`matched_policy` empty) and non-assurance context conditions behave exactly as before.
- [ ] AC7: An exception from either helper follows the branch's existing error path: HTTP warns and
      fails open, explicit returns a 401.
- [ ] AC8: No PDP installed → still no check (fail-open), unchanged.
- [ ] AC9: `session()`'s signature is unchanged, and `parrot.auth.session_pdp` imports without
      navigator-auth at module level.
- [ ] AC10: `wiki/security/pbac-guardrails.md` documents the fresh evaluation and the assurance rules,
      and no longer lists "No MFA/assurance enforcement" or the default branch's roles-cache gap as
      known limitations (`parrot sdd techwiki check` passes).
- [ ] AC11: Every Validation Contract test passes, and `ruff check` / `black --check -l 120` pass on
      the changed Python files.
- [ ] AC12: No public symbol, file or dependency beyond §3 and §6 Edit Sites, and no navigator-auth
      floor or `uv.lock` change.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verified on base `f3f4a74263` (origin/dev, 2026-12-10)
> and against the installed navigator-auth 0.29.0.

### Verified Imports
```python
from parrot.auth.permission import PermissionContext, UserSession, identity_eval_context, permission_userinfo, to_eval_context  # auth/permission.py:219,240,280
from parrot.auth.pbac import setup_pbac                       # auth/pbac.py:69 (cache_ttl default 30)
from parrot.bots.abstract import AbstractBot                  # bots/abstract.py:286
from navigator_auth.abac import pdp as pdp_module             # used by the existing session tests to stub AuditLog
from navigator_auth.abac.context import EvalContext           # navigator_auth/abac/context.py:82
from navigator_auth.abac.policies.resources import ResourceType  # imported in abstract.py:163 as _ResourceType
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
from ..auth.permission import PermissionContext, identity_eval_context   # line 109
_PBAC_AVAILABLE = True                                                  # line 168 (guarded import block 160-174)
async def session(self, ctx=None, *, request=None, app=None, llm=None, user_id=None,
                  session_id=None, authorized_identity=None, **ctx_kwargs)  # line 5756
#   explicit branch: username check + evaluator.invalidate_cache(username) at 5846, check_access 5848, finally invalidate 5857
#   HTTP branch:     "# Build EvalContext from session" at 5859, check_access 5882 with org_id=eval_ctx.org_id, client_id=eval_ctx.client_id
#   shared:          "if not result.allowed:" 5891; "except web.HTTPUnauthorized: raise" 5903; generic except → per-branch fail mode

# navigator_auth/abac/policies/evaluator.py (installed 0.29.0 — dependency, NOT an edit target)
@dataclass
class EvaluationResult:
    allowed: bool; effect: PolicyEffect; matched_policy: Optional[str] = None
    reason: str = ""; evaluation_time_ms: float = 0.0; cached: bool = False
class PolicyIndex:
    def get_by_name(self, name: str) -> Optional[ResourcePolicy]: ...
    def all(self) -> List[ResourcePolicy]: ...
class PolicyEvaluator:
    _index: PolicyIndex
    def invalidate_cache(self, user_id: str = None) -> None: ...   # falsy user_id clears the WHOLE cache; else drops keys whose [0] == str(user_id)
    def check_access(self, ctx, resource_type, resource_name, action, env=None,
                     owner_reports_to=None, org_id=1, client_id=1) -> EvaluationResult: ...
    def get_stats(self) -> Dict[str, Any]: ...   # keys include cache_size, cache_hits, cache_misses
# cache-key user component in check_access:
#   ctx.userinfo.get('username', ctx.userinfo.get('user_id', 'anonymous')) if ctx.userinfo else 'anonymous'
#   (AttributeError/TypeError → 'anonymous'), then str(...)

# navigator_auth/abac/policies/resource_policy.py (installed)
class ResourcePolicy:
    name: str
    conditions: dict      # the policy YAML's conditions.context mapping (load_from_dict passes .get('context', {}))
    _env_conditions: dict # conditions.environment

# navigator_auth/abac/context.py (installed)
class EvalContext(dict, MutableMapping):
    store: dict   # values live here; __getattr__ reads store[key] and raises AttributeError when missing
    # __init__ sets store["mfa"] = bool(userinfo.get("mfa", False)), store["auth_method"] = userinfo.get("auth_method");
    # no "amr" key in 0.29.0. to_eval_context()'s hand-built EvalContext has no "mfa"/"auth_method" at all.
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `check_access_fresh` | `PolicyEvaluator.invalidate_cache` / `.check_access` | method calls | installed `evaluator.py` |
| `unmet_assurance_conditions` | `PolicyEvaluator._index.all()`, `ResourcePolicy.conditions` | attribute read | installed `evaluator.py`, `resource_policy.py` |
| `AbstractBot.session` | `check_access_fresh`, `unmet_assurance_conditions` | function calls | `bots/abstract.py:5846`, `:5882`, `:5891` |

### Does NOT Exist (Anti-Hallucination)
- ~~`eval_ctx["mfa"]`~~ returning the stored value. `EvalContext` subclasses `dict` but keeps its data
  in `.store`, so item access always hits `__missing__` and returns `False`. Use
  `getattr(eval_ctx, "mfa", None)` (verified 2026-12-10: attr `True`, item `False`).
- ~~`PolicyEvaluator.check_access(..., use_cache=False)`~~ / any per-call cache bypass.
- ~~`PolicyEvaluator.get_policy()` / `.policies`~~. The only policy lookup is the private `_index`.
- ~~roles / mfa / amr / auth_method in `PolicyEvaluator._make_cache_key`~~.
- ~~`ConditionSpec.context`~~ in `rs_pep` (only `environment` and `is_manager`).
- ~~`PermissionContext.mfa` / `UserSession.assurance`~~.
- ~~`parrot.auth.session_pdp`~~ before this feature (CREATE).

### Edit Sites (Blueprint Anchors)

Verified against: `f3f4a74263`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/auth/session_pdp.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `from ..auth.permission import PermissionContext, identity_eval_context` | `abstract.py:109` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    async def session(` | `abstract.py:5756` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `evaluator.invalidate_cache(username)  # roles are not in the cache key` | `abstract.py:5846` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `                        # Build EvalContext from session` | `abstract.py:5859` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `                    if not result.allowed:` | `abstract.py:5891` | 1 |
| `packages/ai-parrot/tests/unit/auth/test_session_pdp.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/docs/test_session_pdp_docs.py` | CREATE | — | — | — |
| `wiki/security/pbac-guardrails.md` | MODIFY | `- the user's cached decisions are invalidated right before the check (\`invalidate_cache(username)\`):` | `pbac-guardrails.md:132` | 1 |
| `wiki/security/pbac-guardrails.md` | MODIFY | `### Fail modes` | `pbac-guardrails.md:138` | 1 |
| `wiki/security/pbac-guardrails.md` | MODIFY | `### Known limitations` | `pbac-guardrails.md:149` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep the three cache calls synchronous and adjacent (no `await` between invalidate, check and
  invalidate), the same as the FEAT-1001 explicit block they replace.
- Keep both helper calls inside `session()`'s existing `try:`, so the existing `except` clauses
  decide the fail mode. Do not add a new `except`.
- Google-style docstrings and full type hints. `Any` is the honest type for the duck-typed
  navigator-auth objects. No module-level navigator-auth import in `session_pdp.py`.
- Tests use the real installed evaluator. Mock only the audit log, as the existing session tests do.

### Known Risks / Gotchas
- **Behavior change, intended:** users who were allowed through an `mfa`/`amr`/`auth_method` policy
  without that assurance are now denied. Explicit identities (`authorized_identity=`, used by
  ReportBuilder / AgentTalk hosts) carry no assurance, so they are denied by any policy that
  requires one. Before, such a condition was silently ignored. Call this out in the PR body.
- **Stricter than ideal:** an unmet assurance condition on the *winning* policy denies outright. It
  does not fall through to a lower-priority allow (§1 Deferred).
- **Cache cost:** every `session()` drops all of that user's cached decisions, including tool and
  dataset checks other guards cached. They are re-evaluated by the Rust engine on next use
  (microseconds). An empty-username session clears the whole cache. Only a malformed session can
  produce one.
- **Private API:** `evaluator._index` is navigator-auth-private. If it disappears, M1 raises
  `AttributeError`. HTTP then fails open with a warning on every request (today's MFA behavior),
  and explicit identities get a 401. `test_assurance_missing_index_raises` and the session tests pin
  it.
- Worktree runs: `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`, never `uv sync`.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `navigator-auth` | `>=0.28.8` (unchanged; 0.29.0 locked) | evaluator, EvalContext, policy index |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | parrot-side post-check of the winning policy's assurance conditions | cannot fall through to lower-priority policies; reads navigator-auth's private `_index` | navigator-auth's engine evaluates `conditions.context` and puts roles/assurance in its cache key, so drop M1's assurance check and the per-call invalidation |
| M1 | per-call invalidation instead of a role-aware cache key | drops the user's other cached decisions each session | same upstream fix |

---

## Decisions

```yaml
schema_version: 1
document_id: bots-abstract-fixes-4
entries:
  - id: session-pdp-decisions-uncached
    statement: AbstractBot.session() takes every agent:chat PDP decision fresh, never reading it from or leaving it in the navigator-auth PolicyEvaluator cache, on both the HTTP-session and the explicit-identity branch.
    relation: requires
    about: [bots, auth]
    targets: [sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session]
    contradicts: []
    supersedes: []
    rationale: navigator-auth's cache key omits roles, so a cached decision outlives a role change (issue:589d68ffdf5c).
    rejected_alternatives: ["bypass the cache through owner_reports_to (changes is_manager semantics)", "pop the exact cache key via the private _make_cache_key (time-dependent environment component)"]
  - id: session-assurance-conditions-enforced
    statement: An allow decision in AbstractBot.session() whose winning policy carries an mfa, amr or auth_method context condition the evaluation context does not satisfy is turned into a denial.
    relation: requires
    about: [bots, auth]
    targets: [sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session]
    contradicts: []
    supersedes: []
    rationale: navigator-auth's engine drops conditions.context, so an MFA-only policy allowed users without MFA (issue:e4a30c5d889b).
    rejected_alternatives: ["enforce every context condition (would start denying on conditions deployments rely on being ignored)", "wait for the navigator-auth engine fix"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:f925d870fbf252a5bdf0ec1023f699d70bb2419bb4aeab7de680fb7d7dcb73ac evaluation_digest=sha256:4a580fdd302cf2ffe67eb5cba3473181f2b3573db528e10082f20bb7856f45e6 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:bots-abstract-fixes-4#session-assurance-conditions-enforced@1; scope: sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session; message: sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session impacts 71 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_locked, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler._test, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._bot_session, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._handle_message, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_chunked, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_ndjson, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_sse, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler._ask, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_ask.py#_StudioTestingAskMixin._ask_response, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_db.py#_StudioTestingDbMixin._ask_studio, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_legacy.py#_StudioTestingLegacyMixin._legacy_post, sym:packages/ai-parrot-server/src/parrot/handlers/testing_handler.py#BotConfigTestHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py#_call_post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#_drive, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_agenttalk_identity_reaches_real_pdp, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_refuses_session, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity_attachment, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_binds_the_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_without_key_uses_suspended_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_ordinary_turn_does_not_write_turn_records, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_explicit_context_wins, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_stale_pointer_falls_back, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_turn_serves_dataset_tools_from_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_uses_active_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_second_question_during_resume_suspends_the_turn_again, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_stream_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_retires_base_and_sessions_without_cleaning, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_session_retires_only_that_session, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_retires_only_the_owners_least_recently_used, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_skips_a_session_in_use, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_chat, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_execute, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_end_session_evicts, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_lease_held_during_ask, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_stale_version_fresh_build, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_studio_test_chat_uses_runtime_cache, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#_call_inside_session, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_concurrent_callers_never_cross, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_tenant_mismatch_refuses, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_response_body_cannot_replace_identity, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_resume_preserves_original, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#_enter, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_baseline_http_session_decides, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_evaluator_error_fails_closed_only_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_decision_never_cached_for_http, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_evaluator_error_cleans_up_same_user, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_role_revocation_not_cached, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_isolation, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_zero, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_malformed_username_denies_before_cache_access, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_resolved_tenant_denial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_header_precedence, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_pair, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_allows_when_session_would_deny, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_denies_when_session_would_allow, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_not_in_request_context, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_session_not_read, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_type_checked, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_without_request_is_evaluated, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_malformed_groups_fail_closed_adversarial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_no_pdp_stays_fail_open_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_str_roles_never_reach_the_pdp
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:bots-abstract-fixes-4#session-pdp-decisions-uncached@1; scope: sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session; message: sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session impacts 71 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_locked, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler._test, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._bot_session, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._handle_message, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_chunked, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_ndjson, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_sse, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler._ask, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_ask.py#_StudioTestingAskMixin._ask_response, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_db.py#_StudioTestingDbMixin._ask_studio, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_legacy.py#_StudioTestingLegacyMixin._legacy_post, sym:packages/ai-parrot-server/src/parrot/handlers/testing_handler.py#BotConfigTestHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py#_call_post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#_drive, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_agenttalk_identity_reaches_real_pdp, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_refuses_session, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity_attachment, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_binds_the_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_without_key_uses_suspended_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_ordinary_turn_does_not_write_turn_records, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_explicit_context_wins, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_stale_pointer_falls_back, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_turn_serves_dataset_tools_from_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_uses_active_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_second_question_during_resume_suspends_the_turn_again, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_stream_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_retires_base_and_sessions_without_cleaning, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_session_retires_only_that_session, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_retires_only_the_owners_least_recently_used, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_skips_a_session_in_use, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_chat, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_execute, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_end_session_evicts, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_lease_held_during_ask, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_stale_version_fresh_build, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_studio_test_chat_uses_runtime_cache, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#_call_inside_session, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_concurrent_callers_never_cross, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_tenant_mismatch_refuses, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_response_body_cannot_replace_identity, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_resume_preserves_original, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#_enter, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_baseline_http_session_decides, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_evaluator_error_fails_closed_only_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_decision_never_cached_for_http, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_evaluator_error_cleans_up_same_user, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_role_revocation_not_cached, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_isolation, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_zero, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_malformed_username_denies_before_cache_access, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_resolved_tenant_denial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_header_precedence, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_pair, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_allows_when_session_would_deny, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_denies_when_session_would_allow, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_not_in_request_context, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_session_not_read, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_type_checked, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_without_request_is_evaluated, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_malformed_groups_fail_closed_adversarial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_no_pdp_stays_fail_open_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_str_roles_never_reach_the_pdp
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:bots-abstract-fixes-4#session-assurance-conditions-enforced@1, adr:spec:bots-abstract-fixes-4#session-pdp-decisions-uncached@1; scope: sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session; message: adr:spec:bots-abstract-fixes-4#session-assurance-conditions-enforced and adr:spec:bots-abstract-fixes-4#session-pdp-decisions-uncached share targets and about without an explicit link

Diagnostics:
- none

Coverage:
- Subsystems: bots
- Unmapped tags: authorization, ledger-fix, pbac
- Targets resolved: 1/1
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "authorization",
      "ledger-fix",
      "pbac"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:4a580fdd302cf2ffe67eb5cba3473181f2b3573db528e10082f20bb7856f45e6",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:318fa95f5cab3407c3d75bcae0113eb60facd9a7efea53529b8937a8a115747b",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session impacts 71 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_locked, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler._test, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._bot_session, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._handle_message, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_chunked, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_ndjson, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_sse, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler._ask, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_ask.py#_StudioTestingAskMixin._ask_response, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_db.py#_StudioTestingDbMixin._ask_studio, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_legacy.py#_StudioTestingLegacyMixin._legacy_post, sym:packages/ai-parrot-server/src/parrot/handlers/testing_handler.py#BotConfigTestHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py#_call_post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#_drive, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_agenttalk_identity_reaches_real_pdp, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_refuses_session, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity_attachment, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_binds_the_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_without_key_uses_suspended_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_ordinary_turn_does_not_write_turn_records, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_explicit_context_wins, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_stale_pointer_falls_back, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_turn_serves_dataset_tools_from_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_uses_active_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_second_question_during_resume_suspends_the_turn_again, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_stream_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_retires_base_and_sessions_without_cleaning, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_session_retires_only_that_session, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_retires_only_the_owners_least_recently_used, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_skips_a_session_in_use, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_chat, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_execute, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_end_session_evicts, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_lease_held_during_ask, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_stale_version_fresh_build, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_studio_test_chat_uses_runtime_cache, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#_call_inside_session, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_concurrent_callers_never_cross, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_tenant_mismatch_refuses, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_response_body_cannot_replace_identity, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_resume_preserves_original, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#_enter, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_baseline_http_session_decides, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_evaluator_error_fails_closed_only_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_decision_never_cached_for_http, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_evaluator_error_cleans_up_same_user, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_role_revocation_not_cached, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_isolation, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_zero, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_malformed_username_denies_before_cache_access, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_resolved_tenant_denial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_header_precedence, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_pair, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_allows_when_session_would_deny, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_denies_when_session_would_allow, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_not_in_request_context, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_session_not_read, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_type_checked, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_without_request_is_evaluated, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_malformed_groups_fail_closed_adversarial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_no_pdp_stays_fail_open_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_str_roles_never_reach_the_pdp",
      "participants": [
        {
          "decision_id": "adr:spec:bots-abstract-fixes-4#session-assurance-conditions-enforced",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:ab6cf80ae2a6e73be2bd4b9a5a5127c1f036c85633580b3feeb6e79c1b012445",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session impacts 71 dependent(s): sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume_inner, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent, sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_locked, sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler._test, sym:packages/ai-parrot-server/src/parrot/handlers/prompt.py#PromptTunerHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._bot_session, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._handle_message, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_chunked, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_ndjson, sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_sse, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler._ask, sym:packages/ai-parrot-server/src/parrot/handlers/studio/meta_agent.py#StudioAssistantHandler.post, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_ask.py#_StudioTestingAskMixin._ask_response, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_db.py#_StudioTestingDbMixin._ask_studio, sym:packages/ai-parrot-server/src/parrot/handlers/studio/testing/_legacy.py#_StudioTestingLegacyMixin._legacy_post, sym:packages/ai-parrot-server/src/parrot/handlers/testing_handler.py#BotConfigTestHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_caller_identity.py#_call_post, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#_drive, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_agenttalk_identity_reaches_real_pdp, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_refuses_session, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity, sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py#test_dispatch_strips_authorized_identity_attachment, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_binds_the_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_without_key_uses_suspended_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_ordinary_turn_does_not_write_turn_records, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_explicit_context_wins, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_stale_pointer_falls_back, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_turn_serves_dataset_tools_from_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_uses_active_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_second_question_during_resume_suspends_the_turn_again, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py#test_agenttalk_stream_drops_client_persist_turn, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_retires_base_and_sessions_without_cleaning, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_evict_session_retires_only_that_session, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_retires_only_the_owners_least_recently_used, sym:packages/ai-parrot-server/tests/manager/test_studio_runtime.py#test_trim_sessions_skips_a_session_in_use, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_chat, sym:packages/ai-parrot-server/tests/studio/test_scope_binding.py#_execute, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_end_session_evicts, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_lease_held_during_ask, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_stale_version_fresh_build, sym:packages/ai-parrot-server/tests/studio/test_testing_db_mode.py#test_studio_test_chat_uses_runtime_cache, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#_call_inside_session, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_concurrent_callers_never_cross, sym:packages/ai-parrot-server/tests/studio/test_tool_scope_regressions.py#test_tenant_mismatch_refuses, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_run_request, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_response_body_cannot_replace_identity, sym:packages/ai-parrot/tests/human/test_hitl_audit_ingress.py#TestAgentTalkIngress.test_resume_preserves_original, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#_enter, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_baseline_http_session_decides, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_evaluator_error_fails_closed_only_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_decision_never_cached_for_http, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_evaluator_error_cleans_up_same_user, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_role_revocation_not_cached, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_isolation, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_identity_tenant_zero, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_explicit_malformed_username_denies_before_cache_access, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_resolved_tenant_denial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_header_precedence, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_http_session_tenant_pair, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_allows_when_session_would_deny, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_denies_when_session_would_allow, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_not_in_request_context, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_session_not_read, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_type_checked, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_identity_without_request_is_evaluated, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_malformed_groups_fail_closed_adversarial, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_no_pdp_stays_fail_open_with_identity, sym:packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py#test_str_roles_never_reach_the_pdp",
      "participants": [
        {
          "decision_id": "adr:spec:bots-abstract-fixes-4#session-pdp-decisions-uncached",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:b4bacd0fdc1c11faf7ef4f8bfb9a10d1f6bdca91121a9ef36474764199fe91ed",
      "kind": "possible-supersession",
      "message": "adr:spec:bots-abstract-fixes-4#session-assurance-conditions-enforced and adr:spec:bots-abstract-fixes-4#session-pdp-decisions-uncached share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:bots-abstract-fixes-4#session-assurance-conditions-enforced",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:bots-abstract-fixes-4#session-pdp-decisions-uncached",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:f925d870fbf252a5bdf0ec1023f699d70bb2419bb4aeab7de680fb7d7dcb73ac",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:94cf0fe13c375c68ff260d0f4865d8b65153cd4ccdf8e11ace440680dd79bad8",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

None blocking. Follow-up candidates, not part of this feature: open ledger issues for the other
`check_access` callers listed in §1 Non-Goals, and a navigator-auth issue for the cache key and
context conditions.

---

## 9. Design Research Cross-Check

Skipped: corrective ledger specification. Both defects were reproduced against the installed
dependency before the spec was written. The worker's adversarial review still applies, and no
design review is claimed as passed.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/security/pbac-guardrails.md`: update the section "Agent-session check and
    host-authorized identity (FEAT-975)":
    - replace the explicit-only cache bullet (`:132`) with a paragraph saying both branches evaluate
      fresh through `check_access_fresh`, why (roles not in navigator-auth's cache key), and the
      empty-username whole-cache clear;
    - add an "Assurance conditions" subsection with the §2 Data Models table, the
      `getattr`-not-item note, and that explicit identities never satisfy an assurance condition;
    - add two Fail-modes rows: "Winning allow policy has an unmet assurance condition" →
      `web.HTTPUnauthorized`; "Assurance inspection error" → same as evaluator error for the branch;
    - in Known limitations, remove "No MFA/assurance enforcement on either branch." and "The
      default (`None`) branch keeps its roles-cache gap and default-tenant evaluation.". Add: an
      unmet assurance condition does not fall through to lower-priority policies; context
      conditions other than `mfa`/`amr`/`auth_method` are still not enforced; the other
      `check_access` callers keep both gaps.
  - The docs test `packages/ai-parrot/tests/docs/test_session_pdp_docs.py` asserts the
    "Assurance conditions" heading is present and the two removed limitation lines are gone.
- **API modules**:
  - `parrot.auth.session_pdp`

---

## Worktree Strategy

Provision `feat-FEAT-1005-bots-abstract-fixes-4` with `parrot sdd worktree ensure` after the spec
and tasks are on `origin/dev`, and implement only there. Both ledger claims stay with
`agent:sdd-fix:76e3f2dd`, handed off to `/sdd-done FEAT-1005`. An issue is never closed merely
because its task was filed.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | Claude (`/sdd-fix fixgroup:3a504679ad30`) | Initial spec from ledger group (issue:589d68ffdf5c, issue:e4a30c5d889b) |
| 0.2 | 2026-12-10 | Claude (`/sdd-fix issue:c7ef827ec5ab`) | TASK-6317: `amr` read from the session userinfo, raw `mfa` check, `# shortcut:` markers (issue:c7ef827ec5ab, issue:5034f4ec9cea, issue:502979e1efe0) |
