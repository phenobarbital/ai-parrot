# TASK-5982: Idempotent Redis journal append and isolated service fixtures

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5981
**Assigned-to**: unassigned

## Context

Implements spec §3 M2, M3 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Implement durable append, error types and canonical event identity. Add isolated real Redis/PostgreSQL test fixtures in the declared conftest. Progress/terminal methods are added by the next task; do not ship placeholder methods for them.

**Ladder**: M2: journal | R7 | `human/manager.py:290`, `storage/turn_bus.py:24`; gap N2 | G5–G6, AC7–AC9 | Atomic event/state adapter | 240 LOC (whole module estimate; this task owns only its slice).

**Ladder**: M3: manager | R7 | `human/manager.py:154`, `:380`, `:636`, `:849`; gap N3 | G1–G3, G5–G6, AC2–AC5, AC7–AC13 | Emission sites and transition coordination | 270 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5981: HitlLifecycleEvent and correlation fields. Exclusive: modifies loaded packages/ai-parrot/tests/human/conftest.py; do not run concurrent tests while its fixture definitions change.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/journal.py` | CREATE | Use fixed key layout and DefaultCodec wire format from spec §2 |
| `packages/ai-parrot/tests/human/conftest.py` | MODIFY | Preserve InMemoryRedis |
| `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` | CREATE | Implement each named scenario; assert events/state/side effects, not merely mocked call counts |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import DefaultCodec
from redis.asyncio import Redis
from pathlib import Path
from collections.abc import AsyncIterator
import pytest
import pytest_asyncio
import asyncpg
from parrot.human.events import HitlLifecycleEvent  # supplied by TASK-5981
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/manager.py:290
async def _get_redis(self):
# packages/ai-parrot/tests/human/conftest.py:95
class InMemoryRedis():
```

### Does NOT Exist

- No existing `HitlLifecycleEvent`, durable HITL journal, PostgreSQL HITL projection or original-message scope exists on the authoring base; only prior tasks supply those new symbols.
- `RedisStreamsBackend.stop_consumer` does not exist in installed 0.4.1; use its verified `close()` lifecycle. `BusCore` publish/dispatch success is not a durable HITL commit/SQL ACK.
- No automatic journal retention, audit dashboard, implicit timeout scheduler or actor trusted from LLM/card/body data is part of this feature.

### Transport/storage evidence

`DefaultCodec.encode(self, envelope: EventEnvelope) -> dict[str, Any]` is the stream wire contract. Installed `RedisStreamsBackend` accepts `client`, `streams`, `stream_key_fn`, `group`, `dedup_prefix`, `retention`, `max_deliveries`; `start_consumer(self, on_envelope) -> None` and `close(self) -> None` are async. Use explicit stream list, `group="hitl-audit"`, group-specific dedup, `retention=None`, `max_deliveries=None`; never publish via its default MAXLEN path. Verified locally against navigator-eventbus 0.4.1; recheck on version drift. Existing manager keys are `hitl:interaction:<id>`, `hitl:responses:<id>`, `hitl:result:<id>`; terminal EX is 86400.

Journal namespace: `hitl:audit:sequence:<aggregate>` (`i:<interaction_id>` or `c:<correlation_id>`), `hitl:audit:event:<event_id>`, `hitl:audit:delivery:<delivery_id>`, stream `parrot:hitl:events`. No automatic TTL/trimming of audit keys. See spec §2 for the complete table DDL, envelope and immutable-ID contract.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/human/journal.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/human/conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_journal.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._get_redis",
    "sym:packages/ai-parrot/tests/human/conftest.py#InMemoryRedis"
  ]
}
```

## Implementation Notes

Async I/O only; Pydantic v2, explicit types and Google-style docstrings. Preserve authenticated identities and existing API signatures unless this task explicitly extends them. No broad refactors. Runtime files must contain no planning stubs.

Activate the shared environment; in the feature worktree use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`. Do not run uv sync in a worktree. Save validation evidence under `artifacts/logs/FEAT-951/`.

Service fixtures are function-scoped and isolated. `hitl_redis` owns a local redis-server Unix socket/process; `hitl_postgres_dsn` owns a UUID-named database on the explicit `HITL_TEST_POSTGRES_ADMIN_DSN` test server. Missing services fail requesting durability tests with diagnostics; a skip is not passing evidence. Amendment (operator, 2026-12-04): Redis and PostgreSQL already run on localhost. Without a `redis-server` binary `hitl_redis` uses loopback database 15 (`HITL_TEST_REDIS_URL` overrides), refusing pre-existing HITL keys; without the DSN variable `hitl_postgres_dsn` uses the loopback `DBUSER`/`DBPWD` credentials. Later tasks must keep every test Redis key under `hitl:*` or `parrot:hitl:*`. No network LLM/provider calls are required.

## Implementation Blueprint

Planning scaffolds only: complete every FILL IN before implementation completion; do not commit runtime stubs. Extend imports from Verified Imports as needed. For MODIFY, preserve code outside the described anchored region.

### Steps (in order)

1. Add service fixtures and exercise one real XADD/codec round trip — why: mocks cannot prove Redis script semantics.
2. Implement canonical identity, preflight and append as one bounded script — why: a Lua runtime error does not roll back prior writes.

### `packages/ai-parrot/src/parrot/human/journal.py` (CREATE)

