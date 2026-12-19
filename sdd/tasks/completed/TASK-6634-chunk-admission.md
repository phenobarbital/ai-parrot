# TASK-6634: Revalidate chunk seats at dispatch and handle busy preference

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6633
**Assigned-to**: unassigned

## Context

run_chunk has 89 impacted symbols. A stale preference must not delay or misroute other ready work. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Recheck actual post-probe seat identity and current assessment before starting each MCP task. If a preferred seat became busy, obtain eligible plain capacity without waiting. Preserve execution ownership and plan invalidation.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Revalidate chunk seats at dispatch and handle busy preference |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:15` — `import asyncio`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:108` — `from parrot.flows.dev_loop.sdd_coder.optimization_models import BackgroundRegistration, BackgroundStatus, CoderReviewReceipt, EvidenceRef, ReviewArtifact, WorkflowEvent`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:128` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityBlock`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:140` — `from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, RosterProbe, available_seats, eligible_seats, is_strong_seat`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:147` — `from parrot.flows.dev_loop.sdd_coder.pool import effective_key, ExecutionPool, roster_fingerprint, SeatBusyError`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:149` — `from parrot.flows.dev_loop.sdd_coder.telemetry import CoderTelemetrySink, OutcomeRow, build_attempt_row, resolve_durable_root`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:87–104` — AttemptRecord, PlannedTask, RosterSeat, NativePrep, TaskResult and NativeObservation from parrot.flows.dev_loop.sdd_coder.models.
- After TASK-6625, import the required is_cheap_seat or routing_band helper from parrot.flows.dev_loop.sdd_coder.roster beside is_strong_seat.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276` — `def eligible_seats( assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy ) -> List[RosterSeat]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:343` — `async def admit(self, task_id: str, key: ModelKey, *, wait: bool = True) -> str:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:514` — `async def select_free_seat( self, *, kind: SeatKind, tried_seats: Set[str], eligible_labels: Optional[Set[str]] = None, wait: bool = False, ) -> Optional[RosterSeat]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5839` — `async def run_chunk( self, feature: str, worktree: str, task_ids: List[str], execution_id: Optional[str] = None, ) -> CoderJob:`

### Does NOT Exist

No guarantee that a preferred identity remains free after planning.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.admit",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.run_chunk"
  ]
}
```

## Implementation Notes

TASK-6633 supplies engine.py planned bands and eligible labels. Refresh engine anchors after FEAT-1050 or prerequisite edits. Preserve cancellation settlement, reviewed recovery and ownership.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Recheck actual post-probe seat identity and current assessment before starting each MCP task. If a preferred seat became busy, obtain eligible plain capacity without waiting. Preserve execution ownership and plan invalidation. run_chunk has 89 impacted symbols. A stale preference must not delay or misroute other ready work.
3. Recheck current eligibility before dispatch side effects. Preserve execution-qualified job identity on a kind switch and carry the selected native reservation exactly once.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderEngine:` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# MODIFY — `class SddCoderEngine:` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587)
# Scope: SddCoderEngine.run_chunk at 5839
# Existing: async def run_chunk( self, feature: str, worktree: str, task_ids: List[str], execution_id: Optional[str] = None, ) -> CoderJob:
# FILL IN: Launch MCP work only on an admitted MCP seat. For a native replacement use the existing native preparation handoff through TaskResult. Block only on exhaustion and never dispatch a restricted task to plain.
```

**Why**: run_chunk has 89 impacted symbols. A stale preference must not delay or misroute other ready work.

### FILL IN checklist

- [ ] Launch MCP work only on an admitted MCP seat. For a native replacement use the existing native preparation handoff through TaskResult. Block only on exhaustion and never dispatch a restricted task to plain.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Launch MCP work only on an admitted MCP seat. For a native replacement use the existing native preparation handoff through TaskResult. Block only on exhaustion and never dispatch a restricted task to plain.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

Force the planned cheap model to become suspended or busy, then exercise a substituted model above its ceiling. Verify immediate fallback without a second launch.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6634
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 87feb06e0973d4678e891fb8cd0649b2b4a20d6f
- Closed at (UTC): 2026-12-19T04:14:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 414 · Tokens: 4874260 in / 8932 out |
