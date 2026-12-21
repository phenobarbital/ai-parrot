---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, recovery, routing, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Restart-safe native recovery and reviewed handoff routing

**Feature ID**: FEAT-1074
**Date**: 2026-12-21
**Status**: approved
**Discovered-from**: `issue:ff530fb146a7`, `issue:72c6f77eadf5`, `issue:c13ccdd4548f`, `issue:67ce408b3a5f`, `issue:34acc928a2ab`
**Claim actor**: `agent:sdd-fix:9cafd34a`; `issue:67ce408b3a5f`: `agent:sdd-fix:5a0fd0b3`; `issue:34acc928a2ab`: `agent:sdd-fix:4cd31a36`

## 1. Motivation & Business Requirements

Restore a safe owner-controlled recovery path after an engine restart and after contract drift. Preserve durable ownership, immutable evidence, and normal validation gates. The group was selected by planner v2 (`fixgroup:ec8443a9f5c8`). Issue `7b254aa4f589` was released because Black already passes on dev at 54ebdaa3b1de; it has no implementing diff here.

## 2. Architectural Design

Use existing RecoveryStore capture, reconstruct, return-to-review, receipt-voiding, and ExecutionPool eligibility mechanisms. Capture only adopted inactive holds, and re-review invalidated handoffs via the existing durable transition. No general withdrawal marker or direct merge of unverified native work. Scope the routing change to the pool-bound policy.

## 3. Module Breakdown

### Module 1: Make uncaptured adopted native holds reviewable after restart

After a restart an owned native hold can have state held and an empty snapshot_digest. begin_execution reconstructs metadata, but pending_attempts excludes it; in-memory manager, native identity and validation issuance have disappeared. The observed execution cannot review, validate or merge the abandoned native attempt.

Use the existing capture-on-adoption route. Capture the restored, quiescent, owned, uncaptured hold after verified metadata reconstruction, before returning recovery_pending. Do not recapture live native attempts on ordinary begin_execution calls. Preserve ownership, path/branch validation, immutable capture, and fail-closed retention. Never invent manager/validation evidence or merge unreviewed output. If capture fails, retain the hold and expose an actionable failure so the owner can retry after correcting the condition. Handle idempotent restart and existing captured holds.

Files: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`, `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`

### Module 2: Return contract-drifted adopt and salvage handoffs to review

The existing return-to-review transition only covers repair/redispatch. On changed task-file targets, adopt/salvage remain stuck in repeated recovery_scope_mismatch. FEAT-1050 declined a general withdraw marker; this task extends the existing re-hold transition solely for verified unspent handoffs invalidated by contract drift, preserving the no-withdraw-marker design.

For a verified contract mismatch let _reviewed_seed enter _return_handoff_to_review for adopt/salvage as well. Extend the store guard narrowly for the recovery_scope_mismatch cause; keep the existing refusal for routeless decisions from seat-unavailability paths. Reuse the revision/returned_digest commit point and receipt-voiding protocol; verify the retained snapshot, block spent/foreign/discard and protected paths, and preserve replay and interrupted-return semantics.

Files: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`, `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`

### Module 3: Use the execution-bound reviewed routing policy

The other three cleanup items have shipped: _unspent_receipt is shared, assigner calls is_dispatchable, and test_busy_only_reviewed_route_is_seat_busy exists. _reviewed_route_labels still reads mutable self.roster.complexity while the pool binds _complexity at construction.

Expose execution-bound ComplexityPolicy through a typed read-only pool accessor near seats, and use it consistently for the reviewed route and its retry-label calculation. Preserve legacy non-execution callers, seat-health exclusions, busy semantics and cheap/plain/strong routing. Do not change the already-shared predicates. Check whether bound policy is a mutable reference and preserve the intended execution snapshot semantics. Reuse existing routing helpers and avoid duplicate eligibility logic.

Files: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py`, `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py`, `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py`

### Module 4: Launch validation through a pytest that starts

Added for `issue:67ce408b3a5f`, found while running this feature. The supervisor launches a bare `pytest` resolved on the engine's inherited `PATH`; a stale `~/.local/bin/pytest` made every gate report `no_report`. Probe `pytest` from `PATH`, then `sys.executable -m pytest`, and launch through the first that starts. When none starts, spawn nothing and settle with a `blocked` verdict carrying `environment_error`. Recorded argv stays bare.

Files: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py`, `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_validation.py`

