# TASK-6635: Implement bounded retry stages and native admission checks

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6634
**Assigned-to**: unassigned

## Context

The previous escalated_from truthiness implied strong effort. A cheap-to-plain transition invalidates that assumption. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Use a private stage transition shared by admission and retry. Recheck native effective identity before reservation, fall back immediately to free plain capacity, and reissue MCP work through the worker on kind change. Advance cheap to plain to strong for enabled standard failures, skipping unavailable plain. Prefer free MCP then native per retry stage. When a native preference loses its reservation race to a busy seat, refresh the worker-visible plan for the plain MCP handoff before any launch. Preserve the NativePrep return type.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Implement bounded retry stages and native admission checks |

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

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:514` — `async def select_free_seat( self, *, kind: SeatKind, tried_seats: Set[str], eligible_labels: Optional[Set[str]] = None, wait: bool = False, ) -> Optional[RosterSeat]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:451` — `class AttemptRecord(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2682` — `async def prepare_native( self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None ) -> NativePrep:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2457` — `async def _eligible_retry_labels( self, ctx: _FeatureCtx, task: PlannedTask, *, execution_id: Optional[str] = None ) -> Optional[Set[str]]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2493` — `async def _escalates( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, execution_id: Optional[str] = None ) -> bool:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5497` — `async def _run_task_attempts( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, job_id: str, execution_id: Optional[str] = None, pool: Optional["ExecutionPool"] = None, ) -> TaskResult:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4592` — `async def _run_attempt( self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, attempt: int, job_id: str, execution_id: Optional[str] = None, pool: Optional["ExecutionPool"] = None, repair_from: Optional[str] = None, verdict: Optional[str] = None, escalated_from: str = "", ) -> Tuple[AttemptRecord, Optional[DevelopmentOutput], str, SubWorktreeManager, str, str]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5383` — `async def _select_retry_seat( self, pool: Optional["ExecutionPool"], failed_label: str, tried_seats: set[str], *, eligible_labels: Optional[Set[str]] = None, ) -> Optional[RosterSeat]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5353` — `async def _select_native_retry_seat( self, pool: Optional["ExecutionPool"], tried_seats: set[str], *, eligible_labels: Optional[Set[str]] = None, ) -> Optional[RosterSeat]:`

### Does NOT Exist

No failed_seat parameter at base. An escalation label alone cannot authorize strong effort.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#AttemptRecord",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.prepare_native",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._escalates",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_task_attempts",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_retry_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_native_retry_seat"
  ]
}
```

## Implementation Notes

TASK-6634 supplies engine.py admission and launch context. Refresh engine anchors after FEAT-1050 or prerequisite edits. Preserve cancellation settlement, reviewed recovery and ownership.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Use a private stage transition shared by admission and retry. Recheck native effective identity before reservation, fall back immediately to free plain capacity, and reissue MCP work through the worker on kind change. Advance cheap to plain to strong for enabled standard failures, skipping unavailable plain. Prefer free MCP then native per retry stage. The previous escalated_from truthiness implied strong effort. A cheap-to-plain transition invalidates that assumption.
3. Treat failed_seat=None as the existing reviewed-recovery path. For a standard cheap-enabled task, derive the next tier from the effective failed seat. Use non-waiting selection, preserve a set of tried identities and stop on terminal outcomes. Keep native preparation and MCP dispatch on their existing paths.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderEngine:` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# MODIFY — `class SddCoderEngine:` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587)
# Scope: SddCoderEngine.prepare_native at 2682, SddCoderEngine._eligible_retry_labels at 2457, SddCoderEngine._escalates at 2493, SddCoderEngine._run_task_attempts at 5497, SddCoderEngine._run_attempt at 4592, SddCoderEngine._select_retry_seat at 5383, SddCoderEngine._select_native_retry_seat at 5353
async def _eligible_retry_labels(self, ctx: _FeatureCtx, task: PlannedTask, *,
                                 execution_id: Optional[str] = None, failed_seat: RosterSeat | None = None) -> Optional[Set[str]]:
    """Restrict retries to the next authorized rung. Keep unrelated review calls scoped."""
# FILL IN: Count every launch including repair, cap at three, skip same-seat repair on this ladder, preserve legacy repair and restricted paths. Retry timeout, dispatch error, empty delivery, validation red or fidelity failure. Stop on success, cancellation, unresolved conflict or exhaustion. Only strong targets get strong effort. Preserve immediate predecessor and reviewed-seat restrictions.
```

**Why**: The previous escalated_from truthiness implied strong effort. A cheap-to-plain transition invalidates that assumption.

### FILL IN checklist

- [ ] Count every launch including repair, cap at three, skip same-seat repair on this ladder, preserve legacy repair and restricted paths. Retry timeout, dispatch error, empty delivery, validation red or fidelity failure. Stop on success, cancellation, unresolved conflict or exhaustion. Only strong targets get strong effort. Preserve immediate predecessor and reviewed-seat restrictions.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Count every launch including repair, cap at three, skip same-seat repair on this ladder, preserve legacy repair and restricted paths. Retry timeout, dispatch error, empty delivery, validation red or fidelity failure. Stop on success, cancellation, unresolved conflict or exhaustion. Only strong targets get strong effort. Preserve immediate predecessor and reviewed-seat restrictions.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py -q`

## Test Specification

Exercise a missing plain rung, a three-launch failure, enabled same-seat repair, fidelity failures and the legacy strong-only path. Assert recorded labels and effort independently.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6635
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 852fa19a5b65b3ac3a6a2b43186918e8d2020e31
- Closed at (UTC): 2026-12-19T04:41:01+00:00
- Fix commits: 1fe29c36ebe1c7c323b61bba5dc2578fb4e04618

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 950 · Tokens: 21009897 in / 139987 out |
