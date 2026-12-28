# TASK-6637: Register scoped native retry on the coder toolkit

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6636
**Assigned-to**: unassigned

## Context

The toolkit is the worker trust boundary. No new public schema class is needed. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Define a private strict CoderPrepareNativeArgs derivative with required nonblank attempt_uid in toolkit.py. Register coder_retry_native in the existing argument map and wrap the scoped engine coroutine with _run.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | Register scoped native retry on the coder toolkit |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` | MODIFY | Added at review: `EXPECTED_TOOLS` must list the new `coder_retry_native` tool (commit 375d2b923e) |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:9` — `from typing import Any, Awaitable, Dict, List, Literal, Optional, Union`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:11` — `from pydantic import BaseModel, ValidationError`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:14` — `from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:15` — `from parrot.flows.dev_loop.sdd_coder.models import CoderBgStatusArgs, CoderBgWaitArgs, CoderCleanupArgs, CoderDeliveryReportArgs, CoderEndExecutionArgs, CoderError, CoderFeedbackReportArgs, CoderJob, CoderJobView, CoderMergeArgs, CoderPlanArgs, CoderPlanRequestArgs, CoderPrepareNativeArgs, CoderReadArtifactArgs, CoderRecordFeedbackArgs, CoderRecordNativeObservationArgs, CoderRecordReviewArgs, CoderRecoveryReportArgs, CoderResolveRecoveryArgs, CoderResult, CoderRunChunkArgs, CoderRunValidationArgs, CoderStatusArgs, CoderTaskContextArgs, CoderWaitArgs, RecoveryResolution, RosterConfig, SuspendModelArgs`
- Add Field to the pydantic import at toolkit.py:11, verified at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:13`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:893` — `class CoderPrepareNativeArgs(_Args):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:803` — `class CoderResult(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1785` — `async def record_native_observation( self, feature: str, worktree: str, execution_id: str, observation: dict[str, object], ) -> EvidenceRef:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:84` — `class SddCoderToolkit(AbstractToolkit):`

### Does NOT Exist

No coder_retry_native or corresponding public schema. Use the private argument model.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderPrepareNativeArgs",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_native_observation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit"
  ]
}
```

## Implementation Notes

TASK-6636 supplies native failure continuation. Keep all changes within declared targets and reuse existing fixtures.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Define a private strict CoderPrepareNativeArgs derivative with required nonblank attempt_uid in toolkit.py. Register coder_retry_native in the existing argument map and wrap the scoped engine coroutine with _run. The toolkit is the worker trust boundary. No new public schema class is needed.
3. Add the private argument model at module scope. Reject whitespace-only UIDs and register the operation beside coder_prepare_native. Forward the normalized identity to the engine under the normal CoderResult envelope.
4. Exercise the cases below to catch regressions in AC3–5.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fxc `class SddCoderToolkit(AbstractToolkit):` packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py)
# MODIFY — `class SddCoderToolkit(AbstractToolkit):` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:84)
# Scope: SddCoderToolkit at 84
class _RetryNativeArgs(CoderPrepareNativeArgs):
    """Require the identity issued by native preparation."""
    attempt_uid: str = Field(min_length=1)

# Add to SddCoderToolkit.arg_models
"coder_retry_native": _RetryNativeArgs,

async def coder_retry_native(self, feature: str, worktree: str, task_id: str,
                             execution_id: str, attempt_uid: str) -> CoderResult:
    """Resume once after verified native failure. Reject foreign, live or stale UIDs before mutation."""
    return await self._run(
        "coder_retry_native",
        self._engine._retry_native(feature, worktree, task_id, execution_id, attempt_uid),
        exclusive=True,
    )
# FILL IN: Mismatched execution yields execution_scope_mismatch, unauthorized attempt yields attempt_not_found. Keep evidence references and paging intact. Never dispatch a native agent inside MCP.
```

**Why**: The toolkit is the worker trust boundary. No new public schema class is needed.

### FILL IN checklist

- [ ] Mismatched execution yields execution_scope_mismatch, unauthorized attempt yields attempt_not_found. Keep evidence references and paging intact. Never dispatch a native agent inside MCP.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] Mismatched execution yields execution_scope_mismatch, unauthorized attempt yields attempt_not_found. Keep evidence references and paging intact. Never dispatch a native agent inside MCP.
- [ ] Focused tests pass without network access or live dispatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

Probe schema and method dispatch with a missing UID, wrong execution and a verified terminal failure. A repeated request must return the original result.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6637
- Feature: sdd-coder-cheap-tier-utility-seat
- Implementation SHA: c9240f97d3c775154e569f5f792f4a82bef760bb
- Closed at (UTC): 2026-12-19T05:31:10+00:00
- Fix commits: 375d2b923e367589a8b23fef4653a0787ee8b08b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 3 · Duration: 533 · Tokens: 5677229 in / 22562 out |
