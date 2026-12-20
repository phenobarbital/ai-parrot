# TASK-6630: Verify score rows, calibration and native reconciliation

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6627, TASK-6629
**Assigned-to**: unassigned

## Context

These fixtures establish measurement correctness before the shipped roster changes. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Extend the existing synthetic fixtures. Cover null vs zero, secret exclusion, full line budget, first ordinal vs branch attempt, repeated outcomes and concurrent native finish/merge.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py` | MODIFY | Round-trip both historical and scored attempts. Include adversarial error text and check the maximum serialized byte count. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py` | MODIFY | Use temporary JSONL with repeated event_seq, failed first dispatches, 11/12 samples, gaps and mixed model identities. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py` | MODIFY | Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py:5` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py:9` — `from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py:10` — `from parrot.flows.dev_loop.sdd_coder.telemetry import MAX_LINE_BYTES, AttemptUsageRow, OutcomeRow, CoderTelemetrySink, build_attempt_row, feature_file_name, resolve_durable_root`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py:8` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py:10` — `from scripts.analyze_sdd_coder_usage import load_rows, bucket_of, recommend`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:15` — `import pytest`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:17` — `from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:18` — `from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:166` — `def build_attempt_row( record: AttemptRecord, *, feature_id: str, job_id: str, task_id: str, declared_files: Optional[int], spec_rows: "Optional[List[UsageRecord]]" = None, ) -> AttemptUsageRow:`
- `scripts/analyze_sdd_coder_usage.py:33` — `def load_rows(root: Path) -> pd.DataFrame:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1785` — `async def record_native_observation( self, feature: str, worktree: str, execution_id: str, observation: dict[str, object], ) -> EvidenceRef:`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py:38` — `def test_worst_case_fits_the_budget(self): # Every string field at max_length + 101 turns`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py:44` — `def test_latest_outcome_wins(self, tmp_path: Path):`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:48` — `async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:`

### Does NOT Exist

No live model or reliable historical score baseline. Use deterministic synthetic inputs.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#build_attempt_row",
    "sym:scripts/analyze_sdd_coder_usage.py#load_rows",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_native_observation",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py#TestRowShape.test_worst_case_fits_the_budget",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py#TestJoin.test_latest_outcome_wins",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py#test_observation_does_not_settle_attempt"
  ]
}
```

## Implementation Notes

TASK-6627 supplies success_by_score. TASK-6629 supplies native UID reconciliation. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Extend the existing synthetic fixtures. Cover null vs zero, secret exclusion, full line budget, first ordinal vs branch attempt, repeated outcomes and concurrent native finish/merge. These fixtures establish measurement correctness before the shipped roster changes.
3. Use temporary JSONL files and deterministic native observations to establish the measurement baseline independently of policy activation.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class TestRowShape:` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py)
# MODIFY — `class TestRowShape:` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py:33)
# Scope: TestRowShape.test_worst_case_fits_the_budget at 38
# Extend coverage beside def test_worst_case_fits_the_budget(self): # Every string field at max_length + 101 turns
# FILL IN: Round-trip both historical and scored attempts. Include adversarial error text and check the maximum serialized byte count.
```

**Why**: These fixtures establish measurement correctness before the shipped roster changes. Round-trip both historical and scored attempts. Include adversarial error text and check the maximum serialized byte count.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class TestJoin:` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py)
# MODIFY — `class TestJoin:` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py:41)
# Scope: TestJoin.test_latest_outcome_wins at 44
# Extend coverage beside def test_latest_outcome_wins(self, tmp_path: Path):
# FILL IN: Use temporary JSONL with repeated event_seq, failed first dispatches, 11/12 samples, gaps and mixed model identities.
```

**Why**: These fixtures establish measurement correctness before the shipped roster changes. Use temporary JSONL with repeated event_seq, failed first dispatches, 11/12 samples, gaps and mixed model identities.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:` packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py)
# MODIFY — `async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:` (verified: packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:48)
# Scope: test_observation_does_not_settle_attempt at 48
# Extend coverage beside async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:
# FILL IN: Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release.
```

**Why**: These fixtures establish measurement correctness before the shipped roster changes. Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release.

### FILL IN checklist

- [ ] Prove duplicate UID rejection, unknown usage, warning-only sink failure, no early release, 11 versus 12 samples, score gaps, two-point veto, rate regression and cheap share with plain fallback.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Prove duplicate UID rejection, unknown usage, warning-only sink failure, no early release, 11 versus 12 samples, score gaps, two-point veto, rate regression and cheap share with plain fallback.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py -q`

## Test Specification

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py` — Round-trip both historical and scored attempts. Include adversarial error text and check the maximum serialized byte count.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py` — Use temporary JSONL with repeated event_seq, failed first dispatches, 11/12 samples, gaps and mixed model identities.
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py` — Drive dispatched/finished evidence and conflicting replay against an issued reservation. Assert one row and no early release.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6630
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: f69872cdf35be27b95733e25b0e5eccbada9ed5e
- Closed at (UTC): 2026-12-19T03:42:12+00:00
- Fix commits: f69872cdf35be27b95733e25b0e5eccbada9ed5e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: minimax · Backend: nova · Model: minimax.minimax-m2.5 · Attempts: 1 · Duration: 226 · Tokens: 1436032 in / 13654 out |
