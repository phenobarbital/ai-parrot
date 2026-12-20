# TASK-6628: Capture MCP attempt identity and scores through cancellation

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6625, TASK-6626
**Assigned-to**: unassigned

## Context

A cancellation can bypass normal attempt construction. Preserve FEAT-1050 settlement ownership if already merged. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Snapshot the validated assessment and effective tier before dispatch. Allocate a one-based ordinal per execution and task on actual launch. Populate record fields before success, failure and cancellation writes. Preserve previous label and use shared private bookkeeping for native continuation.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Capture MCP attempt identity and scores through cancellation |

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

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:257` — `def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:166` — `def build_attempt_row( record: AttemptRecord, *, feature_id: str, job_id: str, task_id: str, declared_files: Optional[int], spec_rows: "Optional[List[UsageRecord]]" = None, ) -> AttemptUsageRow:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:451` — `class AttemptRecord(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4592` — `async def _run_attempt( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, attempt: int, job_id: str, execution_id: Optional[str] = None, pool: Optional["ExecutionPool"] = None, repair_from: Optional[str] = None, verdict: Optional[str] = None, escalated_from: str = "", ) -> Tuple[AttemptRecord, Optional[DevelopmentOutput], str, SubWorktreeManager, str, str]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4981` — `async def _settle_cancelled_attempt( self, ctx: _FeatureCtx, task: PlannedTask, collector: AttemptTelemetryCollector, *, assessment: Optional[ComplexityAssessment], attempt: int, attempt_uid: str, job_id: str, pool: Optional["ExecutionPool"], ) -> AttemptRecord:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:597` — `def __init__( self, *, roster: RosterConfig, probe: Optional[RosterProbe] = None, redis_url: Optional[str] = None, worktree_base_path: Optional[str] = None, dispatcher_builder: Callable[..., Any] = build_dispatcher, stream_ttl_seconds: int = 3600, telemetry_dir: Optional[str] = None, ) -> None:`

### Does NOT Exist

No execution-scoped dispatch ordinal at base. Keep attempts independent of branch numbering.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#is_strong_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#build_attempt_row",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#AttemptRecord",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._settle_cancelled_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.__init__"
  ]
}
```

## Implementation Notes

TASK-6625 supplies routing_band and is_cheap_seat. TASK-6626 supplies build_attempt_row projection. Refresh engine anchors after FEAT-1050 or prerequisite edits. Preserve cancellation settlement, reviewed recovery and ownership.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Snapshot the validated assessment and effective tier before dispatch. Allocate a one-based ordinal per execution and task on actual launch. Populate record fields before success, failure and cancellation writes. Preserve previous label and use shared private bookkeeping for native continuation. A cancellation can bypass normal attempt construction. Preserve FEAT-1050 settlement ownership if already merged.
3. Store per-execution, per-task ordinal state in engine initialization. Capture the effective model after fallback and bind the snapshot to attempt_uid before any terminal path. Apply it before both calls to build_attempt_row.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderEngine:` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# MODIFY — `class SddCoderEngine:` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587)
# Scope: SddCoderEngine._run_attempt at 4592, SddCoderEngine._settle_cancelled_attempt at 4981, SddCoderEngine.__init__ at 597
# Existing: async def _run_attempt( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, attempt: int, job_id: str, execution_id: Optional[str] = None, pool: Optional["ExecutionPool"] = None, repair_from: Optional[str] = None, verdict: Optional[str] = None, escalated_from: str = "", ) -> Tuple[AttemptRecord, Optional[DevelopmentOutput], str, SubWorktreeManager, str, str]:
# Existing: async def _settle_cancelled_attempt( self, ctx: _FeatureCtx, task: PlannedTask, collector: AttemptTelemetryCollector, *, assessment: Optional[ComplexityAssessment], attempt: int, attempt_uid: str, job_id: str, pool: Optional["ExecutionPool"], ) -> AttemptRecord:
# Existing: def __init__( self, *, roster: RosterConfig, probe: Optional[RosterProbe] = None, redis_url: Optional[str] = None, worktree_base_path: Optional[str] = None, dispatcher_builder: Callable[..., Any] = build_dispatcher, stream_ttl_seconds: int = 3600, telemetry_dir: Optional[str] = None, ) -> None:
# Log projection failures through self.logger.warning with the task ID only.
# FILL IN: Reused branch suffixes do not change launch order. Cancellation settles once, telemetry failures warn without affecting delivery, and selection remains unchanged.
```

**Why**: A cancellation can bypass normal attempt construction. Preserve FEAT-1050 settlement ownership if already merged.

### FILL IN checklist

- [ ] Reused branch suffixes do not change launch order. Cancellation settles once, telemetry failures warn without affecting delivery, and selection remains unchanged.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Reused branch suffixes do not change launch order. Cancellation settles once, telemetry failures warn without affecting delivery, and selection remains unchanged.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

## Test Specification

Force cancellation and normal failure after dispatch, then compare score fields and UID counts. A skipped reservation must consume no launch.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6628
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: c8370b10121e3ed4f5b3860d7d2cc73de2952b21
- Closed at (UTC): 2026-12-19T02:46:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 (salvaged) · Duration: 276s · Tokens: 3439179 in / 11423 out |
