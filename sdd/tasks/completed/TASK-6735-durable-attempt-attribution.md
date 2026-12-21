# TASK-6735: Durable attempt attribution for reviews and feedback

**Feature**: FEAT-1075 — Durable attempt attribution for reviews and feedback
**Spec**: `sdd/specs/fixgroup-e1b77632f6a1.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Single task owns the engine, evidence, telemetry and associated feedback regressions.
**Discovered-from**: `issue:fcc2dacb12d0`

## Context

FEAT-887 TASK-5608 could not record review after a new execution because engine `_feedback_sources` is the only attempt registry. Implement M1 from the feature spec.

## Scope

Persist engine-issued attribution for newly prepared native and settled MCP attempts outside worktrees through the existing evidence store. Key records by attempt UID, retain feature ID, canonical worktree, task, backend, actual model and originating execution. Reuse the evidence module's safe atomic publication and lock primitives and validate UID/path confinement. A conflicting duplicate must fail closed; identical records are idempotent. Persist before exposing the attempt as reviewable where practical; handle write failure without leaking native reservations or concealing successful delivery.

Both review and feedback use one identity-check path. Keep the existing in-memory fast path and reject known mismatches. On a cache miss read the durable identity and compare every scope field, with historical per-feature attempt telemetry as a fallback only for pre-change attempts when available. Validate typed telemetry rows, match feature/task/UID/backend/actual model (`resolved_model or configured_model`), and reject conflicting candidates rather than trust caller metadata. A missing or corrupt durable source cannot authorize a review. For historical telemetry lacking worktree identity, verify the current resolved feature/task belongs to the repository scope before accepting, and document the limitation. Do not equate the reviewing execution with the delivery execution. Preserve caller execution checks, recovery-cause restrictions, checked-pattern evidence, reachable review-fix commit validation and unknown feedback exposure when context is missing. All read/write I/O must run off the event loop.


## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Persist and validate attempt identity |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py` | MODIFY | Durable identity storage, confined read and atomic write |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` | MODIFY | Typed historical attempt lookup |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` | MODIFY | Restart, mismatched identity and historical evidence regression tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine, CoderFailure
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore
from parrot.flows.dev_loop.sdd_coder.telemetry import AttemptUsageRow, feature_file_name
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback
from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview
```

### Existing Signatures to Use

- `engine.py:3524` — `record_feedback(feature, worktree, feedback, execution_id=None)`.
- `engine.py:3580` — `record_review(feature, worktree, review, execution_id=None)`.
- `engine.py:3378` and `5797` populate `_feedback_sources` for native and MCP attempts, respectively. MCP identity uses `record.resolved_model or record.model`.
- `engine.py:2290` `_resolve_feature` resolves a canonical worktree and index feature ID.
- `engine.py:797` creates `ExecutionEvidenceStore(durable_root)` independently of opt-in telemetry.
- `evidence.py:154` `ExecutionEvidenceStore` owns durable root, confinement, atomic publishing and interprocess locking.
- `telemetry.py:43` `AttemptUsageRow` stores feature/task/attempt/backend/configured_model/resolved_model/execution_id; `feature_file_name(feature_id)` validates path input.
- `test_feedback.py:299` existing review artifact test provides the git sandbox fixture and native dispatch pattern.

### Does NOT Exist

- There is no durable lookup API on `ExecutionEvidenceStore` for attempt attribution today.
- `CoderTelemetrySink` has no lookup API, and telemetry is opt-in. A telemetry-only solution cannot cover new attempts when telemetry is disabled.


## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_feedback",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.record_review",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reserve_native_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._run_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._resolve_feature",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py#ExecutionEvidenceStore",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#AttemptUsageRow",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#feature_file_name",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py#test_record_review_publishes_review_artifact"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the evidence store with an immutable per-attempt identity record. Reuse its lock and atomic-write primitives because concurrent engines must not overwrite identity.
2. Add a typed historical telemetry lookup bounded to the requested feature file; use the existing safe filename helper and typed row validation.
3. Persist identity at the two existing `_feedback_sources` registration sites; validate native and MCP attribution with a shared async helper in both review and feedback entry points.
4. Exercise fresh-engine, same-process and historical paths in the existing feedback tests, including wrong attribution and recording a review artifact without redispatch.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py`

