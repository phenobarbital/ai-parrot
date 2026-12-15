---
title: HITL Audit and Lifecycle Events
summary: Durable HITL lifecycle evidence and independent audit subscribers.
---

# HITL Audit and Lifecycle Events

## Purpose

`parrot.human` records each human-in-the-loop (HITL) step as an immutable, versioned
`HitlLifecycleEvent` in a dedicated Redis stream. PostgreSQL audit persistence is **one
subscriber** of that stream. Applications add their own subscribers next to it.

```text
trusted ingress (AgentTalk HTTP, BaseBot entry points, custom adapter)
        |  hitl.message.received
        v
agent turn ---> HumanInteractionManager ---> Redis: HITL state + stream "parrot:hitl:events"
                 | hitl.interaction.requested        |
                 | hitl.dispatch.before (committed)  +--> group "hitl-audit"
                 v                                   |      PostgresHitlAuditSubscriber
              HumanChannel / tier action             |      -> table hitl_audit_events
                                                     +--> your consumer group(s)
                                                            -> your operations
```

There are two separate ingress boundaries, and they emit different events:

| Boundary | Event | When |
|---|---|---|
| Original message to an agent with a bound journal | `hitl.message.received` | Before routing, skills, guardrails, model calls or tools. Recorded even if the turn never asks a human. |
| Each new HITL request | `hitl.interaction.requested` | In `request_human_input`, `register_and_send` and `request_human_input_async`, before policy selection and dispatch. |

Both carry the same `correlation_id`. The request's `source_message_id` equals the
`event_id` of the receipt. One message can lead to several requests. A request made
directly on the manager (tool, flow node or script with no active message scope) records
only `hitl.interaction.requested`, with `source_message_id = null` and a fresh
`correlation_id`. No receipt is invented for it.

The manager always journals HITL requests. `on_event` and tier/policy callbacks keep
their previous payloads and stay best-effort; they are not audit evidence.

## Public API

- [HitlLifecycleEvent](ref:parrot.human.events): frozen version-1 evidence; `HitlEventName` lists the 25 topics.
- [HitlEventJournal](ref:parrot.human.journal): `HitlEventJournal(redis, *, stream="parrot:hitl:events")`, with `append()`, `commit_progress()` and `commit_terminal()`. Errors: `HitlAuditUnavailable`, `HitlTransitionConflict`, and `ValueError` for a reused ID with different content.
- [PostgresHitlAuditSubscriber](ref:parrot.human.audit): `PostgresHitlAuditSubscriber(dsn)`, with `initialize()`, `start(redis, *, stream=...)`, `history(*, interaction_id, after_sequence=0, limit=100)` and `close()`.
- [hitl_message_scope](ref:parrot.human.ingress): async context manager for original-message identity; also `HitlMessageContext` and `current_hitl_message()`.
- [HumanInteractionManager](ref:parrot.human.manager): accepts `event_journal=`; `get_event_journal()` returns the journal; `advance_chain(interaction_id, cause="timeout", *, actor_id=None, response=None)`.

All of these, plus `setup_hitl_policy`, are lazy exports of `parrot.human`. Importing
them opens no connection and starts no task. `BaseBot.bind_hitl_journal(journal)` binds
an agent.

## Configuration & Parameters

### Redis (state and journal)

- With `event_journal=None` (the default) the manager creates a journal over its own
  Redis client on first use. `None` is automatic configuration, **not** an opt-out.
- The client comes from `HumanInteractionManager(redis_url=...)`, else
  `parrot.conf.REDIS_URL`. An injected journal must point at the same Redis
  (`host`, `port`, `db`, `path` and `username` are compared), otherwise
  `get_event_journal()` raises `ValueError`.
- Use a single Redis database. State and evidence are written by one Lua script; Redis
  Cluster is not supported.
- Provision it as a durable store: persistent volume, persistence (AOF) enabled, an
  eviction policy that never evicts these keys (`noeviction`), and disk and memory
  monitoring. If the Redis volume is lost, events not yet materialized elsewhere are lost.

