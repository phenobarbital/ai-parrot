# TASK-5988: Tier, action, timeout and requester-notification lifecycle evidence

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5987
**Assigned-to**: unassigned

## Context

Implements spec §3 M3 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Complete lifecycle emission for tier entry/advance/timeout, skipped tiers, one-way action execution, chain exhaustion and requester notifications while preserving callback compatibility.

**Ladder**: M3: manager | R7 | `human/manager.py:154`, `:380`, `:636`, `:849`; gap N3 | G1–G3, G5–G6, AC2–AC5, AC7–AC13 | Emission sites and transition coordination | 270 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5987: actor-aware advance and terminal claims; overlapping manager/integration files. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | Instrument actual transition sites after atomic state claim, including first tier, retries, no applicable tier and action-only terminal ESCALATED hand-off |
| `packages/ai-parrot/tests/human/test_tier_events.py` | MODIFY | Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection |
| `packages/ai-parrot/tests/human/test_advance_chain_failure.py` | MODIFY | Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection |
| `packages/ai-parrot/tests/human/test_user_notifications.py` | MODIFY | Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection |
| `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` | MODIFY | Append after TestResponseDecisions; assert real journal order, actor/cause and zero side effects when a before event cannot commit. |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.events import HitlTierEvent
from parrot.human.models import HumanInteraction, InteractionResult
from parrot.human.journal import HitlAuditUnavailable, HitlTransitionConflict  # TASK-5982
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/manager.py:1234
async def _escalate_to_next_tier(self, interaction: HumanInteraction, channel: str, cause: str='timeout', _depth: int=0, source_advance_emitted: bool=False) -> None:
# packages/ai-parrot/src/parrot/human/manager.py:1576
async def _notify_originator(self, interaction: HumanInteraction, message: str) -> None:
# packages/ai-parrot/src/parrot/human/manager.py:1652
async def _finish_with_timeout(self, interaction: HumanInteraction, *, emit_exhausted: bool=False) -> None:
# packages/ai-parrot/src/parrot/human/manager.py:154
async def _emit(self, event_name: str, payload: Any, interaction: Optional[HumanInteraction]=None) -> None:
# packages/ai-parrot/tests/human/test_tier_events.py:64
def mgr_with_events(on_event_fn):
# packages/ai-parrot/tests/human/test_tier_callbacks.py:62
async def _drain() -> None:
# packages/ai-parrot/tests/human/test_advance_chain_failure.py:34
def _make_manager_with_redis(interaction: HumanInteraction) -> HumanInteractionManager:
# packages/ai-parrot/tests/human/test_user_notifications.py:55
def _mock_redis():
```

### Does NOT Exist

- No existing `HitlLifecycleEvent`, durable HITL journal, PostgreSQL HITL projection or original-message scope exists on the authoring base; only prior tasks supply those new symbols.
- `RedisStreamsBackend.stop_consumer` does not exist in installed 0.4.1; use its verified `close()` lifecycle. `BusCore` publish/dispatch success is not a durable HITL commit/SQL ACK.
- No automatic journal retention, audit dashboard, implicit timeout scheduler or actor trusted from LLM/card/body data is part of this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/human/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_tier_events.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_tier_callbacks.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_advance_chain_failure.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_user_notifications.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._escalate_to_next_tier",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._notify_originator",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._finish_with_timeout",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._emit",
    "sym:packages/ai-parrot/tests/human/test_tier_events.py#mgr_with_events",
    "sym:packages/ai-parrot/tests/human/test_tier_callbacks.py#_drain",
    "sym:packages/ai-parrot/tests/human/test_advance_chain_failure.py#_make_manager_with_redis",
    "sym:packages/ai-parrot/tests/human/test_user_notifications.py#_mock_redis"
  ]
}
```

## Implementation Notes

