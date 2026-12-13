# TASK-5981: Versioned lifecycle events and additive correlation models

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implements spec §3 M1 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Define the closed 25-topic catalogue and immutable version-1 records. Add backward-compatible correlation, delivery and revision fields without changing HitlTierEvent or legacy callbacks.

**Ladder**: M1: models | R7 | `human/events.py:157`, `human/models.py:521`; gap N1 (§6 query) | G1–G3, AC1–AC4 | Event schema and correlation fields | 130 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: No dependencies: extends the existing event/model contract and creates its focused tests. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | Append the new event contract next to HitlTierEvent, preserving all existing classes |
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | Add the fields to the existing model bodies, not replacement classes |
| `packages/ai-parrot/tests/human/test_hitl_audit_events.py` | CREATE | Implement each named scenario; assert events/state/side effects, not merely mocked call counts |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from parrot.human.events import HitlTierEvent
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/events.py:157
class HitlTierEvent(BaseModel):
# packages/ai-parrot/src/parrot/human/models.py:521
class HumanInteraction(BaseModel):
# packages/ai-parrot/src/parrot/human/models.py:632
class HumanResponse(BaseModel):
# packages/ai-parrot/src/parrot/human/models.py:682
class InteractionResult(BaseModel):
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
      "path": "packages/ai-parrot/src/parrot/human/events.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/human/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_events.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierEvent",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanInteraction",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanResponse",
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

1. Extend event/model definitions before tests — why: subsequent tasks consume these exact fields.
2. Implement strict validators and serialization tests — why: invalid evidence must fail before any Redis write.

### `packages/ai-parrot/src/parrot/human/events.py` (MODIFY)

Append the new event contract next to HitlTierEvent, preserving all existing classes. Deep-copy JSON evidence at serialization boundaries so caller mutations cannot change already committed content.

Anchor: `class HitlTierEvent(BaseModel):` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/events.py:157`. Apply within this existing definition/module; do not replace the entire file.

```python
HitlEventName = Literal[
    "hitl.message.received",
    "hitl.interaction.requested",
    "hitl.tier.entered",
    "hitl.dispatch.before",
    "hitl.dispatch.sent",
    "hitl.dispatch.failed",
    "hitl.response.received",
    "hitl.response.ignored",
    "hitl.response.approved",
    "hitl.response.rejected",
    "hitl.response.escalated",
    "hitl.tier.advanced",
    "hitl.tier.timed_out",
    "hitl.tier.action_before",
    "hitl.tier.action_executed",
    "hitl.tier.action_failed",
    "hitl.chain.exhausted",
    "hitl.interaction.approved",
    "hitl.interaction.rejected",
    "hitl.interaction.completed",
    "hitl.interaction.cancelled",
    "hitl.interaction.timed_out",
    "hitl.notification.before",
    "hitl.notification.sent",
    "hitl.notification.failed",
]
# JsonValue, Field and BaseModel are from pydantic; datetime from datetime.
class HitlLifecycleEvent(BaseModel):
    """Immutable version-1 lifecycle evidence; validate UTC, JSON values and topic-specific fields.

    Never serialize credentials or unfiltered channel metadata. Event names are the closed
    catalogue in §2, including each of the three notification topics separately.
    """
    model_config = ConfigDict(frozen=True)

    event_id: str
    event_name: HitlEventName
    schema_version: Literal[1] = 1
    occurred_at: datetime
    captured_at: datetime | None = None
    correlation_id: str
    interaction_id: str | None = None
    sequence: int = 0
    source_message_id: str | None = None
    causation_id: str | None = None
    policy_id: str | None = None
    tier_level: int | None = None
    tier_name: str | None = None
    actor_kind: Literal["human", "system", "agent", "unknown"]
    actor_id: str | None = None
    originator: str | None = None
    source_agent: str | None = None
    source_flow: str | None = None
    source_node: str | None = None
    session_id: str | None = None
    channel: str | None = None
    recipient: str | None = None
    response_id: str | None = None
    delivery_id: str | None = None
    from_level: int | None = None
    to_level: int | None = None
    cause: str | None = None
    value: JsonValue = None
    details: dict[str, JsonValue] = Field(default_factory=dict)

    # FILL IN: UTC, UUID, JSON and topic-specific validation; preserve false and empty values.
```

**Why this shape**: Define the closed 25-topic catalogue and immutable version-1 records. Add backward-compatible correlation, delivery and revision fields without changing HitlTierEvent or legacy callbacks.

### `packages/ai-parrot/src/parrot/human/models.py` (MODIFY)

Add the fields to the existing model bodies, not replacement classes. Preserve current validators and constructor defaults.

Anchor: `class HumanInteraction(BaseModel):` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/models.py:521`. Apply within this existing definition/module; do not replace the entire file.

```python
# In HumanInteraction:
correlation_id: str | None = None
source_message_id: str | None = None
source_message_received_at: datetime | None = None
session_id: str | None = None
delivery_id: str | None = None
revision: int = 0
# In HumanResponse:
response_id: str | None = None
delivery_id: str | None = None
```

**Why this shape**: Define the closed 25-topic catalogue and immutable version-1 records. Add backward-compatible correlation, delivery and revision fields without changing HitlTierEvent or legacy callbacks.

### `packages/ai-parrot/tests/human/test_hitl_audit_events.py` (CREATE)

Implement each named scenario; assert events/state/side effects, not merely mocked call counts. No external LLM calls.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestLifecycleEvents:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_event_validation(self) -> None:
        """Verify event validation."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_topic_specific_evidence(self) -> None:
        """Verify topic specific evidence."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_json_values_and_secret_allowlist(self) -> None:
        """Verify json values and secret allowlist."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_legacy_models_and_frozen_payload(self) -> None:
        """Verify legacy models and frozen payload."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Define the closed 25-topic catalogue and immutable version-1 records. Add backward-compatible correlation, delivery and revision fields without changing HitlTierEvent or legacy callbacks.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/events.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/src/parrot/human/models.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_events.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC1: exactly the spec catalogue is accepted; schema != 1 and unknown topics fail validation.
- [ ] AC2–AC4: validate required actor/tier/recipient evidence by topic, aware UTC timestamps and UUID event IDs; retain source timestamps as evidence only.
- [ ] AC13: unknown identity stays unknown; preserve False, empty string and structured JSON; reject non-JSON values and do not admit arbitrary channel metadata.
- [ ] AC11/AC15: legacy interactions deserialize with revision=0 and optional fields absent; old event models and callbacks retain their shape.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_events.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5981 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note


- Task: TASK-5981
- Feature: hitl-audit
- Implementation SHA: 0d781c7bcd317e0e25568c01dc608d6b864536c9
- Closed at (UTC): 2026-12-04T00:05:58+00:00
- Fix commits: 0d781c7bcd317e0e25568c01dc608d6b864536c9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fix | Relaxed tier/value validation for policy-less HITL and allowlisted error/question details. Feedback coder-feedback:bcf2a51320f5e708eea909eb. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 522.161s · Tokens: n/a |
| validation | Merge tier RED (exit 2) only because packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py cannot import fakeredis (not installed; file unchanged from origin/dev; issue:8f7e3a3249d0). All other selected tests passed; that server file was NOT run. |
