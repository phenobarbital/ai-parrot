# TASK-5995: Real-service recovery, race and multi-tier audit evidence

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5990, TASK-5993, TASK-5994
**Assigned-to**: unassigned

## Context

Implements spec §3 M2, M3, M4, M5, M6 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Complete cross-component real Redis/PostgreSQL evidence in the declared integration test file. Test observable history, pending entries, dedup and winner effects through public APIs; do not alter production scope.

**Ladder**: M2: journal | R7 | `human/manager.py:290`, `storage/turn_bus.py:24`; gap N2 | G5–G6, AC7–AC9 | Atomic event/state adapter | 240 LOC (whole module estimate; this task owns only its slice).

**Ladder**: M3: manager | R7 | `human/manager.py:154`, `:380`, `:636`, `:849`; gap N3 | G1–G3, G5–G6, AC2–AC5, AC7–AC13 | Emission sites and transition coordination | 270 LOC (whole module estimate; this task owns only its slice).

**Ladder**: M4: audit subscriber | R7 | `storage/backends/postgres.py:221`, `storage/turn_bus.py:24`; gap N4 | G4–G5, AC6, AC9–AC10 | Idempotent projection and consumer lifecycle | 160 LOC (whole module estimate; this task owns only its slice).

**Ladder**: M5: provenance | R7 | `human/channels/base.py:100`, Teams `on_turn:252`; gap N5 | G2–G3, G6, AC2, AC4, AC12–AC13 | Source/delivery correlation and error propagation | 110 LOC (whole module estimate; this task owns only its slice).

**Ladder**: M6: ingress | R7 | `bots/base.py:1382`, server `handlers/agent.py:1586`; gap N6 | G1, G5–G6, AC7, AC12, AC16 | Message scope and ingress/resume hooks | 130 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5990: HTTP ingress/resume behavior and correlation. TASK-5993: all native provenance and response routing. TASK-5994: explicit agent binding and exported subscriber. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` | MODIFY | Append after TestTierLifecycle |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import HumanInteraction, HumanResponse
from parrot.human.audit import PostgresHitlAuditSubscriber  # TASK-5985
from parrot.human.journal import HitlEventJournal  # TASK-5982/5983
from parrot.human.ingress import hitl_message_scope  # TASK-5984
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/manager.py:58
class HumanInteractionManager():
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
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager"
  ]
}
```

## Implementation Notes

Async I/O only; Pydantic v2, explicit types and Google-style docstrings. Preserve authenticated identities and existing API signatures unless this task explicitly extends them. No broad refactors. Runtime files must contain no planning stubs.

Activate the shared environment; in the feature worktree use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`. Do not run uv sync in a worktree. Save validation evidence under `artifacts/logs/FEAT-951/`.

Service fixtures are function-scoped and isolated. `hitl_redis` owns a local redis-server Unix socket/process; `hitl_postgres_dsn` owns a UUID-named database on the explicit `HITL_TEST_POSTGRES_ADMIN_DSN` test server. Missing services fail requesting durability tests with diagnostics; a skip is not passing evidence. No network LLM/provider calls are required.

## Implementation Blueprint

Planning scaffolds only: complete every FILL IN before implementation completion; do not commit runtime stubs. Extend imports from Verified Imports as needed. For MODIFY, preserve code outside the described anchored region.

### Steps (in order)

1. Create deterministic barrier-controlled interruption points — why: restart evidence cannot rely on lucky timing.
2. Exercise real services and compare both journal and projection — why: fake state/ACK counters cannot establish durability.
3. Record commands, collected counts and service evidence in artifacts/logs/FEAT-951 — why: missing service evidence cannot be called a passing gate.

### `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` (MODIFY)

Append after TestTierLifecycle. Reuse TASK-5982 fixtures. Coordinate crashes/races with events/barriers and bounded waits, never timing-only sleeps. Failure injection at SQL commit/transport ACK boundaries must retain real Redis pending/group behavior and real PostgreSQL constraints.

Dependency-created anchor: `class TestRequestDispatch:` — expected occurrences: **1** after TASK-5986. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestDurableRecovery:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_audit_reclaims_after_restart(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify audit reclaims after restart."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_audit_commit_before_ack(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify audit commit before ack."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_postgres_and_redis_outages(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify postgres and redis outages."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_cross_worker_terminal_races(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify cross worker terminal races."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_consumer_groups_are_independent(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify consumer groups are independent."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_audit_survives_operational_expiry(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify audit survives operational expiry."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_dispatch_races(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify dispatch races."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_multitier_history(self, hitl_redis, hitl_postgres_dsn) -> None:
        """Verify multitier history."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Complete cross-component real Redis/PostgreSQL evidence in the declared integration test file. Test observable history, pending entries, dedup and winner effects through public APIs; do not alter production scope.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC6/AC9: pre-commit consumer crash leaves pending entry; replacement reclaims it. Post-commit/pre-ACK crash retries to exactly one unchanged row.
- [ ] AC7: real Redis unavailability stops request/response before affected effects; PostgreSQL outage leaves pending backlog while manager progresses and recovery drains it.
- [ ] AC8: parameterize response/response, response/timeout, response/cancel, response/escalation with two managers; exactly one terminal result/batch and winner effects.
- [ ] AC9/AC10: independent audit/business groups both receive each event with independent dedup; operational-key expiry preserves stream and SQL history.
- [ ] AC5: timeout before send invalidates old attempt; in-flight send outcome retains original tier and never overwrites newer/terminal state.
- [ ] AC2–AC4/AC16: original receipt -> request -> tier1 manual escalation -> tier2 answer -> final notice has correct actors, values, tiers, timestamps and causation.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_integration.py::TestDurableRecovery -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5995 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5995
- Feature: hitl-audit
- Implementation SHA: 9d2dc9a17c5fe54bf96f1893c6ddd17a934ed340
- Closed at (UTC): 2026-12-04T05:05:50+00:00
- Fix commits: b522df7f7d0b7b90ffb8470252417ac865adf91d, 9d2dc9a17c5fe54bf96f1893c6ddd17a934ed340

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 2 |
| deviation | The strengthened races exposed an intermittent defect in journal.py (TASK-5983): a losing worker raised on the shared terminal event ID. Fixed in d01d7d73a, outside this task's file list. |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 622.179s · Tokens: n/a |
| validation | Merge tier on d01d7d73a GREEN on real Redis and PostgreSQL (80 ai-parrot and 12 server tests; 9 unchanged targets cached). |
