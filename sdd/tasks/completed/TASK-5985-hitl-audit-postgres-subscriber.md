# TASK-5985: PostgreSQL audit projection and direct Redis consumer lifecycle

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5981, TASK-5982
**Assigned-to**: unassigned

## Context

Implements spec §3 M4 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Create the independent audit projection and transport callback. Reuse RedisStreamsBackend directly to prevent BusCore exception isolation from acknowledging failed SQL writes.

**Ladder**: M4: audit subscriber | R7 | `storage/backends/postgres.py:221`, `storage/turn_bus.py:24`; gap N4 | G4–G5, AC6, AC9–AC10 | Idempotent projection and consumer lifecycle | 160 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5981: HitlLifecycleEvent validation. TASK-5982: real Redis/PostgreSQL fixtures and journal envelopes. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/audit.py` | CREATE | Implement the exact table/columns/indexes from §2 |
| `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` | CREATE | Implement each named scenario; assert events/state/side effects, not merely mocked call counts |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend
from redis.asyncio import Redis
import asyncpg  # lazy runtime import; existing dependency
from parrot.human.events import HitlLifecycleEvent  # TASK-5981
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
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
      "path": "packages/ai-parrot/src/parrot/human/audit.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Async I/O only; Pydantic v2, explicit types and Google-style docstrings. Preserve authenticated identities and existing API signatures unless this task explicitly extends them. No broad refactors. Runtime files must contain no planning stubs.

Activate the shared environment; in the feature worktree use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`. Do not run uv sync in a worktree. Save validation evidence under `artifacts/logs/FEAT-951/`.

Service fixtures are function-scoped and isolated. `hitl_redis` owns a local redis-server Unix socket/process; `hitl_postgres_dsn` owns a UUID-named database on the explicit `HITL_TEST_POSTGRES_ADMIN_DSN` test server. Missing services fail requesting durability tests with diagnostics; a skip is not passing evidence. No network LLM/provider calls are required.

## Implementation Blueprint

Planning scaffolds only: complete every FILL IN before implementation completion; do not commit runtime stubs. Extend imports from Verified Imports as needed. For MODIFY, preserve code outside the described anchored region.

### Steps (in order)

1. Implement transaction and equality semantics first — why: successful callback return is the transport ACK boundary.
2. Wire direct backend consumption and lifecycle tests — why: BusCore swallows subscriber/DLQ exceptions.

### `packages/ai-parrot/src/parrot/human/audit.py` (CREATE)

Implement the exact table/columns/indexes from §2. ON CONFLICT alone is insufficient: compare immutable payload equality and reject divergent IDs. Serialize initialization and make DDL replica-safe. Pending entries and unknown schemas must not be ACKed. start succeeds with PostgreSQL offline; initialize retries on delivery.

```python
"""Idempotent PostgreSQL subscriber for the durable HITL stream."""
from __future__ import annotations

from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend
from redis.asyncio import Redis
from .events import HitlLifecycleEvent


class PostgresHitlAuditSubscriber:
    """Commit audit rows before returning to the Redis transport callback."""

    def __init__(self, dsn: str) -> None:
        """Retain deployment DSN privately; do not connect or log it."""
        # FILL IN: pool/backend ownership and serialized initialization state.

    async def initialize(self) -> None:
        """Open bounded asyncpg pool and additive replica-safe schema."""
        # FILL IN: lazy asyncpg import, bounded pool, table/index DDL from spec §2.
        raise NotImplementedError

    async def start(self, redis: Redis, *, stream: str = "parrot:hitl:events") -> None:
        """Start direct audit-group consumer without requiring SQL availability."""
        # FILL IN: explicit stream, group-scoped dedup, no retention/drop limit.
        # FILL IN: backend.start_consumer(self), never BusCore dispatch/publish.
        raise NotImplementedError

    async def __call__(self, envelope: EventEnvelope) -> None:
        """Validate, insert/equality-check and commit before callback success."""
        # FILL IN: lazy initialize; database/schema/identity errors propagate.
        raise NotImplementedError

    async def history(
        self, *, interaction_id: str, after_sequence: int = 0, limit: int = 100,
    ) -> list[HitlLifecycleEvent]:
        """Read ascending sequences with a validated 1..1000 limit."""
        # FILL IN: parameterized query; no unauthenticated HTTP endpoint.
        raise NotImplementedError

    async def close(self) -> None:
        """Stop owned backend before pool; preserve externally supplied Redis."""
        # FILL IN: verified backend close lifecycle, partial-start cleanup.
        raise NotImplementedError
```

**Why this shape**: Create the independent audit projection and transport callback. Reuse RedisStreamsBackend directly to prevent BusCore exception isolation from acknowledging failed SQL writes.

### `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` (CREATE)

Implement each named scenario; assert events/state/side effects, not merely mocked call counts. No external LLM calls.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestAuditSubscriber:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_audit_projection_and_bounded_history(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify audit projection and bounded history."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_envelope_mismatch_and_divergent_duplicate(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify envelope mismatch and divergent duplicate."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_audit_failure_propagates(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify audit failure propagates."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_start_without_postgres_and_resource_ownership(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify start without postgres and resource ownership."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Create the independent audit projection and transport callback. Reuse RedisStreamsBackend directly to prevent BusCore exception isolation from acknowledging failed SQL writes.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/audit.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC6/AC9: real PostgreSQL unique constraint yields exactly one unchanged row for equal retry; divergent payload raises and no ACK occurs before transaction commit.
- [ ] AC6: database initialization/insert failure propagates from callback, initialization retries, healthy producer remains independent.
- [ ] AC10: group hitl-audit, explicit streams, group-specific dedup prefix, retention=None and max_deliveries=None; never publish with backend default trimming.
- [ ] AC9/AC15: bounded parameterized history, additive replica-safe DDL, close stops owned consumer/pool only; partial setup does not leak resources.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5985 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5985
- Feature: hitl-audit
- Implementation SHA: 7d73e6a5526fbf812d7ac23e0256173582e74bf5
- Closed at (UTC): 2026-12-04T00:55:30+00:00
- Fix commits: 7d73e6a5526fbf812d7ac23e0256173582e74bf5

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 (rejected, fidelity violation) + orchestrator reimplementation · Duration: 415.754s · Tokens: in 2973869 / out 15493 |
| validation | Merge tier: the 4 subscriber tests pass on real PostgreSQL and Redis; other targets cached green. Overall RED (exit 2) only for the pre-existing fakeredis import error in test_hitl_web_suspend_resume.py (issue:8f7e3a3249d0), which was NOT run. |
