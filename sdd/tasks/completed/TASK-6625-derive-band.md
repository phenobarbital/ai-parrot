# TASK-6625: Derive routing bands from measured evidence

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6622
**Assigned-to**: unassigned

## Context

Band calculation must be independent of health, preference and live pricing. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Add routing_band and is_cheap_seat alongside is_strong_seat. Normalize native backend, compare exact effective model pairs, and evaluate all scored metrics. Keep selection unchanged.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | Derive routing bands from measured evidence |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:12` — `from typing import Any, Awaitable, Callable, Dict, List, Optional, Set`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:15` — `from parrot.flows.dev_loop.task_scheduler import TaskRef`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:16` — `from parrot.flows.dev_loop.sdd_coder.models import PlanChunk, PlannedTask, RosterConfig, RosterSeat, SeatProbeResult`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:17` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityPolicy`
- Add Literal to typing at roster.py:12, verified at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:8`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:254` — `class ComplexityAssessment(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103` — `class ComplexityPolicy(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:257` — `def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:168` — `class RosterSeat(BaseModel):`

### Does NOT Exist

No routing_band or is_cheap_seat helper exists at base. RosterSeat has no price field.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityAssessment",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#is_strong_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterSeat"
  ]
}
```

## Implementation Notes

TASK-6622 supplies CheapModelIdentity and policy ceilings. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Add routing_band and is_cheap_seat alongside is_strong_seat. Normalize native backend, compare exact effective model pairs, and evaluate all scored metrics. Keep selection unchanged. Band calculation must be independent of health, preference and live pricing.
3. Use policy.bands to identify scored keys. Require complete metrics and component points before checking total_points. Raise ValueError on an inconsistent standard assessment so the planner can reassess.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `def eligible_seats(` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py)
# MODIFY — `def eligible_seats(` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276)
# Scope: is_strong_seat at 257
def routing_band(assessment: ComplexityAssessment, policy: ComplexityPolicy) -> Literal["trivial", "cheap_eligible", "plain_only"] | None:
    """Apply §2 to validated evidence. Fail closed on inconsistent scored metrics."""

def is_cheap_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:
    """Match only the effective normalized backend and deployed model."""
# FILL IN: No policy, complex and unknown yield null. Reject inconsistent standard evidence for reassessment. Accept not_applicable. Prefer zero only when fully measured. Positive scores require a configured admitting ceiling and no two-point metric.
```

**Why**: Band calculation must be independent of health, preference and live pricing.

### FILL IN checklist

- [ ] No policy, complex and unknown yield null. Reject inconsistent standard evidence for reassessment. Accept not_applicable. Prefer zero only when fully measured. Positive scores require a configured admitting ceiling and no two-point metric.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] No policy, complex and unknown yield null. Reject inconsistent standard evidence for reassessment. Accept not_applicable. Prefer zero only when fully measured. Positive scores require a configured admitting ceiling and no two-point metric.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`

## Test Specification

Check a legitimate N/A zero, missing and unknown evidence, positive scores, hard limits, per-entry zero override and two-point veto. Verify no routing change.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6625
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 13a4c1c7627c15bd894fa6c8b7a767edf47eef48
- Closed at (UTC): 2026-12-19T02:14:55+00:00
- Fix commits: 13a4c1c7627c15bd894fa6c8b7a767edf47eef48

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 1 · Duration: 106s · Tokens: 1151092 in / 4610 out. Review fix: missing component points raise; feedback coder-feedback:16cb1c89dac286693dddafaf |