| Key | Content | TTL |
|---|---|---|
| `parrot:hitl:events` (default stream) | one `DefaultCodec` envelope per event | none, never trimmed |
| `hitl:audit:event:<event_id>` | content digest and stored event | none |
| `hitl:audit:sequence:i:<interaction_id>` or `c:<correlation_id>` | per-aggregate counter | none |
| `hitl:audit:delivery:<delivery_id>` | recipient, channel, tier and attempt mapping | none |
| `hitl:audit:deliveries:<interaction_id>` | list of that interaction's mappings, oldest first | none |
| `hitl:interaction:<id>`, `hitl:responses:<id>` | operational state | bounded, at most 24 h |
| `hitl:result:<id>` | terminal result | 86400 s |

Keys written by the journal must not get an expiry: the scripts reject an expiring
stream, event, sequence, delivery or delivery-list key with `HitlAuditUnavailable`.

### PostgreSQL (audit projection)

The library reads no environment variable for the DSN. Your host reads it from its
deployment environment and passes it to `PostgresHitlAuditSubscriber(dsn)`. The examples
use `HITL_AUDIT_POSTGRES_DSN`, a name chosen for this page.

`initialize()` opens an asyncpg pool (1 to 4 connections, 30 s command timeout) and runs
additive DDL under an advisory lock, so the role needs rights to create the table and
indexes on first run. The append-only table `hitl_audit_events` has columns `event_id`
(primary key), `schema_version`, `event_name`, `occurred_at`, `recorded_at`,
`correlation_id`, `interaction_id`, `sequence`, `policy_id`, `tier_level`, `actor_kind`,
`actor_id`, `channel` and `payload` (jsonb, the full event). Indexes cover
`(interaction_id, sequence)`, `(correlation_id, occurred_at, event_id)` and
`(policy_id, occurred_at)`.

### Explicit agent binding

Original messages are recorded only for agents you bind, and **every worker must bind its
own agents**. `setup_hitl_policy(policy, ..., agents=(agent,))` binds the resolved
manager's journal to each supplied agent before it registers the policy. A binding error
propagates (unlike the best-effort Teams setup). With no manager it logs a warning,
returns `False` and binds nothing. Without the helper, call
`agent.bind_hitl_journal(await manager.get_event_journal())`.

## Usage Examples

### Wire a manager, a policy and agents

```python
from parrot.bots.base import BaseBot
from parrot.human import (
    EscalationPolicy,
    EscalationTier,
    HumanChannel,
    HumanInteractionManager,
    set_default_human_manager,
    setup_hitl_policy,
)


async def wire_hitl(agent: BaseBot, channel: HumanChannel, redis_url: str) -> HumanInteractionManager:
    """Create the process manager and record the agent's original messages."""
    manager = HumanInteractionManager(channels={"web": channel}, redis_url=redis_url)
    set_default_human_manager(manager)
    policy = EscalationPolicy.build(
        "Refund approval",
        [
            EscalationTier.interact("review", ["reviewer-user-id"], channel="web", timeout=900),
            EscalationTier.interact("supervisor", ["supervisor-user-id"], channel="web", timeout=900),
        ],
    )
    if not await setup_hitl_policy(policy, manager=manager, agents=[agent]):
        raise RuntimeError("HITL policy was not registered")
    await manager.startup()
    return manager
```

### Host-owned audit subscriber

`setup_hitl_policy` does **not** start a consumer. Run the subscriber in a separate worker
or in a lifecycle task your application owns. Stop it before the manager or Redis closes:
`close()` stops its consumer and pool, and never closes the Redis client you passed.

```python
import asyncio
import os

from redis.asyncio import Redis

from parrot.human import HitlEventJournal, PostgresHitlAuditSubscriber


async def run_audit_worker(redis_url: str, stop: asyncio.Event) -> None:
    """Project the HITL stream into PostgreSQL until asked to stop."""
    redis = Redis.from_url(redis_url, decode_responses=True)
    journal = HitlEventJournal(redis)
    subscriber = PostgresHitlAuditSubscriber(os.environ["HITL_AUDIT_POSTGRES_DSN"])
    try:
        await subscriber.start(journal.redis, stream=journal.stream)
        await stop.wait()
    finally:
        await subscriber.close()
        await redis.aclose()
```

