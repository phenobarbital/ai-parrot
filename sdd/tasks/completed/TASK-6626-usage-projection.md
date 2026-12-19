# TASK-6626: Project scores into bounded attempt JSONL

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6624
**Assigned-to**: unassigned

## Context

Explicit allowlisting prevents telemetry from leaking task contents. See §3 M1 measurement and §5 AC1–2.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) · est. 145 LOC across M1 measurement · projection, native linkage, aggregation · AC1–2

Mirror the optional score fields and previous label on AttemptUsageRow. Copy only those fields in build_attempt_row. Keep per-metric values bounded, never include raw evidence, prompts or errors.

**NOT in scope**: Changing dispatch preference or shipping roster defaults.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` | MODIFY | Project scores into bounded attempt JSONL |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:17` — `from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Tuple`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:19` — `from pydantic import BaseModel, Field`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:21` — `from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord`
- TYPE_CHECKING import of UsageRecord at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:24`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43` — `class AttemptUsageRow(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:166` — `def build_attempt_row( record: AttemptRecord, *, feature_id: str, job_id: str, task_id: str, declared_files: Optional[int], spec_rows: "Optional[List[UsageRecord]]" = None, ) -> AttemptUsageRow:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:451` — `class AttemptRecord(BaseModel):`

### Does NOT Exist

No score columns on AttemptUsageRow at base. Do not copy model_dump output.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#AttemptUsageRow",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#build_attempt_row",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#AttemptRecord"
  ]
}
```

## Implementation Notes

TASK-6624 supplies AttemptRecord score fields. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Mirror the optional score fields and previous label on AttemptUsageRow. Copy only those fields in build_attempt_row. Keep per-metric values bounded, never include raw evidence, prompts or errors. Explicit allowlisting prevents telemetry from leaking task contents.
3. Keep MAX_LINE_BYTES at 8192. Copy component_points independently so mutating the source record cannot alter a row. Do not mark native unknown-token rows calibration eligible.
4. Exercise the cases below to catch regressions in AC1–2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class AttemptUsageRow(BaseModel):` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py)
# MODIFY — `class AttemptUsageRow(BaseModel):` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43)
# Scope: AttemptUsageRow at 43, build_attempt_row at 166
routing_band: Literal["trivial", "cheap_eligible", "plain_only"] | None = None
classification: Literal["standard", "complex", "unknown"] | None = None
total_points: int | None = Field(default=None, ge=0)
component_points: dict[str, int] | None = None
seat_tier: Literal["cheap", "plain", "strong"] | None = None
dispatch_ordinal: int | None = Field(default=None, ge=1)
escalated_from: str = ""

def build_attempt_row(record: AttemptRecord, *, feature_id: str, job_id: str, task_id: str,
                      declared_files: Optional[int], spec_rows: Optional[List[UsageRecord]] = None) -> AttemptUsageRow:
    """Allowlist validated score fields. Exclude source, errors, prompts and unknown token estimates."""
# FILL IN: Old JSONL validates, the line budget holds, unknown native token counters stay null, and zeroes survive serialization.
```

**Why**: Explicit allowlisting prevents telemetry from leaking task contents.

### FILL IN checklist

- [ ] Old JSONL validates, the line budget holds, unknown native token counters stay null, and zeroes survive serialization.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Old JSONL validates, the line budget holds, unknown native token counters stay null, and zeroes survive serialization.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py -q`

## Test Specification

Exercise old and enriched rows, worst-case encoded size and exclusion of sensitive record attributes.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6626
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: 31a15973b3eff478574edaa1f712a728b87a5631
- Closed at (UTC): 2026-12-19T02:35:21+00:00
- Fix commits: 31a15973b3eff478574edaa1f712a728b87a5631

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 (attempt 1 mistral.devstral-2-123b, salvaged: undeclared scratch files) · Attempts: 2 · Duration: 332s · Tokens: 1376526 in / 10432 out. Review fix: cap escalated_from |
