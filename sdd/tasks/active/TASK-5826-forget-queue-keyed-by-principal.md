# TASK-5826: Forget-queue entries carry the principal that queued them, and only that principal honours them (R7)

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: in-progress
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5825
**Assigned-to**: unassigned
**Discovered-from**: `issue:88963719257b`

## Context

Deferred finding 2 of the codex review round 2 on TASK-5825 (`ed9c8e4a8d`), filed as `issue:88963719257b`
(vulnerability, major).

`user_derivative_forgets` is keyed `(tenant_id, source_episode_id)` and records only `forget_event_id`, not
the agent and user that authorised the entry. A forget command's `evidence_refs` are queued as they are.
`UnifiedMemoryManager.forget_user_knowledge` reads entries by `(tenant, forget_event_id)` and honours those
whose episode belongs to the current caller. So user A can cite user B's episode under event id X, and the
entry stays pending. When B later forgets anything under the same event id X, B's call marks that episode
`forgotten`, and the brain's drain deletes the page derived from it. A later citation of the same episode
also overwrites the earlier entry's `forget_event_id` (`ON CONFLICT` on the primary key).

## Scope

- User-memory schema 3: `user_derivative_forgets` gains `agent_id` and `user_id`. Its primary key becomes
  `(tenant_id, agent_id, user_id, source_episode_id)`. `UserMemoryStore.forget` queues each source episode
  under the forgetting principal.
- `ForgetPrincipal(tenant_id, agent_id, user_id)` (`NamedTuple`, `memory/user/store.py`).
- `UserMemoryStore.derivative_forgets(principal, *, limit=500)` returns only that principal's entries,
  oldest first. `complete_derivative_forgets(principal, episode_ids)` removes only that principal's
  entries, in batches of 500.
- Migration on open, inside one `BEGIN IMMEDIATE` (`_migrate_derivative_forgets`). A schema-2 entry moves to
  the one principal of its tenant that recorded an applied `forget` under its event id
  (`user_knowledge_events`). An entry whose event id names several principals, or none, has no provable
  principal and is dropped with a WARNING. A table already in the schema-3 shape is left alone, so
  concurrent openers migrate once.
- `UnifiedMemoryManager._forget_source_episodes(principal)` hands over every entry the principal has
  queued. It marks the principal's own episodes `forgotten` and clears all of the principal's entries it
  read. An entry for another user's episode, or for an unknown episode, can never apply and is dropped.
- `wiki/memory/agent-brain.md`: the forget path.

**NOT in scope**: processing entries without a new forget by the same principal (TASK-5827); the content
of tool episodes (`issue:80222ad2ca22`); id lookup on non-SQLite episode backends.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/user/store.py` | MODIFY | Schema 3, principal-keyed queue, migration |
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | Hand over the principal's entries |
| `packages/ai-parrot/tests/memory/user/test_forget.py` | MODIFY | Principal keying, schema-2 migration |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Another user's forget never reaches a queued entry |
| `wiki/memory/agent-brain.md` | MODIFY | Forget path |

## Codebase Contract (Anti-Hallucination)

Verified against `f9a030dced` on `feat-FEAT-889-agent-brain`, 2026-12-01.

### Verified Imports

```python
from parrot.memory.agent_memory.factory import create_memory_manager
from parrot.memory.agent_memory.models import AgentMemoryConfig, MemoryRequestScope
from parrot.memory.unified.manager import UnifiedMemoryManager
from parrot.memory.user.store import UserMemoryStore
```

### Existing Signatures to Use

- `UserMemoryStore.forget(self, command, *, scope) -> UserMemoryReceipt` — `memory/user/store.py:558`; queues
  `_source_episode_ids(evidence_refs)` into `user_derivative_forgets` (`store.py:86`, `:631`).
- `UserMemoryStore.derivative_forgets(tenant_id, forget_event_id)` and
  `complete_derivative_forgets(tenant_id, episode_ids)` — `store.py:651`, `:674` (both replaced).
- `UserMemoryStore._configure_locked()` — `store.py:699`; `_SCHEMA_VERSION = 2` (`store.py:37`).
- `UserMemoryStore._record_event(...)` — `store.py:930`; writes `user_knowledge_events (tenant_id, agent_id,
  user_id, event_id, command_payload, result_status, knowledge_id, revision)`. An applied forget keeps its
  canonical JSON payload (`"operation": "forget"`).
- `UnifiedMemoryManager.forget_user_knowledge(command, *, scope)`, `_forget_source_episodes(forget_event_id,
  scope)` — `memory/unified/manager.py:466`, `:500`.
- `EpisodicMemoryStore.get_episodes(episode_ids, namespace_filter)`, `mark_forgotten(episode_ids)` —
  `memory/episodic/store.py:1297`, `:1323`.
- `create_memory_manager(config, *, namespace, ...)` — `memory/agent_memory/factory.py:147`.

### Does NOT Exist

- A principal column on `user_derivative_forgets`, or any schema-2 → 3 migration.
- `get_by_ids` on the FAISS, pgvector or Redis episode backends.

## Acceptance Criteria

- [ ] **AC-1**: Two users who cite one episode under one forget event id each queue their own entry. Neither
  overwrites the other's, and each reads only their own.
- [ ] **AC-2**: When user 1 cites user 2's episode and the hand-off fails, user 2's later forget under the same
  event id does not mark that episode, and user 1's entry stays queued under user 1.
- [ ] **AC-3**: User 1's next forget drops that entry unmarked.
- [ ] **AC-4**: Opening a schema-2 database keeps only entries with exactly one recorded principal, sets
  schema 3, and a second open changes nothing.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`

## Test Specification

`test_another_users_forget_never_reaches_an_episode_a_user_queued` (AC-2, AC-3) in
`tests/memory/dream/test_service.py`. `test_derivative_queue_is_keyed_by_the_forgetting_principal` (AC-1) and
`test_schema2_queue_keeps_only_entries_with_a_provable_principal` (AC-4) in `tests/memory/user/test_forget.py`.
That file is outside FEAT-889's test contract, so it runs as a regression check with the rest of
`packages/ai-parrot/tests/memory/`.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:88963719257b` (group `fixgroup:0cef79991bfe`) in a baseline tree at
the feature HEAD. Close with `scripts/sdd/close_task.sh TASK-5826 agent-brain verified`.

## Completion Note

_(filled on close)_
