---
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [agenttalk, rate-limiting, redis, websocket, authentication]
docs:
  policy: required
  pages: [wiki/bots/agent-talk-rate-limiting.md]
  api_modules: [parrot.handlers.agent_rate_limit]
---

# Feature Specification: AgentTalk HTTP and WebSocket Rate Limiting

**Feature ID**: FEAT-953
**Date**: 2026-12-04
**Author**: Jesus Lara (with Codex)
**Status**: approved
**Target version**: next minor release

## 1. Motivation & Business Requirements

### Problem Statement

Add rate-limit capability to AgentTalk's HTTP handler and its WebSocket chat counterpart.
Currently these paths can dispatch agent work without a caller quota. Multiple workers,
connections, agents, or transport switches must not multiply an authenticated caller's allowance.

The user accepted a shared quota per authenticated user and tenant across HTTP and WebSocket,
disabled by default, configurable with a suggested 60 requests per minute, and Redis-backed
enforcement across workers. This specification fixes the remaining implementation contracts.

### Goals

- G1. Enforce one atomic rolling-window quota per authenticated `(tenant, user_id)` across covered transports, agents, connections and workers sharing Redis.
- G2. Keep the feature opt-in; offer validated configuration with 60 admissions per 60 seconds when enabled.
- G3. Reject excess work before execution or stream acknowledgment, with actionable HTTP and WebSocket errors and a retry delay.
- G4. Derive quota identity only from trusted authentication/scope state; preserve authentication and PBAC, and fail closed on enforcement failures.
- G5. Prove concurrency, isolation, expiry, failure and disabled-mode behavior with deterministic tests plus an actual-Redis integration check.

### Non-Goals (explicitly out of scope)

- LLM token/cost budgets, active-generation concurrency limits, waiting queues, retries on behalf of callers, or refunds after admitted work fails.
- Rate limiting GET/PATCH metadata/configuration, notification sockets, MCP/A2A, standalone speech sockets, or separate `/bots/{bot_id}/stream/{sse,ndjson,chunked}` HTTP endpoints. This is scoped ingress protection, not an application-wide abuse-control guarantee.
- AgentVoiceTalk requests that reach inherited `AgentTalk.post` receive its guard; pre-processing in subclasses is not covered by this feature.
- Deferred: per-agent, per-role and per-transport overrides — the accepted policy is one shared user/tenant budget.
- Deferred: an in-memory fallback or alternate backend — it cannot uphold the accepted cross-worker guarantee.
- Deferred: a management UI or new telemetry system — documentation and existing logging suffice.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:b11d5e0646bd3749fc5a8ad88fbf016ec43100e8b891b57c71ac2545afa5c783 evaluation_digest=sha256:845a0e8465524a6e0365c389bfbf751a59ca6646f0c282b8e9c13214a15d6cc0 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Add one server-side module, `parrot.handlers.agent_rate_limit`. Both ingress paths call
`enforce_agent_talk_rate_limit(request)`. Reuse the application-owned `app['redis']`; do
not open another connection pool, change its retry policy, or close it from this module.
`StreamHandler.configure_routes` installs the limiter before registering its routes;
`BotManager.setup` already publishes Redis before it calls this method. Custom hosts
mounting only AgentTalk must call the same installer during application setup.

#### Configuration and lifecycle

Read environment variables at installation, validate with Pydantic v2, and keep immutable
configuration for the application's lifetime:

| Environment variable | Default | Contract |
|---|---|---|
| `PARROT_AGENT_TALK_RATE_LIMIT_ENABLED` | `false` | Pydantic boolean parsing; invalid supplied values fail setup |
| `PARROT_AGENT_TALK_RATE_LIMIT_REQUESTS` | `60` | Decimal integer, 1–10000; reject booleans, fractions, zero and negatives |
| `PARROT_AGENT_TALK_RATE_LIMIT_WINDOW_SECONDS` | `60` | Decimal integer, 1–86400; reject booleans, fractions, zero and negatives |

Limits bound per-principal Redis storage and operational mistakes. Validation applies to
explicit values even when disabled. Register `app['agent_talk_rate_limiter']` as the
configured limiter or `None` when disabled. Installation is idempotent and preserves the
already-installed instance; configuration changes require an application restart.
Enabled installation without `app['redis']` raises `RuntimeError` before serving traffic.
No Redis command is issued at installation or on the disabled request path.

An absent app entry is not an implicit bypass: the guard validates the environment; when
disabled it returns immediately, when enabled it returns a structured 503 indicating missing
installation. It must not lazily mutate a frozen aiohttp application. All workers for one
deployment must use the same configuration, Redis database and key prefix.

#### Quota identity

