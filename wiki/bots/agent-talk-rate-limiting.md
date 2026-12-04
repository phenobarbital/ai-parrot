---
title: AgentTalk HTTP and WebSocket Rate Limiting
summary: Opt-in shared per-user and tenant quotas enforced atomically in Redis.
---

# AgentTalk HTTP and WebSocket Rate Limiting

## Purpose

AgentTalk rate limiting is an opt-in ingress guard for authenticated agent work. It applies one rolling quota to the
trusted `(tenant, user_id)` principal across:

- `POST /api/v1/agents/chat/{agent_id}` and the method-name variant;
- `type="stream_request"` messages on `/bots/{bot_id}/stream/ws`;
- every agent, conversation, WebSocket connection, reconnect, transport, and application worker that shares the same
  Redis database and configuration.

The guard is disabled by default. When enabled, authorized HTTP POST attempts and recognized WebSocket stream requests
must be admitted before uploads, task creation, `stream_start`, or agent execution. It is scoped protection, not an
application-wide abuse-control guarantee.

The quota does **not** cover AgentTalk `GET` or `PATCH`, notification sockets, MCP or A2A traffic, standalone speech
sockets, or the separate `/bots/{bot_id}/stream/sse`, `/bots/{bot_id}/stream/ndjson`, and
`/bots/{bot_id}/stream/chunked` HTTP endpoints. `AgentVoiceTalk` calls that reach the inherited `AgentTalk.post` guard
are covered, but voice-specific preprocessing before that call is not.

## Public API

- [AgentTalkRateLimitConfig](ref:parrot.handlers.agent_rate_limit.AgentTalkRateLimitConfig) — Immutable validated
  opt-in quota configuration.
- [AgentTalkPrincipal](ref:parrot.handlers.agent_rate_limit.AgentTalkPrincipal) — Trusted canonical user and optional
  tenant identity.
- [AgentTalkRateLimitDecision](ref:parrot.handlers.agent_rate_limit.AgentTalkRateLimitDecision) — Admission result and
  retry delay.
- [AgentTalkRateLimiter](ref:parrot.handlers.agent_rate_limit.AgentTalkRateLimiter) — Redis-backed rolling-window
  admission policy that borrows the application's client.
- [install_agent_talk_rate_limit](ref:parrot.handlers.agent_rate_limit.install_agent_talk_rate_limit) — Validates the
  environment and installs the limiter once during application setup.
- [resolve_agent_talk_principal](ref:parrot.handlers.agent_rate_limit.resolve_agent_talk_principal) — Resolves the
  authenticated server-side principal from scope, session, and validated JWT state.
- [enforce_agent_talk_rate_limit](ref:parrot.handlers.agent_rate_limit.enforce_agent_talk_rate_limit) — Admits a request
  or raises the transport-neutral HTTP 401, 429, or 503 response used by the handlers.

## Configuration & Parameters

Configuration is read once when `install_agent_talk_rate_limit` runs. Explicit values are validated even when limiting
is disabled.

| Environment variable | Default | Accepted values |
|---|---:|---|
| `PARROT_AGENT_TALK_RATE_LIMIT_ENABLED` | `false` | Pydantic boolean input; an invalid supplied value fails application setup. |
| `PARROT_AGENT_TALK_RATE_LIMIT_REQUESTS` | `60` | Decimal integer from 1–10000; booleans, fractions, zero, negatives, and larger values are rejected. |
| `PARROT_AGENT_TALK_RATE_LIMIT_WINDOW_SECONDS` | `60` | Decimal integer from 1–86400; booleans, fractions, zero, negatives, and larger values are rejected. |

The installed value is stored at `app["agent_talk_rate_limiter"]`. Disabled installation stores `None` and performs no
Redis, session, scope, or JWT work on requests. Enabled installation requires the application-owned async Redis client
at `app["redis"]`; a missing client raises `RuntimeError` before traffic is served. The limiter borrows that client and
never creates, closes, or changes its pool or retry policy.

Installation is idempotent and preserves the first installed value. Configuration changes therefore require an
application restart. Every worker in one deployment must use the same three settings, Redis database, and
`parrot:agent-talk:ratelimit:v1:` key prefix. Mixed worker settings are unsupported.

`StreamHandler.configure_routes` installs the limiter after `BotManager` publishes shared Redis and before it mounts
the stream routes. A custom host that mounts AgentTalk without `StreamHandler` must keep the same ordering: publish its
existing Redis client, call the installer, and only then begin serving requests.

## Usage Examples

Enable the default 60 admissions per 60 seconds before starting every application worker:

```shell
export PARROT_AGENT_TALK_RATE_LIMIT_ENABLED=true
export PARROT_AGENT_TALK_RATE_LIMIT_REQUESTS=60
export PARROT_AGENT_TALK_RATE_LIMIT_WINDOW_SECONDS=60
```

Install the policy in a custom aiohttp host. `shared_redis` is the host-owned async Redis client used by all workers:

```python
from typing import Any

from aiohttp import web

from parrot.handlers.agent_rate_limit import install_agent_talk_rate_limit


def configure_agent_talk_rate_limit(app: web.Application, shared_redis: Any) -> None:
    """Install AgentTalk admission before the application starts serving."""
    app["redis"] = shared_redis
    install_agent_talk_rate_limit(app)
```

