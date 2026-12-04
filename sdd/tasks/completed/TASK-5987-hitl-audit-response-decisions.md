# TASK-5987: Response receipt, individual decisions and atomic terminal ownership

**Feature**: FEAT-951 — HITL Audit and Lifecycle Events
**Spec**: `sdd/specs/hitl-audit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5986
**Assigned-to**: unassigned

## Context

Implements spec §3 M3 and the assigned §4 tests. The approved architecture records both original-message receipt and HITL request, publishes durable events first, and projects PostgreSQL audit through an independent subscriber.

## Scope

Record authenticated submissions before sentinel/type/consensus handling. Commit accepted votes with their event, preserve actors on manual escalation, and route every terminal result through one atomic winner claim.

**Ladder**: M3: manager | R7 | `human/manager.py:154`, `:380`, `:636`, `:849`; gap N3 | G1–G3, G5–G6, AC2–AC5, AC7–AC13 | Emission sites and transition coordination | 270 LOC (whole module estimate; this task owns only its slice).

**NOT in scope**: other tasks’ deliverables; a new broker, scheduler, retention/compaction policy, dashboard, dependency or public service outside the spec.

**Parallelism**: TASK-5986: manager journal setup and dispatch mapping; overlapping manager/integration/legacy test files. Parallel-safe outside dependency paths: declared files only; any service tests own isolated resources.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | Append response.received first using stable response identity and safe server dispatch context |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | Update private result mocks to keyword-only interaction/events; keep winner/loser, consensus and timeout assertions |
| `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` | MODIFY | Append after dependency-created TestRequestDispatch |

## Codebase Contract (Anti-Hallucination)

Verified against current `dev` at task authoring; exact anchors were re-counted and signatures parsed from source. Dependency-created symbols are explicitly labeled below and must be reverified after their tasks land.

### Verified Imports

```python
from __future__ import annotations
from typing import Literal
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult
from parrot.human.events import HitlLifecycleEvent  # TASK-5981
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.journal import HitlAuditUnavailable, HitlTransitionConflict  # TASK-5982
import pytest
```

Relative imports in CREATE blueprints resolve to the equivalent absolute imports above. Standard-library/Pydantic imports are existing dependencies; no additions are authorized. New symbols are supplied by the named dependencies, not claimed to exist on the authoring base.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/manager.py:849
async def receive_response(self, response: HumanResponse) -> None:
# packages/ai-parrot/src/parrot/human/manager.py:380
async def _persist_result(self, result: InteractionResult) -> bool:
# packages/ai-parrot/src/parrot/human/manager.py:787
async def advance_chain(self, interaction_id: str, cause: Literal['timeout', 'reject', 'business_hours_off', 'action_failed']='timeout') -> None:
# packages/ai-parrot/src/parrot/human/manager.py:407
async def _reconcile_local_waiter(self, interaction_id: str) -> Optional[InteractionResult]:
# packages/ai-parrot/tests/test_human_manager.py:40
def mock_redis():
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
      "path": "packages/ai-parrot/tests/test_human_manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._persist_result",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.advance_chain",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._reconcile_local_waiter",
    "sym:packages/ai-parrot/tests/test_human_manager.py#mock_redis"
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

1. Implement receipt/ignored/action ordering — why: escalation currently discards the response before evidence is recorded.
2. Update terminal helper and all callers in one task — why: mixed signatures or unaudited terminal branches would break atomic ownership.
3. Exercise concurrent winners and lost progress — why: in-process futures alone cannot protect cross-worker state.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)

Append response.received first using stable response identity and safe server dispatch context. Validate delivery mapping and namespaced identity; legacy missing delivery can resolve only one unambiguous dispatch. Duplicate, late, stale-tier and incompatible responses produce ignored with no transition. Accepted APPROVAL literal True/False gets its own topic; escalation preserves actual response and actor. CAS conflicts reload accumulator and revision without duplicate side effects. Extend advance_chain actor/response kwargs now so sentinel ingress is correct. Update ALL _persist_result callers atomically, including cancellation/timeouts/default/legacy escalation/actions; a second winner only reconciles local waiters.

Anchor: `class HumanInteractionManager:` — occurrences: **1**, verified at `packages/ai-parrot/src/parrot/human/manager.py:58`. Apply within this existing definition/module; do not replace the entire file.

```python
async def _persist_result(
    self, result: InteractionResult, *, interaction: HumanInteraction,
    events: list[HitlLifecycleEvent],
) -> bool:
    """Claim terminal result and evidence before any terminal side effect."""
    # FILL IN: detach-current-timer; journal.commit_terminal; return ownership.
    raise NotImplementedError

async def advance_chain(
    self, interaction_id: str,
    cause: Literal["timeout", "reject", "business_hours_off", "action_failed"] = "timeout",
    *, actor_id: str | None = None, response: HumanResponse | None = None,
) -> None:
    """Preserve the accepted actor/answer through a manual transition."""
    # FILL IN: immutable before snapshot, guarded progress, explicit actor kind.
    raise NotImplementedError

