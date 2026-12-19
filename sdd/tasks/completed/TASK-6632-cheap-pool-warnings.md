# TASK-6632: Report unmatched cheap identities and missing plain capacity

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6625
**Assigned-to**: unassigned

## Context

Independent warnings let operators diagnose a blocked high-score task even without a strong tier. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Accumulate warnings for each missing configured cheap pair and rosters whose only non-strong seats are cheap. Check effective available seats. Preserve existing strong warnings without returning early when strong_models is empty.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | Report unmatched cheap identities and missing plain capacity |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:14` — `from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:27` — `from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:28` — `from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, eligible_seats, is_strong_seat`
- After TASK-6625, import the required is_cheap_seat or routing_band helper from parrot.flows.dev_loop.sdd_coder.roster beside is_strong_seat.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:257` — `def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:299` — `def _roster_warnings(self) -> List[str]:`

### Does NOT Exist

No cheap-capacity diagnostics. A missing strong tier currently short-circuits warnings.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#is_strong_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool._roster_warnings"
  ]
}
```

## Implementation Notes

TASK-6625 supplies is_cheap_seat. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Accumulate warnings for each missing configured cheap pair and rosters whose only non-strong seats are cheap. Check effective available seats. Preserve existing strong warnings without returning early when strong_models is empty. Independent warnings let operators diagnose a blocked high-score task even without a strong tier.
3. Check normalized available pairs once per policy entry, without acquiring reservations. Keep the existing no-strong warning and evaluate cheap capacity independently.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class ExecutionPool:` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py)
# MODIFY — `class ExecutionPool:` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:91)
# Scope: ExecutionPool._roster_warnings at 299
# Existing: def _roster_warnings(self) -> List[str]:
# FILL IN: Mixed healthy rosters have no new warning. Missing cheap identities and plain-only starvation can both appear. Empty cheap configuration preserves previous warnings.
```

**Why**: Independent warnings let operators diagnose a blocked high-score task even without a strong tier.

### FILL IN checklist

- [ ] Mixed healthy rosters have no new warning. Missing cheap identities and plain-only starvation can both appear. Empty cheap configuration preserves previous warnings.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Mixed healthy rosters have no new warning. Missing cheap identities and plain-only starvation can both appear. Empty cheap configuration preserves previous warnings.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py -q`

## Test Specification

Assert warning contents for no strong seats, no plain seats, partial cheap availability, and empty cheap configuration.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6632
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: b51872aff0cd5ae0a67d8565e4c37d184493d525
- Closed at (UTC): 2026-12-19T02:29:36+00:00
- Fix commits: b51872aff0cd5ae0a67d8565e4c37d184493d525

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 1 · Duration: 191s · Tokens: 2166814 in / 13383 out. Review fix: warnings from available seats; feedback coder-feedback:da9e0a26df9a4c1ebccfd58c |
