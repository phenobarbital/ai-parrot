# TASK-6023: Lazy token-claim resolution and identity precedence for AgentTalk rate limiting

**Feature**: FEAT-959 — AgentTalk rate-limit identity precedence fixes
**Spec**: `sdd/specs/handlers-agent-rate-limit-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:505ba5bfc33e`

---

## Context

FEAT-953's `resolve_agent_talk_principal` calls `_token_user_id(token_payload)` before it branches on the scope
resolver. That eager call raises 401 for valid callers (spec §1):

1. With a host-installed scope resolver, a token lacking `user_id`/`sub` is rejected before the authoritative
   resolver is consulted.
2. On the default path, a session `user_id=7` is rejected when the token lacks both claims.
3. On the default path, a session `user_id=7` with a token carrying only a different `sub` is rejected as a conflict,
   although `sub` is only the no-session fallback.

This task implements spec §2 (lazy claims, only the configured ID claim is compared) and the spec §4 tests.

---

## Scope

- Delete the eager `token_user_id = _token_user_id(token_payload)` call at the top of `resolve_agent_talk_principal`.
  The custom-resolver branch must read no token claim at all.
- Replace the private `_token_user_id` helper with two private helpers: `_configured_claim_user_id(payload)` returns
  the configured ID claim (or `None` when absent) and `_subject_user_id(payload)` returns the `sub` fallback. Both
  raise the existing `_identity_required()` 401 for malformed values.
- In the default branch, after session and scope resolution, compare **only** the configured claim against the
  session user ID and `scope.user_id` (mismatch → 401). Precedence is `scope.user_id` → session user ID → configured
  claim → `sub`, and `sub` is read only when every earlier source is empty.
- Update the existing `test_trusted_principal_matrix` sub-only "conflict" assertion, which encoded bug 3, into the
  success case. Add the spec §4 tests.

**NOT in scope**: the Lua admission script, `AgentTalkRateLimiter`, configuration, `enforce_agent_talk_rate_limit`,
HTTP (`agent.py`) and WebSocket (`stream.py`) boundaries, tenant/prefix rules, the wiki page (TASK-6024), and the
integration Redis tests.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py` | MODIFY | Lazy claim helpers + default-branch precedence |
| `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py` | MODIFY | Fix sub-only conflict assertion; add regression + missing tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Already imported in agent_rate_limit.py (verified: packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py:14-19)
from navigator_auth import conf as auth_conf
from navigator_session import get_session
from parrot.auth.session_identity import resolve_user_id
from parrot.handlers.scope import get_scope_resolver, has_installed_resolver

# For the new tests (verified via `python -c`: navigator_session.conf.SESSION_STORAGE == "NAVIGATOR_SESSION_STORAGE";
# pattern at packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:11 and test_a2ui_handler.py:9)
from navigator_session.conf import SESSION_STORAGE
from navigator_session.data import SessionData
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py
def _normalized_identifier(value: Any) -> str:                       # line 60 — raises ValueError for None/bool/containers/empty
def _identity_required() -> web.HTTPUnauthorized:                   # line 99
def _token_context(request: web.Request) -> tuple[str | None, Any | None]:  # line 118 — keep as is, still called first
def _claimed_user_value(payload: dict[str, Any]) -> Any:            # line 136 — configured-claim lookup (AUTH_USERID_ATTRIBUTE → user_id → nested)
def _token_user_id(payload: dict[str, Any] | None) -> str | None:   # line 147 — REMOVE (replaced by the two helpers)
class AgentTalkRateLimiter:                                          # line 241
    async def acquire(self, principal: AgentTalkPrincipal) -> AgentTalkRateLimitDecision:  # line 250 — key = prefix + sha256(json [tenant,user_id]); redis.eval(script, 1, key, ...)
async def resolve_agent_talk_principal(request: web.Request) -> AgentTalkPrincipal:  # line 290
    token_user_id = _token_user_id(token_payload)                    # line 300 — the eager call to delete
    if session_user_id and token_user_id and session_user_id != token_user_id:  # line 343
    if scope.user_id and token_user_id and str(scope.user_id) != token_user_id: # line 345
    user_id = scope.user_id or session_user_id or token_user_id      # line 347
async def enforce_agent_talk_rate_limit(request: web.Request) -> None:  # line 364

# packages/ai-parrot-server/src/parrot/handlers/scope.py
class SessionScopeResolver:                                          # line 78 — resolve() calls get_session(request) (line 97)
def has_installed_resolver(app: Any) -> bool:                       # line 140 — app["scope_resolver"] or legacy key
@dataclass(frozen=True) class RequestScope: user_id: str | None; tenant: str | None; groups: frozenset[str]  # line 40

# navigator_session.get_session(request, userdata=None, new=False, ignore_cookie=True)
#   returns request["NAV_SESSION"] if set, else awaits request[SESSION_STORAGE].load_session(request=..., userdata=...,
#   new=..., ignore_cookie=...); a None result returns None; a SessionData result is stored on the request.
# SessionData(*args, data: Mapping | None = None, new: bool = False, id=None, identity=None, max_age=None); .get() works.
```

