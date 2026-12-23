# TASK-6780: Verify candidate-only rollout and ledger isolation

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6776, TASK-6778, TASK-6779
**Assigned-to**: unassigned

## Context

Add async regression tests alongside the existing replay tests. Use temporary ledger roots, deterministic UUIDs, two worktrees in one repository and an unrelated execution. Check acceptance/rejection of every candidate field and assert receipts on identical retries and conflicts. See spec §3 and §5. TASK-6776 supplies typed frequency report. TASK-6778 supplies candidate MCP entry point. TASK-6779 supplies candidate-only worker instructions.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

Deliver verify candidate-only rollout and ledger isolation. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` | MODIFY | Verify candidate-only rollout and ledger isolation |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import pytest`
- `from pydantic import ValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py:226` — `async def test_review_metrics_include_clean_deliveries_and_deduplicate_commits(store: CoderFeedbackStore) -> None:`

### Does NOT Exist

UtilityCandidate and coder_record_candidate are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py#test_review_metrics_include_clean_deliveries_and_deduplicate_commits"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add async regression tests alongside the existing replay tests. Use temporary ledger roots, deterministic UUIDs, two worktrees in one repository and an unrelated execution. Check acceptance/rejection of every candidate field and assert receipts on identical retries and conflicts.
2. Exercise candidate recording with provider access forbidden, malformed stored facts, append/read errors and safe warnings. Verify prompt parity, stable frequency ordering, feature counts, and unchanged typed review rows and limitation.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` (MODIFY)

Verbatim anchor at line 52, 1 exact occurrence.

```text
def test_feedback_accepts_brief_task_ids_only_in_the_known_shapes() -> None:
```

Apply the ordered edits above within this module.

### FILL IN checklist

- [ ] Offline tests detect a provider call during the candidate-only rollout.
- [ ] Tests distinguish missing evidence from empty reports and verify defect denominators.

## Acceptance Criteria

- [ ] Offline tests detect a provider call during the candidate-only rollout.
- [ ] Tests distinguish missing evidence from empty reports and verify defect denominators.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Run all new cases offline using the temporary fixtures in the blueprint.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6780
- Feature: sdd-coder-utility-seat
- Implementation SHA: 5d8665ce18aee3edff66e4faf4040d1065efc49f
- Closed at (UTC): 2026-12-23T14:29:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 305s · Tokens: 149643 |
