# TASK-6633: Bind bands and preferred labels to engine plans

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6623, TASK-6629, TASK-6631
**Assigned-to**: unassigned

## Context

Plan has 43 impacted symbols. Keep selection and persistence together without changing admission here. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Build preferred_labels only for trivial tasks, derive allowed labels from eligible_seats, and copy routing_band onto assigned PlannedTask entries. Reassess inconsistent cached evidence once and fail closed if still invalid.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Bind bands and preferred labels to engine plans |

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
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:360` — `def assign( self, wave: List[TaskRef], task_files: Dict[str, str], *, eligible_labels: Optional[Dict[str, Set[str]]] = None, ) -> List[PlanChunk]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:392` — `class PlannedTask(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2104` — `async def plan( self, feature: str, worktree: str, *, execution_id: Optional[str] = None, ) -> CoderPlan:`

### Does NOT Exist

No preferred set in plan at base. A band does not replace classification.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner.assign",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#PlannedTask",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.plan"
  ]
}
```

## Implementation Notes

TASK-6623 supplies PlannedTask.routing_band. TASK-6629 supplies engine.py. TASK-6631 supplies ChunkAssigner.assign preferred_labels. Refresh engine anchors after FEAT-1050 or prerequisite edits. Preserve cancellation settlement, reviewed recovery and ownership.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Build preferred_labels only for trivial tasks, derive allowed labels from eligible_seats, and copy routing_band onto assigned PlannedTask entries. Reassess inconsistent cached evidence once and fail closed if still invalid. Plan has 43 impacted symbols. Keep selection and persistence together without changing admission here.
3. At engine.py:2225 compute the band from the current assessment. Pass preferred_labels to assign at the assignable_wave call. Populate band values before CoderPlan enters the execution-private cache.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderEngine:` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# MODIFY — `class SddCoderEngine:` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587)
# Scope: SddCoderEngine.plan at 2104
# Existing: async def plan( self, feature: str, worktree: str, *, execution_id: Optional[str] = None, ) -> CoderPlan:
# FILL IN: Full plans show each band, preserve blocking codes for unavailable seats and exclude blocked IDs without stalling peers. No preference for positive scores.
```

**Why**: Plan has 43 impacted symbols. Keep selection and persistence together without changing admission here.

### FILL IN checklist

- [ ] Full plans show each band, preserve blocking codes for unavailable seats and exclude blocked IDs without stalling peers. No preference for positive scores.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Full plans show each band, preserve blocking codes for unavailable seats and exclude blocked IDs without stalling peers. No preference for positive scores.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py -q`

## Test Specification

Compare empty-policy plans and reruns. A blocked task must leave peers runnable, and an eligible positive score must not create a preference.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6633
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 98c7a74fefd4f990677c5477d0f6f428344fc3f6
- Closed at (UTC): 2026-12-19T04:00:49+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 376 · Tokens: 940942 in / 3455 out |
