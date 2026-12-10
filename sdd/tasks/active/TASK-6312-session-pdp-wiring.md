# TASK-6312: Route both `session()` PDP branches through the fresh, assurance-aware helpers

**Feature**: FEAT-1005 — Fresh and assurance-aware PDP decisions in AbstractBot.session()
**Spec**: `sdd/specs/bots-abstract-fixes-4.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6311
**Assigned-to**: unassigned
**Discovered-from**: `issue:589d68ffdf5c`
**Discovered-from**: `issue:e4a30c5d889b`
**Claim actor**: `agent:sdd-fix:76e3f2dd`

---

## Context

Implements spec Module 2 (§3) of FEAT-1005. `AbstractBot.session()` evaluates `agent:chat` on
`agent:<bot.name>`:

- On the **HTTP-session branch** it calls `evaluator.check_access` directly. A cached allow
  therefore survives a role revocation (`issue:589d68ffdf5c`).
- On **both branches** an allow from a policy with `conditions.context.mfa: true` is honoured even
  without MFA (`issue:e4a30c5d889b`).

This task replaces the explicit branch's inline cache block and the HTTP branch's direct call with
`check_access_fresh`, and adds the `unmet_assurance_conditions` post-check, both from TASK-6311.

---

## Scope

**Ladder**: R6 · reuses `AbstractBot.session` (`bots/abstract.py:5756`) and the FEAT-1001 explicit-branch cache block (`abstract.py:5846`) · est. ~25 LOC

- Import `check_access_fresh` and `unmet_assurance_conditions` in `abstract.py`.
- Explicit branch: keep the username validation (401 before any cache access), then replace the
  `invalidate → check_access → invalidate` block with one `check_access_fresh(...)` call.
- HTTP branch: replace `evaluator.check_access(...)` with `check_access_fresh(...)`, keeping
  `org_id=eval_ctx.org_id, client_id=eval_ctx.client_id`.
- After the existing `if not result.allowed:` block, deny on unmet assurance conditions (both
  branches), inside the existing `try:`.
- Rewrite the docstring paragraph "Explicit-identity cache isolation" to cover both branches, and
  add an "Assurance conditions" paragraph.
- Create `packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py` with the 10
  integration tests of spec §4.

**NOT in scope**: the helpers themselves (TASK-6311); the wiki page (TASK-6313); `session()`'s
signature; the per-branch fail modes; any other `check_access` caller (spec §1 Non-Goals);
any change to `test_session_authorized_identity.py` beyond the two tests named below.

**Scope amendment (owner-approved 2026-12-10)**: `test_http_session_tenant_header_precedence` and
`test_explicit_malformed_username_denies_before_cache_access` asserted that HTTP decisions stay
cached, which contradicts spec G1/AC2. Update those assertions only (see Completion Note).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Import + `session()` wiring + docstring |
| `packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py` | CREATE | Session-level regressions |
| `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py` | MODIFY | Two tests only: stop asserting that HTTP decisions are cached (owner-approved) |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `origin/dev` `1d3891abc1` (line numbers below) and the installed navigator-auth 0.29.0.

### Verified Imports
```python
# abstract.py — new line, directly below the existing (verified: abstract.py:109)
#   from ..auth.permission import PermissionContext, identity_eval_context
from ..auth.session_pdp import check_access_fresh, unmet_assurance_conditions   # created by TASK-6311

# tests
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT
from .test_session_authorized_identity import _app, _enter, _identity      # tests/unit/bots/test_session_authorized_identity.py:58,85,80
from .test_turn_publish_after_save import _bot                              # tests/unit/bots/test_turn_publish_after_save.py:75 (BaseBot name="alpha")
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
_PBAC_AVAILABLE = True                                   # line 168 (guarded import block; _ResourceType at line 163)
class AbstractBot:                                       # line 286
    async def session(self, ctx=None, *, request=None, app=None, llm=None, user_id=None,
                      session_id=None, authorized_identity=None, **ctx_kwargs)   # line 5756 — signature unchanged
    # docstring paragraph "Explicit-identity cache isolation: …" lines 5785-5791
    # explicit branch 5840-5857:
    #     eval_ctx, org_id, client_id = identity_eval_context(authorized_identity, request)
    #     userinfo = eval_ctx.userinfo ; username = userinfo.get("username")
    #     if not isinstance(username, str) or not username.strip(): raise web.HTTPUnauthorized(...)
    #     evaluator.invalidate_cache(username)  # roles are not in the cache key      <- line 5846
    #     try: result = evaluator.check_access(eval_ctx, _ResourceType.AGENT, self.name, "agent:chat",
    #                                          org_id=org_id, client_id=client_id)
    #     finally: evaluator.invalidate_cache(username)                                <- line 5857
    # HTTP branch: "# Build EvalContext from session" line 5859; eval_ctx = _EvalContext(...);
    #     result = evaluator.check_access(eval_ctx, _ResourceType.AGENT, self.name, "agent:chat",
    #                                     org_id=eval_ctx.org_id, client_id=eval_ctx.client_id)  <- line 5882
    # shared: "if not result.allowed:" line 5891 (logs + raises web.HTTPUnauthorized)
    #         "except web.HTTPUnauthorized: raise" line 5903
    #         "except Exception as exc:" -> explicit: 401 ; HTTP: warning + fail open