The immutable principal is `(tenant: str | None, user_id: str)`. Use the host-installed
scope resolver when present, preserving its denial responses. Without one, reuse
`SessionScopeResolver` through `get_scope_resolver`, backed by `resolve_user_id` for
the canonical Navigator identity. Empty user identity rejects with 401. A legitimately
tenantless scope uses `None`; it does not share a key with a tenant literally named `global`.
There is no IP, conversation, agent, socket, payload `user_id`, or payload `tenant` fallback.
Custom resolver errors return 503, not a new unscoped quota; a resolver denial remains denied.
On the default path, explicitly load the session before invoking the existing scope resolver
and propagate loading errors: its internal error-to-empty-scope behavior alone cannot meet
this feature's fail-closed requirement. A normal absent session is distinct from a failed load.

The existing WebSocket JWT validator discards `(tenant, payload)` from the application's
IdP. Retain successful validation results under the private request key
`_agent_talk_validated_token`, and use them only when limiting is enabled. Never decode
unverified tokens or introduce a second JWT verification implementation.

For JWT-only connections, load the Navigator session with
`get_session(request, payload, new=False)`, as the existing speech WebSocket does. If no
session identity is available, resolve the configured ID from the **validated** payload
with `resolve_user_id(None, payload)`, then its nonempty scalar `sub`. Reject containers,
booleans and empty identifiers. A host-installed scope resolver remains authoritative and
must resolve JWT users too; it cannot be bypassed by claim fallback. Without a custom
resolver, the quota tenant is the session scope's tenant and nothing else; only `str` or
`None` is valid, and a caller with no session tenant is tenantless. The IdP-returned tenant
is **not** a fallback: `IdentityProvider.decode_token` reads it from the unsigned
`<tenant>:` prefix of the token string, so it is client input and rotating it would mint a
new quota. A host that needs a tenant for JWT-only callers supplies it through its scope
resolver from server-owned or signed data, never from that prefix. Conflicting nonempty
session/token identities reject with 401, as does a prefix that contradicts a nonempty
session tenant. Session loading failures return 503, while a normal absent session
permits verified-claim fallback for the user ID. The implementation must distinguish those
outcomes.

*Revised 2026-12-04 after code review (`issue:331e923b97f8`): the earlier IdP-tenant
fallback contradicted AC2 and AC3.*

Pin the resulting principal under `_agent_talk_rate_limit_principal` for the established
socket. Resolve it before `ws.prepare` without consuming quota. Reauthentication may renew
the same principal; it must not replace the connection with another principal. A rejected
auth frame leaves the previous validated context intact. HTTP and WebSocket authentication
for the same account must resolve the same canonical ID; hosts with noncanonical token
subjects must supply their existing scope resolver to normalize them.

#### Atomic admission algorithm

Use a single Redis sorted set per principal. Key:
`parrot:agent-talk:ratelimit:v1:<sha256(canonical-json([tenant,user_id]))>`.
Serialize the two-element array with UTF-8, compact JSON separators and normalized string
IDs before hashing. Neither raw identity nor auth tokens appear in keys or logs. The
transport, agent and conversation are deliberately absent from the key.

One Lua `EVAL` against one key performs the entire operation:

1. Read Redis `TIME` and compute integer milliseconds; worker clocks are not consulted.
2. Remove scores `<= now_ms - window_ms`, so the live window is `(now-window, now]`.
3. If the unique admission member already exists, return its prior successful admission
   without adding another entry or refreshing TTL. The member is a fresh UUID per guard
   invocation, stable across any underlying client's replay of that EVAL.
4. If the remaining cardinality is below the limit, add that member at `now_ms`, set
   `PEXPIRE` to `window_ms`, and return allowed with `retry_after=0`.
5. Otherwise do not insert or refresh expiry. Return denied and a whole-second delay
   `max(1, ceil((oldest_score + window_ms - now_ms) / 1000))`.

No check-then-increment race, pipeline split, Python lock, worker-local counter or polling.
At most `limit` live entries exist per principal. Idle keys expire; denials do not prolong
them. Bound each awaited admission to one second with `asyncio.wait_for`; propagate
cancellation. Malformed Redis replies, Redis errors and timeout return 503 without calling
the agent. Do not retry at the handler layer or fall back to memory. If Redis applied an
admission but its reply was lost, conservatively retain that consumed slot. Atomicity holds
on the active Redis primary; data loss after Redis failover/reset can reset quotas and is
an infrastructure limitation, not an exactly-once durability guarantee.

#### HTTP boundary and accounting

At `AgentTalk.post`, call the guard after the existing PBAC guard and before `handle_upload`.
Every authorized POST attempt consumes one slot, including JSON, multipart, streaming,
method-name routes, background operations, upload-only requests and HITL resume. Malformed
bodies, unknown agents and subsequent execution errors do not refund an admitted attempt.
Authentication/PBAC denials before the guard do not consume slots. GET and PATCH are unchanged.

Exhaustion returns HTTP 429 before uploads, task creation or response preparation, with
`Content-Type: application/json`, `Retry-After: <seconds>` and `Cache-Control: no-store`:

```json
{"error":"rate_limit_exceeded","message":"AgentTalk rate limit exceeded.","retry_after":1}
```

