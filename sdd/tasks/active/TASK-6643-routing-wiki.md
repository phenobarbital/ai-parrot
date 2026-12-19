# TASK-6643: Documentation — wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6627, TASK-6638, TASK-6639, TASK-6642
**Assigned-to**: unassigned

## Context

Operators need a reproducible procedure for increasing ceilings after measuring outcomes. See §3 M3 defaults and §5 AC6.

## Scope

**Ladder**: R6 · reuses §6 MODIFY both `strong_models` anchors and roster page · est. 12 LOC across M3 defaults · YAML and documentation · AC6

Use sdd/templates/techwiki-page.md to update roster roles, exact pairs, per-model overrides, measured zeroes, warnings, retry handoffs and examples. Document the report denominator, incomplete cases, 12-sample minimum and offline calibration.

**NOT in scope**: Changing runtime logic or automatic calibration.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Documentation — wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No imports. Preserve the existing file format.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276` — `def eligible_seats( assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy ) -> List[RosterSeat]:`
- `scripts/analyze_sdd_coder_usage.py:33` — `def load_rows(root: Path) -> pd.DataFrame:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:319` — `async def coder_plan( self, feature: str, worktree: str, execution_id: str, response_mode: Literal["full", "compact"] = "full" ) -> CoderResult:`

### Does NOT Exist

No dynamic ceiling tuning or utility operation in this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats",
    "sym:scripts/analyze_sdd_coder_usage.py#load_rows",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_plan"
  ]
}
```

## Implementation Notes

TASK-6627 supplies success_by_score report. TASK-6638 supplies compact plan bands. TASK-6639 supplies worker retry and observation instructions. TASK-6642 supplies shipped cheap_models YAML. Use sdd/templates/techwiki-page.md. Preserve existing links and page metadata.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Use sdd/templates/techwiki-page.md to update roster roles, exact pairs, per-model overrides, measured zeroes, warnings, retry handoffs and examples. Document the report denominator, incomplete cases, 12-sample minimum and offline calibration. Operators need a reproducible procedure for increasing ceilings after measuring outcomes.
3. Keep the documented default at zero and show that an explicit model override of zero wins even when the global ceiling rises. Include the analyzer invocation with --root artifacts/logs/sdd-coder-usage.
4. Exercise the cases below to catch regressions in AC6.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `## The roster` wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md)
# MODIFY — `## The roster` (verified: wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:72)
## The roster
### Seat configuration
### Measured bands and ceiling overrides
### Retry examples and exhaustion
### Reading first-attempt success and sample gaps
# FILL IN: Explain empty-policy behavior, strong restrictions, cross-kind fallback and worker authority. Include one valid YAML example and the analyzer command. Verify the page against the spec.
```

**Why**: Operators need a reproducible procedure for increasing ceilings after measuring outcomes.

### FILL IN checklist

- [ ] Explain empty-policy behavior, strong restrictions, cross-kind fallback and worker authority. Include one valid YAML example and the analyzer command. Verify the page against the spec.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Explain empty-policy behavior, strong restrictions, cross-kind fallback and worker authority. Include one valid YAML example and the analyzer command. Verify the page against the spec.
- [ ] `parrot sdd techwiki check --spec sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md --root .` passes.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`

## Test Specification

Verify the documented YAML matches both shipped examples and the retry table includes busy, missing and suspended seats.

Required documentation check: `parrot sdd techwiki check --spec sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md --root .`.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note

Pending finalization.
