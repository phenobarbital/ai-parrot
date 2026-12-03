---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations, ai-parrot-server]
tags: [hitl, audit, events, escalation, persistence]
docs:
  policy: required
  pages: [wiki/integrations/hitl-audit.md]
  api_modules: [parrot.human.events, parrot.human.manager]
---

# Feature Specification: HITL Audit and Lifecycle Events

**Feature ID**: FEAT-951
**Date**: 2026-12-03
**Author**: Jesus Lara (with Codex)
**Status**: draft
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
- Deferred: audit dashboard — no UI requested.
- Deferred: cryptographic signing of audit records — no tamper-evidence requirement supplied.
- Deferred: a new event broker — reuse the declared `navigator-eventbus` dependency.

## 2. Architectural Design

### Overview

**Events are the source of the audit history; PostgreSQL persistence is a subscriber.**
The manager produces immutable lifecycle records. A successful durable append is required
before the corresponding internal transition takes effect or an external action begins.
The audit subscriber persists records asynchronously and independently of ordinary consumers.
PostgreSQL outages delay audit materialization; Redis journal failures stop the affected step.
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

### Event envelope and correlation

The Pydantic `HitlLifecycleEvent` is serialized as `EventEnvelope.payload`.
Envelope `topic`, `event_id`, `timestamp`, `correlation_id` and `schema_version` agree with
its payload. UTC timestamps are timezone-aware. Preserve both server `occurred_at` and
optional source `captured_at`; the latter is evidence supplied by a channel, never the
ordering authority. The database adds `recorded_at`. Per-interaction `sequence` is assigned
atomically when appending, not from wall-clock order. A retried logical event keeps its ID.

Required identity fields: `event_id`, `event_name`, `schema_version=1`, `occurred_at`,
`correlation_id`, `interaction_id` (nullable only before HITL exists), `sequence`,
`policy_id`, `tier_level`, `tier_name`, `actor_kind` (human/system/agent), `actor_id`,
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
| `hitl.message.received` | Initial user-message boundary; exact scope remains Q2. Actor, receipt time and correlation; no fabricated interaction ID. |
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
| `hitl.interaction.completed` | Every completed result, including non-approval answers and conflicts; links its decision event when present. |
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
  `DefaultCodec.encode` wire format. Atomic state/event operations use Redis transactions
  with `WATCH`/`MULTI` or a bounded script; preserve TTLs of existing operational keys.
  The event stream is separate and has no interaction TTL.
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

## 3. Module Breakdown

The final ingress module and its edit sites depend on Q2. The following modules are
independent of that unresolved boundary and form the common implementation contract.

### Module 1: Lifecycle event and correlation models

- **Paths**: `packages/ai-parrot/src/parrot/human/events.py`, `models.py`.
- **Responsibility**: immutable JSON-safe records, UTC validation, typed event names,
  optional delivery/source correlation on interaction and response models.
- **Depends on**: existing Pydantic models.
- **Interface Skeleton**:

```python
# Existing models verified: packages/ai-parrot/src/parrot/human/models.py:521, :635
# Existing events verified: packages/ai-parrot/src/parrot/human/events.py:157
class HitlLifecycleEvent(BaseModel):
    """Immutable version-1 lifecycle evidence; validate UTC, JSON values and topic-specific fields.

    Never serialize credentials or unfiltered channel metadata. Fields are specified in §2.
    """

class HumanInteraction(BaseModel):
    """Retain existing fields; add optional correlation_id, source_message_id and delivery_id."""

class HumanResponse(BaseModel):
    """Retain validation; add optional response_id and delivery_id supplied by trusted adapters."""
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

    def __init__(self, redis: Redis, *, stream: str = "parrot:hitl:events") -> None:
        """Use an externally owned async Redis client; no separate connection or silent fallback."""

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Durably append once by event_id and return its assigned sequence; reject divergent duplicates."""

    async def commit_progress(
        self, *, before: HumanInteraction | None, after: HumanInteraction,
        responses: list[HumanResponse] | None, events: list[HitlLifecycleEvent], ttl: int,
    ) -> None:
        """Atomically compare loaded state, write progress/responses and append evidence.

        Validate/encode before mutation. Raise HitlTransitionConflict on a changed snapshot;
        raise HitlAuditUnavailable on storage failure. Never perform network channel actions.
        """

    async def commit_terminal(
        self, *, interaction: HumanInteraction, result: InteractionResult,
        events: list[HitlLifecycleEvent],
    ) -> bool:
        """Atomically check current tier/state and claim result plus its events.

        True only for the winning result; False for an existing winner; changed nonterminal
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
- **Depends on**: M1, M2.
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
share the instrumented dispatch path. Keep future registration ahead of inline callbacks.
Use actual tier channel overrides. Snapshot tier/recipient before awaiting a channel.
Instrument cancellation, no-applicable-tier, retry, legacy escalation, action failure,
chain exhaustion, timeout/default-response and final requester notices. All terminal callers
must pass through the atomic result/event claim. The existing `_emit` continues delivering
legacy payloads; do not generate the durable journal a second time from those callbacks.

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

    async def __call__(self, envelope: EventEnvelope) -> None:
        """Validate envelope/payload identity and schema, insert, then commit before returning.

        Identical event_id retries are no-ops; mismatched payloads raise ValueError.
        Database exceptions escape so Redis leaves the entry pending. Never ACK manually.
        """

    async def history(
        self, *, interaction_id: str, after_sequence: int = 0, limit: int = 100,
    ) -> list[HitlLifecycleEvent]:
        """Return ascending sequence with 1 <= limit <= 1000; parameterized SQL only.

        This is a trusted application API, not an unauthenticated HTTP endpoint.
        """

    async def close(self) -> None:
        """Close the owned pool after the consumer has stopped; safe to call twice."""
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
Do not change `HumanChannel.send_interaction(...) -> bool`.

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
| `test_multitier_history` | Tier 1 manual escalation, tier 2 answer, terminal notice; correct actors, values, tiers and causation. |

### Validation Contract

tests:
- packages/ai-parrot/tests/human/test_hitl_audit_events.py
- packages/ai-parrot/tests/human/test_hitl_audit_journal.py
- packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py
- packages/ai-parrot/tests/human/test_hitl_audit_integration.py
- packages/ai-parrot/tests/test_human_manager.py
- packages/ai-parrot/tests/human/test_tier_callbacks.py
- packages/ai-parrot/tests/human/test_tier_events.py
- packages/ai-parrot/tests/human/test_advance_chain_failure.py
- packages/ai-parrot/tests/human/test_user_notifications.py
- packages/ai-parrot/tests/handlers/test_web_hitl_reject.py
- packages/ai-parrot-integrations/tests/test_hitl_cards.py
- packages/ai-parrot-integrations/tests/test_teams_channel.py
markers: none

New files above are planned operands, not claims that tests already exist. Freeze exact
fixture setup and ingress test operands after Q2 is resolved. No real LLM calls are needed.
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
- [ ] AC16. Initial-message scope Q2 is resolved and covered by an ingress test before approval.

## 6. Codebase Contract

Verified against base commit `bcab40b1301e8f9cbcce9bec0f7bdcfdc7b8e733`.
The FEAT-ID reservation only updates the remote ledger; source anchors refer to this checkout.

### Verified Imports

```python
from parrot.human.manager import HumanInteractionManager
# verified: packages/ai-parrot/src/parrot/human/manager.py:58
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult
# verified: packages/ai-parrot/src/parrot/human/models.py:521, :635, :682
from parrot.human.events import HitlTierEvent
# verified: packages/ai-parrot/src/parrot/human/events.py:157
from parrot.human.channels.base import HumanChannel, ESCALATE_OPTION_KEY
# verified: packages/ai-parrot/src/parrot/human/channels/base.py:19, :51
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
| Delivery protocol | `send_interaction(interaction: HumanInteraction, recipient: str) -> bool`; True can mean accepted, not read | `packages/ai-parrot/src/parrot/human/channels/base.py:104` |
| Web escalation | Authenticates session, checks respondent, then calls `advance_chain` without actor | `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py:415` |
| Teams identity | `on_turn` derives respondent from validated activity, never submit payload | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:313` |
| PostgreSQL pattern | asyncpg pool and additive initialization; JSONB codec | `packages/ai-parrot/src/parrot/storage/backends/postgres.py:60`, `:221` |
| Bus group pattern | Explicit RedisStreamsBackend/group + EventBus composition | `packages/ai-parrot/src/parrot/storage/turn_bus.py:181` |
| Before-invoke event | Contains possibly truncated question; not a durable ingress receipt | `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:14` |

Installed dependency anchors (read during this run; re-verify against installed version before
implementation): `.venv/lib/python3.12/site-packages/navigator_eventbus/core.py:325`
(`publish`), `:558` (transport dispatch), `:597` (`subscribe`), `:750` (isolated retries),
`:784` (isolated DLQ errors); `backends/redis_streams.py:89` (`DefaultCodec`), `:305`
(`publish`), `:328` (`start_consumer`), `:757` (pending-on-callback-error handling).
These are dependency evidence, not repository files to modify or copy.

### Does NOT Exist (Anti-Hallucination)

- No `HitlLifecycleEvent`, `HitlEventJournal`, `PostgresHitlAuditSubscriber`,
  `hitl_audit_events`, `hitl.message.received`, or complete pre-send lifecycle journal:
  `rg -n 'class HitlAudit|class HitlLifecycleEvent|hitl\.message\.received|hitl\.dispatch\.before|hitl_audit_events' packages --glob '*.py' --glob '*.sql'`
  produced no matches before drafting.
- No actor parameter on `advance_chain`; source verified above. Existing events cannot recover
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

### Edit Sites (Blueprint Anchors)

Counts below were verified with `grep -F -c`. Ingress/wiring rows remain provisional until Q2;
this draft is not eligible for task decomposition yet.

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
| `packages/ai-parrot/src/parrot/human/journal.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/human/audit.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_events.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` | CREATE | — | — | — |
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

### Known Risks / Gotchas

- Source identity differs across platforms (AAD ID, Telegram ID, session ID, recipient email).
  Preserve the authoritative ID plus channel; do not assert that unlike identifiers are equal.
- The current `on_event` is awaited and catches errors, whereas tier callbacks are detached.
  Both remain compatibility mechanisms, not audit durability guarantees.
- Per-tier responses must not be erased from evidence when the active consensus accumulator resets.
- External delivery has an unavoidable acknowledgment uncertainty window; document it explicitly.
- Stream retention without automatic trimming consumes storage; monitor backlog and disk capacity.
- Native audit consumer must not use a shared dedup prefix or a drop-after-max-deliveries policy.
- Registered policy callbacks are process-local; they do not survive restart as executable objects.

### External Dependencies

| Package | Existing declaration | Use |
|---|---|---|
| `pydantic` | `packages/ai-parrot/pyproject.toml:54`, `>=2.12.5,<3` | Lifecycle validation and serialization. |
| `asyncdb` / existing `asyncpg` | `packages/ai-parrot/pyproject.toml:137`; explicit asyncpg extras at `:304`, `:311` | PostgreSQL, following the existing backend's lazy import pattern. |
| `navigator-eventbus` | `packages/ai-parrot/pyproject.toml:201`, `>=0.4.0` | Envelope, public codec and Redis Streams consumer machinery. |
| `redis.asyncio` | Existing manager import at `packages/ai-parrot/src/parrot/human/manager.py:297` | Existing state connection and transactional append. |

No dependency additions are authorized or required. Feature bootstrap must validate required
installed capabilities and database driver before declaring audit configured.

## 8. Open Questions

- [x] Q1. Durable event publication with asynchronous PostgreSQL audit subscriber; stop only when the event cannot be durably stored — confirmed by Jesus Lara: "Si, confirmado".
- [ ] Q2. Original-message receipt means original agent input or creation of the HITL request.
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

Isolation: **per-spec**. The manager is an exclusive edit surface. Implement contracts and
journal before manager instrumentation; audit projection can be implemented independently
once M1 is frozen. Integrate channel provenance after M1/M3, then durability tests and docs.
Do not launch implementation until the initial-message boundary and final wiring are resolved,
Lean Review is complete and the spec is approved. No worktree is created by this spec run.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Jesus Lara / Codex | Requirements and verified research; architecture pending clarification. |