# packages/ai-parrot/src/parrot/auth/session_pdp.py (TASK-6311)
def check_access_fresh(evaluator, eval_ctx, resource_type, resource_name: str, action: str,
                       *, org_id: int, client_id: int) -> Any: ...
def unmet_assurance_conditions(evaluator, result, eval_ctx) -> tuple[str, ...]: ...

# tests/unit/bots/test_session_authorized_identity.py
def _app(tmp_path, monkeypatch, policy: str = ALLOW_RB) -> web.Application   # line 58 — real PDP via setup_pbac
def _identity(groups=("rb_editors",), roles=frozenset(), user_id="42", **metadata) -> PermissionContext  # line 80
async def _enter(bot, **kwargs) -> bool                                       # line 85 — True when the block ran
# app["abac"]._evaluator is the real PolicyEvaluator; get_stats() has cache_size / cache_hits
```

### Does NOT Exist
- ~~`eval_ctx["mfa"]`~~ as a real value (always `False`). The helper reads `getattr`, so do not
  re-implement the check in `abstract.py`.
- ~~a new `except` clause~~ for the assurance check. It stays inside the existing `try:`, so the
  existing handlers decide the fail mode.
- ~~`PermissionContext.mfa` / any assurance on `UserSession`~~. Explicit identities never satisfy
  an assurance condition.
- ~~a `_request` helper that accepts roles/mfa~~. The existing `_request(app, groups, headers)` only
  sets username/user_id/groups, so write a local `_session_request(app, **userinfo)`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.session",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#identity_eval_context",
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep `session()`'s signature, the explicit-branch username validation and the order of the
  existing checks (spec AC3, AC9).
- The denial reason for unmet assurance is exactly `f"Access denied to agent '{self.name}'"`. It
  must not name the policy or the keys, which go to the INFO log only (spec AC4).
- `abstract.py` is security-sensitive and ~7k lines. Touch only the anchors below.
- Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` from the
  worktree. Never `uv sync`.

### References in Codebase
- `tests/unit/bots/test_session_authorized_identity.py:268`
  (`test_explicit_identity_role_revocation_not_cached`) and `:369`
  (`test_explicit_evaluator_error_cleans_up_same_user`): patterns to mirror for the HTTP branch.
  The second one records `invalidate_cache(user_id=None)` and must still see `["42", "42"]`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the import below line 109. *Why*: both branches call the helpers, and `parrot.auth` is
   already imported there.
2. Replace the explicit-branch cache block (anchor at 5846). *Why*: one helper now owns the
   invalidate/check/invalidate sequence for both branches.
3. Replace the HTTP-branch `evaluator.check_access(` call. *Why*: this is the
   `issue:589d68ffdf5c` fix, so the HTTP decision is never served from or left in the cache.
4. Insert the assurance post-check before `except web.HTTPUnauthorized:`. *Why*: the
   `issue:e4a30c5d889b` fix. Inside the `try:`, an inspection error follows the branch's fail mode.
5. Rewrite the docstring paragraph. *Why*: it currently says only the explicit branch is isolated.
6. Write the test file, then run the Validation Commands.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY): import
```python
# occurrences: 1 (verified: grep -c 'from ..auth.permission import PermissionContext, identity_eval_context' abstract.py)
# AFTER — insert below `from ..auth.permission import PermissionContext, identity_eval_context` (verified: abstract.py:109)
from ..auth.session_pdp import check_access_fresh, unmet_assurance_conditions
```

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY): explicit branch
```python
# occurrences: 1 (verified: grep -c 'evaluator.invalidate_cache(username)  # roles are not in the cache key' abstract.py)
# REPLACE lines 5846-5857 — from `evaluator.invalidate_cache(username)  # roles are not in the cache key`
#   through the matching `finally:` / `evaluator.invalidate_cache(username)` — with:
                        result = check_access_fresh(
                            evaluator,
                            eval_ctx,
                            _ResourceType.AGENT,
                            self.name,
                            "agent:chat",
                            org_id=org_id,
                            client_id=client_id,
                        )