`start()` needs Redis but not PostgreSQL: the pool is opened on the first delivery and
retried on later deliveries while the database is down. Inside the manager's process, use
`journal = await manager.get_event_journal()` and leave closing Redis to `manager.close()`.

The audit subscriber consumes with `RedisStreamsBackend.start_consumer(subscriber)`
directly, in group `hitl-audit` with dedup prefix `hitl:audit:dedup:hitl-audit:`,
`retention=None` and `max_deliveries=None`. Its callback returns only after the SQL
transaction commits. Do not put it behind `EventBus`/`BusCore` dispatch, which swallows
handler failures.

### Application subscribers (independent business groups)

Each application uses its own stable group **and a dedup prefix that includes that
group**. Replicas of one application share both. A dedup prefix shared between groups
makes one group suppress delivery to another.

```python
from navigator_eventbus import EventBus, EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend

from parrot.human import HitlEventJournal, HitlLifecycleEvent


async def start_notifier(journal: HitlEventJournal) -> EventBus:
    """Consume HITL topics in the application's own group; the caller closes the bus."""
    backend = RedisStreamsBackend(
        client=journal.redis,
        streams=[journal.stream],
        stream_key_fn=lambda _topic: journal.stream,
        group="refund-notifier",
        dedup_prefix="hitl:refund-notifier:dedup:",
        max_deliveries=None,
    )
    bus = EventBus(backend=backend)

    async def on_approval(envelope: EventEnvelope) -> None:
        event = HitlLifecycleEvent.model_validate(envelope.payload)
        print(event.event_id, event.actor_id, event.value)  # replace with an idempotent operation

    bus.core.subscribe("hitl.response.approved", on_approval)  # "hitl.*" selects every topic
    await bus.connect()
    return bus
```

Stop it with `await bus.close()`. Consume only; never publish back into the authoritative
stream. **`BusCore` gives weaker guarantees than the audit path**: a failing handler is
retried a few times (default 3, 30 s timeout), handed to `on_dlq` if one is configured,
and the entry is then acknowledged. Without a DLQ the failure is only logged. An
envelope that arrives while the bus is closing is dropped and also acknowledged.
Successful `BusCore` publish or dispatch is neither a durable HITL commit nor a SQL
acknowledgment.

When an external operation must not be lost, skip `EventBus` and use the transport
callback. It must return only after your application has durably accepted the event; an
exception leaves the entry pending.

```python
from collections.abc import Awaitable, Callable

from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend

from parrot.human import HitlEventJournal, HitlLifecycleEvent


async def start_ledger(
    journal: HitlEventJournal, apply_once: Callable[[HitlLifecycleEvent], Awaitable[None]]
) -> RedisStreamsBackend:
    """Apply events at least once; ``apply_once`` deduplicates on ``event_id`` and commits."""
    backend = RedisStreamsBackend(
        client=journal.redis,
        streams=[journal.stream],
        stream_key_fn=lambda _topic: journal.stream,
        group="refund-ledger",
        dedup_prefix="hitl:refund-ledger:dedup:",
        max_deliveries=None,
    )

    async def deliver(envelope: EventEnvelope) -> None:
        await apply_once(HitlLifecycleEvent.model_validate(envelope.payload))

    await backend.start_consumer(deliver)
    return backend
```

Stop it with `await backend.close()`.

### Read history

```python
from parrot.human import HitlLifecycleEvent, PostgresHitlAuditSubscriber


async def interaction_history(
    subscriber: PostgresHitlAuditSubscriber, interaction_id: str
) -> list[HitlLifecycleEvent]:
    """Page through one interaction in sequence order."""
    events: list[HitlLifecycleEvent] = []
    after = 0
    while page := await subscriber.history(interaction_id=interaction_id, after_sequence=after, limit=500):
        events.extend(page)
        after = page[-1].sequence
    return events
```