**Amendment (2026-12-04, after TASK-5987)**: `_escalate_to_next_tier` now commits through the journal and returns
without effects when the interaction was never stored. Four listed test files therefore fail or HANG today:
`test_advance_chain_failure.py` (3 failures; its fake escalate lacks `actor_id`/`response`),
`test_tier_callbacks.py` (hangs in `test_slow_callback_does_not_block_result`), `test_tier_events.py` (hangs in
`test_emits_tier_entered_on_escalation`) and `test_user_notifications.py` (3 failures). Persist the interaction in
those tests' fake Redis/journal before escalating, never await an unbounded event (use `asyncio.wait_for`), and run
each file with a shell `timeout`. Keep their legacy assertions.

Async I/O only; Pydantic v2, explicit types and Google-style docstrings. Preserve authenticated identities and existing API signatures unless this task explicitly extends them. No broad refactors. Runtime files must contain no planning stubs.

Activate the shared environment; in the feature worktree use `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`. Do not run uv sync in a worktree. Save validation evidence under `artifacts/logs/FEAT-951/`.

Service fixtures are function-scoped and isolated. `hitl_redis` owns a local redis-server Unix socket/process; `hitl_postgres_dsn` owns a UUID-named database on the explicit `HITL_TEST_POSTGRES_ADMIN_DSN` test server. Missing services fail requesting durability tests with diagnostics; a skip is not passing evidence. No network LLM/provider calls are required.

## Implementation Blueprint

Planning scaffolds only: complete every FILL IN before implementation completion; do not commit runtime stubs. Extend imports from Verified Imports as needed. For MODIFY, preserve code outside the described anchored region.

### Steps (in order)

1. Map each remaining lifecycle branch to the closed catalogue — why: tier callbacks omit pre-send and per-person evidence.
2. Separate audit failures from external action outcomes — why: a failed append cannot authorize another side effect.
3. Retain exact legacy tests while adding durable assertions — why: callback consumers remain supported.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)

Instrument actual transition sites after atomic state claim, including first tier, retries, no applicable tier and action-only terminal ESCALATED hand-off. Record action_before before NOTIFY/TICKET side effects; error=True is failure before advance. Notification before/sent/failed uses distinct purpose and acceptance semantics. Audit exceptions must escape broad action/channel handlers without triggering ordinary failure escalation. Never invent timeout from TTL-only expiry.

Anchor: `class HumanInteractionManager:` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/manager.py:58`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: retain signatures of _escalate_to_next_tier, _notify_originator,
# _finish_with_timeout, _handle_timeout and no-applicable-tier helpers.
# All progress changes use immutable before snapshots + commit_progress.
# Actual destination tier is committed with tier.advanced/tier.entered as appropriate.
# Capture skipped-tier evidence without fictitious entered events.
# action_before / notification.before must be awaited before external calls.
# Durable events are independent of _emit; never append from legacy callbacks.
# Preserve source actor and causation across every recursive/automatic branch.
```

**Why this shape**: Complete lifecycle emission for tier entry/advance/timeout, skipped tiers, one-way action execution, chain exhaustion and requester notifications while preserving callback compatibility.

### `packages/ai-parrot/tests/human/test_tier_events.py` (MODIFY)

Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection. Update private helper mocks only as required by the evidence signature; retain callback exception isolation checks.

Anchor: `def mgr_with_events(on_event_fn):` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_tier_events.py:64`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: compare durable event order with legacy callback behavior; do not conflate their payload types.
```

**Why this shape**: Complete lifecycle emission for tier entry/advance/timeout, skipped tiers, one-way action execution, chain exhaustion and requester notifications while preserving callback compatibility.

### `packages/ai-parrot/tests/human/test_tier_callbacks.py` (MODIFY)

Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection. Update private helper mocks only as required by the evidence signature; retain callback exception isolation checks.