### Does NOT Exist
- ~~`fakeredis`~~ — not installed; use a recording fake object with an `eval` coroutine (existing test pattern).
- ~~`parrot.handlers.agent_rate_limit.resolve_token_identity`~~ / ~~`_resolve_claims`~~ — no such helpers; create only
  `_configured_claim_user_id` and `_subject_user_id`.
- ~~`RequestScope.EMPTY` used as a resolver result for tests~~ — exists, but build explicit `RequestScope(...)` values
  as the existing tests do.
- ~~A public API change~~ — `resolve_agent_talk_principal`/`enforce_agent_talk_rate_limit` signatures are fixed.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py#_token_user_id",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py#_claimed_user_value",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py#resolve_agent_talk_principal",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py#AgentTalkRateLimiter",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#SessionScopeResolver"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep `_token_context(request)` where it is (first, both branches): a malformed private validated-token context
  still rejects with 401 as today.
- A malformed **configured** claim (container/boolean) beside a session identity still rejects with 401. It is the
  value being compared, and validated-token garbage fails closed.
- `sub` is never compared with anything. It is read only when `scope.user_id`, the session user ID and the configured
  claim are all empty.
- No new public symbol, file or dependency (spec §2, AC11 of FEAT-953).

---

## Implementation Blueprint

### Steps (in order)
1. Replace `_token_user_id` with `_configured_claim_user_id` and `_subject_user_id` — *why*: the two claims have
   different roles (comparison vs last-resort fallback) and must be resolved at different points.
2. Delete the eager call at line 300 — *why*: it is what rejects valid callers before the resolver/session decide.
3. Rewrite the default-branch comparison/precedence (lines 343–347) — *why*: only the configured claim may conflict.
4. Update the sub-only conflict assertion and add the tests — *why*: it encoded bug 3. The issue also asks for
   coverage that FEAT-953 never wrote.
5. `ruff check --fix` + `black -l 120` the two files, run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py` (MODIFY) — helpers
```python
# occurrences: 1 (verified: grep -c 'def _token_user_id(payload: dict\[str, Any\] | None) -> str | None:' agent_rate_limit.py)
# REPLACE the whole `_token_user_id` function (verified: agent_rate_limit.py:147-160) with:
def _configured_claim_user_id(payload: dict[str, Any] | None) -> str | None:
    """Return the validated token's configured ID claim, ``None`` when absent; reject malformed claims."""
    if payload is None:
        return None
    raw = _claimed_user_value(payload)
    if raw in (None, ""):
        return None
    try:
        # Reject containers and booleans before the canonical helper stringifies them.
        _normalized_identifier(raw)
        return _normalized_identifier(resolve_user_id(None, payload))
    except ValueError as exc:
        raise _identity_required() from exc


def _subject_user_id(payload: dict[str, Any] | None) -> str | None:
    """Return the validated token's ``sub``: the last-resort fallback when no other identity exists."""
    if payload is None:
        return None
    try:
        return _normalized_identifier(payload.get("sub"))
    except ValueError as exc:
        raise _identity_required() from exc
```
**Why this shape**: The configured claim is compared with session identity, so it must be validated whenever it is
present. `sub` is only a fallback (FEAT-953 §2 "if no session identity is available") and is read lazily.

### `agent_rate_limit.py` (MODIFY) — `resolve_agent_talk_principal`
```python
# occurrences: 1 (verified: grep -c '    token_user_id = _token_user_id(token_payload)' agent_rate_limit.py)
# DELETE the line `    token_user_id = _token_user_id(token_payload)` (verified: agent_rate_limit.py:300); keep the
# `token_tenant, token_payload = _token_context(request)` line above it unchanged.