`limit` must be 1 to 1000. `history()` is a trusted application API, not an HTTP
endpoint; add your own authorization. It does not return the original-message receipt
(its `interaction_id` is null). Join it through `source_message_id`, which every event of
the request carries:

```sql
-- $1 = source_message_id taken from the interaction's history
SELECT payload FROM hitl_audit_events WHERE event_id = $1::uuid;

-- send attempts with no recorded outcome
SELECT b.interaction_id, b.payload->>'delivery_id', b.payload->>'recipient', b.occurred_at
FROM hitl_audit_events b
WHERE b.event_name = 'hitl.dispatch.before'
  AND NOT EXISTS (
      SELECT 1 FROM hitl_audit_events o
      WHERE o.interaction_id = b.interaction_id
        AND o.event_name IN ('hitl.dispatch.sent', 'hitl.dispatch.failed')
        AND o.payload->>'delivery_id' = b.payload->>'delivery_id'
  );
```

### Replay the stream into the audit table

A new consumer group starts at the beginning of the stream. Because inserts are
idempotent on `event_id`, the subscriber can be driven by a temporary group with its own
dedup prefix, for example to rebuild an empty table.

```python
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend

from parrot.human import HitlEventJournal, PostgresHitlAuditSubscriber


async def start_replay(
    journal: HitlEventJournal, subscriber: PostgresHitlAuditSubscriber, run_id: str
) -> RedisStreamsBackend:
    """Re-deliver the whole stream under a fresh group; close the backend when caught up."""
    group = f"hitl-audit-replay-{run_id}"
    backend = RedisStreamsBackend(
        client=journal.redis,
        streams=[journal.stream],
        stream_key_fn=lambda _topic: journal.stream,
        group=group,
        dedup_prefix=f"hitl:audit:dedup:{group}:",
        max_deliveries=None,
    )
    await backend.start_consumer(subscriber)
    return backend
```

Destroy the temporary group afterwards (`XGROUP DESTROY parrot:hitl:events <group>`).

### Custom adapters and resume

`BaseBot.ask`, `ask_stream`, `invoke` and `conversation`, `PandasAgent.ask`, and
`VoiceBot.ask` and `ask_stream` open a message scope when the bot has a bound journal and
no scope is active. For voice audio the words are not known at receipt, so the receipt's
question is `[audio input: transcript unavailable at receipt]`; audio is never stored, and
one audio stream is one receipt however many spoken turns it carries. The voice WebSocket
handler and the broadcast session open that scope once per turn, so provider reconnects
reuse it, and the handler names an actor only for an authenticated connection. AgentTalk HTTP opens the outer scope
(channel `web`, identity from the authenticated session) after access checks and input
parsing, before the per-bot request lock; the BaseBot call inside reuses it. Nested agent
calls inherit it and record no second receipt.

**An override of those methods that does not call `super()`, or any other entry point,
must open the scope itself** at its trusted adapter boundary:

```python
from parrot.human import HitlEventJournal, hitl_message_scope


async def handle_platform_message(
    journal: HitlEventJournal, agent, text: str, authenticated_user_id: str | None, session_id: str | None
) -> object:
    """Record receipt, then run the agent's custom entry point inside the scope."""
    async with hitl_message_scope(
        journal,
        question=text,
        source_agent=agent.name,
        user_id=authenticated_user_id,
        session_id=session_id,
        channel="slack",
    ):
        return await agent.handle(text)  # your custom entry point
```

`agent.handle` stands for your own method. `question` is stored untruncated: exclude
credentials and binary attachment bodies. A `user_id` that is empty, `None` or
`"anonymous"` is recorded as `actor_kind="unknown"`. `received_at` must be an aware UTC
datetime when supplied.

A HITL response is not a new message. To resume, rebuild a `HitlMessageContext` from the
**server-stored** interaction (never from a request body) and pass it as `resume_context`.
No receipt is emitted, and later requests link to the original message.