### Module 5: Treat an unstartable test runner as infrastructure

Refuse dispatch with `validation_runner_unavailable` before any seat is launched when a task declares pytest and no launcher starts. Extend the existing Vitest environment-error path in `_consolidate` to every runner, and give the gate a new request id after such a verdict so the same delivery can be validated once the host is repaired.

Files: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`, `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py`

### Module 6: Void the old decision when an attempt is held again

Added for `issue:34acc928a2ab`. A failed `coder_merge` of an attempt whose handoff was already transferred takes the hold again but leaves the old receipts, so no resolution can release it. `RecoveryStore.hold` starts a new review in that case with the existing `returned_digest` commit point and receipt voiding; voiding also archives `seeded.json`. Replaying a verified transfer releases a hold that is still held.

Files: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`, `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`

## 4. Test Specification

Reuse existing sandbox feature and real recovery-store fixtures. Each task adds targeted regression coverage.

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool_encapsulation.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_validation.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_contract.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_task_tier_end_to_end.py
markers: none

## 5. Acceptance Criteria
- [ ] An uncaptured native hold containing uncommitted changes is visible in recovery_pending after a fresh engine resumes its execution, and recovery_report returns its files.
- [ ] Owner can resolve a real review decision and proceed with the ordinary validated handoff workflow. Foreign, active, missing or unverifiable attempts remain protected.
- [ ] Repeated begin_execution and repeated restart preserve the same snapshot and do not capture a live native attempt; capture failures preserve the source and expose a retryable diagnostic.
- [ ] A changed task contract for an unspent adopt or salvage triggers recovery_review_required and permits an owner to inspect and issue a new valid decision without ending execution.
- [ ] Previously returned request IDs are stale, held revision increments once, and original snapshot/branch remains retained; a restart or partially voided receipt is recoverable.
- [ ] Foreign, seeded, discarded, missing-snapshot and non-contract-drift adopt/salvage requests still refuse without mutation.
- [ ] Reviewed route and retry eligibility use the same execution-bound policy even when the engine roster policy changes; legacy callers retain behavior.
- [ ] Existing busy-only dispatch test still reports seat_busy and keeps handoff; excluded or suspended seats remain unavailable.
- [ ] Shared predicates remain in use and no additional routing implementation is introduced.
- [ ] A broken `PATH` pytest falls back to the engine's interpreter; a healthy one is used unchanged.
- [ ] When no pytest starts, dispatch is refused before any attempt; after delivery the task ends `failed` without repair, escalation or suspension.
- [ ] The same delivery can be validated and merged after the runner is repaired, without another dispatch.
- [ ] An attempt held again after a recorded decision can be reviewed, resolved and released; the earlier resolution is stale and its receipt is archived.
- [ ] Replaying a verified transfer releases a hold that is still held.

## 6. Codebase Contract

Verified on dev 54ebdaa3b1de. Use existing symbols and imports as recorded in task contracts. No new dependencies.

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:867` — `SddCoderEngine.begin_execution`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4132` — `SddCoderEngine.capture_attempt`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4967` — `SddCoderEngine._recovery_meta_from_hold`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4617` — `SddCoderEngine._recovery_target`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1627` — `RecoveryStore.reconstruct`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4748` — `SddCoderEngine._reviewed_seed`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4984` — `SddCoderEngine._return_handoff_to_review`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1160` — `RecoveryStore.return_to_review`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1181` — `RecoveryStore._return_to_review_sync`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1214` — `RecoveryStore._void_after_commit_sync`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4910` — `SddCoderEngine._reviewed_route_labels`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2848` — `SddCoderEngine._eligible_retry_labels_for_id`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:232` — `ExecutionPool.seats`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:488` — `ExecutionPool.assigner`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:538` — `ExecutionPool.is_dispatchable`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1483` — `RecoveryStore._unspent_receipt`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1490` — `RecoveryStore.unspent_handoff_branches`

## 7. Worktree Strategy

Use the feature worktree provisioned by `parrot sdd worktree ensure`. Serialize TASK-6729, TASK-6730, TASK-6731 and TASK-6733 because they modify engine.py; TASK-6732 touches only background.py and may run alongside them. TASK-6734 modifies recovery.py and follows TASK-6730. Run feature tests using worktree PYTHONPATH.

## 8. Open Questions

None blocking. The existing no-withdraw-marker decision remains in force; contract-drift re-review is its bounded extension.
