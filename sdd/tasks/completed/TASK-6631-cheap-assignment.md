# TASK-6631: Prefer unused cheap seats and enforce individual ceilings

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6625
**Assigned-to**: unassigned

## Context

Preference is a subset of permission and must never bypass the ceiling. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Filter standard seats by exact effective identity and individual ceiling using an explicit None check. Extend assign with preferred_labels. Scan unused preferred intersected with allowed before the ordinary allowed pass. Keep the cyclic cursor deterministic.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | Prefer unused cheap seats and enforce individual ceilings |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:12` — `from typing import Any, Awaitable, Callable, Dict, List, Optional, Set`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:15` — `from parrot.flows.dev_loop.task_scheduler import TaskRef`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:16` — `from parrot.flows.dev_loop.sdd_coder.models import PlanChunk, PlannedTask, RosterConfig, RosterSeat, SeatProbeResult`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:17` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityPolicy`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103` — `class ComplexityPolicy(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276` — `def eligible_seats( assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy ) -> List[RosterSeat]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:360` — `def assign( self, wave: List[TaskRef], task_files: Dict[str, str], *, eligible_labels: Optional[Dict[str, Set[str]]] = None, ) -> List[PlanChunk]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:431` — `def _next_seat(self, used_labels: Set[str], allowed: Optional[Set[str]]) -> Optional[RosterSeat]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:392` — `class PlannedTask(BaseModel):`

### Does NOT Exist

No preferred_labels argument at base. Expert tier selection is separate.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner.assign",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner._next_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#PlannedTask"
  ]
}
```

## Implementation Notes

TASK-6625 supplies routing_band and is_cheap_seat in roster.py. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Filter standard seats by exact effective identity and individual ceiling using an explicit None check. Extend assign with preferred_labels. Scan unused preferred intersected with allowed before the ordinary allowed pass. Keep the cyclic cursor deterministic. Preference is a subset of permission and must never bypass the ceiling.
3. At both seat searches in assign, try a nonempty intersection before the full allowed set. Preserve the existing cursor update only when closing the chunk. Never interpret an empty permission set as unrestricted.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `def eligible_seats(` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py)
# MODIFY — `def eligible_seats(` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276)
# Scope: eligible_seats at 276, ChunkAssigner.assign at 360, ChunkAssigner._next_seat at 431
def eligible_seats(assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy) -> List[RosterSeat]:
    """Filter in roster order with the same fail-closed ceiling used by admission."""

def assign(self, wave: List[TaskRef], task_files: Dict[str, str], *,
           eligible_labels: Optional[Dict[str, Set[str]]] = None,
           preferred_labels: Optional[Dict[str, Set[str]]] = None) -> List[PlanChunk]:
    """Try unused preferred ∩ allowed then unused allowed before closing a chunk."""
# FILL IN: An occupied cheap seat never closes a chunk with free plain capacity. Preserve empty allowed errors, one seat per chunk, restricted identities, expert tiers and empty-policy rotation.
```

**Why**: Preference is a subset of permission and must never bypass the ceiling.

### FILL IN checklist

- [ ] An occupied cheap seat never closes a chunk with free plain capacity. Preserve empty allowed errors, one seat per chunk, restricted identities, expert tiers and empty-policy rotation.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] An occupied cheap seat never closes a chunk with free plain capacity. Preserve empty allowed errors, one seat per chunk, restricted identities, expert tiers and empty-policy rotation.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py -q`

## Test Specification

Compare deterministic chunk ordering with and without preferred labels. Assert one seat per chunk and immediate fallback when preferred capacity is exhausted.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6631
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 53f7617d62d8b2440a8f3f731227e6ee73e2e8b8
- Closed at (UTC): 2026-12-19T03:50:11+00:00
- Fix commits: 53f7617d62d8b2440a8f3f731227e6ee73e2e8b8

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 555 · Tokens: 3582383 in / 10174 out |