```python
from parrot.human import HitlEventJournal, HitlMessageContext, HumanInteraction, hitl_message_scope


async def resume_with_origin(journal: HitlEventJournal, stored: HumanInteraction, run_resume) -> object:
    """Restore the original message identity around a resumed operation."""
    context = HitlMessageContext(
        correlation_id=stored.correlation_id,
        source_message_id=stored.source_message_id,
        received_at=stored.source_message_received_at,
        source_agent=stored.source_agent,
        user_id=stored.originator,
        session_id=stored.session_id,
        channel=stored.channel,
    )
    async with hitl_message_scope(
        journal,
        question=stored.question,
        source_agent=stored.source_agent,
        user_id=stored.originator,
        session_id=stored.session_id,
        channel=stored.channel,
        resume_context=context,
    ):
        return await run_resume()
```

This needs an interaction that has a source message. An already active scope wins over
`resume_context`. AgentTalk's `hitl_response` branch does this restoration itself when
the stored interaction has correlation, source message, receipt time and source agent;
otherwise it resumes with no scope. It returns 202 `pending` while no terminal result
exists, `already_answered` or `expired` with 200, and 503 on `HitlAuditUnavailable`. Its
early `already_answered` and `expired` replies are returned **without** calling the
manager, so those late submissions are not journaled.

## Event Catalogue and Ordering

Every event has `event_id` (UUID), `event_name`, `schema_version=1`, UTC `occurred_at`,
`correlation_id`, `sequence`, `actor_kind` (`human`, `system`, `agent`, `unknown`) and
`actor_id` (required unless `unknown`). Every topic except `hitl.message.received`
requires `interaction_id`. The "model requires" column is what validation enforces.

| Topic | Emitted when | Model requires |
|---|---|---|
| `hitl.message.received` | original message at agent ingress; `details.question` | no `interaction_id` |
| `hitl.interaction.requested` | each new request; `details.question`, `details.requested_targets` | |
| `hitl.tier.entered` | the selected tier, including the first | `tier_level`, `tier_name` |
| `hitl.dispatch.before` | committed before each recipient send | `recipient`, `delivery_id`, `channel` |
| `hitl.dispatch.sent` | channel returned true (delivered or accepted, never "read") | `recipient`, `delivery_id`, `channel` |
| `hitl.dispatch.failed` | `details.error_code`: `not_accepted`, `channel_not_registered` or exception class | `recipient`, `delivery_id`, `channel` |
| `hitl.response.received` | submission for a loaded interaction, before any classification | `value` |
| `hitl.response.ignored` | `cause`: `late`, `unknown_delivery`, `missing_delivery`, `ambiguous_delivery`, `respondent_mismatch`, `stale_tier`, `incompatible`, `duplicate` | `cause` |
| `hitl.response.approved` | accepted individual APPROVAL answer `True` | `value=True` |
| `hitl.response.rejected` | accepted individual APPROVAL answer `False` | `value=False` |
| `hitl.response.escalated` | Escalate sentinel or detected escalation intent | `value` |
| `hitl.response.commented` | a comment attached to an already-recorded decision (FEAT-996 amendment); `details.comment`, `causation_id` = the decision receipt | |
| `hitl.tier.advanced` | committed cursor change; `details.skipped` marks a skipped tier | `from_level`, `to_level`, `cause` |
| `hitl.tier.timed_out` | timer fired on a policy tier | `tier_level`, `tier_name` |
| `hitl.tier.action_before` | committed before a NOTIFY/TICKET action; `details.action_kind`, `details.recipients` | `tier_level`, `tier_name` |
| `hitl.tier.action_executed` | action succeeded; only `details.action_kind` | `tier_level`, `tier_name` |
| `hitl.tier.action_failed` | action raised or returned `error=True`; `details.error` | `tier_level`, `tier_name` |
| `hitl.chain.exhausted` | no applicable starting tier, or end of chain | |
| `hitl.interaction.approved` | terminal APPROVAL outcome `True` | `value=True` |
| `hitl.interaction.rejected` | terminal APPROVAL outcome `False` | `value=False` |
| `hitl.interaction.completed` | any other terminal result, including conflicts and action hand-off | |
| `hitl.interaction.cancelled` | winning cancellation; `cause` and `details.reason` | |
| `hitl.interaction.timed_out` | terminal result that timed out | |
| `hitl.notification.before` | committed before a requester notice | `recipient` |
| `hitl.notification.sent` | the notice call neither raised nor returned `False` | `recipient` |
| `hitl.notification.failed` | the notice call raised or was refused; `details.error` | `recipient` |