The example delay is illustrative; the actual value comes from Redis. Backend or installation
failure returns HTTP 503 with `error="rate_limit_unavailable"`, a fixed non-sensitive message,
and `retry_after=1`, plus the same headers. Missing identity returns 401 with
`error="rate_limit_identity_required"` and no retry header. Preserve custom resolver HTTP
denials unchanged. Successful response bodies, headers and streaming formats remain unchanged.

#### WebSocket boundary

Scope: `/bots/{bot_id}/stream/ws`, `type="stream_request"`. Validate that each decoded text
frame is an object before dispatch. Invalid JSON, non-object frames, unknown types, `auth`,
`ping`, protocol ping/pong and connection establishment consume no quota. Every recognized
`stream_request` consumes one admission before `stream_start` or `bot.ask_stream`.
Keep the existing prompt extraction contract; this feature does not rename `prompt` to `query`.

On exhaustion send exactly one frame for that request:

```json
{"type":"error","code":"rate_limit_exceeded","status":429,"message":"AgentTalk rate limit exceeded.","retry_after":1}
```

On backend failure use `code="rate_limit_unavailable"`, `status=503`, `retry_after=1`.
No `stream_start`, content, final message or `stream_complete` follows a rejection. Keep the
socket open so the client can ping and retry. Identity denial before upgrade is HTTP 401;
an unexpected identity/authorization denial during dispatch is an error frame with status
401/403, followed by close code 1008. Handle these explicitly so the existing broad
exception handler cannot turn rate-limit failures into `Invalid JSON`. Do not send raw
exception text, token claims or Redis connection details. Reconnects do not reset quota.

### Component Diagram

```text
BotManager.setup -> existing app['redis']
                -> StreamHandler.configure_routes -> install_agent_talk_rate_limit

AgentTalk.post -- auth/PBAC --+--> shared guard --> one atomic Redis admission
WS stream_request -- auth --+        |                     |
                             identity/scope           allow or reject
                                                         |
                                           agent dispatch / 429 or WS error
```

### Integration Points

| Existing component | Integration type | Notes |
|---|---|---|
| `AgentTalk.post` | admission call | Before parsing/uploading and any background continuation |
| `StreamHandler` | startup, identity and per-message admission | Preserve routes, auth middleware and successful frames |
| `BotManager._register_shared_redis` | reuse unchanged | Owns Redis lifecycle; runs before stream route setup |
| `get_scope_resolver` / `resolve_user_id` | reuse unchanged | Canonical trusted identity and tenant resolution |

### Data Models and New Public Interfaces

The Pydantic models and callable signatures in §3 are the complete new module API.
No new HTTP route, client SDK, provider integration, backend interface, or dependency is added.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Redis quota and trusted principal | R7 | Shared Redis: `packages/ai-parrot-server/src/parrot/manager/manager.py:1773`; scope: `packages/ai-parrot-server/src/parrot/handlers/scope.py:145`; Pydantic: `packages/ai-parrot/pyproject.toml:54`. Gap N1: no shared ingress limiter (`rg -n 'AgentTalkRateLimit\|enforce_agent_talk_rate_limit' packages/ai-parrot-server/src` with alternation enabled returned no matches). | G1–G5, AC1–AC5, AC8–AC10 | One concrete limiter, models and small setup/guard/identity functions; Lua atomic operation | ~250 |
| M2: HTTP admission boundary | R7 | Existing POST/PBAC path: `packages/ai-parrot-server/src/parrot/handlers/agent.py:1586`. Gap N2: no admission guard in this handler (`rg -n 'rate_limit\|RateLimit'` with alternation enabled on that file returned no matches). | G1, G3–G5, AC3, AC6, AC9 | Import and one awaited guard; new behavior tests at the ingress boundary | ~5 |
| M3: WebSocket admission and setup | R7 | Existing validator, message dispatch and route registration: `packages/ai-parrot-server/src/parrot/handlers/stream.py:344`, `:419`, `:484`. Gap N3: no quota or retained token identity (`rg -n 'rate_limit\|RateLimit\|agent_talk_validated_token'` with alternation enabled on that file returned no matches). | G1–G5, AC3, AC7–AC10 | Retain validated identity, install shared limiter, guard messages, explicit errors | ~100 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 3 · est. new LOC 355.

Rungs describe the remaining work, not the underlying dependencies. R2: the existing
voice-broadcast `_RateLimiter` is a private process-local boolean gate, unsuitable for
cross-worker enforcement/retry metadata. Provider retry controls are outbound. R3: stdlib
supplies JSON, hashing, UUID and timeout, not distributed admission. R4/R5: aiohttp and the
installed Redis client supply transport/EVAL, not this quota/identity/protocol policy.
R6: HTTP wiring alone is one call, but the new boundary's security/accounting behavior and
new test file require M2's recorded R7 work. No reusable limiter covering these gaps was found.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | §2 algorithm, identity precedence, env validation, exact signatures below and error codes fixed | — |
| M2 | yes | One guard after PBAC before upload; all POST attempts count; responses from M1 | — |
| M3 | yes | Same-principal authentication, per-stream-request check before acknowledgment, fixed frames and close policy | — |

