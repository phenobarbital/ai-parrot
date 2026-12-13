---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations, ai-parrot-server]
tags: [hitl, audit, events, escalation, persistence]
docs:
  policy: required
  pages: [wiki/integrations/hitl-audit.md]
  api_modules: [parrot.human.events, parrot.human.journal, parrot.human.audit, parrot.human.ingress, parrot.human.manager]
---

# Feature Specification: HITL Audit and Lifecycle Events

**Feature ID**: FEAT-951
**Date**: 2026-12-03
**Author**: Jesus Lara (with Codex)
**Status**: approved
**Target version**: TBD (next minor)

## 1. Motivation & Business Requirements

### Problem Statement

The validated multi-tier `parrot.human` workflow needs a complete, timestamped history:
when human input was requested, who answered at each tier, what they answered, and when
and by whom an escalation occurred. Each lifecycle step must emit an event that applications
can subscribe to, including original message receipt, pre-send, card/message send, response,
and distinct approval, rejection and escalation events.

Current tier callbacks are best-effort and Redis interaction/result records expire. They
cannot by themselves guarantee a durable history. Escalation drops the respondent identity,
and the suspend entry point bypasses the common dispatch method.

### Goals

- G1. Produce correlated, timestamped events for the complete HITL lifecycle across tiers and channels.
- G2. Preserve each respondent's identity and answer, distinguishing individual answers from consensus outcomes.
- G3. Preserve escalation actor, reason, source tier and destination tier; identify automatic transitions as system actions.
- G4. Implement audit persistence as an event subscriber, as proposed by the user, and allow additional independent subscribers.
- G5. Define durable delivery, retry, deduplication and failure semantics explicitly, preserving existing callback compatibility.
- G6. Cover blocking, suspend and hybrid interaction entry points, delivery failures, timeouts, cancellation and terminal races.

### Non-Goals (explicitly out of scope)

- Replacing HITL routing, consensus rules, existing card rendering or provider SDKs.
- A durable workflow scheduler: this feature records actual transitions and does not invent
  a timeout/decision when Redis TTL alone expires without any worker executing that transition.
- Deferred: audit dashboard — no UI requested.
- Deferred: cryptographic signing of audit records — no tamper-evidence requirement supplied.
- Deferred: a new event broker — reuse the declared `navigator-eventbus` dependency.
- Deferred: automatic retention/compaction — needs an operator-approved archival and consumer-watermark policy; no unacknowledged audit evidence may be trimmed.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:daa0c6122162a0e4cbcc5c516b03ef136938caef455261f2735a9648d1400c7c evaluation_digest=sha256:639c596f69caaa3b248b932320eaf61c0f2832c78277d54029d8771941965ccb rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Events are the source of the audit history; PostgreSQL persistence is a subscriber.**
The manager produces immutable lifecycle records. A successful durable append is required
before the corresponding internal transition takes effect or an external action begins.
The audit subscriber persists records asynchronously and independently of ordinary consumers.
PostgreSQL outages delay audit materialization; Redis journal failures stop the affected step.
A manager creates its journal lazily over its existing Redis client when `event_journal=None`;
None is automatic configuration, not an audit opt-out. An injected journal must use the same
Redis database/key namespace. A journal append is awaited, never a detached callback.
Existing `on_event` and tier/policy callbacks remain compatible and best-effort.

Reuse `navigator_eventbus.EventEnvelope`, `RedisStreamsBackend`, and `DefaultCodec`.
Do not treat `EventBus.core.publish()` return as proof of durability: the installed
`BusCore.publish` catches ordinary outbox append failures. Do not put the mandatory audit
subscriber behind `BusCore`'s error-isolating dispatch: even a failed DLQ callback is swallowed.
Use `RedisStreamsBackend.start_consumer(audit_subscriber)` directly for this subscriber;
its callback returns only after the PostgreSQL transaction commits. Exceptions leave the
entry pending for reclaim. Optional application subscribers can use the normal EventBus API.

An HITL-specific journal adapter coordinates existing Redis state and stream writes in one
transaction. It is not a new broker. The same Redis connection/database must own HITL state
and its journal. The manager's current `SET NX` terminal ownership is preserved, but the
winning result and its terminal events are committed together; no winner can resolve a
future or publish rehydration before that commit. Nonterminal response accumulation and
tier cursor changes use optimistic concurrency against the loaded state to prevent lost
responses and stale-tier decisions. A failed comparison reloads state; it must not replay
an external send automatically.

### Component Diagram

```text
trusted ingress / HITL entry points
                 |
                 v
HumanInteractionManager ----> Redis state + durable HITL event stream
       |                       (one atomic commit for state transitions)
       v                                         |
HumanChannel / tier action                       +--> audit consumer group
(pre-send committed first)                       |      -> PostgreSQL audit table
                                                 |
                                                 +--> application consumer group(s)
                                                        -> subscribed operations
```

### Both input boundaries and scope lifetime

For each original message to an agent configured for HITL auditing, emit
`hitl.message.received` immediately after authenticated parsing/agent resolution, before
waiting for that agent's request lock, output routing, skill execution, guardrails, model
calls or tools. Then emit `hitl.interaction.requested` for **each** new request created by
any of the three manager entry points. Multiple requests can share one source message.
A message that never reaches HITL still has its ingress record. A direct manager request
without a user message emits only `requested`, with explicit null source-message fields;
never fabricate a user-message receipt.

`hitl_message_scope` owns an immutable Pydantic context in a ContextVar. HTTP AgentTalk
opens the outer scope after access/session validation and normal input parsing; its BaseBot
call sees that scope and reuses it. Direct/native-platform BaseBot calls open the scope at
entry if no outer one exists. Nested agent calls inherit it without duplicating receipt.
The receipt timestamp represents the first supported trusted application boundary, not the
TCP packet arrival or an unverified platform timestamp. Do not truncate `question` to the
512-character BeforeInvokeEvent summary. Attachments are referenced by existing identifiers,
not copied as binary blobs. Runtime credentials are never included. If no authenticated identity exists at a trusted
direct-call boundary, actor_kind is unknown; never relabel the literal anonymous fallback
as a verified person.

Bind/reset context around the **whole** await/async-generator iteration, including early
return, cancellation, exceptions and stream close. A task may inherit the context only for
the lifetime of its originating operation. Never keep per-user correlation on a shared bot
attribute; only the journal binding is per-agent. At the start of each HITL request, copy
correlation, source-message ID, receipt timestamp and session ID into the interaction before
persisting it. Only missing values are filled; conflicting explicitly supplied trusted context
must raise rather than silently relink the history.

HITL response requests are not new original-message ingress. AgentTalk's `hitl_response`
branch restores context from the **server-loaded interaction**, including on `bot.resume`,
so another HITL request during resume still refers to the original message. Body-provided
correlation/actor fields cannot override this. Other orchestrators can use the same explicit
`resume_context` API with a server-stored context. Preserve existing legacy rehydration
payload keys and add `correlation_id`, `source_message_id`, `source_message_received_at`,
and `session_id`; do not rewrite the suspend protocol.

### Compatibility and request identity

Legacy callers may omit new correlation/delivery fields. The new durable event payloads are
versioned separately from existing `on_event`/`HitlTierEvent` objects; shared topic names do
not authorize changing legacy callback payloads. A direct manager request creates
its own correlation ID and explicitly records no original user message. A source receipt can
exist before an interaction ID is allocated; a request links that receipt without rewriting it.
`revision` starts at zero for deserialized old interactions and increments on every committed
progress update. Compatible old in-flight interactions can be journaled from their next observed
step; no pre-upgrade history is invented. Document this boundary when enabling the feature.
Replying to such an interaction is covered by the dispatch-less rules in Module 5.

Each inbound transport response gets a stable `response_id` from its activity/callback ID when
available. For legacy inputs with none, generate one per observed submission; identical network
retries without source IDs may appear as separate ignored receipts, but the per-delivery voter
and terminal guards prevent a second decision. Reset the active consensus accumulator when
entering another interactive tier, while retaining all previous responses in journal events.
Recipient delivery history and accepted-voter checks are scoped to that tier/attempt, not just
the entire interaction ID. Actor identifiers are namespaced by channel; a Teams AAD identity
must not be compared to an email string as if the formats were identical.

### Runtime wiring and configuration

`setup_hitl_policy(..., agents=(agent,))` binds the manager journal to the explicitly supplied
agents through `BaseBot.bind_hitl_journal`. Keep the old helper arguments valid. A bootstrap
failure to bind a requested journal propagates; it is not the helper's best-effort Teams
setup failure. Integrations that do not use this helper can call `bind_hitl_journal` directly.
This explicit binding records all original messages for those agents; it does not subscribe
to every conversation in the installation. Every worker must bind its configured agents.

