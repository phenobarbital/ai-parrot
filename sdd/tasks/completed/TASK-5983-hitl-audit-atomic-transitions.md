# TASK-5983: Atomic progress and terminal state plus evidence

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5982
**Assigned-to**: unassigned

## Context

Implements spec §3 M2 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Extend the journal with optimistic revision-guarded progress and SET-NX-equivalent terminal commits. Commit state, active responses, delivery mappings and their events together.

**Ladder**: M2: journal | R7 | `human/manager.py:290`, `storage/turn_bus.py:24`; gap N2 | G5–G6, AC7–AC9 | Atomic event/state adapter | 240 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5982: HitlEventJournal append internals and real-service fixtures; overlapping journal/test files. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/journal.py` | MODIFY | Dependency-created anchor class HitlEventJournal: must occur once after TASK-5982 |
| `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` | MODIFY | Append this class after TestJournalAppend (dependency-created unique anchor); keep existing tests |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult
from parrot.human.events import HitlLifecycleEvent  # TASK-5981
from parrot.human.journal import HitlEventJournal, HitlAuditUnavailable, HitlTransitionConflict  # TASK-5982
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/models.py:521
class HumanInteraction(BaseModel):
# packages/ai-parrot/src/parrot/human/models.py:682
class InteractionResult(BaseModel):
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
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_journal.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanInteraction",
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionResult"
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

1. Extend the validated script modes before integrating the manager — why: state/evidence atomicity is a prerequisite.
2. Exercise conflicts and corrupted key types against real Redis — why: Python-only validation cannot prove write atomicity.

### `packages/ai-parrot/src/parrot/human/journal.py` (MODIFY)

Dependency-created anchor class HitlEventJournal: must occur once after TASK-5982. Extend its private bounded script with progress/terminal modes; reuse append identity checks. Before every mutation precheck all key types, args, duplicates, result ownership, revision and complete batch. Validate/serialize in Python; allocate IDs before ambiguous retries.

Dependency-created anchor: `class HitlEventJournal:` — expected occurrences: **1** after TASK-5982. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
async def commit_progress(
    self, *, before: HumanInteraction | None, after: HumanInteraction,
    responses: list[HumanResponse] | None, events: list[HitlLifecycleEvent], ttl: int,
) -> None:
    """Compare revision, increment and atomically persist progress with evidence."""
    # FILL IN: absent result, before=None creation guard, immutable before snapshot.
    raise NotImplementedError

async def commit_terminal(
    self, *, interaction: HumanInteraction, result: InteractionResult,
    events: list[HitlLifecycleEvent],
) -> bool:
    """Claim result and terminal evidence once, preserving result EX 86400."""
    # FILL IN: current tier/revision, stored winner retry False, stale state conflict.
    raise NotImplementedError
```

**Why this shape**: Extend the journal with optimistic revision-guarded progress and SET-NX-equivalent terminal commits. Commit state, active responses, delivery mappings and their events together.

### `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` (MODIFY)

Append this class after TestJournalAppend (dependency-created unique anchor); keep existing tests. Exercise two concurrent clients on the same isolated Redis instance.

Dependency-created anchor: `class TestJournalAppend:` — expected occurrences: **1** after TASK-5982. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestJournalTransitions:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_atomic_progress(self, hitl_redis) -> None:
        """Verify atomic progress."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_atomic_terminal(self, hitl_redis) -> None:
        """Verify atomic terminal."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_batch_preflight_no_partial_writes(self, hitl_redis) -> None:
        """Verify batch preflight no partial writes."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_retry_and_expiry(self, hitl_redis) -> None:
        """Verify retry and expiry."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Extend the journal with optimistic revision-guarded progress and SET-NX-equivalent terminal commits. Commit state, active responses, delivery mappings and their events together.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/journal.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_journal.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC7/AC8: injected wrong types/malformed batch/divergent ID/ownership conflicts leave all state and stream keys unchanged.
- [ ] AC8: two terminal contenders produce one result and one terminal batch; duplicate terminal retry returns False, stale nonterminal revision raises HitlTransitionConflict.
- [ ] AC2/AC9: concurrent partial responses cannot overwrite votes; revision advances once per accepted progress, not on rejected writes.
- [ ] AC5/AC9: dispatch.before and delivery mapping commit together; operational TTL remains bounded while audit evidence survives expiry.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_journal.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5983 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5983
- Feature: hitl-audit
- Implementation SHA: 8b4bbd3a44f61dd2d8488db35dc19a0578d1e859
- Closed at (UTC): 2026-12-04T00:52:58+00:00
- Fix commits: 8b4bbd3a44f61dd2d8488db35dc19a0578d1e859

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 2 · Duration: 807.036s · Tokens: n/a |
| validation | Merge tier: the 16 journal/ingress tests pass on real services and other targets are cached green. Overall RED (exit 2) only for the pre-existing fakeredis import error in test_hitl_web_suspend_resume.py (issue:8f7e3a3249d0), which was NOT run. |
