---
title: Prospective Intentions
summary: Time triggered user intentions kept in code, injected when due, demoted to facts on expiry (FEAT 942)
---

# Prospective Intentions

## Purpose

A prospective intention is something the user means to do at a given time, for example "review the contract on
Friday". It is a row in `user_intentions`, in the same SQLite file as user knowledge, scoped by
`(tenant_id, agent_id, user_id)`. The table holds only open intentions: completing or cancelling one deletes the row.

The state `due` is derived (`due_at <= now < expires_at`) and never stored. Code owns the clock and the lifecycle.
The model only resolves relative dates into a timestamp and decides when to create, move or close an intention.

An intention is not a reminder. `ReminderToolkit` pushes a message outside a turn; an intention sends nothing and is
only placed in the context of a later request. There is no code link between the two.

## Public API

- [`IntentionStore`](ref:parrot.memory.user.intentions.IntentionStore) — open intentions of one user
- [`ProspectiveIntention`](ref:parrot.memory.user.intentions.ProspectiveIntention) — one open intention
- [`IntentionReceipt`](ref:parrot.memory.user.intentions.IntentionReceipt) — outcome of one mutation
- [`UserMemoryToolkit`](ref:parrot.memory.user.tools.UserMemoryToolkit) — agent tools that create and manage them

## Configuration & Parameters

| `AgentMemoryConfig` field | Default | Behavior |
|---|---:|---|
| `enable_intentions` | `False` | Enables the store, the tools and the context section; requires `enable_user_memory` |
| `intention_context_tokens` | `200` | Fixed token cap of the `pending_intentions` section (`>= 0`) |
| `intention_horizon_hours` | `24` | Upcoming intentions due within this many hours are delivered (`>= 0`) |
| `intention_grace_hours` | `72` | Hours after `due_at` before an intention expires (`>= 1`) |

A user may hold at most 50 unexpired intentions; a further `create` returns `ignored`. A statement has 1 to 500
characters.

### Agent tools

| Tool | Arguments | Effect |
|---|---|---|
| `um_create_intention` | `statement`, `due_at` | Creates an open intention |
| `um_list_intentions` | none | Lists open intentions with id, revision, due time and the `due` flag (at most 20) |
| `um_reschedule_intention` | `intention_id`, `expected_revision`, `due_at` | Moves `due_at` and `expires_at`, bumps the revision |
| `um_complete_intention` | `intention_id`, `expected_revision` | Deletes a fulfilled intention |
| `um_cancel_intention` | `intention_id` | Deletes an intention at the user's request |

Identity comes only from the bound request scope; no tool argument carries it. Every tool fails with `ValueError`
when no scope is bound or the scope has no user. A repeated `create` with the same arguments in the same turn returns
`duplicate`.

`due_at` must be an ISO 8601 datetime with a UTC offset, such as `2026-12-04T09:00:00+01:00`, and must be in the
future. A naive datetime is rejected.

### Context delivery

Before assembling context, `UnifiedMemoryManager.prepare_context()` sweeps the user's expired intentions and then
loads those that are due or fall inside the horizon, ordered by `due_at`, whatever the query says. They are packed
into `pending_intentions` before the weighted sections, up to the fixed cap, and are presented as data, not as
instructions. A retrieval failure is logged and leaves the section empty.

### Expiry and demotion

`expires_at` is `due_at` plus the grace period. The sweep turns each expired intention into an explicit `fact` with
value `{"past_intention": statement, "due_at": iso}` through the normal `upsert` path, then deletes the row. A fact
the user has forgotten is therefore not recreated. Each row is demoted and deleted in one transaction, so a cancel, completion
or reschedule never lands halfway. A row whose demotion fails stays for the next sweep.

## Usage Examples

```python
from parrot.memory.agent_memory.models import AgentMemoryConfig

config = AgentMemoryConfig(
    enable_user_memory=True,
    enable_intentions=True,
    intention_horizon_hours=48,
)
```

The model resolves "on Friday at nine" and calls:

```text
um_create_intention(statement="Review the contract", due_at="2026-12-04T09:00:00+01:00")
```

## Gotchas

- The sweep is lazy: it runs only when that user's context is prepared. A user who never returns keeps unswept rows.
  A deployment that must enforce retention without a visit has to host its own sweep.
- Terminal states are not kept. There is no record of why a completed or cancelled intention left the context.
- An agent that also loads `ReminderToolkit` offers two reminder like tools and the model may choose between them
  inconsistently.
- Intentions carry only `event:` evidence references, because chat storage references are bound to one session.
- Background extraction never creates intentions; only the agent tool does.

## Related

- [User Memory](./user-memory.md) — where demoted intentions land as facts
- [Agent Memory](./agent-memory.md) — configuration keys
- [Consolidation Gate](./consolidation-gate.md) — the other FEAT 942 capability
