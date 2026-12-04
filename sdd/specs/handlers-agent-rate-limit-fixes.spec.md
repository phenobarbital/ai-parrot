---
type: feature
base_branch: dev
status: approved
feature_id: FEAT-959
projects: [ai-parrot-server]
tags: [agenttalk, rate-limiting, authentication, ledger-fix]
e2e:
  policy: none
  reason: Identity-precedence fix inside one module; covered by deterministic unit tests driving the real resolver, session storage seam and admission key path. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/bots/agent-talk-rate-limiting.md]
  api_modules: [parrot.handlers.agent_rate_limit]
---
# FEAT-959 — AgentTalk rate-limit identity precedence fixes

**Status**: approved (authorized ledger fix)
**Source**: issue:505ba5bfc33e (discovered from spec:FEAT-953, which is merged and closed)

## 1. Problem and scope
FEAT-953's `resolve_agent_talk_principal` calls `_token_user_id(token_payload)` before it branches on the scope
resolver. `_token_user_id` raises 401 when a validated token has neither the configured ID claim nor `sub`. Three
valid callers are therefore rejected:

1. A host-installed scope resolver is never consulted when the token lacks both claims. FEAT-953 §2 makes that
   resolver authoritative ("it cannot be bypassed by claim fallback"), so it must decide alone.
2. On the default path, a request whose Navigator session resolves `user_id=7` is rejected for the same reason,
   although the session identity alone is sufficient.
3. A session `user_id=7` with a token carrying only a different `sub` is rejected as a conflict. `sub` is only the
   last-resort fallback "if no session identity is available" (FEAT-953 §2). It is not the configured ID claim, and
   many IdPs set it to a username or e-mail that legitimately differs from the numeric session ID.

The issue also lists tests that FEAT-953 required but never wrote. Out of scope: Lua admission, configuration,
HTTP/WebSocket boundaries, tenant rules and every other module.

## 2. Design
Token claims are resolved **lazily** and only on the default (no custom resolver) path:

- **Custom resolver installed** (`has_installed_resolver(app)`): no token claim is read and no claim error can be
  raised. The resolver's `RequestScope` alone builds the principal. Its denial is preserved, its failure is 503 and
  an empty or invalid `user_id` is 401, all unchanged. Malformed private request state (`_token_context`) still
  rejects as today.
- **Default path**: the session is loaded and the default scope resolved exactly as today. Then:
  - The **configured ID claim** is read from the validated payload, using the same lookup `resolve_user_id(None,
    payload)` uses (`AUTH_USERID_ATTRIBUTE`, then `user_id`, then the same keys nested under `AUTH_SESSION_OBJECT`).
    When present and nonempty, it is normalized and must be a nonempty scalar; containers and booleans reject
    with 401. It is the only token value compared with session or scope identity, and a mismatch rejects with 401.
  - `sub` is read **only** when neither the scope nor the session supplies a user ID and the configured claim is
    absent. It must be a nonempty scalar, otherwise 401.
  - Precedence stays `scope.user_id`, then session user ID, then configured claim, then `sub`. Tenant rules
    (session or scope tenant only, the unsigned `<tenant>:` prefix only ever rejects) are unchanged.
- An absent configured claim plus an absent `sub` is not an error by itself. It ends in 401 only when no other
  identity source exists (the existing empty-identity rejection).

Private helpers may be split or renamed: the ladder reads the configured claim and `sub` separately. The public
signatures in FEAT-953 §3 stay unchanged, and no public symbol, file or dependency is added.

The wiki page's "Identity is server-owned" gotcha gains one sentence on this precedence: a custom resolver is
authoritative, `sub` is a fallback only without session identity, and only the configured ID claim is compared.

## 3. Module breakdown and interfaces
One task, one module plus its unit tests and the wiki sentence.
- MODIFY `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py`: lazy claim resolution inside the
  default branch of `resolve_agent_talk_principal`; the custom-resolver branch never touches token claims.
- MODIFY `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py`: fix the sub-only "conflict" assertion,
  which encoded bug 3, and add the regression and missing tests from §4.
- MODIFY `wiki/bots/agent-talk-rate-limiting.md`: one sentence in the existing gotcha.

## 4. Tests
All in `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py`:
- Custom resolver plus a token without `user_id`/`sub`: the resolver's principal is returned, no 401.
- **Resolver precedence over JWT**: a custom resolver returning `alice`, with a token whose configured claim and
  `sub` name `bob`, returns `alice` without conflict and without reading claims.
