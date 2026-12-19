# TASK-6636: Claim native failure transitions once and resume dispatch

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6635
**Assigned-to**: unassigned

## Context

Concurrent worker notifications can otherwise double-spend a launch and release a different reservation. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Add a private engine coroutine taking feature, worktree, task_id, execution_id and attempt_uid. Validate execution and task ownership plus terminal failure or engine validation evidence before atomically claiming transition. Share the retry budget and previous label across handoffs.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Claim native failure transitions once and resume dispatch |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:15` — `import asyncio`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:108` — `from parrot.flows.dev_loop.sdd_coder.optimization_models import BackgroundRegistration, BackgroundStatus, CoderReviewReceipt, EvidenceRef, ReviewArtifact, WorkflowEvent`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:128` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityBlock`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:140` — `from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, RosterProbe, available_seats, eligible_seats, is_strong_seat`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:147` — `from parrot.flows.dev_loop.sdd_coder.pool import effective_key, ExecutionPool, roster_fingerprint, SeatBusyError`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:149` — `from parrot.flows.dev_loop.sdd_coder.telemetry import CoderTelemetrySink, OutcomeRow, build_attempt_row, resolve_durable_root`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:87–104` — AttemptRecord, PlannedTask, RosterSeat, NativePrep, TaskResult and NativeObservation from parrot.flows.dev_loop.sdd_coder.models.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:387` — `async def release(self, attempt_uid: str) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:604` — `class TaskResult(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:1071` — `class NativeObservation(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1785` — `async def record_native_observation( self, feature: str, worktree: str, execution_id: str, observation: dict[str, object], ) -> EvidenceRef:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2770` — `async def _reserve_native_attempt( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, model: str, assessment_id: str, execution_id: Optional[str], pool: Optional[ExecutionPool], attempt: int, repair_from: Optional[str] = None, ) -> NativePrep:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3912` — `async def merge(self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None) -> TaskResult:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5497` — `async def _run_task_attempts( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, job_id: str, execution_id: Optional[str] = None, pool: Optional["ExecutionPool"] = None, ) -> TaskResult:`

### Does NOT Exist

No native resume operation at base. An observation does not authorize release.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.release",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#TaskResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#NativeObservation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_native_observation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reserve_native_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.merge",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts"
  ]
}
```

## Implementation Notes

TASK-6635 supplies engine.py bounded transition and retry selection. Refresh engine anchors after FEAT-1050 or prerequisite edits. Preserve cancellation settlement, reviewed recovery and ownership.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Add a private engine coroutine taking feature, worktree, task_id, execution_id and attempt_uid. Validate execution and task ownership plus terminal failure or engine validation evidence before atomically claiming transition. Share the retry budget and previous label across handoffs. Concurrent worker notifications can otherwise double-spend a launch and release a different reservation.
3. Within the engine lock, look up a previously claimed result before deciding a UID is stale. Check ownership before returning any result. Share one in-progress continuation for racing requests and avoid holding a lock across dispatch.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderEngine:` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# MODIFY — `class SddCoderEngine:` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587)
# Scope: SddCoderEngine.record_native_observation at 1785, SddCoderEngine._reserve_native_attempt at 2770, SddCoderEngine.merge at 3912, SddCoderEngine._run_task_attempts at 5497
async def _retry_native(self, feature: str, worktree: str, task_id: str,
                        execution_id: str, attempt_uid: str) -> TaskResult:
    """Claim a verified failed reservation once and resume the bounded ladder."""
# FILL IN: Reject foreign, stale or live UIDs before mutation. A matching replay returns the prior TaskResult without a second launch. Release the failed reservation once, preserve branch ownership and return attempts or retry_native preparation.
```

**Why**: Concurrent worker notifications can otherwise double-spend a launch and release a different reservation.

### FILL IN checklist

- [ ] Reject foreign, stale or live UIDs before mutation. A matching replay returns the prior TaskResult without a second launch. Release the failed reservation once, preserve branch ownership and return attempts or retry_native preparation.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Reject foreign, stale or live UIDs before mutation. A matching replay returns the prior TaskResult without a second launch. Release the failed reservation once, preserve branch ownership and return attempts or retry_native preparation.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

## Test Specification

Race identical retry requests and a foreign execution. Confirm one release and one launch, then repeat against live, missing and expired evidence.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6636
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: d4bb1caa60cf2d93d5726954f429d289d818500e
- Closed at (UTC): 2026-12-19T05:16:57+00:00
- Fix commits: d4bb1caa60cf2d93d5726954f429d289d818500e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 · Duration: 1575 · Tokens: n/a in / n/a out |
