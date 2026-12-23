# TASK-6782: Aggregate terminal utility calls and usage coverage

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6776, TASK-6781
**Assigned-to**: unassigned

## Context

Extend CoderReviewReport with an empty-by-default utility_calls list. Aggregate unique validated terminal events inside CoderReviewStore._report. Exclude started events from terminal counts. See spec §3 and §5. TASK-6776 supplies CoderReviewReport with candidate frequencies. TASK-6781 supplies UtilityCall terminal replay.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver aggregate terminal utility calls and usage coverage. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py` | MODIFY | Aggregate terminal utility calls and usage coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import asyncio`
- `from typing import Annotated, Literal`
- `from pydantic import BaseModel, ConfigDict, Field, ValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py:67` — `class CoderReviewReport(BaseModel):`
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py:100` — `def _report(self) -> CoderReviewReport:`

### Does NOT Exist

UtilityCall and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py#CoderReviewReport",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py#CoderReviewStore._report"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend CoderReviewReport with an empty-by-default utility_calls list. Aggregate unique validated terminal events inside CoderReviewStore._report. Exclude started events from terminal counts.
2. Group by operation, model, outcome and reason. Sum known input and output tokens separately and count missing values for each. Order by descending count then dimension keys with stable nullable ordering. Surface replay I/O failures.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py` (MODIFY)

Verbatim anchor at line 67, 1 exact occurrence.

```text
class CoderReviewReport(BaseModel):
```

Apply the ordered edits above within this module. Keep report() asynchronous and run replay in _report.

### FILL IN checklist

- [ ] Historical reports deserialize with empty utility lists.
- [ ] Missing usage stays distinguishable from measured zero; candidate/defect results are unaffected.

## Acceptance Criteria

- [ ] Historical reports deserialize with empty utility lists.
- [ ] Missing usage stays distinguishable from measured zero; candidate/defect results are unaffected.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py::test_review_metrics_include_clean_deliveries_and_deduplicate_commits`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6782
- Feature: sdd-coder-utility-seat
- Implementation SHA: 54030e59b9eb002400a9827ae722393b4404ea43
- Closed at (UTC): 2026-12-23T01:30:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 122s · Tokens: 95493 total |