### Module 1: Redis quota and trusted principal

- **Path**: CREATE `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py`.
- **Owned validation/docs**: CREATE `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py`, `packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py`, `wiki/bots/agent-talk-rate-limiting.md`.
- **Responsibility**: configuration, scope resolution, bounded atomic admission and transport-neutral enforcement through aiohttp exceptions.
- **Depends on**: existing scope/identity helpers and shared Redis.
- **Interface Skeleton** (declarations and docstrings only; no implementation bodies):

```python
class AgentTalkRateLimitConfig(BaseModel):
    """Immutable validated opt-in quota; validate the environment as specified in §2."""
    enabled: bool = False
    requests: int = 60
    window_seconds: int = 60

class AgentTalkPrincipal(BaseModel):
    """Immutable authenticated identity; user_id is nonempty, tenant may be None."""
    user_id: str
    tenant: str | None

class AgentTalkRateLimitDecision(BaseModel):
    """Immutable decision: allowed implies retry_after=0; denied implies >=1."""
    allowed: bool
    retry_after: int

class AgentTalkRateLimiter:
    """One Redis-backed rolling-window policy; never owns or closes the supplied client."""
    def __init__(self, redis: Any, config: AgentTalkRateLimitConfig) -> None:
        """Retain the existing async Redis client and immutable validated configuration."""
    async def acquire(self, principal: AgentTalkPrincipal) -> AgentTalkRateLimitDecision:
        """Atomically admit within one second; propagate backend errors/cancellation; never refund."""

def install_agent_talk_rate_limit(app: web.Application) -> None:
    """Idempotently validate env/setup; missing Redis when enabled fails startup; disabled does no I/O."""

async def resolve_agent_talk_principal(request: web.Request) -> AgentTalkPrincipal:
    """Resolve trusted scope/validated JWT per §2; reject absent/conflicting identity and resolver failures."""

async def enforce_agent_talk_rate_limit(request: web.Request) -> None:
    """Return on disabled/admitted; raise JSON HTTP 429/503/401 or preserve scope denials; no agent work."""
```

Use private helpers only for canonical serialization, configuration loading, response construction
and Lua result validation. They are private implementation details (AC11).

### Module 2: HTTP admission boundary

- **Path**: MODIFY `packages/ai-parrot-server/src/parrot/handlers/agent.py`.
- **Owned validation**: CREATE `packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py`.
- **Responsibility**: reject before resource consumption while preserving existing auth/PBAC and successful responses.
- **Depends on**: M1, importing `enforce_agent_talk_rate_limit`.
- **Interface Skeleton**:

```python
# verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:139
class AgentTalk(SafeUploadMixin, BaseView):
    # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:1586
    async def post(self):
        """Preserve auth/PBAC; admit once before uploads; reject 429/503/401 before dispatch or streaming."""
```

The existing public signature stays unchanged. Add no exemption or guard inside lower-level
execution helpers: that would risk bypassing or double-charging streaming/background/resume work.

### Module 3: WebSocket admission, identity and installation

- **Path**: MODIFY `packages/ai-parrot-server/src/parrot/handlers/stream.py`.
- **Owned validation**: CREATE `packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py`.
- **Responsibility**: install the limiter; retain trusted JWT context; gate messages; preserve usable control frames.
- **Depends on**: M1, importing the installer, principal resolver and enforcement guard.
- **Interface Skeleton**:

```python
# verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:66
class StreamHandler(BaseHandler):
    # verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:344
    async def _validate_token(self, request: web.Request, token: str) -> bool:
        """Keep the existing IdP validator; retain validated context; reject principal switches when enabled."""
    # verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:287
    async def stream_websocket(self, request: web.Request) -> web.WebSocketResponse:
        """Resolve/pin enabled quota identity before upgrade without charging; validate object frames."""
    # verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:419
    async def _handle_message(
        self, ws: web.WebSocketResponse, data: dict, bot: AbstractBot, request: web.Request,
    ):
        """Charge stream_request before stream_start; explicit 429/503 frames; control frames remain uncharged."""
    # verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:484
    def configure_routes(self, app: web.Application):
        """Install the limiter before routes; preserve existing auth middleware and endpoint registration."""
```

Preserve `_ws_subprotocol_preauth_middleware`'s existing ordering and validation contract.
When disabled, do not add session/principal resolution or change token acceptance. The
existing `auth` frame still uses `authorization: "Bearer ..."`; do not change its wire grammar.

## 4. Test Specification

### Unit Tests

Names below describe tests to create, not existing pytest nodes.