# occurrences: 1 each (verified: grep -c on lines 343, 345, 347)
# REPLACE lines 343-347:
#     if session_user_id and token_user_id and session_user_id != token_user_id: raise ...
#     if scope.user_id and token_user_id and str(scope.user_id) != token_user_id: raise ...
#     user_id = scope.user_id or session_user_id or token_user_id
# WITH:
        claim_user_id = _configured_claim_user_id(token_payload)
        # Only the configured ID claim can conflict; ``sub`` is a fallback, never a comparison operand.
        if session_user_id and claim_user_id and session_user_id != claim_user_id:
            raise _identity_required()
        if scope.user_id and claim_user_id and str(scope.user_id) != claim_user_id:
            raise _identity_required()
        user_id = scope.user_id or session_user_id or claim_user_id
        if not user_id:
            user_id = _subject_user_id(token_payload)
```
**Why**: The custom-resolver branch no longer sees any token claim (AC1). On the default path a session/scope
identity suffices (AC2), only the configured claim conflicts (AC3), and JWT-only fallback is unchanged (AC4).

### `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'conflict\["_agent_talk_validated_token"\] = ("tenant-b", {"sub": "bob"})' test file)
# In test_trusted_principal_matrix (verified: test_agent_rate_limit.py:104-112): the sub-only token must now resolve
# to the session identity `alice`; add a configured-claim conflict ({"user_id": "bob"}) that still raises 401.
# FILL IN: rewrite those lines — bounded by AC3

# AFTER — insert new tests above `async def test_custom_resolver_denial_and_failure() -> None:` (occurrences: 1,
# verified: test_agent_rate_limit.py:219), with `from navigator_session.conf import SESSION_STORAGE` and
# `from navigator_session.data import SessionData` added to the imports.
@pytest.mark.asyncio
async def test_custom_resolver_is_authoritative_over_token_claims() -> None:
    """A host resolver alone decides; claimless or conflicting tokens never 401 on that path."""
    # FILL IN: app["scope_resolver"] returning alice/tenant-a; tokens (None, {}) and (None, {"user_id": "bob",
    # "sub": "bob"}) both resolve to AgentTalkPrincipal("alice", "tenant-a") — bounded by AC1