- Default path, session `user_id=7`, token with neither claim: principal `7`.
- Default path, session `user_id=7`, token with only `sub="jdoe"`: principal `7` (the existing `{"sub": "bob"}`
  conflict assertion becomes this success case).
- Default path, session `user_id=7`, token whose configured claim is `8`: 401. Configured claim `7`: admitted.
- Default path, malformed configured claim (container or boolean) beside a session identity: 401.
- No session: configured claim, then `sub`, still resolve. Malformed or empty `sub` still rejects (existing test).
- **Default resolver / JWT-only agreement with HTTP, without mocking `resolve_agent_talk_principal`,
  `get_session` or `get_scope_resolver`**: a fake navigator-session storage is installed under
  `request[SESSION_STORAGE]`, and an enabled `AgentTalkRateLimiter` runs over a key-recording fake Redis. A
  cookie/HTTP-shaped request and a JWT-only request (validated-token context, session loaded through the same
  storage) for the same account charge the **same** Redis key through `enforce_agent_talk_rate_limit`. So does a
  JWT-only request with no session and a matching configured claim, against a tenantless HTTP session.
- **Tenant `None` vs `"global"`**: the two principals produce different Redis keys.
- **Separator collision**: `(tenant="a:b", user="c")` vs `(tenant="a", user="b:c")`, and tenant/user pairs whose
  naive concatenation collides, produce different keys. The same principal always produces the same key.

### Validation Contract
tests:
- packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py
- packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py
- packages/ai-parrot-server/tests/unit/test_stream_auth.py
markers: none

### Validation Notes
Run with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src` from the feature worktree.

## 5. Acceptance criteria
1. A host-installed scope resolver alone determines the principal; token claims never cause a 401 or a conflict on
   that path.
2. On the default path, a session or scope identity is sufficient. A token lacking `user_id`/`sub` is admitted
   under that identity.
3. Only the configured ID claim is compared with session/scope identity. A differing `sub` never rejects, and a
   differing configured claim still rejects with 401.
4. JWT-only fallback (configured claim, then `sub`) and malformed-claim rejection are unchanged when no session
   identity exists. Tenant and unsigned-prefix rules are unchanged.
5. The §4 tests exist and pass, including the real-resolver HTTP/JWT agreement, `None` vs `"global"` and separator
   collision. Validation-contract suites and changed-file lint pass.

## 6. Codebase contract
Verified in `origin/dev` at `d65de4fde9`: `parrot.handlers.agent_rate_limit` defines `_claimed_user_value`,
`_token_user_id`, `_token_context`, `resolve_agent_talk_principal`, `enforce_agent_talk_rate_limit`,
`AgentTalkRateLimiter.acquire` (key = `parrot:agent-talk:ratelimit:v1:` + sha256 of compact JSON
`[tenant, user_id]`), and imports `has_installed_resolver`, `get_scope_resolver` (`parrot.handlers.scope`),
`resolve_user_id` (`parrot.auth.session_identity`) and `get_session` (`navigator_session`). `SessionScopeResolver`
calls `get_session(request)`. `navigator_session.get_session` returns `request[SESSION_OBJECT]` or loads it
through `request[SESSION_STORAGE].load_session(...)`, and `navigator_session.conf` exports `SESSION_STORAGE`.
The test pattern exists in `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:149`. There is no
`fakeredis` in the environment.

### Edit sites
- `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py:147` — `def _token_user_id(payload: dict[str, Any] | None) -> str | None:` (1 occurrence(s)).
- `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py:300` — `token_user_id = _token_user_id(token_payload)` (1 occurrence(s)).
- `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py:343` — `if session_user_id and token_user_id and session_user_id != token_user_id:` (1 occurrence(s)).
- `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py:347` — `user_id = scope.user_id or session_user_id or token_user_id` (1 occurrence(s)).
- `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py:105` — `conflict["_agent_talk_validated_token"] = ("tenant-b", {"sub": "bob"})` (1 occurrence(s)).
- `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py:219` — `async def test_custom_resolver_denial_and_failure() -> None:` (1 occurrence(s)).
- `wiki/bots/agent-talk-rate-limiting.md:145` — `- **Identity is server-owned.**` (1 occurrence(s)).

## 7. Dependencies
None new. FEAT-953 is merged into dev (PR #2262).

## 8. Worktree strategy
Implement and validate in `feat-FEAT-959-handlers-agent-rate-limit-fixes`, based on `origin/dev`. The `/sdd-fix`
workflow keeps all work isolated and never switches the main checkout's branch.