| Test behavior | Module | Required assertion |
|---|---|---|
| Configuration and setup | M1 | Defaults, enabled/disabled, invalid bounds/types, missing Redis, idempotent install, missing installation fail-closed |
| Disabled fast path | M1 | No Redis, session, scope or JWT resolution; success path unchanged |
| Trusted principal | M1 | Integer/UUID normalization through canonical helper, custom scope precedence, global tenant, unsigned token tenant prefix never selecting a quota, missing identity, conflicting credentials and session/resolver failures |
| Key construction | M1 | Distinct tenants/users cannot collide through separators; same principal has same key independent of transport/agent/session; no cleartext identities |
| Backend decisions/failures | M1 | Strict reply validation; 429 delay rounding, one-second timeout, error mapping and cancellation propagation; no fallback |
| HTTP ordering | M2 | 401/403 precede charging; 429/503 precede handle_upload, bot resolution, ask/ask_stream, resume and task creation |
| HTTP accounting | M2 | One admission for every POST path including malformed/unknown-agent/failed requests after the guard; no refunds or duplicate charges; GET/PATCH unchanged |
| HTTP successful compatibility | M2 | JSON, chunked output and auth-required trailers remain intact when admitted/disabled |
| WebSocket protocol | M3 | Only stream_request charged; rejection sends one error, no start/complete, socket remains usable for ping/retry |
| WebSocket identity | M3 | Cookie/header/JWT-only connections share canonical quota; reconnect and parallel sockets do not reset it; valid reauth same identity works; switched/invalid identity leaves pinned state intact |
| WebSocket error handling | M3 | Invalid JSON and non-object frames consume no quota; known errors are not mislabeled Invalid JSON; no secrets disclosed |

### Integration Tests

| Scenario | Required evidence |
|---|---|
| Actual Redis concurrency | Two independent async Redis clients and limiter instances race more than N admissions for one principal: exactly N allowed, including identical-timestamp members |
| Rolling window/TTL | Original Lua runs against Redis; expired seeded entries are removed, active entries count, oldest active entry determines retry, denied operations do not extend TTL, admitted entries have bounded TTL |
| EVAL replay | Replaying the same admission UUID during the window does not consume another slot; a new request UUID does |
| Cross-transport quota | aiohttp HTTP and actual WebSocket requests against two app instances sharing Redis consume one budget; swapping agent/session/payload identity cannot evade it |
| Isolation and recovery | Different user/tenant gets independent capacity; Redis error prevents dispatch; after service recovery retained quota still applies |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py
- packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py
- packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py
- packages/ai-parrot-server/tests/unit/test_stream_auth.py
- packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py::TestWsSubprotocolPreauth
- packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py
markers: none

### Validation Notes

The first four operands are declared CREATE files and must exist after implementation.
The others exist and protect current behavior. No real LLM calls or deterministic E2E CLI
are needed: aiohttp test applications and stub agents suffice. Run with
`PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src` in the feature worktree.
Store test logs in `artifacts/logs/FEAT-953/` in the primary checkout.

### Test Data / Fixtures

- Fake agents record calls and yield fixed strings/messages; assert zero dispatch on rejection.
- Existing AsyncMock/aiohttp test patterns; freeze or control fake backend time for unit boundaries.
- Integration fixture reads `PARROT_TEST_REDIS_URL` for a dedicated test Redis, requires connectivity,
  and fails with an actionable message if absent. Do not silently skip required atomicity evidence.
  Use random synthetic principal IDs and delete only keys owned by that test; never FLUSHDB.
- Provision that Redis in the implementation validation environment. `redis-server` was not on this
  authoring host's PATH; no new Python dependency or infrastructure deployment is part of this spec.
- Use independent pools/application instances for concurrency; testing a fake alone cannot prove Lua atomicity.

## 5. Acceptance Criteria

- [ ] AC1. Disabled by default; enabling uses validated 60/60 defaults, explicit bounds and restart semantics; disabled requests perform no quota backend/identity work.
- [ ] AC2. At most N admissions survive in the rolling window per principal on the active Redis primary, even across workers, transports, agents, sockets and reconnects.
- [ ] AC3. Only authenticated server identity/tenant determines quota; body/query/session-ID changes cannot bypass it; JWT-only and HTTP identities agree.
- [ ] AC4. One atomic Redis operation decides admission using Redis time, bounded storage/TTL, unique members and replay-safe admission within the live window.
- [ ] AC5. Missing installation/backend, malformed replies, timeout and scope failures fail closed; no memory fallback; cancellation propagates; no agent work begins.
- [ ] AC6. HTTP limit rejection is JSON 429 with Retry-After before uploads/tasks/streams; all covered POST attempts count once; GET/PATCH unchanged; successful output formats preserved.
- [ ] AC7. WebSocket limit rejection has the exact error code/status/delay, no stream acknowledgment or execution, and leaves ping/retry usable; control/invalid messages are uncharged.
- [ ] AC8. Missing/conflicting identity is rejected; WebSocket principal switching is rejected without corrupting the current principal; existing authentication and PBAC protections remain.
- [ ] AC9. All §4 operands pass, including actual-Redis multi-client and cross-transport tests; no real provider calls are required.
- [ ] AC10. The §10 wiki page documents setup, precise scope/accounting, response examples, Redis outage/failover limits and client retry behavior.
- [ ] AC11. No public symbol, file or dependency beyond §3, §6 Edit Sites and §7 dependencies is introduced without revising this spec.

