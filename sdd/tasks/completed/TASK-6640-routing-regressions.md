# TASK-6640: Verify score eligibility, preference and pool diagnostics

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6632, TASK-6633
**Assigned-to**: unassigned

## Context

A truth table catches drift between the policy, planner and assigner. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Extend fake-policy and roster coverage for duplicates, unknown and N/A evidence, zero override, positive eligibility, a two-point component, unavailable identities and simultaneous warnings.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py` | MODIFY | Exercise the classification matrix with zero overrides, missing and not_applicable metrics, aliases and hard limits. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | Force duplicate preferred labels, exhaustion and plain fallback in the same chunk. Compare rotation with no preferred labels. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` | MODIFY | Compare missing identities, strong-only, cheap-only and mixed capacity, including simultaneous warnings. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py:11` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py:14` — `from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py:15` — `from parrot.flows.dev_loop.sdd_coder.models import CoderJob, PlannedTask, RosterConfig, RosterSeat`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py:21` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityContract, ComplexityEvidence, ComplexityPolicy, ComplexityTarget, MetricEvidence, StrongModelIdentity`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py:5` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py:8` — `from parrot.flows.dev_loop.sdd_coder import ChunkAssigner, RosterConfig, RosterProbe, RosterSeat, available_seats`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py:9` — `from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats, eligible_seats_for_tier, is_strong_seat`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py:10` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityContract, ComplexityEvidence, ComplexityPolicy, StrongModelIdentity`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py:7` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py:8` — `from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py:12` — `from parrot.flows.dev_loop.sdd_coder.pool import ExecutionPool, SeatBusyError`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103` — `class ComplexityPolicy(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276` — `def eligible_seats( assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy ) -> List[RosterSeat]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:360` — `def assign( self, wave: List[TaskRef], task_files: Dict[str, str], *, eligible_labels: Optional[Dict[str, Set[str]]] = None, ) -> List[PlanChunk]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:299` — `def _roster_warnings(self) -> List[str]:`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py:177` — `async def test_complex_task_blocked_without_strong_models( git_sandbox_feature, weak_roster, noop_probe, strong_policy, monkeypatch ):`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py:35` — `def test_assign_distinct_seats_per_chunk(tasks, seats):`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py:82` — `async def test_pool_private_state(mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list) -> None:`

### Does NOT Exist

No seat-local price or tier attribute. Match policy identity.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner.assign",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool._roster_warnings",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py#test_complex_task_blocked_without_strong_models",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py#test_assign_distinct_seats_per_chunk",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py#test_pool_private_state"
  ]
}
```

## Implementation Notes

TASK-6632 supplies ExecutionPool warnings. TASK-6633 supplies planned routing bands and preference. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Extend fake-policy and roster coverage for duplicates, unknown and N/A evidence, zero override, positive eligibility, a two-point component, unavailable identities and simultaneous warnings. A truth table catches drift between the policy, planner and assigner.
3. Test the public band and eligibility contracts through the existing fixtures. Use explicit scores rather than inferring scores from seat names.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `async def test_complex_task_blocked_without_strong_models(` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py)
# MODIFY — `async def test_complex_task_blocked_without_strong_models(` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py:177)
# Scope: test_complex_task_blocked_without_strong_models at 177
# Extend coverage beside async def test_complex_task_blocked_without_strong_models( git_sandbox_feature, weak_roster, noop_probe, strong_policy, monkeypatch ):
# FILL IN: Exercise the classification matrix with zero overrides, missing and not_applicable metrics, aliases and hard limits.
```

**Why**: A truth table catches drift between the policy, planner and assigner. Exercise the classification matrix with zero overrides, missing and not_applicable metrics, aliases and hard limits.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `def test_assign_distinct_seats_per_chunk(tasks, seats):` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py)
# MODIFY — `def test_assign_distinct_seats_per_chunk(tasks, seats):` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py:35)
# Scope: test_assign_distinct_seats_per_chunk at 35
# Extend coverage beside def test_assign_distinct_seats_per_chunk(tasks, seats):
# FILL IN: Force duplicate preferred labels, exhaustion and plain fallback in the same chunk. Compare rotation with no preferred labels.
```

**Why**: A truth table catches drift between the policy, planner and assigner. Force duplicate preferred labels, exhaustion and plain fallback in the same chunk. Compare rotation with no preferred labels.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `async def test_pool_private_state(mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list) -> None:` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py)
# MODIFY — `async def test_pool_private_state(mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list) -> None:` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py:82)
# Scope: test_pool_private_state at 82
# Extend coverage beside async def test_pool_private_state(mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list) -> None:
# FILL IN: Compare missing identities, strong-only, cheap-only and mixed capacity, including simultaneous warnings.
```

**Why**: A truth table catches drift between the policy, planner and assigner. Compare missing identities, strong-only, cheap-only and mixed capacity, including simultaneous warnings.

### FILL IN checklist

- [ ] Assert empty-policy parity, deterministic cyclic preference and same-chunk plain fallback. Check both strong-only and no-strong rosters, per-model veto and post-probe identity.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Assert empty-policy parity, deterministic cyclic preference and same-chunk plain fallback. Check both strong-only and no-strong rosters, per-model veto and post-probe identity.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py -q`

## Test Specification

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py` — Exercise the classification matrix with zero overrides, missing and not_applicable metrics, aliases and hard limits.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` — Force duplicate preferred labels, exhaustion and plain fallback in the same chunk. Compare rotation with no preferred labels.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` — Compare missing identities, strong-only, cheap-only and mixed capacity, including simultaneous warnings.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6640
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: aca7cb609d8d81166785117e40d2f8b5f2bdc966
- Closed at (UTC): 2026-12-19T04:15:06+00:00
- Fix commits: e87f4a8da0bbca5221bf3e9c2ab4da08de8193e1

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 548 · Tokens: 3669081 in / 19975 out |
