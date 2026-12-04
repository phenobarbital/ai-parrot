# TASK-5986: Manager journal binding, request creation and recipient dispatch

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5983, TASK-5984
**Assigned-to**: unassigned

## Context

Implements spec §3 M3 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

**Ladder**: M3: manager | R7 | `human/manager.py:154`, `:380`, `:636`, `:849`; gap N3 | G1–G3, G5–G6, AC2–AC5, AC7–AC13 | Emission sites and transition coordination | 270 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5983: atomic progress/terminal journal API. TASK-5984: current_hitl_message context; immutable source fields. Exclusive: modifies loaded packages/ai-parrot/tests/human/conftest.py; do not run concurrent tests while its fixture definitions change.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | Preserve all existing constructor positional parameters; add keyword-only event_journal=None (automatic journal, never opt-out) |
| `packages/ai-parrot/tests/human/conftest.py` | MODIFY | Keep TASK-5982 real-service fixtures |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | Adapt only manager/journal test setup in this task |
| `packages/ai-parrot/tests/human/test_tier_events.py` | MODIFY | Adapt only manager/journal test setup in this task |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | Adapt only manager/journal test setup in this task |
| `packages/ai-parrot/tests/human/test_advance_chain_failure.py` | MODIFY | Adapt only manager/journal test setup in this task |
| `packages/ai-parrot/tests/human/test_user_notifications.py` | MODIFY | Adapt only manager/journal test setup in this task |
| `packages/ai-parrot/tests/human/test_web_hitl_integration.py` | MODIFY | Adapt only manager/journal test setup in this task |
| `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` | CREATE | Implement each named scenario; assert events/state/side effects, not merely mocked call counts |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult
from parrot.human.journal import HitlEventJournal, HitlAuditUnavailable, HitlTransitionConflict  # TASK-5982/5983
from parrot.human.events import HitlLifecycleEvent  # TASK-5981
from parrot.human.ingress import current_hitl_message  # TASK-5984
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/manager.py:80
def __init__(self, channels: Optional[Dict[str, HumanChannel]]=None, redis_url: Optional[str]=None, reject_detector: Optional[RejectIntentDetector]=None, on_event: Optional[Callable[[str, Any], Awaitable[None]]]=None) -> None:
# packages/ai-parrot/src/parrot/human/manager.py:636
async def _dispatch_to_channel(self, interaction: HumanInteraction, channel: str) -> None:
# packages/ai-parrot/src/parrot/human/manager.py:687
async def register_and_send(self, interaction: HumanInteraction, channel: str='telegram') -> asyncio.Future:
# packages/ai-parrot/src/parrot/human/manager.py:525
async def request_human_input(self, interaction: HumanInteraction, channel: str='telegram') -> InteractionResult:
# packages/ai-parrot/src/parrot/human/manager.py:716
async def request_human_input_async(self, interaction: HumanInteraction, channel: str='telegram', schedule_timeout: bool=True) -> str:
# packages/ai-parrot/src/parrot/human/manager.py:1806
async def _trigger_rehydration(self, interaction: HumanInteraction, result: InteractionResult) -> None:
# packages/ai-parrot/tests/human/conftest.py:95
class InMemoryRedis():
# packages/ai-parrot/tests/test_human_manager.py:40
def mock_redis():
# packages/ai-parrot/tests/human/test_tier_events.py:64
def mgr_with_events(on_event_fn):
# packages/ai-parrot/tests/human/test_tier_callbacks.py:62
async def _drain() -> None:
# packages/ai-parrot/tests/human/test_advance_chain_failure.py:34
def _make_manager_with_redis(interaction: HumanInteraction) -> HumanInteractionManager:
# packages/ai-parrot/tests/human/test_user_notifications.py:55
def _mock_redis():
# packages/ai-parrot/tests/human/test_web_hitl_integration.py:138
async def real_manager(fake_socket_manager, fake_redis):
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
      "path": "packages/ai-parrot/tests/human/conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/test_human_manager.py",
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
      "path": "packages/ai-parrot/tests/human/test_web_hitl_integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_integration.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.__init__",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._dispatch_to_channel",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.register_and_send",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.request_human_input",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.request_human_input_async",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._trigger_rehydration",
    "sym:packages/ai-parrot/tests/human/conftest.py#InMemoryRedis",
    "sym:packages/ai-parrot/tests/test_human_manager.py#mock_redis",
    "sym:packages/ai-parrot/tests/human/test_tier_events.py#mgr_with_events",
    "sym:packages/ai-parrot/tests/human/test_tier_callbacks.py#_drain",
    "sym:packages/ai-parrot/tests/human/test_advance_chain_failure.py#_make_manager_with_redis",
    "sym:packages/ai-parrot/tests/human/test_user_notifications.py#_mock_redis",
    "sym:packages/ai-parrot/tests/human/test_web_hitl_integration.py#real_manager"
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

