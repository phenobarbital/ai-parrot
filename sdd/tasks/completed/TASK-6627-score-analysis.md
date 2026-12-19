# TASK-6627: Report first dispatch outcomes and offline ceilings

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6626
**Assigned-to**: unassigned

## Context

Merged-only consumption statistics cannot estimate first-attempt success. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Add success_by_score and report its table through the existing CLI output path from main. Consume load_rows UID joins and highest event_seq. Keep recommend and token cohorts separate. Group first dispatches by backend, effective model and score, including failures.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/analyze_sdd_coder_usage.py` | MODIFY | Report first dispatch outcomes and offline ceilings |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `scripts/analyze_sdd_coder_usage.py:19` — `import pandas as pd`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43` — `class AttemptUsageRow(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:84` — `class OutcomeRow(BaseModel):`
- `scripts/analyze_sdd_coder_usage.py:265` — `def main() -> int:`
- `scripts/analyze_sdd_coder_usage.py:33` — `def load_rows(root: Path) -> pd.DataFrame:`

### Does NOT Exist

No success_by_score. recommend filters to merged attempts.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "scripts/analyze_sdd_coder_usage.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#AttemptUsageRow",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#OutcomeRow",
    "sym:scripts/analyze_sdd_coder_usage.py#main",
    "sym:scripts/analyze_sdd_coder_usage.py#load_rows"
  ]
}
```

## Implementation Notes

TASK-6626 supplies AttemptUsageRow JSONL fields. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Add success_by_score and print its table from main. Consume load_rows UID joins and highest event_seq. Keep recommend and token cohorts separate. Group first dispatches by backend, effective model and score, including failures. Merged-only consumption statistics cannot estimate first-attempt success.
3. Feed the joined frame directly to success_by_score before any merged-only filtering. Treat no paired outcome as incomplete. Compare cheap first merges with all settled trivial first attempts.
4. Exercise the cases below to catch regressions in AC1–2.

### `scripts/analyze_sdd_coder_usage.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `def recommend(df: pd.DataFrame, *, max_tokens: int) -> pd.DataFrame:` scripts/analyze_sdd_coder_usage.py)
# MODIFY — `def recommend(df: pd.DataFrame, *, max_tokens: int) -> pd.DataFrame:` (verified: scripts/analyze_sdd_coder_usage.py:127)
# Scope: main at 265, load_rows at 33
def success_by_score(df: pd.DataFrame) -> pd.DataFrame:
    """Count complete first attempts, flag gaps and suppress unsupported ceilings."""
# FILL IN: Show merged numerator over settled attempts, trivial cheap-first share, escalations and separate incomplete, legacy and unscored counts. Without a cheap list report only a measured standard-zero baseline. Require 12 settled first attempts at every contiguous eligible score from zero and rate at least the zero baseline. Exclude two-point components and never write policy.
```

**Why**: Merged-only consumption statistics cannot estimate first-attempt success.

### FILL IN checklist

- [ ] Show merged numerator over settled attempts, trivial cheap-first share, escalations and separate incomplete, legacy and unscored counts. Without a cheap list report only a measured standard-zero baseline. Require 12 settled first attempts at every contiguous eligible score from zero and rate at least the zero baseline. Exclude two-point components and never write policy.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Show merged numerator over settled attempts, trivial cheap-first share, escalations and separate incomplete, legacy and unscored counts. Without a cheap list report only a measured standard-zero baseline. Require 12 settled first attempts at every contiguous eligible score from zero and rate at least the zero baseline. Exclude two-point components and never write policy.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py -q`

## Test Specification

Use mixed merged and failed outcomes, duplicate attempt IDs, repeated outcome sequences, cold starts and sparse scores. Confirm the pre-existing token table is unchanged.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6627
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: d2a50e1187c413b7541f8a51f0327e0cd14924a6
- Closed at (UTC): 2026-12-19T02:48:52+00:00
- Fix commits: d2a50e1187c413b7541f8a51f0327e0cd14924a6

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 161s · Tokens: 1083056 in / 5681 out. Review fix: report rewritten to the contract (test_usage_analysis.py 15 passed, run directly; the merge-tier selection was fully cached); feedback coder-feedback:65c97a380ba5570e5221ddae |
