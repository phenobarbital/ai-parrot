# TASK-6787: Verify call receipts and priced baseline comparisons

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6780, TASK-6782, TASK-6783
**Assigned-to**: unassigned

## Context

Add deterministic utility ledger fixtures. Verify per-category replay, safe malformed-record handling, stable sort ties, nullable usage and distinct terminal versus started counts. Run competing reservations from the same feature and test interrupted starts and storage failures. See spec §3 and §5. TASK-6780 supplies shared candidate fixtures and test_feedback.py. TASK-6782 supplies typed utility call summaries. TASK-6783 supplies feature reservation and observability cost checks.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver verify call receipts and priced baseline comparisons. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` | MODIFY | Verify call receipts and priced baseline comparisons |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import pytest`
- `from pydantic import ValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py:226` — `async def test_review_metrics_include_clean_deliveries_and_deduplicate_commits(store: CoderFeedbackStore) -> None:`
- `packages/ai-parrot/src/parrot/observability/cost/calculator.py:274` — `def price_call(`

### Does NOT Exist

UtilityCall and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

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

1. Add deterministic utility ledger fixtures. Verify per-category replay, safe malformed-record handling, stable sort ties, nullable usage and distinct terminal versus started counts. Run competing reservations from the same feature and test interrupted starts and storage failures.
2. Price comparable fixture worker-only and delegated runs using observed input/output/cache categories and exact provider/model prices. Include worker overhead and full fallback; exclude coder subagents from worker totals. Assert zero, unknown, exhausted and concurrently reserved allowances independently.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` (MODIFY)

Verbatim anchor at line 52, 1 exact occurrence.

```text
def test_feedback_accepts_brief_task_ids_only_in_the_known_shapes() -> None:
```

Apply the ordered edits above within this module.

### FILL IN checklist

- [ ] Unknown pricing or incomplete baseline prevents spending. Tests detect double-counted cache tokens or fallback omission.
- [ ] Duplicate receipts cannot change sums or original review denominators.

## Acceptance Criteria

- [ ] Unknown pricing or incomplete baseline prevents spending. Tests detect double-counted cache tokens or fallback omission.
- [ ] Duplicate receipts cannot change sums or original review denominators.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Run all new cases offline using the temporary fixtures in the blueprint.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6787
- Feature: sdd-coder-utility-seat
- Implementation SHA: 882f2a218226073e42a8274a9de8a5ceabd57686
- Closed at (UTC): 2026-12-23T15:23:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 328s · Tokens: n/a |
