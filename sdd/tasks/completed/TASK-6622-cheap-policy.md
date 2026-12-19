# TASK-6622: Validate cheap model identities and ceilings

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

A policy with two tiers for one deployed identity would make admission ambiguous. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Add CheapModelIdentity beside StrongModelIdentity with forbidden extras, nonblank names and strict nonnegative integer max_points or None. Add cheap_models: tuple[CheapModelIdentity, ...] = () and cheap_max_points: int = 0 to ComplexityPolicy. Extend the existing identity validator across both sets.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | Validate cheap model identities and ceilings |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:8` — `from typing import Any, Dict, Literal, Optional, Tuple`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:10` — `from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103` — `class ComplexityPolicy(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:198` — `def _validate_strong_models(self) -> "ComplexityPolicy":`

### Does NOT Exist

No CheapModelIdentity or cheap_max_points exists. StrongModelIdentity.effort does not determine membership.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy._validate_strong_models"
  ]
}
```

## Implementation Notes

Independent policy validation in complexity_models.py. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Add CheapModelIdentity beside StrongModelIdentity with forbidden extras, nonblank names and strict nonnegative integer max_points or None. Add cheap_models: tuple[CheapModelIdentity, ...] = () and cheap_max_points: int = 0 to ComplexityPolicy. Extend the existing identity validator across both sets. A policy with two tiers for one deployed identity would make admission ambiguous.
3. Set extra="forbid" on CheapModelIdentity and validate max_points strictly at field level. Extend the existing seen map after validating strong models so overlaps cannot pass through a second independent set.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class ComplexityPolicy(BaseModel):` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py)
# MODIFY — `class ComplexityPolicy(BaseModel):` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103)
# Scope: ComplexityPolicy at 103, ComplexityPolicy._validate_strong_models at 198
class CheapModelIdentity(BaseModel):
    """Validate strict identity and optional nonnegative override before accepting policy."""
    model_config = ConfigDict(extra="forbid")
    canonical_model: str
    backend: str
    model: str
    max_points: int | None = Field(default=None, strict=True, ge=0)

# ComplexityPolicy fields
cheap_models: tuple[CheapModelIdentity, ...] = ()
cheap_max_points: int = Field(default=0, strict=True, ge=0)
# FILL IN: Reject duplicates, overlaps, booleans, fractions and negative values. Preserve explicit zero, legacy defaults and assessment vocabulary. Include fields in normal policy hashing.
```

**Why**: A policy with two tiers for one deployed identity would make admission ambiguous.

### FILL IN checklist

- [ ] Reject duplicates, overlaps, booleans, fractions and negative values. Preserve explicit zero, legacy defaults and assessment vocabulary. Include fields in normal policy hashing.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Reject duplicates, overlaps, booleans, fractions and negative values. Preserve explicit zero, legacy defaults and assessment vocabulary. Include fields in normal policy hashing.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py -q`

## Test Specification

Load old policy defaults, then try zero, true, 1.5, whitespace and duplicated native pairs. Verify assessment hashes only change with policy content.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6622
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 63c8b6743d4c9005d9971b922daecb329b926c75
- Closed at (UTC): 2026-12-19T02:02:49+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 298s · Tokens: 2664053 in / 13139 out. Attempt 1 rejected (undeclared test edit); salvaged; feedback coder-feedback:2502cbdca475495d116b2759 |