The manager always journals HITL requests, including direct tool/node use. Deploy a separate
worker (or an application-owned lifecycle task) using `PostgresHitlAuditSubscriber(dsn)` and
`await subscriber.start(journal.redis, stream=journal.stream)`. DSN is read from the deployment
environment by the host; no new global configuration subsystem or per-policy PostgreSQL
connection is required. Stop subscriber before manager/Redis shutdown. Partial setup failures
close only resources created in that attempt; never close externally supplied clients.

For application subscribers, create EventBus consumers with `RedisStreamsBackend(client=...,
streams=[journal.stream], stream_key_fn=..., group=<stable application name>,
dedup_prefix=<prefix including that group>)`; subscribe through
`bus.core.subscribe("hitl.response.approved", handler)` or `"hitl.*"`. Their instances consume,
they do not publish back into the authoritative stream through `BusCore`. The mandatory audit
subscriber uses direct `start_consumer` so PostgreSQL failure is never swallowed. An external
operation that needs stronger delivery than ordinary BusCore retry/DLQ isolation can likewise
use the transport callback and must return only after durable application acknowledgment.

### Event envelope and correlation

The Pydantic `HitlLifecycleEvent` is serialized as `EventEnvelope.payload`.
Envelope `topic`, `event_id`, `timestamp`, `correlation_id` and `schema_version` agree with
its payload. UTC timestamps are timezone-aware. Preserve both server `occurred_at` and
optional source `captured_at`; the latter is evidence supplied by a channel, never the
ordering authority. The database adds `recorded_at`. Per-interaction `sequence` is assigned
atomically when appending, not from wall-clock order. A retried logical event keeps its ID. Pre-HITL events use a correlation-scoped sequence;
interaction events use an interaction-scoped sequence. `source_message_id` is the event ID
of `hitl.message.received`, not an interaction ID. Sequence zero is allowed only before append.

Required identity fields: `event_id`, `event_name`, `schema_version=1`, `occurred_at`,
`correlation_id`, `interaction_id` (nullable only before HITL exists), `sequence`,
`policy_id`, `tier_level`, `tier_name`, `actor_kind` (human/system/agent/unknown), `actor_id`,
`source_agent`, `source_flow`, `source_node`, `session_id`, and `channel` where applicable.
Use separate `recipient`, `response_id`, `delivery_id`, `causation_id`, `from_level`,
`to_level`, `cause`, `value`, and `details` fields for event-specific evidence.
The requester and the approving human are separate identities. System timeouts have
`actor_kind=system`, `actor_id=timeout`; never attribute them to the last respondent.

Only authenticated channel/session identity can populate a human actor. No identity,
tier cursor or correlation key is accepted from LLM tool arguments. Persist JSON-safe
question/response content needed for the history, including false, empty strings, forms
and partial votes. Do not serialize arbitrary request headers, `teams_value`, bearer tokens,
provider options, webhook secrets or entire interaction objects into event `details`.

### Event catalogue

| Topic | Emission point and mandatory evidence |
|---|---|
| `hitl.message.received` | Original user message at trusted agent ingress, before routing/model/tool work. Actor, server receipt time and correlation; no fabricated interaction ID. |
| `hitl.interaction.requested` | All three manager entry points, before policy entry or dispatch. Question, requester, source and requested targets. |
| `hitl.tier.entered` | Actual selected tier, including the first; snapshot level/name and cause. |
| `hitl.dispatch.before` | Immediately before each recipient's card/message send. Delivery ID, channel, recipient, tier, purpose. |
| `hitl.dispatch.sent` | Channel returns True, meaning delivered or accepted for delivery according to its contract. Never claim read receipt. |
| `hitl.dispatch.failed` | False return, exception or missing channel; sanitized error code and same delivery ID. |
| `hitl.response.received` | Authenticated, structurally valid submission at manager ingress, before sentinel handling or consensus. Actual answer and actor. |
| `hitl.response.ignored` | Duplicate, late, wrong-tier or incompatible submission. Reason; no decision or escalation effect. |
| `hitl.response.approved` | An accepted individual APPROVAL response whose value is literally True. |
| `hitl.response.rejected` | An accepted individual APPROVAL response whose value is literally False. |
| `hitl.response.escalated` | Accepted explicit Escalate sentinel or detected escalation intent. Original answer, requesting human and source tier. |
| `hitl.tier.advanced` | Committed tier transition, with actual source/destination, actor and cause. A skipped tier is labeled as skipped. |
| `hitl.tier.timed_out` | Timeout at a specific tier; independent of whether the policy advances or terminates. |
| `hitl.tier.action_before` | Before NOTIFY/TICKET side effects; action kind, tier and intended recipients. |
| `hitl.tier.action_executed` | Action success with an allowlisted result summary. |
| `hitl.tier.action_failed` | Action error, including `error=True`, before any resulting advance. |
| `hitl.chain.exhausted` | No applicable tier or end of chain; no fictitious entered tier. |
| `hitl.interaction.approved` | Winning terminal boolean approval outcome after consensus. |
| `hitl.interaction.rejected` | Winning terminal boolean rejection outcome after consensus. |
| `hitl.interaction.completed` | COMPLETED results, including non-approval answers/conflicts, plus terminal ESCALATED hand-off to a one-way action; result status is explicit. Links its boolean decision event when present. |
| `hitl.interaction.cancelled` | Winning cancellation with caller identity when known and explicit reason. |
| `hitl.interaction.timed_out` | Winning timeout terminal result. |
| `hitl.notification.before` / `sent` / `failed` | Requester notices, including final confirmations; distinguish acceptance from verified delivery. |

A response's `False` means rejection, not escalation. Retain the legacy internal
`cause="reject"` alias for callers, but new event data distinguishes `manual_escalation`
from `approval_rejected`. The `response.*` event describes a person's action; the
`interaction.*` event describes the resulting consensus. Conflicting votes generate
individual decision events and a neutral completed result, never a false aggregate approval.

Pre-send is a fact recorded before the external call, not a synchronous subscriber veto or
card mutation hook. An asynchronous consumer may observe it after the send has happened.

### Durability, acknowledgment and ordering

- Use a dedicated stream and independent consumer groups: `hitl-audit` for persistence;
  each independent business application owns a distinct stable group. Replicas of one
  application share that application's group. Dedup prefixes must include the group;
  a shared global dedup key would suppress delivery to other applications.
- The journal validates and encodes every event before any state mutation. Use the public
  `DefaultCodec.encode` wire format. Atomic state/event operations use a bounded Redis Lua
  script on the existing single Redis database; preserve TTLs of operational keys. Check
  key types, loaded revision, result ownership, duplicate IDs and all arguments BEFORE
  mutating: Redis scripts do not roll back writes after a runtime error. Serialize and
  validate JSON in Python before invoking the script; no arbitrary Lua code from callers.
  The feature does not introduce Redis Cluster support.
  The event stream is separate and has no interaction TTL. Journal key layout is fixed:
  `hitl:audit:sequence:<aggregate>` (integer; `i:<interaction_id>` or `c:<correlation_id>`),
  `hitl:audit:event:<event_id>` (canonical logical digest plus assigned serialized event),
  `hitl:audit:delivery:<delivery_id>` (interaction/tier/recipient/channel/attempt mapping),
  `hitl:audit:deliveries:<interaction_id>` (list of that interaction's mappings, oldest first,
  appended atomically with each new mapping; resolution never scans the keyspace),
  and the dedicated stream. Journal keys have no automatic TTL in this feature. Prefixes
  must not be discovered as Streams; consumers use the explicit stream list.
  An event-ID retry compares content excluding the server-assigned sequence; a mismatch
  fails before writes. An atomic terminal retry with the same already-stored batch returns
  False and reconciles the stored winner, avoiding duplicate terminal effects.
- Never trim or expire unaudited entries. Disable automatic MAXLEN/time trimming for the
  dedicated stream. This feature performs no automatic journal deletion. An explicit
  retention/compaction policy is deferred; storage exhaustion rejects writes visibly.
- Audit consumption uses group mode, explicit stream names, group-scoped dedup, and no
  retry-exhaustion drop. A PostgreSQL outage leaves entries in the pending list; restart
  and reclaim retry the same IDs. Reject unknown payload schemas without acknowledging
  them. Valid version-1 envelopes are checked before publication; restrict stream writers
  to the application. Backend decode errors are an operational alert, never audit success.
- PostgreSQL inserts are idempotent on `event_id`. Reprocessing identical content succeeds
  without changing timestamps or payload. Reusing an ID with different content fails visibly.
  Commit precedes stream ACK. Crash between commit and ACK yields a harmless duplicate insert.