An exhausted HTTP request receives a JSON 429 before upload parsing or agent dispatch. The delay is computed from Redis;
`1` is an example:

```http
HTTP/1.1 429 Too Many Requests
Content-Type: application/json
Retry-After: 1
Cache-Control: no-store

{"error":"rate_limit_exceeded","message":"AgentTalk rate limit exceeded.","retry_after":1}
```

If enforcement is unavailable, the HTTP response is a fixed, non-sensitive JSON 503 with a one-second retry value:

```http
HTTP/1.1 503 Service Unavailable
Content-Type: application/json
Retry-After: 1
Cache-Control: no-store

{"error":"rate_limit_unavailable","message":"AgentTalk rate limit is unavailable.","retry_after":1}
```

A missing or conflicting principal receives HTTP 401 with
`{"error":"rate_limit_identity_required","message":"AgentTalk rate limit identity is required."}` and no
`Retry-After` header. A custom scope resolver's own HTTP denial is preserved.

Only a recognized WebSocket stream request consumes a slot:

```json
{"type":"stream_request","prompt":"Summarize this document."}
```

Exhaustion sends exactly one error frame for that request and keeps the socket open for ping and a later retry:

```json
{"type":"error","code":"rate_limit_exceeded","status":429,"message":"AgentTalk rate limit exceeded.","retry_after":1,"session_id":"…","turn_id":"…"}
```

A Redis or installation failure uses the corresponding 503 frame:

```json
{"type":"error","code":"rate_limit_unavailable","status":503,"message":"AgentTalk rate limit is unavailable.","retry_after":1,"session_id":"…","turn_id":"…"}
```

Like every stream error frame, both carry the request's `session_id` and `turn_id`. Neither rejection is followed by
`stream_start`, content, a final message, or `stream_complete`. An unexpected identity
or authorization denial during dispatch sends a 401/403 error frame and then closes the socket with code `1008`.

## Gotchas

- **Identity is server-owned.** The user comes from the installed scope resolver, the session, or an already validated
  WebSocket JWT; the tenant comes only from the scope resolver or the session. Payload `user_id`, payload `tenant`, IP
  address, conversation, agent, socket, and unverified token claims never select a quota. Custom resolvers must
  normalize the same account to the same principal on HTTP and WebSocket. A tenantless `None` principal is distinct
  from a tenant named `global`. An installed scope resolver alone decides the principal, so token claims are never
  consulted on that path. Without one, a session identity wins, then the validated token's configured ID claim
  (`AUTH_USERID_ATTRIBUTE`), and its `sub` is read (and validated) only when neither supplies an identity. Only the
  configured ID claim can conflict with the session and cause a 401; a present but malformed configured claim is
  always rejected.
- **The token's tenant prefix is ignored.** The `<tenant>:` prefix on a Navigator token is not signed, so it never
  selects a quota. JWT-only callers without a session tenant share the tenantless quota of their user ID. Hosts that
  need tenant separation for them must install a scope resolver backed by server-owned or signed data. A prefix that
  contradicts a nonempty session tenant is rejected with 401.
- **Accounting happens at admission.** Every authorized AgentTalk POST counts once, including JSON, multipart,
  streaming, method-name, background, upload-only, HITL resume, malformed-body, unknown-agent, and later-failing
  attempts. Every recognized `stream_request` counts once before `stream_start`. Authentication or PBAC denials before
  the guard do not count. WebSocket connection setup, `auth`, application `ping`, protocol ping/pong, invalid JSON,
  non-object frames, and unknown message types do not count.
- **There are no refunds or server-side retries.** A failure after admission leaves the slot consumed. Reconnects do
  not reset quota. Clients should wait at least the HTTP `Retry-After` or WebSocket `retry_after` delay, add jitter, and
  submit the operation again; the limiter does not queue or poll for capacity.
- **Redis is the shared authority.** One Lua `EVAL` uses Redis time and a sorted set to decide admission atomically on
  the active primary. Keys contain a SHA-256 digest of canonical identity JSON, not raw identities or tokens. Idle keys
  expire after the configured window, and denials do not extend their lifetime.
- **Outages fail closed.** Missing installation, Redis errors, malformed replies, scope failures, and the one-second
  admission timeout return 503 without starting agent work. There is no in-memory fallback. If Redis applied an
  admission but its reply was lost, that slot remains consumed.
- **Redis failover is not durable accounting.** Atomicity holds on the active primary, but Redis failover, reset, or
  write loss can reset quotas. Use a reliable shared service; this feature is not a billing ledger or exactly-once
  durability guarantee.
- **Validate against a dedicated service.** Set `PARROT_TEST_REDIS_URL` to an isolated test Redis and run
  `packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py`. The tests use owned randomized keys;
  do not point them at production or use `FLUSHDB`.

## Related

- [Agents and Chatbots](agents-and-chatbots.md) — Core agent and chatbot concepts used by AgentTalk.
- [Agent configuration lifecycle](agent-configure-lifecycle.md) — Session-scoped AgentTalk configuration behavior.
- [SaaS authentication hardening](../migration/feat-446-saas-auth-hardening.md) — Authentication and WebSocket
  preauthentication behavior that rate-limit identity preserves.
