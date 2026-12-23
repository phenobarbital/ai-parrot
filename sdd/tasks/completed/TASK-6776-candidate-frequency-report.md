# TASK-6776: Report candidate frequencies across worktrees

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6774
**Assigned-to**: unassigned

## Context

Extend CoderReviewReport with an empty-by-default utility_candidates list. Use validated candidate records from the shared ledger in CoderReviewStore._report; report() already offloads it. See spec §3 and §5. TASK-6774 supplies UtilityCandidate and its validated replay.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

Deliver report candidate frequencies across worktrees. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py` | MODIFY | Report candidate frequencies across worktrees |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import asyncio`
- `from typing import Annotated, Literal`
- `from pydantic import BaseModel, ConfigDict, Field, ValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py:67` — `class CoderReviewReport(BaseModel):`
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py:100` — `def _report(self) -> CoderReviewReport:`

### Does NOT Exist

UtilityCandidate and coder_record_candidate are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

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

1. Extend CoderReviewReport with an empty-by-default utility_candidates list. Use validated candidate records from the shared ledger in CoderReviewStore._report; report() already offloads it.
2. Group by action. Emit action, self count, fallback count and distinct feature count. Sort by descending total count then action. Leave rows, limitation and all review denominators intact.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py` (MODIFY)

Verbatim anchor at line 67, 1 exact occurrence.

```text
class CoderReviewReport(BaseModel):
```

Apply the ordered edits above within this module. Keep report() asynchronous and run replay in _report.

### FILL IN checklist

- [ ] Duplicate actions do not inflate counts. Different features contribute once each per action.
- [ ] Empty and legacy ledgers preserve typed report access and empty candidate output.

## Acceptance Criteria

- [ ] Duplicate actions do not inflate counts. Different features contribute once each per action.
- [ ] Empty and legacy ledgers preserve typed report access and empty candidate output.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py::test_review_metrics_include_clean_deliveries_and_deduplicate_commits`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6776
- Feature: sdd-coder-utility-seat
- Implementation SHA: b454b209f3ca49e411ac4f1faa0c8febb7ca2877
- Closed at (UTC): 2026-12-23T01:16:01+00:00
- Fix commits: f9b3936058a14d97b71b7f0ab0c9e9fdf9cb3313

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_notes | coder-feedback:109a06e3a0a192fdc2f811ea - counts now per recorded action |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 235s · Tokens: n/a |
