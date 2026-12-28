---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, ledger-fix, review, feedback]
docs:
  policy: none
---

# Feature Specification: Durable attempt attribution for reviews and feedback

**Feature ID**: FEAT-1075
**Date**: 2026-12-21
**Author**: agent:sdd-fix:5825afec
**Status**: approved
**Target version**: next patch
**Discovered-from**: `issue:fcc2dacb12d0`

## 1. Motivation & Business Requirements

The engine rejects reviews for deliveries made during a previous execution or before an MCP server restart, because `_feedback_sources` is process-local. FEAT-887 TASK-5608 demonstrated that a finished delivery cannot receive the review evidence needed to finalize. Feedback shares the same identity check. The planner group is `fixgroup:e1b77632f6a1`; its file extraction was empty although the ledger issue explicitly identifies `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`. This feature is scoped to the issue's recorded source anchor.

## 2. Architectural Design

Persist engine-issued attribution for newly prepared native and settled MCP attempts outside worktrees through the existing evidence store. Key records by attempt UID, retain feature ID, canonical worktree, task, backend, actual model and originating execution. Reuse the evidence module's safe atomic publication and lock primitives and validate UID/path confinement. A conflicting duplicate must fail closed; identical records are idempotent. Persist before exposing the attempt as reviewable where practical; handle write failure without leaking native reservations or concealing successful delivery.

Both review and feedback use one identity-check path. Keep the existing in-memory fast path and reject known mismatches. On a cache miss read the durable identity and compare every scope field, with historical per-feature attempt telemetry as a fallback only for pre-change attempts when available. Validate typed telemetry rows, match feature/task/UID/backend/actual model (`resolved_model or configured_model`), and reject conflicting candidates rather than trust caller metadata. A missing or corrupt durable source cannot authorize a review. For historical telemetry lacking worktree identity, verify the current resolved feature/task belongs to the repository scope before accepting, and document the limitation. Do not equate the reviewing execution with the delivery execution. Preserve caller execution checks, recovery-cause restrictions, checked-pattern evidence, reachable review-fix commit validation and unknown feedback exposure when context is missing. All read/write I/O must run off the event loop.


## 3. Module Breakdown

### M1 — Durable attempt attribution

Reuse existing durable evidence storage, telemetry schema and both engine review entry points. Modify only the following files:

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py`

### Interface Skeletons

```python
# ExecutionEvidenceStore (existing class)
async def record_attempt_identity(self, *, attempt_uid: str, feature_id: str, worktree: str, task_id: str, backend: str, model: str, execution_id: str) -> None:
    """Persist immutable engine-issued attempt attribution."""

async def read_attempt_identity(self, attempt_uid: str) -> dict[str, str] | None:
    """Load a validated durable attribution record by UID."""
```

The existing engine public signatures remain unchanged. A private shared attribution helper is used by both callers.

## 4. Test Specification

- Fresh engine with same durable root can review a prior native and MCP delivery and obtain a durable `review_ref` under a new reviewing execution.
- Feedback for the same delivery succeeds across restart, and retains existing recovery-cause restrictions.
- Unknown UID, wrong feature/worktree/task/backend/model, corrupt and conflicting records fail closed. Actual model wins over configured model.
- Existing historical attempt rows can authenticate a matching delivery when telemetry exists; absence of evidence fails closed. New identity persistence works with telemetry disabled.
- Existing same-engine review and feedback behaviors, checked-pattern guard and commit validation pass; no provider call or redispatch is needed for review.


### Validation Contract

tests:
  - packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py
markers: none


## 5. Acceptance Criteria

- Fresh engine with same durable root can review a prior native and MCP delivery and obtain a durable `review_ref` under a new reviewing execution.
- Feedback for the same delivery succeeds across restart, and retains existing recovery-cause restrictions.
- Unknown UID, wrong feature/worktree/task/backend/model, corrupt and conflicting records fail closed. Actual model wins over configured model.
- Existing historical attempt rows can authenticate a matching delivery when telemetry exists; absence of evidence fails closed. New identity persistence works with telemetry disabled.
- Existing same-engine review and feedback behaviors, checked-pattern guard and commit validation pass; no provider call or redispatch is needed for review.


## 6. Codebase Contract

Verified on dev at `1855664b04`.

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

### Edit Sites

| File | Anchor | Occurrences |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3524` | `async def record_feedback(` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3580` | `async def record_review(` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3261` | `async def _reserve_native_attempt(` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5434` | `async def _run_attempt(` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:154` | `class ExecutionEvidenceStore:` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43` | `class AttemptUsageRow(BaseModel):` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py:299` | `async def test_record_review_publishes_review_artifact(` | 1 |

## 7. External Dependencies

Existing standard library and Pydantic only.

## 8. Worktree Strategy

One isolated feature worktree and one task. Concurrent edits to engine.py are expected on other feature branches; reconcile against dev at closeout.

## 9. Open Questions

Historical attempt evidence can be unavailable if telemetry was disabled. In that case the existing rejection is correct because attribution cannot be established. No open design question blocks implementation.