## 6. Codebase Contract

Verified against **08f9ed2b55072bd734bdb8452b5b6820f2cd1a8a** on 2026-12-04.
References describe current code; proposed symbols in §3 do not yet exist.

### Verified Imports

```python
from aiohttp import web  # existing use: packages/ai-parrot-server/src/parrot/handlers/agent.py:18
from pydantic import BaseModel  # existing use: packages/ai-parrot-server/src/parrot/handlers/agent.py:20
from navigator_session import get_session  # existing use: packages/ai-parrot-server/src/parrot/handlers/agent.py:24
from parrot.auth.session_identity import resolve_user_id  # packages/ai-parrot/src/parrot/auth/session_identity.py:92
from parrot.handlers.scope import get_scope_resolver, has_installed_resolver  # packages/ai-parrot-server/src/parrot/handlers/scope.py:140
```

M2/M3 import the new helpers from `.agent_rate_limit` only after M1 creates that module.
The Redis client is supplied by the app; do not construct it or require a new package.

### Existing Class Signatures and Call Sites

| Component | Existing contract | Verified at |
|---|---|---|
| `AgentTalk` | `class AgentTalk(SafeUploadMixin, BaseView)` with auth/session decorators | `packages/ai-parrot-server/src/parrot/handlers/agent.py:137` |
| HTTP entry | `async def post(self)`; PBAC precedes upload parsing | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1586`, `:1634`, `:1642` |
| Conversation identity | `_get_user_session(self, data: dict)` prefers payload `user_id`; not quota identity | `packages/ai-parrot-server/src/parrot/handlers/agent.py:979` |
| Shared Redis | `_register_shared_redis(self) -> None`; preserves borrowed client and owns only its created pool | `packages/ai-parrot-server/src/parrot/manager/manager.py:1773` |
| Setup ordering | Redis registration before `StreamHandler().configure_routes(self.app)` | `packages/ai-parrot-server/src/parrot/manager/manager.py:2509`, `:2774` |
| Stream class/routes | `class StreamHandler(BaseHandler)`; four independently mounted stream routes | `packages/ai-parrot-server/src/parrot/handlers/stream.py:66`, `:484` |
| Token validator | `_validate_token(request, token) -> bool`; `app['auth']._idp.decode_token(code=token)` returns `(tenant,payload)` | `packages/ai-parrot-server/src/parrot/handlers/stream.py:344`, `:363` |
| WS preauthentication | `_ws_subprotocol_preauth_middleware` sets `request['authenticated']` after token validation | `packages/ai-parrot-server/src/parrot/handlers/stream.py:370` |
| WS dispatch | `_handle_message(self, ws, data: dict, bot: AbstractBot, request)`; sends start before `bot.ask_stream` | `packages/ai-parrot-server/src/parrot/handlers/stream.py:419`, `:456` |
| Prompt contract | `_extract_stream_params(self, payload, *extra_ignored_keys)` reads `prompt`, not the docstring's `query` | `packages/ai-parrot-server/src/parrot/handlers/stream.py:107` |
| Scope | `RequestScope(user_id: str \| None, tenant: str \| None, groups: frozenset[str], ...)`; resolver has `async resolve(request)` | `packages/ai-parrot-server/src/parrot/handlers/scope.py:40`, `:73` |
| Scope selection | `get_scope_resolver(app)` chooses installed/legacy/default resolver | `packages/ai-parrot-server/src/parrot/handlers/scope.py:145` |
| Canonical ID | `resolve_user_id(request: Any, session: Any = None) -> str \| None` | `packages/ai-parrot/src/parrot/auth/session_identity.py:92` |
| Token session hydration precedent | `await get_session(request, user.raw_payload, new=False)` | `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:105` |
| Inadequate existing limiter | `_RateLimiter.allow(key: str) -> bool`, process-local deque and monotonic clock | `packages/ai-parrot-server/src/parrot/handlers/voice_broadcast.py:149` |

The local installed Redis client exposes `eval(script, numkeys, *keys_and_args)` via
`redis/commands/core.py:5662`; the async client used by BotManager awaits this operation.
This is verified dependency API evidence, not a repository edit site.

### Integration Points

| New component | Connects to | Via | Verified at |
|---|---|---|---|
| HTTP admission | `AgentTalk.post` | Await guard after PBAC before upload | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1639` |
| WS admission | `StreamHandler._handle_message` | Await guard before start acknowledgment | `packages/ai-parrot-server/src/parrot/handlers/stream.py:452` |
| Installation | `StreamHandler.configure_routes` | Idempotent setup before route additions | `packages/ai-parrot-server/src/parrot/handlers/stream.py:504` |
| Principal resolver | Existing scope + canonical identity | Read server state only | `packages/ai-parrot-server/src/parrot/handlers/scope.py:97`, `:103` |