- Business subscribers are at-least-once and must deduplicate their own side effects.
  No exactly-once claim is made for email, tickets or other external systems.
- Redis persistence and storage must be provisioned durably (persistent volume, persistence
  configuration and capacity monitoring). Process recovery is guaranteed by stream retention;
  loss of the Redis durable volume is not recoverable from an unmaterialized audit event.

### External send uncertainty

An external send cannot be atomically committed with Redis. Persist `dispatch.before`
first. If the process dies after the provider accepts the send but before the outcome
append, the audit retains an unresolved delivery attempt. Do not invent `sent`, mark it
failed, or silently resend. A recorded response can still reference that delivery attempt.
For inline CLI channels, a response can arrive inside `send_interaction`; allow
`before -> response -> sent` ordering and retain the correct tier snapshot for the final
send acknowledgment. Register futures before dispatch in hybrid mode as in BLOCK mode.

### PostgreSQL projection

Create one append-only `hitl_audit_events` table: `event_id uuid PRIMARY KEY`,
`schema_version integer`, `event_name text`, `occurred_at timestamptz`,
`recorded_at timestamptz DEFAULT now()`, `correlation_id text`, `interaction_id text NULL`,
`sequence bigint`, `policy_id text NULL`, `tier_level integer NULL`, `actor_kind text`,
`actor_id text NULL`, `channel text NULL`, `payload jsonb NOT NULL`.
Index `(interaction_id, sequence)`, `(correlation_id, occurred_at, event_id)`, and
`(policy_id, occurred_at)`. Event content is immutable; only duplicate equality checks
are allowed. Use parameterized SQL, pooled asyncpg and bounded query limits.
No automatic audit TTL, deletion endpoint or dashboard is introduced.
An unsuccessful subscriber initialization/insert must propagate to the transport. Serialize
initialization within the subscriber, and make DDL safe across worker replicas.

## 3. Module Breakdown

Seven modules form the implementation contract. No implementation is part of this spec run.

Test ownership: M1 owns new `test_hitl_audit_events.py`; M2/M3 own new
`test_hitl_audit_journal.py` and `test_hitl_audit_integration.py`; M4 owns new
`test_hitl_audit_subscriber.py`; M5 owns new `test_hitl_audit_channels.py` and the Web
escalation regression; M6 owns new `test_hitl_audit_ingress.py` and the existing server
suspend/resume regression; M7 extends existing `test_hitl_bootstrap.py`. New core tests
live in `packages/ai-parrot/tests/human/`.

#### Necessity Ladder

R1: every retained module serves explicit goals/criteria. R2: reuse manager/channel methods,
Pydantic models, Redis, asyncpg and navigator-eventbus below; none implements the missing
end-to-end domain contract. R3: datetime/UUID/ContextVar/context managers supply primitives,
not HITL audit semantics. R4: Redis scripting and PostgreSQL constraints supply atomicity,
not event coverage/provenance. R5: declared dependencies supply transport/serialization, not
the HITL journal or PostgreSQL projection. R6: each remaining capability requires coordinated
changes, not one existing argument/configuration. Therefore the *remaining* code is R7;
existing broker and DB-driver code is reused rather than counted as new code.

| Module | Rung | Reuses (evidence) / missing capability | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: models | R7 | `human/events.py:157`, `human/models.py:521`; gap N1 (§6 query) | G1–G3, AC1–AC4 | Event schema and correlation fields | 130 |
| M2: journal | R7 | `human/manager.py:290`, `storage/turn_bus.py:24`; gap N2 | G5–G6, AC7–AC9 | Atomic event/state adapter | 240 |
| M3: manager | R7 | `human/manager.py:154`, `:380`, `:636`, `:849`; gap N3 | G1–G3, G5–G6, AC2–AC5, AC7–AC13 | Emission sites and transition coordination | 270 |
| M4: audit subscriber | R7 | `storage/backends/postgres.py:221`, `storage/turn_bus.py:24`; gap N4 | G4–G5, AC6, AC9–AC10 | Idempotent projection and consumer lifecycle | 160 |
| M5: provenance | R7 | `human/channels/base.py:100`, Teams `on_turn:252`; gap N5 | G2–G3, G6, AC2, AC4, AC12–AC13 | Source/delivery correlation and error propagation | 110 |
| M6: ingress | R7 | `bots/base.py:1382`, server `handlers/agent.py:1586`; gap N6 | G1, G5–G6, AC7, AC12, AC16 | Message scope and ingress/resume hooks | 130 |
| M7: binding/docs | R7 | `human/bootstrap.py:19`, `human/__init__.py:24`; gap N7 | G4–G6, AC10–AC12, AC14–AC15 | Bind agents, exports and docs | 40 |

Paths in this ladder are relative to the relevant distribution's `src/parrot/`; §6 supplies
full repository paths. Estimated lines exclude tests/documentation and count only new code.

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 7 ·
deferred 4 · est. new LOC 1080. The zeros categorize remaining implementation, not absence of reuse.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Closed topic catalogue, fields, UTC/JSON validation and additive models below | — |
| M2 | no | Domain-specific journal; Lua commit, revision guard, immutable IDs and failure types fixed | Critical atomicity/retry review; retain with primary implementer |
| M3 | no | Shared dispatch, actor propagation, terminal winner and event ordering fixed | Broad existing control-flow surface requires careful integration |
| M4 | yes | One table, idempotent INSERT/equality check, direct transport callback and pool lifetime | — |
| M5 | yes | Existing adapter signatures, trusted identity, optional delivery/source IDs | — |
| M6 | no | ContextVar scope, two receipt boundaries, nested/restart rules fixed | Async generator, cancellation and suspend integration require primary review |
| M7 | yes | Existing bootstrap signature plus agents; lazy exports; documentation contract | — |

### Module 1: Lifecycle event and correlation models

- **Paths**: `packages/ai-parrot/src/parrot/human/events.py`, `models.py`.
- **Responsibility**: immutable JSON-safe records, UTC validation, typed event names,
  optional delivery/source correlation on interaction and response models.
- **Depends on**: existing Pydantic models.
- **Interface Skeleton**:

```python
# Existing models verified: packages/ai-parrot/src/parrot/human/models.py:521, :632
# Existing events verified: packages/ai-parrot/src/parrot/human/events.py:157
HitlEventName = Literal[
    "hitl.message.received",
    "hitl.interaction.requested",
    "hitl.tier.entered",
    "hitl.dispatch.before",
    "hitl.dispatch.sent",
    "hitl.dispatch.failed",
    "hitl.response.received",
    "hitl.response.ignored",
    "hitl.response.approved",
    "hitl.response.rejected",
    "hitl.response.escalated",
    "hitl.tier.advanced",
    "hitl.tier.timed_out",
    "hitl.tier.action_before",
    "hitl.tier.action_executed",
    "hitl.tier.action_failed",
    "hitl.chain.exhausted",
    "hitl.interaction.approved",
    "hitl.interaction.rejected",
    "hitl.interaction.completed",
    "hitl.interaction.cancelled",
    "hitl.interaction.timed_out",
    "hitl.notification.before",
    "hitl.notification.sent",
    "hitl.notification.failed",
]
# JsonValue, Field and BaseModel are from pydantic; datetime from datetime.
class HitlLifecycleEvent(BaseModel):
    """Immutable version-1 lifecycle evidence; validate UTC, JSON values and topic-specific fields.

    Never serialize credentials or unfiltered channel metadata. Event names are the closed
    catalogue in §2, including each of the three notification topics separately.
    """
    event_id: str
    event_name: HitlEventName
    schema_version: Literal[1] = 1
    occurred_at: datetime
    captured_at: datetime | None = None
    correlation_id: str
    interaction_id: str | None = None
    sequence: int = 0
    source_message_id: str | None = None
    causation_id: str | None = None
    policy_id: str | None = None
    tier_level: int | None = None
    tier_name: str | None = None
    actor_kind: Literal["human", "system", "agent", "unknown"]
    actor_id: str | None = None
    originator: str | None = None
    source_agent: str | None = None
    source_flow: str | None = None
    source_node: str | None = None
    session_id: str | None = None
    channel: str | None = None
    recipient: str | None = None
    response_id: str | None = None
    delivery_id: str | None = None
    from_level: int | None = None
    to_level: int | None = None
    cause: str | None = None
    value: JsonValue = None
    details: dict[str, JsonValue] = Field(default_factory=dict)

class HumanInteraction(BaseModel):
    """Add only the fields below; retain all existing fields and validators.

    Manager owns revision; correlation is copied from trusted ingress, never LLM arguments.
    """
    correlation_id: str | None = None
    source_message_id: str | None = None
    source_message_received_at: datetime | None = None
    session_id: str | None = None
    delivery_id: str | None = None
    revision: int = 0

class HumanResponse(BaseModel):
    """Retain validation; add optional source IDs supplied by trusted adapters, not LLMs."""
    response_id: str | None = None
    delivery_id: str | None = None
```