```
**Why**: the username check above it stays, so a blank or non-`str` username still gets a 401
before any cache access (AC3). `check_access_fresh` derives the same user string the old block
passed (`userinfo["username"]`).

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY): HTTP branch
```python
# occurrences: 1 (verified: grep -c '                        # Build EvalContext from session' abstract.py)
# REPLACE the `result = evaluator.check_access(` call that follows `eval_ctx = _EvalContext(...)` below
#   `# Build EvalContext from session` (verified: abstract.py:5882; the OTHER `result = evaluator.check_access(`
#   at 5848 is gone after the previous block) with:
                        result = check_access_fresh(
                            evaluator,
                            eval_ctx,
                            _ResourceType.AGENT,
                            self.name,
                            "agent:chat",
                            org_id=eval_ctx.org_id,
                            client_id=eval_ctx.client_id,
                        )
```

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY): assurance post-check
```python
# occurrences: 1 (verified: grep -c '                except web.HTTPUnauthorized:' abstract.py)
# BEFORE — insert above `                except web.HTTPUnauthorized:` (verified: abstract.py:5903),
#   i.e. after the `if not result.allowed:` block (abstract.py:5891), at the same indentation as that `if`:
                    unmet = unmet_assurance_conditions(evaluator, result, eval_ctx)
                    if unmet:
                        self.logger.info(
                            "PBAC: access denied for user=%s agent=%s reason=unmet assurance %s (policy %s)",
                            userinfo.get("username", "unknown"),
                            self.name,
                            ",".join(unmet),
                            result.matched_policy,
                        )
                        raise web.HTTPUnauthorized(reason=f"Access denied to agent '{self.name}'")
```
**Why**: `eval_ctx` and `userinfo` are bound on both branches by this point. The raise is
re-raised by the existing `except web.HTTPUnauthorized: raise`, and any other exception from the
helper goes to `except Exception`, so the HTTP branch fails open and the explicit branch returns a
401 (AC7).

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY): docstring
```python
# occurrences: 1 (verified: grep -c "        Explicit-identity cache isolation: the evaluator's cache key does not" abstract.py)
# REPLACE the paragraph starting at that line (abstract.py:5785-5791, ends "on success, denial and evaluator error alike.")
# FILL IN: two paragraphs, same 8-space indentation and ~100-col wrap as the surrounding docstring — bounded by spec §2:
#   "Fresh decisions: navigator-auth's cache key has no roles, so both branches evaluate through
#    ``check_access_fresh``, which drops the user's cached decisions right before and right after the check
#    (an empty user component clears the whole cache). The explicit branch still rejects a non-str/blank
#    username first."
#   "Assurance conditions: navigator-auth's engine ignores ``conditions.context``; an allow whose winning policy
#    has an unmet ``mfa``/``amr``/``auth_method`` condition (``unmet_assurance_conditions``) is a 401. Explicit
#    identities carry no assurance and never satisfy one."
```

### `packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py` (CREATE)
Start from the Test Specification scaffold. All 10 tests are required.

### FILL IN checklist
- [ ] `abstract.py` docstring: two paragraphs; bounded by spec §2 Overview
- [ ] `test_session_pdp_hardening.py`: all 10 test bodies; bounded by spec §4 Integration Tests

---

## Acceptance Criteria

- [ ] HTTP branch: a revoked role is denied and a granted role is allowed on the very next `session()`
      (spec AC1).
- [ ] After `session()` on either branch the evaluator holds no entry for that user (spec AC2).
- [ ] The explicit branch still returns a 401 for a blank or non-`str` username before any cache call
      (spec AC3), and every test in `test_session_authorized_identity.py` passes (only the two tests in
      the scope amendment are edited).
- [ ] An unmet `mfa`/`amr`/`auth_method` condition on the winning allow policy gives a 401 with reason
      `Access denied to agent 'alpha'` on both branches (spec AC4).
- [ ] Deny decisions, policies without assurance conditions and the no-PDP path behave as before (spec
      AC6, AC8). Helper errors follow the branch fail mode (spec AC7).
- [ ] `session()`'s signature is unchanged (spec AC9).
- [ ] `ruff check` and `black --check -l 120` pass on the test file. `ruff check` passes on
      `abstract.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py -q`
- `pytest packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py
"""FEAT-1005 — ``session()`` takes fresh, assurance-aware PDP decisions against a real PDP."""
from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.conf import SESSION_OBJECT