1. Adapt legacy test setup explicitly — why: mocked Redis cannot execute the real Lua transaction.
2. Wire journal/context and unify entry dispatch — why: suspend currently bypasses common send and hybrid registers futures too late.
3. Test real pre-send append ordering and failure — why: a recorded send attempt must precede the external effect.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)

Preserve all existing constructor positional parameters; add keyword-only event_journal=None (automatic journal, never opt-out). Validate injected Redis/database identity. Commit initial requested before policy selection, including no-applicable-tier. Fill only missing trusted correlation fields, reject conflicts. All entry points use common dispatch; register future before inline callback. Snapshot tier/channel/recipient, commit delivery map + dispatch.before before send; record sent/failed after call even if state advanced; never resend solely after a status CAS conflict.

Anchor: `class HumanInteractionManager:` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/manager.py:58`. Apply within this existing definition/module; do not replace the entire file.

```python
# Extend existing __init__ signature with *, event_journal: HitlEventJournal | None = None.
async def get_event_journal(self) -> HitlEventJournal:
    """Return/create journal over this manager's Redis; reject incompatible injection."""
    # FILL IN: lazy setup with existing async lock and no SQL work.
    raise NotImplementedError

# FILL IN: instrument request_human_input, register_and_send,
# request_human_input_async and _dispatch_to_channel with atomic journal calls.
# Use model_copy(deep=True) before mutation and per-recipient delivery snapshots.
# Keep direct requests source_message_id=None when no ingress context exists.
# Store added correlation keys in callback metadata and _trigger_rehydration payload.
# Keep legacy callbacks and their original payloads separate from durable events.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/human/conftest.py` (MODIFY)

Keep TASK-5982 real-service fixtures. Add a private deterministic journal test double for unrelated manager unit tests and inject it only in their fixtures; preserve InMemoryRedis behavior. Mocked persistence must understand revision comparisons and assigned sequence so tests cannot accidentally approve impossible progress.

Anchor: `class InMemoryRedis:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/conftest.py:95`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: extend existing local test setup at InMemoryRedis and dependent fixtures.
# The recording journal shares this fake's state; no production audit bypass.
# Preserve hitl_redis and hitl_postgres_dsn fixtures from TASK-5982.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/test_human_manager.py` (MODIFY)

Adapt only manager/journal test setup in this task. Inject a deterministic recording journal using the same fake Redis; retain meaningful legacy assertions and fail-closed behavior. Use real journal fixtures for atomicity tests, never this double. Arrange mocks to accept the forthcoming keyword-only interaction/events terminal contract without suppressing winner/loser assertions.

Anchor: `def mock_redis():` — occurrences: **1**, verified at `packages/ai-parrot/tests/test_human_manager.py:40`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: keep the existing test cases and fixtures; add explicit journal injection.
# Return assigned event sequences and implement state/revision updates in the double.
# Never monkeypatch all production managers to opt out of journaling.
# Existing callback payload assertions remain unchanged.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/human/test_tier_events.py` (MODIFY)

Adapt only manager/journal test setup in this task. Inject a deterministic recording journal using the same fake Redis; retain meaningful legacy assertions and fail-closed behavior. Use real journal fixtures for atomicity tests, never this double. Arrange mocks to accept the forthcoming keyword-only interaction/events terminal contract without suppressing winner/loser assertions.

Anchor: `def mgr_with_events(on_event_fn):` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_tier_events.py:64`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: keep the existing test cases and fixtures; add explicit journal injection.
# Return assigned event sequences and implement state/revision updates in the double.
# Never monkeypatch all production managers to opt out of journaling.
# Existing callback payload assertions remain unchanged.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/human/test_tier_callbacks.py` (MODIFY)

Adapt only manager/journal test setup in this task. Inject a deterministic recording journal using the same fake Redis; retain meaningful legacy assertions and fail-closed behavior. Use real journal fixtures for atomicity tests, never this double. Arrange mocks to accept the forthcoming keyword-only interaction/events terminal contract without suppressing winner/loser assertions.

Anchor: `async def _drain() -> None:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_tier_callbacks.py:62`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: keep the existing test cases and fixtures; add explicit journal injection.
# Return assigned event sequences and implement state/revision updates in the double.
# Never monkeypatch all production managers to opt out of journaling.
# Existing callback payload assertions remain unchanged.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/human/test_advance_chain_failure.py` (MODIFY)

Adapt only manager/journal test setup in this task. Inject a deterministic recording journal using the same fake Redis; retain meaningful legacy assertions and fail-closed behavior. Use real journal fixtures for atomicity tests, never this double. Arrange mocks to accept the forthcoming keyword-only interaction/events terminal contract without suppressing winner/loser assertions.