Anchor: `async def _drain() -> None:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_tier_callbacks.py:62`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: compare durable event order with legacy callback behavior; do not conflate their payload types.
```

**Why this shape**: Complete lifecycle emission for tier entry/advance/timeout, skipped tiers, one-way action execution, chain exhaustion and requester notifications while preserving callback compatibility.

### `packages/ai-parrot/tests/human/test_advance_chain_failure.py` (MODIFY)

Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection. Update private helper mocks only as required by the evidence signature; retain callback exception isolation checks.

Anchor: `def _make_manager_with_redis(interaction: HumanInteraction) -> HumanInteractionManager:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_advance_chain_failure.py:34`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: compare durable event order with legacy callback behavior; do not conflate their payload types.
```

**Why this shape**: Complete lifecycle emission for tier entry/advance/timeout, skipped tiers, one-way action execution, chain exhaustion and requester notifications while preserving callback compatibility.

### `packages/ai-parrot/tests/human/test_user_notifications.py` (MODIFY)

Preserve legacy callback payload assertions and add matching durable lifecycle assertions using explicit journal injection. Update private helper mocks only as required by the evidence signature; retain callback exception isolation checks.

Anchor: `def _mock_redis():` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_user_notifications.py:55`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: compare durable event order with legacy callback behavior; do not conflate their payload types.
```

**Why this shape**: Complete lifecycle emission for tier entry/advance/timeout, skipped tiers, one-way action execution, chain exhaustion and requester notifications while preserving callback compatibility.

### `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` (MODIFY)

Append after TestResponseDecisions; assert real journal order, actor/cause and zero side effects when a before event cannot commit.

Dependency-created anchor: `class TestRequestDispatch:` — expected occurrences: **1** after TASK-5986. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestTierLifecycle:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_terminal_paths(self, hitl_redis) -> None:
        """Verify terminal paths."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_action_failure_and_chain_exhaustion(self, hitl_redis) -> None:
        """Verify action failure and chain exhaustion."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_notifications_and_skipped_tiers(self, hitl_redis) -> None:
        """Verify notifications and skipped tiers."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_audit_errors_do_not_become_action_failures(self, hitl_redis) -> None:
        """Verify audit errors do not become action failures."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Complete lifecycle emission for tier entry/advance/timeout, skipped tiers, one-way action execution, chain exhaustion and requester notifications while preserving callback compatibility.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/manager.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_tier_events.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_tier_callbacks.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_advance_chain_failure.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_user_notifications.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC4/AC12: actual tier transitions include cause/from/to/actor, skipped tiers explicit, chain exhausted emits without a fabricated entered tier.
- [ ] AC5/AC7: each action and notice has a durable before event and known outcome; audit failure stops work rather than masquerading as action failure.
- [ ] AC8: cancellation, defaults, timeout, legacy escalation and action-only terminal paths retain atomic result/evidence ownership.
- [ ] AC11: callbacks are still best effort with tier-to-policy fallback; no callback failure disables mandatory audit publication.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_integration.py::TestTierLifecycle -q`
- `pytest packages/ai-parrot/tests/human/test_tier_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`
- `pytest packages/ai-parrot/tests/human/test_advance_chain_failure.py -q`
- `pytest packages/ai-parrot/tests/human/test_user_notifications.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5988 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5988
- Feature: hitl-audit
- Implementation SHA: 46301b9e3df8d9748a0562c686dfaacfd3f3a7db
- Closed at (UTC): 2026-12-04T03:35:49+00:00
- Fix commits: 46301b9e3df8d9748a0562c686dfaacfd3f3a7db

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (2 on gpt-5.6-terra) · Duration: 1865.194s · Tokens: n/a |
| validation | Merge tier on 46301b9e3: selected ai-parrot tests pass (132, other targets cached green); the first run on the delivery passed 138, which also verifies TASK-5987 and TASK-5989. Overall RED (exit 2) only for the pre-existing fakeredis import error in test_hitl_web_suspend_resume.py (issue:8f7e3a3249d0), which was NOT run. |
