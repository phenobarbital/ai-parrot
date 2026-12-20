# TASK-6638: Keep routing bands visible in bounded worker responses

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6633, TASK-6637
**Assigned-to**: unassigned

## Context

Views must describe the routing decision without bypassing the compact response size limit. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Preserve routing_band in full and compact plan and attempt responses in the existing projection wrapper. Keep paging handles, evidence storage and response limits intact.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | Keep routing bands visible in bounded worker responses (target corrected at review: `toolkit._project` delegates to `views.project_response`) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:9` — `from typing import Any, Awaitable, Dict, List, Literal, Optional, Union`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:11` — `from pydantic import BaseModel, ValidationError`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:14` — `from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:15` — `from parrot.flows.dev_loop.sdd_coder.models import CoderBgStatusArgs, CoderBgWaitArgs, CoderCleanupArgs, CoderDeliveryReportArgs, CoderEndExecutionArgs, CoderError, CoderFeedbackReportArgs, CoderJob, CoderJobView, CoderMergeArgs, CoderPlanArgs, CoderPlanRequestArgs, CoderPrepareNativeArgs, CoderReadArtifactArgs, CoderRecordFeedbackArgs, CoderRecordNativeObservationArgs, CoderRecordReviewArgs, CoderRecoveryReportArgs, CoderResolveRecoveryArgs, CoderResult, CoderRunChunkArgs, CoderRunValidationArgs, CoderStatusArgs, CoderTaskContextArgs, CoderWaitArgs, RecoveryResolution, RosterConfig, SuspendModelArgs`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:392` — `class PlannedTask(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:451` — `class AttemptRecord(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:296` — `async def _project(self, payload: BaseModel, mode: Literal["full", "compact"], execution_id: str) -> Dict[str, Any]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:319` — `async def coder_plan( self, feature: str, worktree: str, execution_id: str, response_mode: Literal["full", "compact"] = "full" ) -> CoderResult:`

### Does NOT Exist

No guaranteed compact band field. Do not extend the public projection API.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#PlannedTask",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#AttemptRecord",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit._project",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_plan"
  ]
}
```

## Implementation Notes

TASK-6633 supplies PlannedTask.routing_band in plans. TASK-6637 supplies toolkit.py retry envelope. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Preserve routing_band in full and compact plan and attempt responses in the existing projection wrapper. Keep paging handles, evidence storage and response limits intact. Views must describe the routing decision without bypassing the compact response size limit.
3. Preserve the 16 KiB compact response budget. Use existing evidence-backed paging if the band cannot fit inline. Keep the full payload recoverable and avoid mutating the cached plan.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderToolkit(AbstractToolkit):` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py)
# MODIFY — `class SddCoderToolkit(AbstractToolkit):` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:84)
# Scope: SddCoderToolkit._project at 296, SddCoderToolkit.coder_plan at 319
# Existing: async def _project(self, payload: BaseModel, mode: Literal["full", "compact"], execution_id: str) -> Dict[str, Any]:
# Existing: async def coder_plan( self, feature: str, worktree: str, execution_id: str, response_mode: Literal["full", "compact"] = "full" ) -> CoderResult:
# FILL IN: Both response modes expose matching bands for returned tasks and attempts. Oversize replies retain the bounded projection and recoverable full source.
```

**Why**: Views must describe the routing decision without bypassing the compact response size limit.

### FILL IN checklist

- [ ] Both response modes expose matching bands for returned tasks and attempts. Oversize replies retain the bounded projection and recoverable full source.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Both response modes expose matching bands for returned tasks and attempts. Oversize replies retain the bounded projection and recoverable full source.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

## Test Specification

Compare full and compact responses for all bands, null and a result large enough to trigger paging.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6638
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: a7d94ffa30263ce2464541c661e7b49da920fd40
- Closed at (UTC): 2026-12-19T05:45:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: minimax · Backend: nova · Model: minimax.minimax-m2.5 · Attempts: 2 · Duration: 613 · Tokens: 3299648 in / 10600 out |
