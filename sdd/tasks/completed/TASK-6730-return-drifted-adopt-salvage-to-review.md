# TASK-6730: Return contract-drifted adopt and salvage handoffs to review

**Feature**: FEAT-1074 — Restart-safe native recovery and reviewed handoff routing
**Spec**: `sdd/specs/sdd-coder-engine-fixes-8.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6729
**Assigned-to**: unassigned
**Discovered-from**: `issue:72c6f77eadf5`

## Context

The existing return-to-review transition only covers repair/redispatch. On changed task-file targets, adopt/salvage remain stuck in repeated recovery_scope_mismatch. FEAT-1050 declined a general withdraw marker; this task extends the existing re-hold transition solely for verified unspent handoffs invalidated by contract drift, preserving the no-withdraw-marker design.

## Scope

For a verified contract mismatch let _reviewed_seed enter _return_handoff_to_review for adopt/salvage as well. Extend the store guard narrowly for the recovery_scope_mismatch cause; keep the existing refusal for routeless decisions from seat-unavailability paths. Reuse the revision/returned_digest commit point and receipt-voiding protocol; verify the retained snapshot, block spent/foreign/discard and protected paths, and preserve replay and interrupted-return semantics.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Scoped implementation |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | Scoped implementation |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | Regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports in each module; `ComplexityPolicy` is defined in `parrot.flows.dev_loop.sdd_coder.complexity_models`; `RecoveryStore` and `RecoveryReviewError` are defined in `parrot.flows.dev_loop.sdd_coder.recovery`. No dependencies added.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4748` — `SddCoderEngine._reviewed_seed` (`async def _reviewed_seed(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4984` — `SddCoderEngine._return_handoff_to_review` (`async def _return_handoff_to_review(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1160` — `RecoveryStore.return_to_review` (`async def return_to_review(self, attempt_uid: str, execution_id: str, *, code: str, cause: str) -> Dict[str, Any]:`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1181` — `RecoveryStore._return_to_review_sync` (`def _return_to_review_sync(self, attempt_uid: str, execution_id: str, code: str, cause: str) -> Dict[str, Any]:`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1214` — `RecoveryStore._void_after_commit_sync` (`def _void_after_commit_sync(`)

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
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_seed",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._return_handoff_to_review",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.return_to_review",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._return_to_review_sync",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._void_after_commit_sync"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

Anchor (1 literal occurrence(s), use the method named in Scope):

```python
if seed["decision"] not in ("repair", "redispatch"):
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Use the existing helper and state transitions for the specified case.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`

Anchor (1 literal occurrence(s), use the method named in Scope):

```python
or receipt.get("decision") not in ("repair", "redispatch")
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Use the existing helper and state transitions for the specified case.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`

Anchor (1 literal occurrence(s), use the method named in Scope):

```python
async def test_return_to_review_refuses_spent_foreign_or_routeless_handoffs(tmp_path: Path) -> None:
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Extend the fixture/test next to the anchor with the acceptance scenarios below.

### FILL IN checklist

- A changed task contract for an unspent adopt or salvage triggers recovery_review_required and permits an owner to inspect and issue a new valid decision without ending execution.
- Previously returned request IDs are stale, held revision increments once, and original snapshot/branch remains retained; a restart or partially voided receipt is recoverable.
- Foreign, seeded, discarded, missing-snapshot and non-contract-drift adopt/salvage requests still refuse without mutation.

## Acceptance Criteria

- [ ] A changed task contract for an unspent adopt or salvage triggers recovery_review_required and permits an owner to inspect and issue a new valid decision without ending execution.
- [ ] Previously returned request IDs are stale, held revision increments once, and original snapshot/branch remains retained; a restart or partially voided receipt is recoverable.
- [ ] Foreign, seeded, discarded, missing-snapshot and non-contract-drift adopt/salvage requests still refuse without mutation.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

## Completion Note

- Task: TASK-6730
- Feature: sdd-coder-engine-fixes-8
- Implementation SHA: c8bc2d917ccdf7ca38bd4b60088dc662767c2a2f
- Closed at (UTC): 2026-12-21T23:14:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 433s · Tokens: n/a |