### Module 2: Durable event journal and atomic transition adapter

- **Path**: `packages/ai-parrot/src/parrot/human/journal.py` (new).
- **Responsibility**: persist validated event envelopes and coordinate existing Redis state
  changes with their evidence; reuse Redis and navigator-eventbus wire/consumer machinery.
- **Depends on**: M1.
- **Interface Skeleton**:

```python
class HitlAuditUnavailable(RuntimeError):
    """Durable event commit failed; callers must stop the affected step and surface the error."""

class HitlTransitionConflict(RuntimeError):
    """Loaded interaction state changed; reload without repeating external effects."""

class HitlEventJournal:
    """HITL-specific adapter over the manager's Redis connection and one dedicated stream."""

    redis: Redis
    stream: str

    def __init__(self, redis: Redis, *, stream: str = "parrot:hitl:events") -> None:
        """Use an externally owned async Redis client; no separate connection or silent fallback."""

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Durably append once by event_id and return its assigned sequence; reject divergent duplicates."""

    async def deliveries(self, interaction_id: str) -> list[dict[str, Any]]:
        """Return one interaction's delivery mappings, oldest first; raise HitlAuditUnavailable on failure."""

    async def commit_progress(
        self, *, before: HumanInteraction | None, after: HumanInteraction,
        responses: list[HumanResponse] | None, events: list[HitlLifecycleEvent], ttl: int,
    ) -> None:
        """Atomically compare loaded revision, increment it, write progress/responses and append evidence.

        Validate/encode before mutation. Check that no terminal result already exists.
        Raise HitlTransitionConflict on a changed snapshot or a terminal winner;
        raise HitlAuditUnavailable on storage failure. Never perform network channel actions.
        """

    async def commit_terminal(
        self, *, interaction: HumanInteraction, result: InteractionResult,
        events: list[HitlLifecycleEvent],
    ) -> bool:
        """Atomically check current tier/state and claim result plus its events.

        True only for the winning result; False for an existing winner or an idempotent retry; changed nonterminal
        state raises HitlTransitionConflict. Preserve the existing result TTL of 86400 seconds.
        """
```

`Redis` means `redis.asyncio.Redis`, already used by the manager. Do not introduce a second
state-store abstraction, copied broker, SQL outbox or singleton event queue. Atomic batches
must allocate IDs before retries and never regenerate them on uncertain commit outcomes.

### Module 3: Manager lifecycle instrumentation

- **Path**: `packages/ai-parrot/src/parrot/human/manager.py`.
- **Responsibility**: all event emission sites, actor propagation, terminal ownership,
  per-recipient dispatch evidence and compatibility with legacy callbacks.
- **Depends on**: M1, M2, M6.
- **Interface Skeleton**:

```python
# verified: packages/ai-parrot/src/parrot/human/manager.py:58, :80
class HumanInteractionManager:
    def __init__(
        self, channels: Optional[Dict[str, HumanChannel]] = None,
        redis_url: Optional[str] = None,
        reject_detector: Optional[RejectIntentDetector] = None,
        on_event: Optional[Callable[[str, Any], Awaitable[None]]] = None,
        *, event_journal: HitlEventJournal | None = None,
    ) -> None:
        """Add durable events without changing legacy callback signatures; no PostgreSQL dependency."""

    async def get_event_journal(self) -> HitlEventJournal:
        """Return/create the journal over this manager's Redis client; validate injected-client identity."""

    # modifies private helper verified: packages/ai-parrot/src/parrot/human/manager.py:380
    async def _persist_result(
        self, result: InteractionResult, *, interaction: HumanInteraction,
        events: list[HitlLifecycleEvent],
    ) -> bool:
        """Delegate to atomic terminal claim; all internal terminal callers supply their evidence.

        Preserve detach-current-timer behaviour; no terminal effect precedes the journal commit.
        """

    # verified: packages/ai-parrot/src/parrot/human/manager.py:787
    async def advance_chain(
        self, interaction_id: str,
        cause: Literal["timeout", "reject", "business_hours_off", "action_failed"] = "timeout",
        *, actor_id: str | None = None, response: HumanResponse | None = None,
    ) -> None:
        """Preserve the accepted human actor/answer through manual escalation.

        System causes have explicit system actors. A legacy manual caller without identity
        is recorded as unknown; never fabricate the requester or last respondent as actor.
        """

    # verified: packages/ai-parrot/src/parrot/human/manager.py:849
    async def receive_response(self, response: HumanResponse) -> None:
        """Record each authenticated submission before classification; commit accepted votes atomically.

        Rejected/late/duplicate submissions cannot trigger decision or escalation effects.
        Preserve answers from every tier in the journal even when active consensus resets.
        """
```

All entry points (`request_human_input`, `register_and_send`, `request_human_input_async`)
share the instrumented dispatch path. Keep future registration ahead of inline callbacks. Commit the initial interaction and
`requested` before policy resolution, including the no-applicable-tier case. Increment
`HumanInteraction.revision` on every committed progress change. Capture an immutable before
snapshot before mutating cursor/targets; never compare a mutated object to itself.
Append `response.received` first, before sentinel handling or classification. Atomic accepted
progress then emits the specific response action with the state change, including manual
escalation, using the receipt as causation_id. Ignored submissions emit `response.ignored`
without state changes. A receipt can exist without an accepted action after a storage failure;
retry uses its stable receipt identity and never erases it. A terminal decision event references the accepted response as its cause.
When partial consensus is committed, another responder must reload that accumulator and
revision. A stale contender cannot overwrite votes, advance twice or terminally decide an old tier.
Use actual tier channel overrides. Snapshot tier/recipient before awaiting a channel. Append an observed send outcome even if
an inline response or another worker already terminated/advanced the interaction; update
delivery status only if its revision is still current. Never overwrite terminal state or
retry a physical send merely because that subsequent status update lost its comparison.
Instrument cancellation, no-applicable-tier, retry, legacy escalation, action failure,
chain exhaustion, timeout/default-response and final requester notices. All terminal callers
must pass through the atomic result/event claim. The existing `_emit` continues delivering
legacy payloads; do not generate the durable journal a second time from those callbacks.

M3 also owns scoped test-double updates in `tests/human/conftest.py`,
`tests/test_human_manager.py`, `tests/human/test_tier_events.py`,
`tests/human/test_tier_callbacks.py`, `tests/human/test_advance_chain_failure.py`,
`tests/human/test_user_notifications.py`, and `tests/human/test_web_hitl_integration.py`
under ai-parrot. Inject a deterministic journal test double for unrelated legacy tests;
never disable auditing globally or use the double as evidence of atomicity. Real-journal
integration tests remain mandatory. Adjust private `_persist_result` mocks to the new
keyword-only evidence contract without weakening winner/loser assertions.

### Module 4: PostgreSQL audit subscriber

- **Path**: `packages/ai-parrot/src/parrot/human/audit.py` (new).
- **Responsibility**: durable append-only projection and bounded history reads.
- **Depends on**: M1; consumes M2's envelopes without importing the manager.
- **Interface Skeleton**:

```python
class PostgresHitlAuditSubscriber:
    """Idempotent async projection of HITL envelopes; persistence exceptions propagate to the consumer."""

    def __init__(self, dsn: str) -> None:
        """Receive a DSN from deployment configuration; never log it."""

    async def initialize(self) -> None:
        """Open a bounded asyncpg pool and apply additive, idempotent table/index DDL."""

    async def start(self, redis: Redis, *, stream: str = "parrot:hitl:events") -> None:
        """Start one dedicated RedisStreamsBackend audit-group consumer with this callable.

        Use the externally owned Redis client, explicit stream, group=hitl-audit, group-specific
        dedup prefix, retention=None and max_deliveries=None. Never publish via this backend.
        SQL initialization occurs on first delivery and is retried when unavailable; starting
        consumption must not discard backlog or require PostgreSQL to be healthy already.
        """

    async def __call__(self, envelope: EventEnvelope) -> None:
        """Validate envelope/payload identity and schema, insert, then commit before returning.

        Identical event_id retries are no-ops; mismatched payloads raise ValueError.
        Database exceptions escape so Redis leaves the entry pending. Never ACK manually.
        """

    async def history(
        self, *, interaction_id: str, after_sequence: int = 0, limit: int = 100,
    ) -> list[HitlLifecycleEvent]:
        """Return ascending sequence with 1 <= limit <= 1000; parameterized SQL only.

        This is a trusted application API, not an unauthenticated HTTP endpoint; the source_message_id allows a trusted SQL join to ingress evidence.
        """

    async def close(self) -> None:
        """Stop the owned consumer, then close the pool; never close the injected Redis client."""
```

