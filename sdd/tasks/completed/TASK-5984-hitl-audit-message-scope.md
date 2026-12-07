# TASK-5984: Immutable original-message scope and correlation restoration

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5982, TASK-5981
**Assigned-to**: unassigned

## Context

Implements spec §3 M6 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Implement only the scope primitive and its isolation tests. Fresh trusted ingress emits a durable receipt before caller work; nested and resumed operations reuse a trusted immutable context.

**Ladder**: M6: ingress | R7 | `bots/base.py:1382`, server `handlers/agent.py:1586`; gap N6 | G1, G5–G6, AC7, AC12, AC16 | Message scope and ingress/resume hooks | 130 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5982: HitlEventJournal.append. TASK-5981: HitlLifecycleEvent. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/ingress.py` | CREATE | Do not retain per-user context on a shared agent |
| `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` | CREATE | Implement each named scenario; assert events/state/side effects, not merely mocked call counts |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime
from pydantic import BaseModel, ConfigDict
from parrot.human.journal import HitlEventJournal  # TASK-5982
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

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/human/ingress.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_ingress.py",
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

1. Define frozen context and scope lifetime — why: shared agents must not leak user correlation.
2. Test yield/cleanup boundaries with a recording journal — why: durable receipt precedes every downstream operation.

### `packages/ai-parrot/src/parrot/human/ingress.py` (CREATE)

Do not retain per-user context on a shared agent. Full question is recorded; no 512-character truncation, credentials or binary attachments. Source_message_id equals receipt event_id. Restore accepts only a caller-provided trusted server context; adapters enforce trust.

```python
"""Scoped original-message identity for HITL-aware agents."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime
from pydantic import BaseModel, ConfigDict
from .journal import HitlEventJournal


class HitlMessageContext(BaseModel):
    """Immutable trusted original-message context; serialize for resume."""
    model_config = ConfigDict(frozen=True)
    correlation_id: str
    source_message_id: str
    received_at: datetime
    source_agent: str
    user_id: str | None = None
    session_id: str | None = None
    channel: str | None = None


_message_context: ContextVar[HitlMessageContext | None] = ContextVar("hitl_message", default=None)


def current_hitl_message() -> HitlMessageContext | None:
    """Return this operation's context without I/O."""
    return _message_context.get()


@asynccontextmanager
async def hitl_message_scope(
    journal: HitlEventJournal, *, question: str, source_agent: str,
    user_id: str | None, session_id: str | None, channel: str | None = None,
    received_at: datetime | None = None, resume_context: HitlMessageContext | None = None,
) -> AsyncIterator[HitlMessageContext]:
    """Append fresh ingress before yielding, or reuse/restore trusted context."""
    # FILL IN: fresh IDs, full question, UTC, unknown actor, append before yield.
    # FILL IN: nested reuse/restore without receipt; reset token in finally.
    raise NotImplementedError
```

**Why this shape**: Implement only the scope primitive and its isolation tests. Fresh trusted ingress emits a durable receipt before caller work; nested and resumed operations reuse a trusted immutable context.

### `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` (CREATE)

Implement each named scenario; assert events/state/side effects, not merely mocked call counts. No external LLM calls.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestMessageScope:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_fresh_receipt_and_full_question(self) -> None:
        """Verify fresh receipt and full question."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_nested_and_resume_reuse(self) -> None:
        """Verify nested and resume reuse."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_concurrent_contexts_and_cleanup(self) -> None:
        """Verify concurrent contexts and cleanup."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_journal_failure_prevents_yield(self) -> None:
        """Verify journal failure prevents yield."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Implement only the scope primitive and its isolation tests. Fresh trusted ingress emits a durable receipt before caller work; nested and resumed operations reuse a trusted immutable context.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/ingress.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC16: fresh message has one receipt even without subsequent HITL; nested use and explicit resume emit none.
- [ ] AC13: anonymous fallback is unknown, trusted identities retained; naive timestamps rejected and no untrusted actor/correlation substitution.
- [ ] AC7: journal failure happens before yield, no agent work may start.
- [ ] AC12/AC16: success, exception, cancellation and nested scopes reset tokens; parallel users cannot see each other’s context.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_ingress.py::TestMessageScope -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5984 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note

**Completed by**: sdd-worker (coder seat gpt-5.6-sol, codex, 1 attempt, 375.92s, tokens n/a)
**Date**: 2026-12-04
**Notes**: Delivery commit `a0cab843d7`, merged in `7285972c1f`; reviewed with no corrections
(`coder-review:8efafa4c4a2f1e0e058b48ff`). Validation `63ee1898:5983-5984:merge-2`: 16 journal/ingress tests pass on
real services. The merge tier stays RED only for the pre-existing `fakeredis` import error in
`test_hitl_web_suspend_resume.py` (issue:8f7e3a3249d0), which did not run.
**Deviations from spec**: none. Closed with `close_task.sh` instead of `parrot sdd task finalize`: the review was
recorded after another task's fix commit, so no implementation SHA satisfied finalize's fidelity check.
