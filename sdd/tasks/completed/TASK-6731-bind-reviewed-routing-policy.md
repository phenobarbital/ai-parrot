# TASK-6731: Use the execution-bound reviewed routing policy

**Feature**: FEAT-1074 — Restart-safe native recovery and reviewed handoff routing
**Spec**: `sdd/specs/sdd-coder-engine-fixes-8.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-6730
**Assigned-to**: unassigned
**Discovered-from**: `issue:c13ccdd4548f`

## Context

The other three cleanup items have shipped: _unspent_receipt is shared, assigner calls is_dispatchable, and test_busy_only_reviewed_route_is_seat_busy exists. _reviewed_route_labels still reads mutable self.roster.complexity while the pool binds _complexity at construction.

## Scope

Expose execution-bound ComplexityPolicy through a typed read-only pool accessor near seats, and use it consistently for the reviewed route and its retry-label calculation. Preserve legacy non-execution callers, seat-health exclusions, busy semantics and cheap/plain/strong routing. Do not change the already-shared predicates. Check whether bound policy is a mutable reference and preserve the intended execution snapshot semantics. Reuse existing routing helpers and avoid duplicate eligibility logic.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Scoped implementation |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | Scoped implementation |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | Regression coverage |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` | MODIFY | Regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports in each module; `ComplexityPolicy` is defined in `parrot.flows.dev_loop.sdd_coder.complexity_models`; `RecoveryStore` and `RecoveryReviewError` are defined in `parrot.flows.dev_loop.sdd_coder.recovery`. No dependencies added.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4910` — `SddCoderEngine._reviewed_route_labels` (`async def _reviewed_route_labels(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2848` — `SddCoderEngine._eligible_retry_labels_for_id` (`async def _eligible_retry_labels_for_id(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:232` — `ExecutionPool.seats` (`def seats(self) -> List[RosterSeat]:`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:488` — `ExecutionPool.assigner` (`def assigner(self) -> Optional[ChunkAssigner]:`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:538` — `ExecutionPool.is_dispatchable` (`def is_dispatchable(self, seat: RosterSeat) -> bool:`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1483` — `RecoveryStore._unspent_receipt` (`def _unspent_receipt(self, directory: Path) -> Optional[Dict[str, Any]]:`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1490` — `RecoveryStore.unspent_handoff_branches` (`def unspent_handoff_branches(self, inventory: Dict[str, Dict[str, Any]]) -> Set[str]:`)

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
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._reviewed_route_labels",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.seats",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.assigner",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.is_dispatchable",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._unspent_receipt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.unspent_handoff_branches"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

Anchor (6 literal occurrence(s), use the method named in Scope):

```python
policy = self.roster.complexity
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Use the existing helper and state transitions for the specified case.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py`

Anchor (1 literal occurrence(s), use the method named in Scope):

```python
def seats(self) -> List[RosterSeat]:
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Use the existing helper and state transitions for the specified case.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py`

Anchor (1 literal occurrence(s), use the method named in Scope):

```python
class TestComplexityDispatchAdmission
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Extend the fixture/test next to the anchor with the acceptance scenarios below.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py`

Anchor (17 literal occurrence(s), use the method named in Scope):

```python
def test_
```

Apply the changes in Scope at this anchor. Preserve current signatures and unrelated behavior. Extend the fixture/test next to the anchor with the acceptance scenarios below.

### FILL IN checklist

- Reviewed route and retry eligibility use the same execution-bound policy even when the engine roster policy changes; legacy callers retain behavior.
- Existing busy-only dispatch test still reports seat_busy and keeps handoff; excluded or suspended seats remain unavailable.
- Shared predicates remain in use and no additional routing implementation is introduced.

## Acceptance Criteria

- [ ] Reviewed route and retry eligibility use the same execution-bound policy even when the engine roster policy changes; legacy callers retain behavior.
- [ ] Existing busy-only dispatch test still reports seat_busy and keeps handoff; excluded or suspended seats remain unavailable.
- [ ] Shared predicates remain in use and no additional routing implementation is introduced.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool_encapsulation.py -q`

## Completion Note

- Task: TASK-6731
- Feature: sdd-coder-engine-fixes-8
- Implementation SHA: 058d91d1a16a2d9fc792956d843f017591c6b6fc
- Closed at (UTC): 2026-12-21T23:39:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 713s · Tokens: n/a |