### Does NOT Exist (Anti-Hallucination)

- N1. `parrot.handlers.agent_rate_limit`, `AgentTalkRateLimiter`, `enforce_agent_talk_rate_limit`, `install_agent_talk_rate_limit`: no matches from `rg -n 'AgentTalkRateLimit|enforce_agent_talk_rate_limit|install_agent_talk_rate_limit' packages/ai-parrot-server/src packages/ai-parrot-server/tests`.
- N2. An AgentTalk admission guard: `rg -n 'rate_limit|RateLimit' packages/ai-parrot-server/src/parrot/handlers/agent.py` returned no matches.
- N3. A StreamHandler quota or retained JWT principal: `rg -n 'rate_limit|RateLimit|agent_talk_validated_token' packages/ai-parrot-server/src/parrot/handlers/stream.py` returned no matches.
- There is no `AgentTalk` WebSocket method: chat WS dispatch is in `StreamHandler`; `/ws/user` is a separate notification/chat-channel manager and not the target.
- Wiki `wiki/bots/agent.md` mentions `parrot/handlers/agent_talk.py`; that legacy path is not the verified source. Use `packages/ai-parrot-server/src/parrot/handlers/agent.py`.
- Do not assume the existing `TokenValidator` is the same as the app's IdP; this design preserves StreamHandler's app-bound validator and does not import it.

### Edit Sites (Blueprint Anchors)

Base commit: **08f9ed2b55072bd734bdb8452b5b6820f2cd1a8a**. Counts verified with
`grep -Fc` (literal fixed-string form of `grep -c`). The StreamHandler class anchor contains
the exact method attachment points recorded in M3's skeleton. Recheck at task decomposition.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `    async def post(self):` | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1586` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | `class StreamHandler(BaseHandler):` | `packages/ai-parrot-server/src/parrot/handlers/stream.py:66` | 1 |
| `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_stream_rate_limit.py` | CREATE | — | — | — |
| `wiki/bots/agent-talk-rate-limiting.md` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- aiohttp and async I/O; no provider SDK calls, new framework, middleware-wide quota or changes to `clients/base.py`.
- Pydantic v2 frozen models; environment is server-owned; no request payload can set policy.
- Existing logging only; fixed error text, no prompts, tokens, payloads, principal IDs or Redis URLs in errors/logs.
- Redis `EVAL` is one bounded single-key operation. Do not use a client-side lock to claim cross-worker safety.
- Preserve existing auth decorators, PBAC ordering, session behavior and normal stream bytes.
- Keep retry metadata on rejection only. Clients must wait at least the advertised delay and should add jitter.

### Known Risks / Gotchas

- Redis availability becomes required only when enabled; fail-closed 503 is deliberate. A one-second
  timeout can consume a slot without work if Redis applied the script before the timeout.
- Redis reset/failover with lost writes may reset quotas. Use a dedicated reliable Redis service;
  the feature does not promise durable billing or financial-grade accounting.
- Custom scopes must produce consistent identity/tenant across transports. Failures must not open
  a tenantless escape hatch. Tenantless identities are distinct from every named tenant.
- Rolling policy changes across workers are not supported: roll consistent settings together.
- Streams are charged once at admission, not per chunk. This does not cap long-lived work or
  inbound frame flooding; deployment ingress controls handle those separate resource limits.
- Separate StreamHandler HTTP endpoints remain outside this scope and can invoke the same bots.
  Operators requiring universal protection must restrict those routes or expand the approved scope.
- FEAT-952's SSE proposal also targets agent.py. Rebase/reverify if it lands first; this guard
  precedes format selection, so rate-limit errors remain ordinary HTTP JSON before SSE starts.

### External Dependencies

No additions or manifest changes.

| Package/platform | Evidence | Use |
|---|---|---|
| Pydantic v2 | `packages/ai-parrot/pyproject.toml:54` | Config/principal/decision models |
| aiohttp via existing Navigator stack | `packages/ai-parrot/pyproject.toml:134`; `packages/ai-parrot-server/src/parrot/handlers/agent.py:18` | Responses, exceptions and WebSocket integration |
| navigator-session | `packages/ai-parrot/pyproject.toml:117` | Trusted session hydration |
| redis.asyncio, already resolved | `uv.lock:14203`; existing import at `packages/ai-parrot-server/src/parrot/manager/manager.py:1792` | Borrowed client and atomic EVAL; no new pool |
| Python standard library | `asyncio.wait_for`, `json.dumps`, `hashlib.sha256`, `uuid.uuid4` | Bounded async operation and canonical key/member creation |

## Worktree Strategy