### Module 5: Native channel provenance

- **Paths**: core `human/channels/cli.py`, `human/channels/web.py`; integrations
  `human/channels/teams.py`, `human/channels/telegram.py`,
  `integrations/msteams/hitl_cards.py`; server `handlers/web_hitl.py`.
- **Responsibility**: stable response/delivery identity and preserving authenticated escalation actors.
- **Depends on**: M1, M3.
- **Interface Skeleton**:

```python
# verified: packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:252
async def on_turn(self, turn_context: TurnContext) -> None:
    """Use validated platform identity and activity ID; allowlist delivery correlation.

    Do not copy identity from card data or leak full teams_value into audit events.
    """

# verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:99
def render(self, interaction: HumanInteraction, render_reject_button: Optional[bool] = None) -> Dict[str, Any]:
    """Carry delivery_id in every submission action, including form and Escalate actions."""

# Existing model verified: packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:253
class HITLResponseBody(BaseModel):
    """Keep existing fields; optional IDs are correlation hints validated against server state."""
    delivery_id: str | None = None
    response_id: str | None = None

# verified: packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:312
async def post(self) -> web.Response:
    """Preserve authenticated actor and answer on the Escalate path; return 503 on audit unavailability.

    Validate correlation against the server's dispatch record, not caller-provided tier/actor fields.
    """
```

Manager creates a delivery ID per recipient and attempt and persists its tier/recipient mapping
before sending. Teams echoes it in submit data; Telegram stores it with existing server-side
callback tokens and message metadata; CLI copies it from its interaction snapshot; Web emits
it in the question payload and accepts it in the response body. These are provenance hints,
not authorization credentials. Existing authentication and respondent checks still apply.
Use platform activity/callback IDs for transport dedup where available. For legacy responses
without delivery ID, resolve a unique matching server dispatch only; ambiguous or stale-tier
submissions are recorded as ignored, never assigned to the current tier by guessing.

Two dispatch-less cases are accepted as exceptions to that rule. Both require a reply without
`delivery_id`, an interaction with no delivery mapping at all and no `policy_id`:

- `open_broadcast`: the interaction names no `target_humans`; any respondent that reaches
  manager ingress may answer.
- `pre_audit`: the interaction has no `correlation_id` (created before auditing) and the
  respondent is one of its `target_humans`, matched directly or by the channel's recipient
  check; otherwise the reply is ignored as `respondent_mismatch`.

`details.delivery_attribution` carries the case name on the `hitl.response.received`,
`approved`, `rejected` and `ignored` events; no delivery or recipient evidence is invented.
Every other reply without a unique match stays ignored, including after a retry re-dispatch
and for tiered interactions. A redelivered reply keeps the provenance of its first receipt.

`HumanChannel.send_notification` returns `Optional[bool]`: `False` means the notice was not
accepted and is journaled as `hitl.notification.failed`; `True` or `None` counts as sent.
Do not change `HumanChannel.send_interaction(...) -> bool`. A single delivery ID belongs to
one recipient/attempt, never the mutable shared interaction's last target. Dispatch passes a
model snapshot with that ID; the root interaction retains its own stable ID. Register the
server mapping atomically with `dispatch.before`. Telegram token/message mappings and Teams
card data carry the same ID; exclude it from form business values. For Web paused envelopes,
M6 owns the server file changes. CLI uses aware UTC timestamps and daemon/companion payloads
retain the correlation fields through existing model serialization.

Web Escalate submissions must enter `receive_response` as a FREE_TEXT response carrying the
sentinel, actor and source/delivery IDs; do not bypass receipt auditing by calling advance_chain
without a response. Existing tests expecting a direct advance call are updated to assert this
manager ingress contract. Other direct trusted callers may still use the extended advance API.
Teams/Telegram must not consume reply tokens, set success tombstones, mark cards answered or
send positive response acknowledgments before durable acceptance. Audit failure yields a
retryable indication; preserve the input's stable response ID. A channel acknowledges recorded receipt, not aggregate approval. Known tombstoned/late responses
still reach the receipt/ignored audit path after identity validation, without resuming work.

### Module 6: Original-message ingress and resume correlation

- **Paths**: `packages/ai-parrot/src/parrot/human/ingress.py` (new),
  `packages/ai-parrot/src/parrot/bots/base.py`,
  `packages/ai-parrot-server/src/parrot/handlers/agent.py`.
- **Responsibility**: original-message event, scoped propagation, authenticated HTTP receipt,
  direct/native-platform BaseBot fallback and correlation restoration during resume.
- **Depends on**: M1, M2; manager M3 reads this context before creating requests.
- **Interface Skeleton**:

```python
# New: parrot.human.ingress; use contextlib.asynccontextmanager and contextvars.ContextVar.
class HitlMessageContext(BaseModel):
    """Frozen server-owned identity of the original message; safe to serialize for resume."""
    correlation_id: str
    source_message_id: str
    received_at: datetime
    source_agent: str
    user_id: str | None = None
    session_id: str | None = None
    channel: str | None = None

@asynccontextmanager
async def hitl_message_scope(
    journal: HitlEventJournal, *, question: str, source_agent: str,
    user_id: str | None, session_id: str | None,
    channel: str | None = None, received_at: datetime | None = None,
    resume_context: HitlMessageContext | None = None,
) -> AsyncIterator[HitlMessageContext]:
    """Commit original-message receipt before yielding, or reuse/restore a trusted context.

    Generate a UUID for correlation and source event on fresh ingress. Restore emits no
    receipt; nested use reuses the active context. Finally resets the token, including stream
    cancellation. HitlAuditUnavailable propagates before agent work. Reject naive timestamps.
    Caller identity must come from its trusted session/platform, never arbitrary body fields.
    """

def current_hitl_message() -> HitlMessageContext | None:
    """Return this task's context only; no I/O, shared bot state or global mutable cache."""

# Existing model verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:86
class PausedEnvelope(BaseModel):
    """Keep current paused response fields and add a delivery correlation hint."""
    delivery_id: str | None = None

# verified: packages/ai-parrot/src/parrot/bots/base.py:168
class BaseBot(AbstractBot):
    def bind_hitl_journal(self, journal: HitlEventJournal) -> None:
        """Bind only the shared journal service; never bind a user's message context on the bot."""
```

Keep exact public signatures of `ask`, `ask_stream`, `invoke`, and `conversation` unchanged.
Insert the scope before their routing/model/tool paths; preserve existing identity/defaulting
semantics and finally blocks. Coroutine and async-generator paths require distinct lifetime
handling. AgentTalk records its outer receipt before `_run_agent_request` takes the bot lock;
the `hitl_response` branch skips fresh receipt and restores the loaded interaction's context
around `bot.resume`. Catch `HitlAuditUnavailable` as 503 before writing a successful response;
for an already-started stream, use its existing error-trailer path and stop processing.
Never swallow the exception in broad agent error handling and continue tools.

The same server file adds optional `delivery_id` to `PausedEnvelope` and forwards the
allowlisted `delivery_id`/`response_id` into `HumanResponse` on resume. A missing/ambiguous
or merely escalating response must not resume the agent as if a terminal answer existed;
check the stored result before deleting suspended state. A new received message after the
previous scope has exited gets a new correlation ID even in the same conversation session.

### Module 7: Binding, exports and documentation

- **Paths**: `packages/ai-parrot/src/parrot/human/bootstrap.py`,
  `packages/ai-parrot/src/parrot/human/__init__.py`, `wiki/integrations/hitl-audit.md` (new).
- **Responsibility**: explicit agent binding via existing setup, lazy public exports and
  an executable-by-host configuration/subscription recipe in documentation.
- **Depends on**: M3, M4, M5, M6.
- **Interface Skeleton**:

```python
# verified: packages/ai-parrot/src/parrot/human/bootstrap.py:19
async def setup_hitl_policy(
    policy: EscalationPolicy, *, app: Any = None, manager: Any = None,
    notify: Optional[NotifyConfig] = None, tools: Sequence[HumanApprovalTool] = (),
    agents: Sequence[BaseBot] = (),
) -> bool:
    """Preserve existing wiring; additionally bind the same journal to supplied agents.

    Manager missing keeps the current False contract; an explicitly requested journal
    binding must propagate audit setup errors rather than falsely reporting success.
    Do not start one audit consumer for every policy registration.
    """
```