### Detail keys for comments

The following detail keys are available on response events:

- `details.comment`: the comment text (when present).
- `details.comment_missing`: `true` when a required comment was not provided.
- `details.comment_truncated`: `true` when the comment was truncated to 1000 characters.

The `reason` key keeps its meaning for machine causes on `hitl.interaction.*` terminal events.


### Individual answers versus consensus

`hitl.response.*` describes what one person did. `hitl.interaction.*` describes the
result, and exactly **one** terminal topic is written per interaction. Only APPROVAL
interactions emit `response.approved`/`rejected`; for other types the accepted evidence is
the receipt itself. A split vote yields the individual decision events and then a
`hitl.interaction.completed` whose `value` is `{"conflict": true, "responses": [...]}`,
never an aggregate approval. `False` means rejection, not escalation: manual escalation is
recorded with `cause="manual_escalation"` (callers of `advance_chain` still pass
`"reject"`).

A timed-out result is always `hitl.interaction.timed_out`, including
`TimeoutAction.DEFAULT` (`details.result_status` is then `completed`) and a manual
escalation past the last tier (the actor is then the human who escalated).

### Actors

| Event | Actor |
|---|---|
| message receipt | authenticated `user_id`, else `unknown` |
| requested, dispatch | `source_agent` as `agent`; without one, `unknown` (requested) or `system` (dispatch) |
| response events and the terminal event they cause | the human respondent |
| manual `tier.advanced` | the supplied `actor_id`, else `unknown` |
| automatic `tier.advanced` | `system`, `actor_id` equal to the cause (`timeout`, `business_hours_off`, `action_failed`, `starting_tier_skipped`) |
| timeouts | `system` / `timeout`, never the last respondent |
| cancellation | always `unknown`: `cancel_pending(interaction_id, reason)` receives no identity |
| other manager steps | `system` / `human_interaction_manager` |

Channel identifiers differ (web session user, Telegram user ID, Teams AAD object ID,
recipient email). Read `actor_id` together with `channel`.

### Ordering and correlation

Order by `sequence`, not by time. It is assigned atomically at append, per interaction
(pre-HITL receipts use a per-correlation counter). For response events, `occurred_at` and
`captured_at` both come from `HumanResponse.timestamp` (the manager substitutes its own
clock only if that value is not UTC), so they are channel-side evidence.

`causation_id` chains the steps:

```text
response.received -> response.approved | rejected -> interaction.*
response.received -> response.ignored
response.received -> response.escalated -> tier.advanced -> tier.entered
tier.timed_out    -> tier.advanced -> tier.entered -> tier.action_before -> action_executed | action_failed
tier.timed_out | response.escalated -> chain.exhausted -> interaction.timed_out
dispatch.before -> dispatch.sent | failed
notification.before -> notification.sent | failed
```

Cancellation, action hand-off and legacy-escalation terminal events have no cause event.
Leaving the last tier writes `chain.exhausted` but no durable `tier.advanced` (the legacy
callback still receives one). A channel that answers inside `send_interaction` (CLI)
produces `dispatch.before`, the response events, then `dispatch.sent`.

Example lifecycle (one interaction, sequence order):

```text
requested, tier.entered(1), dispatch.before(a), dispatch.sent(a),
response.received(a, "__escalate__" sentinel), response.escalated(a),
tier.advanced(1 -> 2, manual_escalation), tier.entered(2), dispatch.before(b), dispatch.sent(b),
response.received(b, true), response.approved(b), interaction.approved(b)
```

Sample snapshot of that approval (abridged):