- **Isolation**: per-spec, one feature worktree for FEAT-953; task sub-worktrees follow the SDD engine convention.
- **Module dependency graph**: M2 → M1 (guard import); M3 → M1 (installer, resolver and guard imports). No M2/M3 source dependency; they can run concurrently once M1's contract exists.
- **Shared files**: none across modules. M3 exclusively owns all stream.py edits; M1 owns the Redis integration file and docs. Run the final cross-transport validation after M2 and M3 are available; do not introduce a false code dependency between them.
- **Exclusive resources**: the actual-Redis tests need a dedicated test URL and use unique principals/owned keys, enabling parallel execution. No global migration, lockfile update or shared pool teardown.
- **Cross-feature dependencies**: none required. FEAT-952 shares agent.py and requires anchor revalidation if merged first.

## Decisions

```yaml
schema_version: 1
document_id: agent-talk-ratelimit
entries:
  - id: shared-redis-admission
    statement: Enabled AgentTalk HTTP and chat WebSocket ingress must share one atomic Redis rolling-window quota per authenticated user and tenant across workers, and reject work when enforcement is unavailable.
    relation: requires
    about: [server]
    targets:
      - file:packages/ai-parrot-server/src/parrot/handlers/agent.py
      - file:packages/ai-parrot-server/src/parrot/handlers/stream.py
    contradicts: []
    supersedes: []
    rationale: The user explicitly accepted cross-transport, Redis-backed enforcement across workers; local fallback or separate quotas would violate that guarantee.
    rejected_alternatives: [per-process counters, separate transport budgets, fail-open backend errors]
  - id: trusted-quota-principal
    statement: Rate-limit keys must derive from trusted authentication and server scope, never client-supplied conversation identity, and WebSocket JWT authentication must retain the validated principal.
    relation: requires
    about: [auth, server]
    targets:
      - file:packages/ai-parrot-server/src/parrot/handlers/agent.py
      - file:packages/ai-parrot-server/src/parrot/handlers/stream.py
    contradicts: []
    supersedes: []
    rationale: AgentTalk accepts payload user IDs for conversation handling, while the current WebSocket validator discards token identity; neither is sufficient for an enforceable caller quota.
    rejected_alternatives: [payload-keyed quotas, connection-keyed quotas]
```

## Consequences

<!-- decision-audit: input_digest=sha256:b11d5e0646bd3749fc5a8ad88fbf016ec43100e8b891b57c71ac2545afa5c783 evaluation_digest=sha256:845a0e8465524a6e0365c389bfbf751a59ca6646f0c282b8e9c13214a15d6cc0 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, server
- Unmapped tags: agenttalk, authentication, rate-limiting, redis, websocket
- Targets resolved: 2/2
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
      "auth",
      "server"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "agenttalk",
      "authentication",
      "rate-limiting",
      "redis",
      "websocket"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:845a0e8465524a6e0365c389bfbf751a59ca6646f0c282b8e9c13214a15d6cc0",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:b11d5e0646bd3749fc5a8ad88fbf016ec43100e8b891b57c71ac2545afa5c783",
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
    "structural_revision": "sha256:eddb825f8de4f2671b599d6ebdbb38eb6aab51c5a4a6dbc5a808ab056a902e4f",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Quota scope — user accepted: per authenticated user + tenant, shared across transports.
- [x] Activation/threshold — user accepted: disabled by default; configurable, suggested 60 requests/minute.
- [x] Distributed enforcement — user accepted Redis-backed enforcement across workers.
- [x] Failure/accounting policy — design decision: fail closed with 503, no refunds, count authorized POST attempts and recognized WS stream requests; documented in §2.
- [x] Identity and control messages — design decision: trusted canonical principal, preserve JWT-only access, ping/auth uncharged, no mid-connection principal switching.

No unresolved design blockers. Release scheduling is informational; the target is the next minor release.

## 9. Design Research Cross-Check

Status: **skipped** — direct inline request; no accepted brainstorm/proposal or completed intake,
so the optional independent design-research precondition was not met. No independent review
is claimed. Author performed the required Lean Review L1–L10: module coverage, verified reuse,
new-code gaps, file ownership, dependency evidence, goal traceability, no speculative layers,
trust-boundary behavior, tests and fidelity to accepted policy all pass.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

- **Policy**: required.
- **Pages**: CREATE `wiki/bots/agent-talk-rate-limiting.md` (M1): environment setup, custom-host
  installer ordering, canonical identity, exact routes and accounting, HTTP/WS errors/retry,
  shared Redis requirements, failure/failover semantics, consistent rollout and validation prerequisites.
- **API modules**: `parrot.handlers.agent_rate_limit`; Google-style docstrings must describe
  identity rejection, disabled behavior, lifecycle ownership and failure semantics.
- Documentation delivery is recorded by `parrot sdd techwiki check`; policy is informational
  for SDD closeout and does not add a separate deployment gate.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara (with Codex) | Initial spec with user-accepted shared, opt-in Redis rate-limit policy |