Anchor: `def _make_manager_with_redis(interaction: HumanInteraction) -> HumanInteractionManager:` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_advance_chain_failure.py:34`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: keep the existing test cases and fixtures; add explicit journal injection.
# Return assigned event sequences and implement state/revision updates in the double.
# Never monkeypatch all production managers to opt out of journaling.
# Existing callback payload assertions remain unchanged.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/human/test_user_notifications.py` (MODIFY)

Adapt only manager/journal test setup in this task. Inject a deterministic recording journal using the same fake Redis; retain meaningful legacy assertions and fail-closed behavior. Use real journal fixtures for atomicity tests, never this double. Arrange mocks to accept the forthcoming keyword-only interaction/events terminal contract without suppressing winner/loser assertions.

Anchor: `def _mock_redis():` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_user_notifications.py:55`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: keep the existing test cases and fixtures; add explicit journal injection.
# Return assigned event sequences and implement state/revision updates in the double.
# Never monkeypatch all production managers to opt out of journaling.
# Existing callback payload assertions remain unchanged.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/human/test_web_hitl_integration.py` (MODIFY)

Adapt only manager/journal test setup in this task. Inject a deterministic recording journal using the same fake Redis; retain meaningful legacy assertions and fail-closed behavior. Use real journal fixtures for atomicity tests, never this double. Arrange mocks to accept the forthcoming keyword-only interaction/events terminal contract without suppressing winner/loser assertions.

Anchor: `async def real_manager(fake_socket_manager, fake_redis):` — occurrences: **1**, verified at `packages/ai-parrot/tests/human/test_web_hitl_integration.py:138`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: keep the existing test cases and fixtures; add explicit journal injection.
# Return assigned event sequences and implement state/revision updates in the double.
# Never monkeypatch all production managers to opt out of journaling.
# Existing callback payload assertions remain unchanged.
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` (CREATE)

Implement each named scenario; assert events/state/side effects, not merely mocked call counts. No external LLM calls.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestRequestDispatch:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_all_entry_modes(self, hitl_redis) -> None:
        """Verify all entry modes."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_inline_response_registration(self, hitl_redis) -> None:
        """Verify inline response registration."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_delivery_outcomes(self, hitl_redis) -> None:
        """Verify delivery outcomes."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_journal_failure_stops_send(self, hitl_redis) -> None:
        """Verify journal failure stops send."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Bind the manager journal lazily to its existing Redis and instrument request creation and per-recipient dispatch across BLOCK/SUSPEND/HOT_THEN_SUSPEND. Adapt scoped legacy fixtures so incremental manager changes remain testable.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/manager.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/conftest.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/test_human_manager.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_tier_events.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_tier_callbacks.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_advance_chain_failure.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_user_notifications.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_web_hitl_integration.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC7/AC16: each entry point durably commits requested before resolution/dispatch; direct manager use invents no original message; trusted context copied or conflict raised.
- [ ] AC5/AC12: recipient-specific delivery IDs and snapshots survive inline replies and tier changes; channel True means acceptance, False/exception/missing channel records failed.
- [ ] AC7: failed pre-send commit causes zero physical sends; failed post-send status CAS never repeats the send and never overwrites terminal state.
- [ ] AC11/AC15: legacy callbacks remain best effort with identical payloads; fixture doubles are scoped, real-service tests remain mandatory.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_integration.py::TestRequestDispatch -q`
- `pytest packages/ai-parrot/tests/test_human_manager.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`
- `pytest packages/ai-parrot/tests/human/test_advance_chain_failure.py -q`
- `pytest packages/ai-parrot/tests/human/test_user_notifications.py -q`
- `pytest packages/ai-parrot/tests/human/test_web_hitl_integration.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5986 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5986
- Feature: hitl-audit
- Implementation SHA: 578962c5aa89f55fcbb7ffc4951ee69981663d16
- Closed at (UTC): 2026-12-04T01:47:35+00:00
- Fix commits: 9b2eae26817a00b5e66c3b59885a7d12ed8f169c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| deviation | Delivery merged by hand after a task-tier red caused by one leftover event key in loopback Redis database 15 (not deleted). The fixture now skips occupied databases and repeats cleanup (578962c5a). manager.py was black-formatted in the review fix. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (2 on gpt-5.6-terra) · Duration: 2446.001s · Tokens: n/a |
| validation | Merge tier: 99 selected ai-parrot tests pass on real Redis and PostgreSQL, other targets cached green. Overall RED (exit 2) only for the pre-existing fakeredis import error in test_hitl_web_suspend_resume.py (issue:8f7e3a3249d0), which was NOT run. |
