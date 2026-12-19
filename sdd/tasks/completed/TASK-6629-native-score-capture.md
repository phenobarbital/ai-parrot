# TASK-6629: Reconcile native evidence and merge by attempt UID

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6628
**Assigned-to**: unassigned

## Context

The existing merge fallback is keyed by task and deliberately skips native telemetry. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Snapshot native reservation identity. Under an execution-scoped lock use validated dispatched and finished evidence, reconciling absent finish at terminal failure or merge. Link every outcome to the issued UID and preserve increasing event sequences on re-merge.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Reconcile native evidence and merge by attempt UID |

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

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:322` — `async def write_attempt(self, row: AttemptUsageRow) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:326` — `async def write_outcome(self, row: OutcomeRow) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:1071` — `class NativeObservation(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2770` — `async def _reserve_native_attempt( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, model: str, assessment_id: str, execution_id: Optional[str], pool: Optional[ExecutionPool], attempt: int, repair_from: Optional[str] = None, ) -> NativePrep:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1785` — `async def record_native_observation( self, feature: str, worktree: str, execution_id: str, observation: dict[str, object], ) -> EvidenceRef:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3912` — `async def merge(self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None) -> TaskResult:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5121` — `async def _emit_outcome( self, ctx: _FeatureCtx, *, attempt_rec: AttemptRecord, task_id: str, outcome: str, conflict_file_count: int = 0, unexpected_file_count: int = 0, ) -> None:`

### Does NOT Exist

No native telemetry row from merge at base. A task-only key does not identify a native launch.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#CoderTelemetrySink.write_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#CoderTelemetrySink.write_outcome",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#NativeObservation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reserve_native_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_native_observation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.merge",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._emit_outcome"
  ]
}
```

## Implementation Notes

TASK-6628 supplies engine.py launch bookkeeping. Refresh engine anchors after FEAT-1050 or prerequisite edits. Preserve cancellation settlement, reviewed recovery and ownership.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Snapshot native reservation identity. Under an execution-scoped lock use validated dispatched and finished evidence, reconciling absent finish at terminal failure or merge. Link every outcome to the issued UID and preserve increasing event sequences on re-merge. The existing merge fallback is keyed by task and deliberately skips native telemetry.
3. Validate and append evidence before projection. Serialize terminal writes by UID and keep merge reconciliation independent of the task-only latest MCP record. Preserve re-merge outcome events.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderEngine:` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# MODIFY — `class SddCoderEngine:` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587)
# Scope: SddCoderEngine._reserve_native_attempt at 2770, SddCoderEngine.record_native_observation at 1785, SddCoderEngine.merge at 3912, SddCoderEngine._emit_outcome at 5121
async def record_native_observation(self, feature: str, worktree: str, execution_id: str,
                                    observation: dict[str, object]) -> EvidenceRef:
    """Validate scope, UID and event replay before projecting finished evidence. Never release or accept."""
# Log projection failures through self.logger.warning with the task ID only.
# FILL IN: One row per observed attempt, no stale MCP identity or fabricated counters. Foreign, conflicting and duplicate events preserve existing error or replay semantics. Observations never release, accept or merge. Unsettled reservations remain incomplete.
```

**Why**: The existing merge fallback is keyed by task and deliberately skips native telemetry.

### FILL IN checklist

- [ ] One row per observed attempt, no stale MCP identity or fabricated counters. Foreign, conflicting and duplicate events preserve existing error or replay semantics. Observations never release, accept or merge. Unsettled reservations remain incomplete.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] One row per observed attempt, no stale MCP identity or fabricated counters. Foreign, conflicting and duplicate events preserve existing error or replay semantics. Observations never release, accept or merge. Unsettled reservations remain incomplete.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

Replay the same finished event twice, merge twice and inject a sink failure. Check evidence conflicts and no premature release.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6629
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: a47cdf911fa3084a848b262f3fee1a8099d7d108
- Closed at (UTC): 2026-12-19T03:34:51+00:00
- Fix commits: a47cdf911fa3084a848b262f3fee1a8099d7d108

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 2 · Duration: 494 · Tokens: 2805791 in / 10403 out |