@pytest.mark.asyncio
async def test_session_identity_needs_no_token_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default path: session user 7 admits claimless and sub-only tokens; a configured-claim mismatch is 401."""
    # FILL IN: session {"user_id": 7}; tokens {}, {"sub": "jdoe"}, {"user_id": 7} → "7"; {"user_id": 8} → 401;
    # {"user_id": ["7"]} and {"user_id": True} beside the session → 401 — bounded by AC2, AC3


@pytest.mark.asyncio
async def test_jwt_only_and_http_charge_the_same_key() -> None:
    """Real resolver, real navigator get_session and default scope resolver: HTTP and JWT-only share one key."""
    # FILL IN: a fake storage under request[SESSION_STORAGE] whose load_session returns SessionData for a test
    # header (HTTP) or for userdata["user_id"] (JWT); an enabled AgentTalkRateLimiter over a key-recording fake
    # redis in app["agent_talk_rate_limiter"]; run enforce_agent_talk_rate_limit for (a) HTTP session with
    # programs ["acme"] vs JWT whose session loads the same data, and (b) tenantless HTTP session vs JWT-only with
    # no session and a matching configured claim; assert equal keys per pair and a different key across pairs.
    # Do NOT monkeypatch resolve_agent_talk_principal, get_session or get_scope_resolver — bounded by spec §4


@pytest.mark.asyncio
async def test_quota_keys_isolate_tenant_none_global_and_separators() -> None:
    """Tenant None vs "global" and separator-colliding pairs never share a key; one principal is stable."""
    # FILL IN: acquire through AgentTalkRateLimiter with a key-recording fake redis for (None,"u") vs ("global","u"),
    # ("a:b","c") vs ("a","b:c"), ("a","bc") vs ("ab","c"); assert all distinct and a repeated principal reuses its
    # key — bounded by spec §4
```
**Why**: Covers the three reproduced bugs and the four missing tests the issue names. The agreement test drives the
real `resolve_agent_talk_principal` → `SessionScopeResolver` → `navigator_session.get_session` chain.

### FILL IN checklist
- [ ] `test_trusted_principal_matrix` sub-only assertion → success; configured-claim conflict → 401 (AC3)
- [ ] `test_custom_resolver_is_authoritative_over_token_claims` (AC1)
- [ ] `test_session_identity_needs_no_token_claim` (AC2, AC3)
- [ ] `test_jwt_only_and_http_charge_the_same_key`: no mocking of the resolver chain (spec §4)
- [ ] `test_quota_keys_isolate_tenant_none_global_and_separators` (spec §4)

---

## Acceptance Criteria

- [ ] A host-installed scope resolver alone determines the principal; token claims never cause 401/conflict there.
- [ ] Default path: session/scope identity suffices; a token lacking `user_id`/`sub` is admitted under it.
- [ ] Only the configured ID claim is compared; a differing `sub` never rejects, and a differing configured claim is 401.
- [ ] JWT-only fallback (configured claim, then `sub`) and malformed-claim rejection unchanged without session identity.
- [ ] New tests pass. `ruff check` and `black --check -l 120` are clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py -q`

---

## Test Specification

See the blueprint test stubs above. Each must assert on the returned `AgentTalkPrincipal`, on
`web.HTTPUnauthorized`, or on the Redis key passed as `redis.eval(...)` positional argument 2.

---

## Agent Instructions

1. Work in `feat-FEAT-959-handlers-agent-rate-limit-fixes` (`parrot sdd worktree ensure --slug
   handlers-agent-rate-limit-fixes --feature-id FEAT-959`), never on `dev`.
2. Verify the Codebase Contract, mark the task in-progress in `sdd/tasks/index/handlers-agent-rate-limit-fixes.json`.
3. Implement from the blueprint, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`.
4. Commit only the two listed files; close with `scripts/sdd/close_task.sh` (worktree) and fill the Completion Note.

---

## Completion Note

**Completed by**: agent:sdd-fix:0b572177 (Claude Opus 5.5, /sdd-fix session)
**Date**: 2026-12-04
**Notes**: Replaced `_token_user_id` with `_configured_claim_user_id` and `_subject_user_id`. Removed the eager claim
read at the top of `resolve_agent_talk_principal`. Claims are now read only in the default branch: the configured ID
claim is the only value compared with session/scope identity, and `sub` is read only when no other identity exists.
In `test_trusted_principal_matrix` the sub-only token now resolves to the session user (`alice`, tenant `None`,
because that point of the test patches in an empty-scope resolver), and a configured-claim mismatch still raises 401.
Added the custom-resolver authority test, the session-suffices test, the real-chain HTTP/JWT key agreement test
(fake navigator-session storage under `SESSION_STORAGE`, no mocking of the resolver, `get_session` or
`get_scope_resolver`) and the tenant `None`/`"global"`/separator key-isolation test.
Validation: `test_agent_rate_limit.py` 12 passed. Contract run: 28 passed, 1 failed. The failure is
`test_stream_rate_limit.py::test_ws_preauth_does_not_need_session_storage`, which fails identically on an unmodified
baseline of 437a78e4b1. TASK-6014 (87f4208618) removed `request["authenticated"] = True` from the WS preauth
middleware, and the FEAT-953 test still asserts it. That is merge fallout under `issue:895772a07d6a`, claimed by
another session, and out of scope here. ruff and black are clean.

**Review (adversarial, /sdd-done)**: codex + a Claude code-review subagent, given the same neutral brief.
CONFIRM (codex, major): falsy malformed configured claims (`False`/`[]`/`{}`) were read as absent by the truthiness
fallback and admitted under the session. Fixed: every present candidate is validated first, with regression cases
added. CONFIRM (Claude, nit): wiki precedence wording, and an explicit no-session assertion in the agreement test.
REJECT (Claude): "case (b) loads a session". JWT lookup keys on `"9"`, which the storage does not hold, and that is
now asserted. REJECT: "agreement/key tests pass on old code". They are requested regression guards; the
resolver-precedence and session tests detect the bug. REJECT (out of scope, pre-existing): no
`scope.user_id` vs session cross-check.

**Deviations from spec**: none