Add lazy exports for `HitlLifecycleEvent`, `HitlEventName`, `HitlEventJournal`,
`HitlAuditUnavailable`, `HitlTransitionConflict`, `PostgresHitlAuditSubscriber`,
`HitlMessageContext`, `hitl_message_scope`, and `current_hitl_message` using the existing
PEP 562 mapping (`human/__init__.py:24`); importing models must not import optional channels,
open PostgreSQL/Redis connections or start tasks. No other public service or wrapper is needed.
The documentation API is the catalogue and recipes from §10; no executable code module.

## 4. Test Specification

### Unit Tests

| Test | Module | Behaviour |
|---|---|---|
| `test_event_validation` | M1 | UTC timestamps, JSON-safe false/empty/form values, required actor/tier fields and schema/topic agreement. |
| `test_no_secrets_in_event` | M1/M3 | Provider options, tokens, headers and raw channel metadata cannot appear in serialized records. |
| `test_event_id_retries` | M2 | Same event is appended once; divergent duplicate ID fails; ambiguous network retry preserves the ID. |
| `test_atomic_progress` | M2/M3 | Response accumulation, tier cursor and events commit together; concurrent progress reloads state. |
| `test_atomic_terminal` | M2/M3 | Winner result and events commit together; loser cannot resolve/notify as a second winner. |
| `test_journal_failure_stops_step` | M2/M3 | Failed commit causes no send, cursor advance, resolved decision or success acknowledgment. |
| `test_all_entry_modes` | M3 | BLOCK, SUSPEND and HOT_THEN_SUSPEND produce requested/pre-send/outcome records. |
| `test_inline_response` | M3 | CLI response during send sees its registered future and original delivery/tier snapshot. |
| `test_delivery_outcomes` | M3 | Multiple recipients, missing channel, True, False and exception produce correct independent attempts. |
| `test_individual_and_consensus_events` | M3 | Each vote is recorded; bool-only aggregate decisions; ties and free text remain neutral. |
| `test_escalation_actor` | M3/M5 | Sentinel, detected intent and Web escalation preserve actor and answer; timeout has system actor. |
| `test_terminal_paths` | M3 | Cancellation, default response, legacy escalation, timeout, chain exhaustion and action-only terminal paths. |
| `test_rejected_ingress` | M3/M5 | Duplicate, late, incompatible and stale-tier answers are auditable but have no decision effect. |
| `test_audit_projection` | M4 | Insert, equality-checked duplicate, divergent duplicate, ordered bounded reads and immutable stored payload. |
| `test_audit_failure_propagates` | M4 | Database failure escapes the subscriber; it cannot report successful processing. |
| `test_native_provenance` | M5 | Every Teams submit and Telegram/CLI/Web response preserves delivery/source identity safely. |
| `test_ingress_and_request_correlation` | M6 | Both events for one request; several requests share one receipt; non-HITL messages still have a receipt. |
| `test_ingress_scope_isolation` | M6 | Concurrent users, nested calls, all four BaseBot entries, direct replies, early exceptions and closed async generators. |
| `test_resume_preserves_original` | M6 | Restored context emits no new original receipt and links a second HITL request correctly. |
| `test_bootstrap_audit_binding` | M7 | Supplied agents share the exact journal; repeated setup, missing manager, binding failure and lazy imports. |
| `test_legacy_callbacks_unchanged` | M3 | Existing event signatures, tier fallback and best-effort exception handling stay compatible. |

### Integration Tests

Run against isolated real Redis and PostgreSQL fixtures; fake dictionaries are insufficient
for transaction, consumer group, reclaim or unique-constraint evidence. Services can be
explicitly provisioned test fixtures; do not touch production databases. If unavailable,
report missing evidence rather than counting a skip as a passed durability gate.

| Test | Required evidence |
|---|---|
| `test_audit_reclaims_after_restart` | Kill consumer after delivery and before commit; replacement persists the pending record. |
| `test_audit_commit_before_ack` | Crash after SQL commit and before ACK; retry yields exactly one unchanged audit row. |
| `test_postgres_outage` | HITL continues with journal available, uncommitted audit stays pending, recovery drains it. |
| `test_redis_outage` | Request/response fails before progressing when the durable event cannot be committed. |
| `test_cross_worker_terminal_races` | Response/response, response/timeout, response/cancel and response/escalation use two managers. |
| `test_consumer_groups_are_independent` | Audit and business group each receive the same event, with separate dedup keys. |
| `test_audit_survives_operational_expiry` | Expiry of interaction/result keys does not remove stream evidence or PostgreSQL history. |
| `test_dispatch_races` | A timeout/advance before sending invalidates the old attempt; an already in-flight external send retains its original tier in the eventual receipt. |
| `test_multitier_history` | Tier 1 manual escalation, tier 2 answer, terminal notice; correct actors, values, tiers and causation. |

### Validation Contract

tests:
- packages/ai-parrot/tests/human/test_hitl_audit_events.py
- packages/ai-parrot/tests/human/test_hitl_audit_journal.py
- packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py
- packages/ai-parrot/tests/human/test_hitl_audit_integration.py
- packages/ai-parrot/tests/human/test_hitl_audit_ingress.py
- packages/ai-parrot/tests/human/test_hitl_audit_channels.py
- packages/ai-parrot/tests/human/test_hitl_bootstrap.py
- packages/ai-parrot/tests/human/test_web_hitl_integration.py
- packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py
- packages/ai-parrot/tests/test_human_manager.py
- packages/ai-parrot/tests/human/test_tier_callbacks.py
- packages/ai-parrot/tests/human/test_tier_events.py
- packages/ai-parrot/tests/human/test_advance_chain_failure.py
- packages/ai-parrot/tests/human/test_user_notifications.py
- packages/ai-parrot/tests/handlers/test_web_hitl_reject.py
- packages/ai-parrot-integrations/tests/test_hitl_cards.py
- packages/ai-parrot-integrations/tests/test_teams_channel.py
markers: none

### Validation Notes

New files above are planned operands, not claims that tests already exist. Freeze exact
fixture setup and node IDs during task decomposition; these file operands are binding. No real LLM calls are needed.
This feature does not invoke the repository deterministic E2E CLI; no `e2e` plan is declared.

### Test Data / Fixtures

Use fixed UUIDs, timezone-aware fixed timestamps, two human actors, a three-tier policy,
fake channels with success/failure/inline-reply behaviours, and real isolated service fixtures
for durability. Include false, empty text, structured form values and sensitive metadata canaries.
Store validation logs under `artifacts/logs/FEAT-951/`.

## 5. Acceptance Criteria

- [ ] AC1. All requested lifecycle steps have typed, versioned events with stable IDs and timestamps.
- [ ] AC2. Every accepted answer retains its value and authenticated actor at its originating tier.
- [ ] AC3. Approval, rejection and manual escalation have distinct response topics; consensus outcomes are separate.
- [ ] AC4. Every automatic/manual escalation records cause, actor and actual source/destination tiers.
- [ ] AC5. Each send attempt records pre-send and known outcome per recipient; an unresolved attempt is never reported as delivered.
- [ ] AC6. PostgreSQL audit is an independent idempotent subscriber; SQL failures leave events recoverable and do not block healthy journal publication.
- [ ] AC7. Journal failure prevents the corresponding step; no silent degradation to process logs or memory-only delivery.
- [ ] AC8. Terminal state and terminal evidence are atomic across workers; only the winner causes terminal effects.
- [ ] AC9. Restart, PostgreSQL outage, duplicate delivery and operational-key expiry preserve audit history.
- [ ] AC10. Independent application groups can subscribe to all or selected HITL topics without stealing audit messages.
- [ ] AC11. Existing callback signatures and failure isolation remain compatible; callbacks cannot disable required audit publication.
- [ ] AC12. Every wait strategy, native channel, action tier, cancellation and timeout path is covered by the Validation Contract.
- [ ] AC13. Unknown identities, ambiguous delivery attribution and ignored responses are explicit; no guessed human authorship.
- [ ] AC14. Documentation includes subscription, replay/reclaim, event catalogue, configuration and delivery guarantees.
- [ ] AC15. No public symbol, file or dependency beyond the final Module Breakdown/Edit Sites/External Dependencies contract is introduced.
- [ ] AC16. Both the original message and each HITL request emit distinct correlated events; a turn without HITL still records ingress, and resume/nested calls do not fabricate another original message.

## 6. Codebase Contract

Verified against base commit `3340b2be1fccf06937d6bd5bc4bf5ed5f3c83f64`.
Source anchors were reverified after syncing dev; FEAT-951 is preserved from the original reservation.

### Verified Imports