```json
{
  "event_name": "hitl.response.approved",
  "schema_version": 1,
  "sequence": 12,
  "actor_kind": "human",
  "actor_id": "supervisor-user-id",
  "channel": "web",
  "recipient": "supervisor-user-id",
  "tier_level": 2,
  "tier_name": "supervisor",
  "value": true,
  "details": {"response_type": "approval"}
}
```

## Gotchas

### Delivery and acknowledgment

- **Pre-send is evidence, not a hook.** `hitl.dispatch.before`, `tier.action_before` and
  `notification.before` are committed before the external call, but subscribers consume
  asynchronously. They cannot veto or modify a card, and may see the event after the send.
- **Unresolved sends are real.** If a process dies, or Redis fails, after the provider
  accepted a send and before the outcome was appended, only `dispatch.before` exists. It
  is not marked sent or failed and is not resent automatically.
- Delivery is at least once. The PostgreSQL insert is idempotent: identical redelivery is
  a no-op, different content under one `event_id` raises and stays pending. A crash
  between commit and ACK only causes a duplicate insert attempt. Your own subscribers
  must deduplicate their side effects; nothing is exactly-once for email or tickets.
- A response needs a matching server delivery mapping. Without `delivery_id` it is
  accepted only if exactly one attempt matches recipient and current tier; after a retry
  re-dispatch there are two, so it is ignored as `ambiguous_delivery`. Native channels echo
  `delivery_id`, so their replies are unaffected. The agentd channel publishes `delivery_id`
  with each request; an attach console has to send it back in `hitl.respond`.
- Two cases without any mapping are accepted (marked on the received, approved, rejected
  and ignored events), both only for interactions without a policy:
  one with no `target_humans` (`details.delivery_attribution=open_broadcast`), and one
  created before auditing, from a listed target (`pre_audit`).
- One person has one vote per tier, whichever of their delivery attempts they answer.
- The respondent must be the dispatched recipient. A channel that identifies people
  differently overrides `HumanChannel.is_recipient_identity()`; Teams resolves a recipient
  email through Graph and compares the AAD object ID. If it cannot be proven, the answer is
  ignored as `respondent_mismatch`.
- A transport retry with the same respondent and `response_id` reuses the stored receipt,
  including its timestamp. The same ID with a different answer raises `ValueError`.
- A submission for an interaction whose state already expired returns silently, with no
  receipt. Requests rejected by an HTTP handler (authentication, respondent gate,
  validation) never reach the journal. Delivery keys never expire and accumulate.

### Redis failure versus PostgreSQL outage

- **Redis/journal failure stops the affected step.** No receipt means the agent turn does
  not start; no `requested` or `dispatch.before` means no send; no response commit means
  no decision and no resolved future. There is no fallback to logs or memory. Journal
  writes raise `HitlAuditUnavailable` (HTTP 503 in AgentTalk and the web respond
  handler), but state reads that happen first can surface the raw Redis exception.
- A tier change commits before its action or send. If `tier.action_before` then fails, the
  action does not run and no new timer is armed. A timer acts on the latest state and
  retries a lost commit; if it still fails, the blocking caller receives the exception.
- `HitlAuditUnavailable` raised inside a tool is never turned into a tool result: the tool
  layer and the client tool loops propagate it, so the agent turn stops.
- **A PostgreSQL outage does not stop HITL.** Entries stay in the `hitl-audit` pending
  list. The transport reclaims entries idle for 60 s, in a pass every 30 s, up to 32 per
  pass per consumer, so a large backlog drains slowly; more replicas help.
- Watch `XPENDING parrot:hitl:events hitl-audit`, `XINFO GROUPS parrot:hitl:events`,
  `XLEN`, Redis memory/disk and subscriber error logs.
- **Schema failures differ by layer.** A payload that fails `HitlLifecycleEvent`
  validation, or disagrees with its envelope, raises and stays pending forever
  (`max_deliveries=None`). An envelope the transport cannot decode, including an
  unsupported envelope `schema_version`, also **stays pending** in the `hitl-audit`
  group: it is logged, never acknowledged or dedup-marked, and reclaimed again until a
  consumer can decode it. This applies to the audit subscriber only, not to your own
  consumer groups. Nothing moves it to a dead-letter queue: upgrade the consumer, or
  have an operator inspect it and `XACK` it. Restrict stream writers to the application.