```python
# MODIFY at class ExecutionEvidenceStore: (verified: evidence.py:154; occurrences: 1)
async def record_attempt_identity(self, *, attempt_uid: str, feature_id: str, worktree: str, task_id: str, backend: str, model: str, execution_id: str) -> None:
    """Persist immutable engine-issued attempt attribution."""
    # FILL IN: UID confinement, typed identity, atomic/idempotent publication per AC.

async def read_attempt_identity(self, attempt_uid: str) -> dict[str, str] | None:
    """Load a validated durable attribution record by UID."""
    # FILL IN: controlled missing/corrupt record semantics per AC.
```

Why: reuse the existing always-on durable evidence root and filesystem safety primitives.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py`

```python
# AFTER class AttemptUsageRow(BaseModel): (verified: telemetry.py:43; occurrences: 1)
# Add module-level typed reader after the model definitions.
# FILL IN: validated feature file, streaming read and unambiguous exact UID rows; use asyncio.to_thread at call site.
```

Why: existing deliveries predate durable identity records and may be represented in historical telemetry.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# MODIFY record_feedback and record_review (verified: engine.py:3524,3580; occurrences: 1 each)
# Preserve both method signatures and existing downstream validation.
# FILL IN: one private async check using in-memory source, durable identity then historical telemetry.
# MODIFY _reserve_native_attempt and _run_attempt (verified: engine.py:3261,5434; occurrences: 1 each)
# FILL IN: persist exactly the identity used in the existing cache, with scope and execution;
# preserve native reservation cleanup and MCP settlement even on persistence failure.
```

Why: authorization remains based on engine-issued evidence, and reviewing execution may differ from originating execution.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py`

```python
# AFTER test_record_review_publishes_review_artifact (verified: test_feedback.py:299; occurrences: 1)
# FILL IN: restart tests using git_sandbox_feature and noop_probe; explicitly begin a new execution
# and check the returned review artifact, then repeat for feedback and MCP identity.
# Add historical telemetry fixture and negative tests per acceptance criteria.
```

Why: a test that reuses the same engine will never exercise the original cache-miss bug.

### FILL IN checklist

- Verify durable root, exact attribution and conflict semantics.
- Preserve current rejection paths, recovery cause and checked-pattern evidence.
- Exercise both delivery paths with telemetry disabled; cover legacy rows separately.
- Run all feedback tests and confirm durable review reference.

## Acceptance Criteria

- Fresh engine with same durable root can review a prior native and MCP delivery and obtain a durable `review_ref` under a new reviewing execution.
- Feedback for the same delivery succeeds across restart, and retains existing recovery-cause restrictions.
- Unknown UID, wrong feature/worktree/task/backend/model, corrupt and conflicting records fail closed. Actual model wins over configured model.
- Existing historical attempt rows can authenticate a matching delivery when telemetry exists; absence of evidence fails closed. New identity persistence works with telemetry disabled.
- Existing same-engine review and feedback behaviors, checked-pattern guard and commit validation pass; no provider call or redispatch is needed for review.


## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py -q`

## Agent Instructions

Read the spec, verify anchors at implementation HEAD, preserve concurrent work, implement only declared files, run the validation command and report verified delivery evidence. Close by `$sdd-done FEAT-1075` after merge.

## Completion Note

- Task: TASK-6735
- Feature: fixgroup-e1b77632f6a1
- Implementation SHA: 02f01f618f23bc5e6d3910bd8dbfa326ab5f3d74
- Closed at (UTC): 2026-12-21T23:14:39+00:00
- Fix commits: 02f01f618f23bc5e6d3910bd8dbfa326ab5f3d74

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fix | Attempt registration moved ahead of the durable identity write (FEAT-1050 M5); regression test added. Feedback coder-feedback:c3fdc255e11ed864eba70727. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 478s · Tokens: n/a |
| validation | test_feedback.py: 43 passed on final HEAD; lint check clean. |

**Post-close review fixes** (31d8111ad7eae5799064a3eda6a5bd14ff4e5e84): independent code review found a cross-feature cache hit, a leaked sub-worktree on identity-write failure and native dispatch blocked without a durable store; all fixed with tests. Feedback coder-feedback:3a7d385a1cc083f6e21cd802, coder-feedback:8a1c3923d7758b9d95356b29. Final HEAD: merge-tier 46 passed; 826 related tests passed with 2 load-dependent failures in test_engine_dispatch.py, which passed on rerun (101 passed). Deferred: issue:02ac9d948afb, issue:941a24e63253, issue:a132ee07b65a.