Use fixed key layout and DefaultCodec wire format from spec §2. Validate every event and key type before writes; reuse one bounded Lua preparation/append path so the next task can compose atomic batches.

```python
"""Durable HITL evidence over the manager-owned Redis database."""
from __future__ import annotations

from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import DefaultCodec
from redis.asyncio import Redis

from .events import HitlLifecycleEvent


class HitlAuditUnavailable(RuntimeError):
    """A durable journal operation failed; stop the affected step."""


class HitlTransitionConflict(RuntimeError):
    """A loaded interaction snapshot no longer owns the transition."""


class HitlEventJournal:
    """Use an externally owned Redis client and a dedicated untrimmed stream."""

    redis: Redis
    stream: str

    def __init__(self, redis: Redis, *, stream: str = "parrot:hitl:events") -> None:
        """Bind existing resources without opening another connection."""
        self.redis = redis
        self.stream = stream

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Append one immutable logical event and return its assigned sequence."""
        # FILL IN: pre-encode envelope; bounded Lua checks types/digest before writes.
        # FILL IN: preserve ID/sequence on retry; no MAXLEN or journal expiry.
        raise NotImplementedError
```

**Why this shape**: Implement durable append, error types and canonical event identity. Add isolated real Redis/PostgreSQL test fixtures in the declared conftest. Progress/terminal methods are added by the next task; do not ship placeholder methods for them.

### `packages/ai-parrot/tests/human/conftest.py` (MODIFY)

Preserve InMemoryRedis. Add opt-in function-scoped service fixtures: hitl_redis(tmp_path) starts redis-server on a private Unix socket, TCP disabled, persistence disabled, owns process shutdown; hitl_postgres_dsn reads HITL_TEST_POSTGRES_ADMIN_DSN pointing to a dedicated test server, creates a UUID-named database and drops only that database in finally. Missing executable/DSN fails only the requesting durability test with an actionable message, never skips it. No shared Redis flush or production database operations.

Anchor: `class InMemoryRedis:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/conftest.py:95`. Apply within this existing definition/module; do not replace the entire file.

```python
# Add local test fixtures; retain existing fixtures and InMemoryRedis.
@pytest_asyncio.fixture
async def hitl_redis(tmp_path: Path) -> AsyncIterator[Redis]:
    """Own one isolated redis-server process and client per test."""
    # FILL IN: asyncio subprocess, bounded ready polling, yield client, close/terminate.
    raise NotImplementedError

@pytest_asyncio.fixture
async def hitl_postgres_dsn() -> AsyncIterator[str]:
    """Own a disposable UUID-named database on the explicit test server."""
    # FILL IN: asyncpg admin connection, safe generated identifier, finally cleanup.
    raise NotImplementedError
```

**Why this shape**: Implement durable append, error types and canonical event identity. Add isolated real Redis/PostgreSQL test fixtures in the declared conftest. Progress/terminal methods are added by the next task; do not ship placeholder methods for them.

### `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` (CREATE)

Implement each named scenario; assert events/state/side effects, not merely mocked call counts. No external LLM calls.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestJournalAppend:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_event_id_retries(self, hitl_redis) -> None:
        """Verify event id retries."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_divergent_id_and_wrongtype_leave_no_writes(self, hitl_redis) -> None:
        """Verify divergent id and wrongtype leave no writes."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_group_wire_format_and_sequence(self, hitl_redis) -> None:
        """Verify group wire format and sequence."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_journal_keys_do_not_expire(self, hitl_redis) -> None:
        """Verify journal keys do not expire."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Implement durable append, error types and canonical event identity. Add isolated real Redis/PostgreSQL test fixtures in the declared conftest. Progress/terminal methods are added by the next task; do not ship placeholder methods for them.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/journal.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/conftest.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC7/AC9: real Redis proves same logical event ID is appended once, divergent payload rejected before mutation, and ambiguous retries recover the stored assigned event.
- [ ] AC1: envelope topic/event_id/timestamp/correlation/schema agree with payload; per-interaction and pre-interaction correlation counters remain separate.
- [ ] AC9: sequence, digest, delivery mapping and stream have no automatic TTL/MAXLEN; preserve decoded string/byte compatibility with the manager client.
- [ ] AC15: existing Redis/navigator-eventbus dependencies only; test fixtures create/clean only their isolated resources.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_journal.py::TestJournalAppend -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5982 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5982
- Feature: hitl-audit
- Implementation SHA: 90c52354706e22d573c8b7ba5b90a09fe3b982b9
- Closed at (UTC): 2026-12-04T00:35:28+00:00
- Fix commits: 14e33f489342c848825efb538b232800c5f09db8, 90c52354706e22d573c8b7ba5b90a09fe3b982b9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 2 |
| deviation | Operator-approved: service fixtures use the running loopback Redis (db 15) and configured loopback PostgreSQL credentials when no redis-server binary or admin DSN exists. Earlier blocker note superseded. |
| review_fix | Lossless Redis append and delivery mapping owned by dispatch events. Feedback coder-feedback:d7b12e1048c621c1ed308b06. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (2 on gpt-5.6-terra) · Duration: 1180.206s · Tokens: n/a |
| validation | Merge tier: all 82 tests of the ai-parrot group pass against loopback Redis and PostgreSQL. Overall RED (exit 2) only for the pre-existing fakeredis import error in test_hitl_web_suspend_resume.py (issue:8f7e3a3249d0), which was NOT run. |