# receive_response(self, response: HumanResponse) -> None remains unchanged.
# FILL IN: accepted action uses receipt causation_id; terminal event links decision.
# Aggregate decision requires literal bool; conflict/free-text completion is neutral.
# Snapshot active tier before all awaits; reset accumulator only on committed entry.
```

**Why this shape**: Record authenticated submissions before sentinel/type/consensus handling. Commit accepted votes with their event, preserve actors on manual escalation, and route every terminal result through one atomic winner claim.

### `packages/ai-parrot/tests/test_human_manager.py` (MODIFY)

Update private result mocks to keyword-only interaction/events; keep winner/loser, consensus and timeout assertions. Add failure propagation assertions where existing tests exercise terminal paths.

Anchor: `def mock_redis():` — occurrences: **1**, verified at `packages/ai-parrot/tests/test_human_manager.py:40`. Apply within this existing definition/module; do not replace the entire file.

```python
# FILL IN: assert terminal evidence and existing future/rehydration behavior together.
```

**Why this shape**: Record authenticated submissions before sentinel/type/consensus handling. Commit accepted votes with their event, preserve actors on manual escalation, and route every terminal result through one atomic winner claim.

### `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` (MODIFY)

Append after dependency-created TestRequestDispatch. Use two managers against one real Redis fixture for at least response/response and response/cancel races; defer broader recovery matrix to TASK-5995.

Dependency-created anchor: `class TestRequestDispatch:` — expected occurrences: **1** after TASK-5986. It does not exist on the authoring base. Re-count after dependencies complete; stop on mismatch rather than claiming a verified current line.

```python
"""Focused FEAT-951 regression coverage."""
from __future__ import annotations

import pytest


class TestResponseDecisions:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_individual_and_consensus_events(self, hitl_redis) -> None:
        """Verify individual and consensus events."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_escalation_actor_and_false_rejection(self, hitl_redis) -> None:
        """Verify escalation actor and false rejection."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_ignored_receipts(self, hitl_redis) -> None:
        """Verify ignored receipts."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_terminal_winner_and_commit_failure(self, hitl_redis) -> None:
        """Verify terminal winner and commit failure."""
        # FILL IN: arrange the scenario and assert observable evidence; see ACs.
        raise NotImplementedError
```

**Why this shape**: Record authenticated submissions before sentinel/type/consensus handling. Commit accepted votes with their event, preserve actors on manual escalation, and route every terminal result through one atomic winner claim.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/manager.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/test_human_manager.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_hitl_audit_integration.py` — implement the anchored/scaffolded scope, complete its named tests, preserve dependency contracts and satisfy the criteria below.

## Acceptance Criteria

- [ ] AC2/AC3/AC13: every observed accepted/ignored response retains exact value and authoritative actor at source tier; False rejects, not escalates; conflict never yields aggregate approval.
- [ ] AC7/AC8: result and terminal batch commit together; only winner resolves/notifies/rehydrates; failed commit leaves terminal effects unperformed.
- [ ] AC4: manual sentinel and detected intent preserve actor/value; legacy actorless direct advance is unknown; timeout is system/timeout.
- [ ] AC9/AC12: accepted voters are per delivery/tier; duplicate retries and stale contenders cannot overwrite votes or advance twice.
- [ ] All task validation commands pass with collected tests; changed Python passes repository black/ruff checks; no incomplete implementation markers remain.

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_audit_integration.py::TestResponseDecisions -q`
- `pytest packages/ai-parrot/tests/test_human_manager.py -q`

## Test Specification

The named blueprint test classes/functions are the frozen task-owned node IDs. For existing regression files retain their existing cases and add the scoped scenarios described above. Assert observable state, immutable evidence, actor/value/tier/causation and effect ordering, including negative paths. Use fixed UUIDs/UTC times, two actors and a three-tier policy as relevant. Real-service tests must prove Redis transactions/pending groups and SQL uniqueness, rather than only mock expectations.

## Agent Instructions

1. Work in the feature worktree created by `parrot sdd worktree ensure --slug hitl-audit --feature-id FEAT-951`; do not implement on dev.
2. Read `sdd/specs/hitl-audit.spec.md` and confirm dependency tasks are done in `sdd/tasks/index/hitl-audit.json`.
3. Reverify imports/signatures/anchors; if upstream contracts drift, update this task before implementation. Do not invent missing symbols.
4. Mark this task in-progress with started_at in the per-spec index and commit that state.
5. Implement only declared targets, complete every blueprint marker and run the exact Validation Commands plus scoped lint.
6. Commit only scoped code/test/doc changes; preserve other work in the shared repository.
7. Close with `parrot sdd task close TASK-5987 hitl-audit verified`; fill Completion Note and commit SDD state.

## Completion Note

**Completed by**: sdd-worker (seat gpt-5.6-sol, codex, 3 attempts with 2 on gpt-5.6-terra, tokens n/a)
**Date**: 2026-12-04
**Notes**: Merged as `40150b296c` (+ lint `fc8835bad4`) after the engine's task-tier gate accepted attempt 3.
Reviewed with no corrections (`coder-review:d2d3f97dd32074e846f094c4`). `test_human_manager.py`: 61 passed
locally. The merge tier is NOT green at closure: it timed out (run `63ee1898:5987-5989:merge-1`) because the legacy
tier tests owned by TASK-5988 fail or hang after TASK-5987 made escalation commit through the journal, and
`test_hitl_web_suspend_resume.py` cannot import `fakeredis` (issue:8f7e3a3249d0). TASK-5988's merge-tier run is
the verification that is still owed.
**Deviations from spec**: the escalation path already commits tier transition evidence, overlapping TASK-5988.
