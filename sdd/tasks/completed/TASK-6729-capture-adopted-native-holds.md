# TASK-6729: Make uncaptured adopted native holds reviewable after restart

**Feature**: FEAT-1074 — Restart-safe native recovery and reviewed handoff routing
**Spec**: `sdd/specs/sdd-coder-engine-fixes-8.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:ff530fb146a7`

## Context

After a restart an owned native hold can have state held and an empty snapshot_digest. begin_execution reconstructs metadata, but pending_attempts excludes it; in-memory manager, native identity and validation issuance have disappeared. The observed execution cannot review, validate or merge the abandoned native attempt.

## Scope

Use the existing capture-on-adoption route. Capture the restored, quiescent, owned, uncaptured hold after verified metadata reconstruction, before returning recovery_pending. Do not recapture live native attempts on ordinary begin_execution calls. Preserve ownership, path/branch validation, immutable capture, and fail-closed retention. Never invent manager/validation evidence or merge unreviewed output. If capture fails, retain the hold and expose an actionable failure so the owner can retry after correcting the condition. Handle idempotent restart and existing captured holds.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Scoped implementation |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | Regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports in each module; `ComplexityPolicy` is defined in `parrot.flows.dev_loop.sdd_coder.complexity_models`; `RecoveryStore` and `RecoveryReviewError` are defined in `parrot.flows.dev_loop.sdd_coder.recovery`. No dependencies added.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:867` — `SddCoderEngine.begin_execution` (`async def begin_execution(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4132` — `SddCoderEngine.capture_attempt` (`async def capture_attempt(self, attempt_uid: str) -> RecoverySnapshot:`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4967` — `SddCoderEngine._recovery_meta_from_hold` (`def _recovery_meta_from_hold(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4617` — `SddCoderEngine._recovery_target` (`async def _recovery_target(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1627` — `RecoveryStore.reconstruct` (`async def reconstruct(`)

### Does NOT Exist

No general withdraw marker or durable native manager registry is provided by this workflow. Use existing recovery and pool contracts.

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
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.begin_execution",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.capture_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._recovery_meta_from_hold",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._recovery_target",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.reconstruct"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

Anchor (1 literal occurrence(s), use the method named in Scope):

```python
adopted = await self._recovery.reconstruct(
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Use the existing helper and state transitions for the specified case.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`

Anchor (1 literal occurrence(s), use the method named in Scope):

```python
async def test_reconstruct_adopts_only_owned_inactive_holds(tmp_path: Path) -> None:
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Extend the fixture/test next to the anchor with the acceptance scenarios below.

### FILL IN checklist

- An uncaptured native hold containing uncommitted changes is visible in recovery_pending after a fresh engine resumes its execution, and recovery_report returns its files.
- Owner can resolve a real review decision and proceed with the ordinary validated handoff workflow. Foreign, active, missing or unverifiable attempts remain protected.
- Repeated begin_execution and repeated restart preserve the same snapshot and do not capture a live native attempt; capture failures preserve the source and expose a retryable diagnostic.

## Acceptance Criteria

- [ ] An uncaptured native hold containing uncommitted changes is visible in recovery_pending after a fresh engine resumes its execution, and recovery_report returns its files.
- [ ] Owner can resolve a real review decision and proceed with the ordinary validated handoff workflow. Foreign, active, missing or unverifiable attempts remain protected.
- [ ] Repeated begin_execution and repeated restart preserve the same snapshot and do not capture a live native attempt; capture failures preserve the source and expose a retryable diagnostic.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Completion Note

- Task: TASK-6729
- Feature: sdd-coder-engine-fixes-8
- Implementation SHA: 3e976100599f00a777da8de89ad2190ead81e130
- Closed at (UTC): 2026-12-21T22:57:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| recovery | Attempts 1-2 (gpt-5.6-sol) were held by a host pytest that could not import pytest. Attempt 2 was adopted after review; attempt 1 was discarded as a duplicate. |
| residual_risk | A concurrent second begin_execution during the first capture can omit that attempt from recovery_pending; a capture failure on one hold delays the remaining captures until retry. |
| reuse | Reuses capture_attempt and RecoveryStore.reconstruct/release; no new helper. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 3 · Duration: n/a (native) · Tokens: n/a |
