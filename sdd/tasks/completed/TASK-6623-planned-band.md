# TASK-6623: Carry a nullable routing band on planned tasks

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

This plan model has 67 downstream symbols. Keep its change additive and independent of assignment. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Append routing_band to PlannedTask with the nullable literal type below. Keep the existing assessment_id and serialized model defaults.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | Carry a nullable routing band on planned tasks |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:10` — `from typing import Any, Dict, List, Literal, Optional, Tuple`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:13` — `from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:392` — `class PlannedTask(BaseModel):`

### Does NOT Exist

No routing_band on PlannedTask. Never add a fourth classification.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#PlannedTask"
  ]
}
```

## Implementation Notes

Independent nullable plan field in models.py. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Append routing_band to PlannedTask with the nullable literal type below. Keep the existing assessment_id and serialized model defaults. This plan model has 67 downstream symbols. Keep its change additive and independent of assignment.
3. Use the existing Literal import. Keep new state on PlannedTask so assessment serialization and identity remain stable.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class PlannedTask(BaseModel):` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py)
# MODIFY — `class PlannedTask(BaseModel):` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:392)
# Scope: PlannedTask at 392
routing_band: Literal["trivial", "cheap_eligible", "plain_only"] | None = None
# FILL IN: Historical plan payloads validate without the new key. Only the three named bands or null validate.
```

**Why**: This plan model has 67 downstream symbols. Keep its change additive and independent of assignment.

### FILL IN checklist

- [ ] Historical plan payloads validate without the new key. Only the three named bands or null validate.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Historical plan payloads validate without the new key. Only the three named bands or null validate.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

Round-trip the old task shape and all three supported bands. Reject a classification string used as a band.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6623
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 63c8b6743d4c9005d9971b922daecb329b926c75
- Closed at (UTC): 2026-12-19T02:02:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 137s · Tokens: 133372 in / 2074 out |
