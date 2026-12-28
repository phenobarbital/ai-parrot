# TASK-6624: Attach measured routing evidence to attempt records

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6623
**Assigned-to**: unassigned

## Context

AttemptRecord feeds 41 downstream symbols and the JSONL projection needs a typed source. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Add optional score, classification, component map, routing band, seat tier and dispatch ordinal to AttemptRecord. Keep escalated_from and assessment_id. Validate positive ordinals, nonnegative totals and points from zero to two.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | Attach measured routing evidence to attempt records |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:10` — `from typing import Any, Dict, List, Literal, Optional, Tuple`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:13` — `from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:451` — `class AttemptRecord(BaseModel):`

### Does NOT Exist

No dispatch_ordinal on AttemptRecord. The branch attempt is not an ordinal.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#AttemptRecord"
  ]
}
```

## Implementation Notes

TASK-6623 supplies models.py. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Add optional score, classification, component map, routing band, seat tier and dispatch ordinal to AttemptRecord. Keep escalated_from and assessment_id. Validate positive ordinals, nonnegative totals and points from zero to two. AttemptRecord feeds 41 downstream symbols and the JSONL projection needs a typed source.
3. Leave actual scores optional for historical records. Keep classification constrained to the existing vocabulary. Never infer measured zero from a default.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class PlannedTask(BaseModel):` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py)
# MODIFY — `class PlannedTask(BaseModel):` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:392)
# Scope: AttemptRecord at 451
routing_band: Literal["trivial", "cheap_eligible", "plain_only"] | None = None
classification: Literal["standard", "complex", "unknown"] | None = None
total_points: int | None = Field(default=None, ge=0)
component_points: dict[str, int] | None = None
seat_tier: Literal["cheap", "plain", "strong"] | None = None
dispatch_ordinal: int | None = Field(default=None, ge=1)
# FILL IN: A legacy record keeps absent fields null. Measured zero differs from missing data. No branch number is converted into an ordinal.
```

**Why**: AttemptRecord feeds 41 downstream symbols and the JSONL projection needs a typed source.

### FILL IN checklist

- [ ] A legacy record keeps absent fields null. Measured zero differs from missing data. No branch number is converted into an ordinal.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] A legacy record keeps absent fields null. Measured zero differs from missing data. No branch number is converted into an ordinal.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py -q`

## Test Specification

Construct records with omitted fields and explicit zero. Reject negative scores, invalid component values and ordinal zero.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6624
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 8b80ce8ff19e45ed6470a61bba3064cc0b739b8f
- Closed at (UTC): 2026-12-19T02:18:29+00:00
- Fix commits: 7ae4c83ea01749caafb55a8a7f8eaf9c0f9d8c02, 8b80ce8ff19e45ed6470a61bba3064cc0b739b8f

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 2 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 193s · Tokens: 1309636 in / 5915 out. Review fixes: bound component points 0-2, document fields; feedback coder-feedback:b0b903deae33185b10187fa3 |