from .test_session_authorized_identity import _app, _enter, _identity
from .test_turn_publish_after_save import _bot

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


@pytest.fixture
async def bot():
    return await _bot()


def _session_request(app: web.Application, **userinfo: Any):
    """A request whose HTTP session carries ``userinfo`` (username "sess" unless overridden)."""
    request = make_mocked_request("POST", "/api/v1/agents/chat/alpha", app=app)
    request[SESSION_OBJECT] = {
        AUTH_SESSION_OBJECT: {"username": "sess", "user_id": 1, "groups": ["staff"], **userinfo}
    }
    return request


async def test_http_role_revocation_not_cached(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_ROLE_ADMIN)
    assert await _enter(bot, request=_session_request(app, roles=["agent_admin"]), app=app) is True
    with pytest.raises(web.HTTPUnauthorized):
        await _enter(bot, request=_session_request(app, roles=[]), app=app)


async def test_http_mfa_required_denied_without_mfa(bot, tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, ALLOW_MFA_ONLY)
    with pytest.raises(web.HTTPUnauthorized) as denied:
        await _enter(bot, request=_session_request(app), app=app)
    assert denied.value.reason == "Access denied to agent 'alpha'"


# FILL IN: test_http_role_grant_not_cached, test_http_session_leaves_no_cache_entry,
#   test_http_mfa_required_allowed_with_mfa, test_http_auth_method_condition,
#   test_explicit_identity_never_satisfies_assurance (with and without request; use _identity(groups=("staff",))),
#   test_deny_policy_with_assurance_unchanged, test_inspection_error_follows_branch_fail_mode
#   (monkeypatch parrot.bots.abstract.unmet_assurance_conditions to raise RuntimeError: HTTP enters and a
#    "failing open" warning is logged; explicit -> 401), test_no_pdp_still_fail_open — one per spec §4 row.
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `base_branch`.
2. **Read the spec**: §2 Overview, §5 AC1–AC9.
3. **Check dependencies**: TASK-6311 must be `"done"` in `sdd/tasks/index/bots-abstract-fixes-4.json`.
4. **Verify the Codebase Contract**: re-run each `grep -c` above. A count that changed means the
   anchor moved, so re-locate it. A count of `0` means stop and report the drift.
5. **Update status** to `"in-progress"` and commit only the index file.
6. **Implement** from the blueprint and complete every `# FILL IN:`.
7. **Verify** with the Validation Commands
   (`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`).
8. **Commit the code**, staging only the two files above.
9. **Close the task** with `parrot sdd task close TASK-6312 bots-abstract-fixes-4 verified`.
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note

**BLOCKED — not completed (2026-12-10, execution `8ac1129d-9b69-477f-b483-e03d224c8038`).**

The contract contradicts itself. This task requires every test in
`test_session_authorized_identity.py` to pass unchanged, but 6 of them assert that HTTP-branch
decisions stay in the evaluator cache, which spec G1 / AC2 forbid:

- `test_http_session_tenant_header_precedence[trusted|untrusted]` (line 315): `assert evaluator._cache`
  after the HTTP deny.
- `test_explicit_malformed_username_denies_before_cache_access[4 params]` (lines 358-360): after an
  HTTP allow, `calls == ["check"]` (no invalidation) and a non-empty cache.

Evidence: three attempts (kimi-k3 twice, gpt-5.6-sol once) reported the same conflict. The attempt-3
branch `feat-FEAT-1005-bots-abstract-fixes-4--TASK-6312-a3-8ac1129d9b69477fb483e03d224c8038`
(`fd8ca92440`, not merged, not yet reviewed) was re-run by the worker: 109 passed, exactly these 6 failed.

Proposed resolution (needs owner approval): add `test_session_authorized_identity.py` to this task's
files (MODIFY) and update only those assertions — capture the tenant pair from the `check_access`
call instead of reading the cache; expect `["invalidate", "check", "invalidate"]` for the HTTP allow
and seed the "unrelated entry" with a direct `check_access` for another user.