```python
from parrot.human.manager import HumanInteractionManager
# verified: packages/ai-parrot/src/parrot/human/manager.py:58
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult
# verified: packages/ai-parrot/src/parrot/human/models.py:521, :632, :682
from parrot.human.events import HitlTierEvent
# verified: packages/ai-parrot/src/parrot/human/events.py:157
from parrot.human.channels.base import HumanChannel, ESCALATE_OPTION_KEY
# verified: packages/ai-parrot/src/parrot/human/channels/base.py:19, :47
from navigator_eventbus import EventBus, EventEnvelope
# repository usage verified: packages/ai-parrot/src/parrot/storage/turn_bus.py:23
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend, DefaultCodec
# RedisStreamsBackend usage: packages/ai-parrot/src/parrot/storage/turn_bus.py:24
# DefaultCodec verified in installed navigator_eventbus/backends/redis_streams.py:89
```

### Existing Class Signatures and Behaviour

| Component | Verified contract | Anchor |
|---|---|---|
| Manager construction | `(channels=None, redis_url=None, reject_detector=None, on_event=None)` | `packages/ai-parrot/src/parrot/human/manager.py:80` |
| Callback dispatch | `_emit(event_name: str, payload: Any, interaction: Optional[HumanInteraction] = None) -> None`; errors swallowed | `packages/ai-parrot/src/parrot/human/manager.py:154` |
| Result claim | `_persist_result(result: InteractionResult) -> bool`; `SET NX EX 86400` | `packages/ai-parrot/src/parrot/human/manager.py:380` |
| BLOCK | `request_human_input(interaction, channel="telegram") -> InteractionResult` | `packages/ai-parrot/src/parrot/human/manager.py:525` |
| Send | `_dispatch_to_channel(interaction, channel) -> None`; loops targets, stores status | `packages/ai-parrot/src/parrot/human/manager.py:636` |
| Hybrid | `register_and_send(interaction, channel="telegram") -> asyncio.Future`; currently registers future after send | `packages/ai-parrot/src/parrot/human/manager.py:687` |
| SUSPEND | `request_human_input_async(interaction, channel="telegram", schedule_timeout=True) -> str`; direct send loop | `packages/ai-parrot/src/parrot/human/manager.py:716` |
| Escalation | `advance_chain(interaction_id, cause="timeout") -> None`; no actor argument | `packages/ai-parrot/src/parrot/human/manager.py:787` |
| Response | `receive_response(response: HumanResponse) -> None`; sentinel intercepted before accumulation | `packages/ai-parrot/src/parrot/human/manager.py:849` |
| Tier advance | `_escalate_to_next_tier(interaction, channel, cause="timeout", _depth=0, source_advance_emitted=False) -> None` | `packages/ai-parrot/src/parrot/human/manager.py:1234` |
| Delivery protocol | `send_interaction(interaction: HumanInteraction, recipient: str) -> bool`; True can mean accepted, not read | `packages/ai-parrot/src/parrot/human/channels/base.py:100` |
| Web escalation | Authenticates session, checks respondent, then calls `advance_chain` without actor | `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:415` |
| Teams identity | `on_turn` derives respondent from validated activity, never submit payload | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:313` |
| PostgreSQL pattern | asyncpg pool and additive initialization; JSONB codec | `packages/ai-parrot/src/parrot/storage/backends/postgres.py:60`, `:221` |
| Bus group pattern | Explicit RedisStreamsBackend/group + EventBus composition | `packages/ai-parrot/src/parrot/storage/turn_bus.py:181` |
| Before-invoke event | Contains possibly truncated question; not a durable ingress receipt | `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:14` |

Installed versions: navigator-eventbus 0.4.1, redis 5.2.1, asyncpg 0.32.0.
Installed dependency anchors (read during this run; re-verify against installed version before
implementation): `.venv/lib/python3.12/site-packages/navigator_eventbus/core.py:325`
(`publish`), `:558` (transport dispatch), `:597` (`subscribe`), `:750` (isolated retries),
`:784` (isolated DLQ errors); `backends/redis_streams.py:89` (`DefaultCodec`), `:305`
(`publish`), `:328` (`start_consumer`), `:757` (pending-on-callback-error handling).
These are dependency evidence, not repository files to modify or copy.

### Ingress and binding anchors

| Existing site | Attachment contract | Verified at |
|---|---|---|
| `BaseBot.ask` | Scope before routing/skills, whole await lifetime, preserve signature | `packages/ai-parrot/src/parrot/bots/base.py:1382` |
| `BaseBot.ask_stream` | Scope before skill preparation; reset on generator close | `packages/ai-parrot/src/parrot/bots/base.py:2252` |
| `BaseBot.invoke` | Same receipt fallback for direct call | `packages/ai-parrot/src/parrot/bots/base.py:865` |
| `BaseBot.conversation` | Same receipt fallback for deprecated public call | `packages/ai-parrot/src/parrot/bots/base.py:368` |
| `AgentTalk.post` | Authenticated input, outer receipt before request lock; skip fresh receipt for hitl_response | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1586` |
| `AgentTalk._handle_hitl_resume_inner` | Restore server-owned interaction context around bot.resume | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1402` |
| `PausedEnvelope` | Optional delivery_id; retain existing turn_id == interaction_id protocol | `packages/ai-parrot-server/src/parrot/handlers/agent.py:86` |
| `setup_hitl_policy` | Add optional keyword-only agents sequence | `packages/ai-parrot/src/parrot/human/bootstrap.py:19` |
| Lazy public exports | Extend `_LAZY_EXPORTS`, type-checking imports and `__all__` | `packages/ai-parrot/src/parrot/human/__init__.py:24` |

### Does NOT Exist (Anti-Hallucination)

- No `HitlLifecycleEvent`, `HitlEventJournal`, `PostgresHitlAuditSubscriber`,
  `hitl_audit_events`, `hitl.message.received`, or complete pre-send lifecycle journal (N1/N2/N4):
  `rg -n 'class HitlAudit|class HitlLifecycleEvent|hitl\.message\.received|hitl\.dispatch\.before|hitl_audit_events' packages --glob '*.py' --glob '*.sql'`
  produced no matches before drafting.
- N3. No actor parameter on `advance_chain`; source verified above. Existing events cannot recover
  the escalation actor once the response is discarded.
- No durable PostgreSQL audit writer in `parrot.human`. `security.AuditLedger` targets
  credential invocation, defaults to memory and swallows storage failure
  (`packages/ai-parrot/src/parrot/security/audit_ledger.py:296`, `:338`); it does not cover this contract.
- No `navigator_eventbus.core.bus` package: installed `BusCore` lives in
  `navigator_eventbus/core.py`. Do not invent the nested import.
- `EventBus.publish` accepts the legacy Event facade; typed envelopes use `bus.core.publish`.
  Neither is the strict producer commit required here.
- `BeforeInvokeEvent` and `MessageAddedEvent` are not durable receipt records. The latter is
  emitted when history is saved, too late to establish when HITL input first arrived.

- N1/N2/N4 follow-up proof: `rg -n 'class HitlLifecycleEvent|class HitlEventJournal|class PostgresHitlAuditSubscriber' packages --glob '*.py'` returned no matches.
- N5. Native delivery/response provenance fields do not exist: `rg -n 'delivery_id|response_id' packages/ai-parrot/src/parrot/human packages/ai-parrot-integrations/src/parrot/human packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` returned no matches. Existing channel token/message IDs are reused, but are not a cross-tier delivery contract.
- N6/N7. No HITL message scope or agent journal binding: `rg -n 'hitl_message_scope|bind_hitl_journal' packages --glob '*.py'` returned no matches. Existing `setup_hitl_policy` takes policy/app/manager/notify/tools only (`human/bootstrap.py:19`).

### Edit Sites (Blueprint Anchors)

Counts below were verified with `grep -F -c`. Each row belongs to a module; downstream tasks must recheck anchors.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `class HitlTierEvent(BaseModel):` | `packages/ai-parrot/src/parrot/human/events.py:157` | 1 |
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `class HumanInteraction(BaseModel):` | `packages/ai-parrot/src/parrot/human/models.py:521` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `class HumanInteractionManager:` | `packages/ai-parrot/src/parrot/human/manager.py:58` | 1 |
| `packages/ai-parrot/src/parrot/human/bootstrap.py` | MODIFY | `async def setup_hitl_policy(` | `packages/ai-parrot/src/parrot/human/bootstrap.py:19` | 1 |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | `_LAZY_EXPORTS: dict[str, str] = {` | `packages/ai-parrot/src/parrot/human/__init__.py:24` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `class BaseBot(AbstractBot):` | `packages/ai-parrot/src/parrot/bots/base.py:168` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/cli.py` | MODIFY | `class CLIHumanChannel(HumanChannel):` | `packages/ai-parrot/src/parrot/human/channels/cli.py:44` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/web.py` | MODIFY | `class WebHumanChannel(HumanChannel):` | `packages/ai-parrot/src/parrot/human/channels/web.py:26` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `class TeamsHumanChannel(HumanChannel):` | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:72` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `class TelegramHumanChannel(HumanChannel):` | `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:57` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `class TeamsCardRenderer:` | `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:81` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` | MODIFY | `class HITLResponseHandler(BaseView):` | `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:299` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `class AgentTalk(SafeUploadMixin, BaseView):` | `packages/ai-parrot-server/src/parrot/handlers/agent.py:139` | 1 |
| `packages/ai-parrot/tests/human/conftest.py` | MODIFY | `class InMemoryRedis:` | `packages/ai-parrot/tests/human/conftest.py:95` | 1 |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | `def mock_redis():` | `packages/ai-parrot/tests/test_human_manager.py:40` | 1 |
| `packages/ai-parrot/tests/human/test_tier_events.py` | MODIFY | `def mgr_with_events(on_event_fn):` | `packages/ai-parrot/tests/human/test_tier_events.py:64` | 1 |
| `packages/ai-parrot/tests/human/test_advance_chain_failure.py` | MODIFY | `def _make_manager_with_redis(interaction: HumanInteraction) -> HumanInteractionManager:` | `packages/ai-parrot/tests/human/test_advance_chain_failure.py:34` | 1 |
| `packages/ai-parrot/tests/human/test_user_notifications.py` | MODIFY | `def _mock_redis():` | `packages/ai-parrot/tests/human/test_user_notifications.py:55` | 1 |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | `async def _drain() -> None:` | `packages/ai-parrot/tests/human/test_tier_callbacks.py:62` | 1 |
| `packages/ai-parrot/tests/human/test_web_hitl_integration.py` | MODIFY | `async def real_manager(fake_socket_manager, fake_redis):` | `packages/ai-parrot/tests/human/test_web_hitl_integration.py:138` | 1 |
| `packages/ai-parrot/tests/handlers/test_web_hitl_reject.py` | MODIFY | `class TestEscalateRoute:` | `packages/ai-parrot/tests/handlers/test_web_hitl_reject.py:66` | 1 |
| `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` | MODIFY | `async def manager(fake_redis):` | `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py:49` | 1 |
| `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` | MODIFY | `def reset_default_manager() -> Iterator[None]:` | `packages/ai-parrot/tests/human/test_hitl_bootstrap.py:38` | 1 |
| `packages/ai-parrot/src/parrot/human/journal.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/human/audit.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_events.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/human/ingress.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` | CREATE | — | — | — |
| `wiki/integrations/hitl-audit.md` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Async I/O, Pydantic v2, explicit types, parameterized SQL, pooled resources and existing
  lazy exports. Do not modify `clients/base.py` or add a new dependency.
- Keep durable audit emission independent from best-effort callbacks; audit availability
  errors must not be caught by broad channel/action exception handlers and treated as a
  normal action failure that advances to another tier.
- Do not use shared mutable agent attributes for per-request correlation; use scoped context
  with explicit lifetime and serialization into `HumanInteraction` before suspend.
- Keep channel authentication intact. A delivery ID is a correlation key, not proof of identity.
- No PostgreSQL write in the manager. No event subscriber performs HITL state transitions implicitly.

### Lean Review

L1–L10 checked against this revision: seven modules/seven ladder rows; source/manifest and
absence-search evidence recorded; every CREATE belongs to an R7 module; public interfaces
serve stated goals; no speculative broker/base class/configuration layer; trust boundaries,
error handling, test contract and both user-confirmed ingress events retained. New-code tests
cover each logical R7 module. The L7 scan only matched existing asyncio Future terminology
and the pre-existing TestEscalateRoute anchor; these are backed by AC8/AC12, not speculation. Legacy tests assert compatibility of the changed integration,
not the internals of reused transport/DB libraries. Consequence gate is recorded separately
in the generated sections.

### Known Risks / Gotchas

- Source identity differs across platforms (AAD ID, Telegram ID, session ID, recipient email).
  Preserve the authoritative ID plus channel; do not assert that unlike identifiers are equal.
- The current `on_event` is awaited and catches errors, whereas tier callbacks are detached.
  Both remain compatibility mechanisms, not audit durability guarantees.
- Per-tier responses must not be erased from evidence when the active consensus accumulator resets.
- External delivery has an unavoidable acknowledgment uncertainty window; document it explicitly.
- Stream retention without automatic trimming consumes storage; monitor backlog and disk capacity.
- Native audit consumer must not use a shared dedup prefix or a drop-after-max-deliveries policy.
- Custom agent overrides that bypass all BaseBot entry points must wrap the documented
  message scope at their trusted adapter boundary; callbacks after history persistence cannot
  reconstruct original receipt time.
- Registered policy callbacks are process-local; they do not survive restart as executable objects.

### External Dependencies

| Package | Existing declaration | Use |
|---|---|---|
| `pydantic` | `packages/ai-parrot/pyproject.toml:54`, `>=2.12.5,<3` | Lifecycle validation and serialization. |
| `asyncdb` / existing `asyncpg` | `packages/ai-parrot/pyproject.toml:137`; explicit asyncpg extras at `:304`, `:311` | PostgreSQL, following the existing backend's lazy import pattern. |
| `navigator-eventbus` | `packages/ai-parrot/pyproject.toml:201`, `>=0.4.0` | Envelope, public codec and Redis Streams consumer machinery. |
| `redis.asyncio` | `uv.lock:1145`, `>=5.0.0`; manager import at `packages/ai-parrot/src/parrot/human/manager.py:297` | Existing state connection and transactional append. |

No dependency additions are authorized or required. Feature bootstrap must validate required
installed capabilities and database driver before declaring audit configured.

## Consequences

<!-- decision-audit: input_digest=sha256:daa0c6122162a0e4cbcc5c516b03ef136938caef455261f2735a9648d1400c7c evaluation_digest=sha256:639c596f69caaa3b248b932320eaf61c0f2832c78277d54029d8771941965ccb rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/hitl-audit.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, server, skills, tools
- Unmapped tags: audit, escalation, events, hitl, persistence
- Targets resolved: 0/0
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
      "bots",
      "clients",
      "config",
      "flows",
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "audit",
      "escalation",
      "events",
      "hitl",
      "persistence"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/hitl-audit.spec.md"
    }
  ],
  "evaluation_digest": "sha256:639c596f69caaa3b248b932320eaf61c0f2832c78277d54029d8771941965ccb",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:daa0c6122162a0e4cbcc5c516b03ef136938caef455261f2735a9648d1400c7c",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Durable event publication with asynchronous PostgreSQL audit subscriber; stop only when the event cannot be durably stored — confirmed by Jesus Lara: "Si, confirmado".
- [x] Q2. Initial-message scope — Jesus Lara: "registramos ambos (mensaje original y solcitud HITL)". Emit `hitl.message.received` at ingress and `hitl.interaction.requested` at manager request creation; correlate both.
- [x] Q3. Audit architecture — user proposes audit as a subscriber to the lifecycle events; accepted as the design direction.

## 9. Design Research Cross-Check

Status: skipped (direct request; no accepted `hitl-audit` brainstorm/proposal and no intake
with phase `rounds_complete`). Independent review is not claimed. Expert consultation
was also skipped because this run has no exploration source document.

## 10. Documentation

- **Policy**: required.
- **Page**: `wiki/integrations/hitl-audit.md` — create with the event catalogue, lifecycle
  diagrams, subscriber examples, delivery/ACK semantics, backlog/restart operations,
  storage requirements and distinction between individual response and consensus events.
- **API modules**: `parrot.human.events`, `parrot.human.journal`, `parrot.human.audit`,
  `parrot.human.manager`; complete Google-style public docstrings.

## Worktree Strategy

Module graph: 7 modules, 13 dependency edges: M1→M2/M3/M4/M5/M6; M2→M3/M6;
M6→M3/M7; M3→M5/M7; M4→M7; M5→M7. Exclusive surfaces: manager (M3), BaseBot (M6).
M6 owns all edits in server `handlers/agent.py`, including the M5 provenance integration.

Isolation: **per-spec**. The manager is an exclusive edit surface. Implement contracts and
journal before manager instrumentation; audit projection can be implemented independently
once M1 is frozen. Integrate channel provenance after M1/M3, then durability tests and docs.
Do not launch implementation until this spec is approved and decomposed into tasks. No worktree is created by this spec run.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Jesus Lara / Codex | Initial research draft. |
| 0.2 | 2026-12-04 | Jesus Lara / Codex | Confirmed subscriber architecture and both ingress boundaries; completed contracts and validation plan. |
| 0.3 | 2026-12-04 | Jesus Lara / Claude | Approved the `open_broadcast` and `pre_audit` dispatch-less replies; declared the delivery-list key, `HitlEventJournal.deliveries`, `details.delivery_attribution` and the `send_notification` return value. |