- The transport's dedup keys live 24 h. Replaying within that time needs a new dedup
  prefix.

### Retention, access and expiry

- Nothing is trimmed or deleted automatically: not the stream, the `hitl:audit:*` keys or
  the table. Storage exhaustion makes writes fail visibly. Any archival policy must be
  yours and must never remove entries a group has not acknowledged.
- Original questions and answers, including form values, are stored **in full and in
  clear text** in Redis and PostgreSQL. `details` is allowlisted and rejects
  credential-like keys, but nothing redacts `question` or `value`. Restrict access to both
  stores, encrypt according to your policy, and plan privacy/erasure handling yourself.
- Operational TTL expiry emits **no** event. There is no implicit scheduler: timeouts are
  in-process timer tasks. With `request_human_input_async(..., schedule_timeout=False)`,
  or after the owning process dies, an interaction can expire with no `timed_out` record.

### Context lifetime

- The scope covers the whole await and is reset on return, error and cancellation. For a
  stream it is bound only while the next chunk is produced or the stream is closed, so the
  consumer never sees it between chunks.
- A task created inside a scope (such as a timer) inherits it. A later message after the
  scope exits gets a new correlation ID, even in the same session.
- Inside a scope, an interaction may leave `correlation_id`, `source_message_id`,
  `source_message_received_at`, `session_id` and `source_agent` unset; they are filled from
  the context. A different value for the first three, or for `session_id` when the scope has
  one, raises `ValueError`. A tool or nested agent keeps its own `source_agent`.
- The legacy non-policy `TimeoutAction.ESCALATE` path creates a child interaction with a
  new ID and its own deliveries. It copies the parent's `correlation_id`,
  `source_message_id`, `source_message_received_at` and `session_id`.

### Caller cancellation

- Cancelling a task blocked in `request_human_input` records
  `hitl.interaction.cancelled` with `cause="caller_cancelled"` before the call returns
  `CANCELLED`. If another terminal result won first, the caller gets that result. If the
  journal write fails, the error propagates.
- `HumanInteractionManager.close()` is not a cancellation: blocked callers get
  `CANCELLED`, nothing is recorded and the interaction stays pending.

### Channel behaviour when a receipt cannot be recorded

- Teams and Telegram ask the person to retry, keep tokens, cards and pending state, and
  re-raise `HitlAuditUnavailable`. The Teams text is the `reply_retry` key; the Telegram
  text is fixed. A Telegram Cancel button or `/cancel` that cannot be recorded behaves
  the same way: nothing is shown as cancelled.
- Telegram drops its in-memory delivery mapping on a terminal update, on cancellation and
  on `close()`. The durable delivery keys in Redis are kept.

### Current limitations of the implementation

- A reply without `delivery_id` is ignored after a `RETRY` re-dispatch, and a tiered
  interaction that was never dispatched cannot be answered.
- A voice audio receipt does not contain the spoken words.
- A requester notification counts as sent unless the channel raises or returns `False`.

### Upgrade boundary

No history is invented for the time before enabling the feature. Older interactions load
with `revision=0`, and are journaled from their next observed step, using the interaction
ID as correlation where none exists. They have no delivery mapping: a reply from a listed
target to a non-policy interaction is accepted as `pre_audit`, while **tiered interactions
sent before the upgrade ignore replies as `missing_delivery`**. Drain or re-issue those
when enabling, and upgrade every worker together: old workers write no evidence.

## Related

- [HITL Tier Callbacks](./hitl-tier-callbacks.md): best-effort tier and policy callbacks.
- [HITL Confirmation](./hitl-confirmation.md): approval-gated tools.
- [HITL Teams Channel](./hitl-teams-channel.md): Teams channel setup.
- `sdd/specs/hitl-audit.spec.md`: FEAT-951 design and acceptance criteria.
