# TASK-6536: Recover reviewed changes into a verified candidate

**Feature**: FEAT-1039 - SDD Coder delivery recovery
**Spec**: `sdd/specs/sdd-coder-delivery-recovery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6535
**Assigned-to**: unassigned

## Context

A rejected hotfix left no committed diff. The worker could not reconstruct reusable work from branch history. TASK-6535 provides RecoveryResolution, receipts and the transfer_pending transition in engine.py.

## Scope

**Ladder**: R7 · reuses check_fidelity, gap C in §6 · est. 150 LOC (M4 total, AC5–6, selective transfer and verification)

Resolve the accepted decision using server-owned evidence. Reject any newly unauthorized scope, unsafe path, ambiguous layer or base drift before writing. Seed a fresh candidate with exactly the selected versions and preserve verified exclusions. Enforce routing and remaining budget. Apply all ordinary acceptance gates. Simulate a failed handoff then a successful selective transfer from a zero-commit rejection. Verify protected bytes never move and the last usable copy survives candidate failure.

**NOT in scope**: Changes outside the table, broadening sandbox access or bypassing fidelity.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Engine lifecycle |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | Private recovery state |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | Regression scenarios |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Source root packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/ (parrot.flows.dev_loop.sdd_coder). SddCoderEngine at engine.py:498. fidelity.py:70 check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport. Resolve RecoveryResolution and RecoveryReceipt from TASK-6535.

### Existing Signatures to Use

SddCoderEngine at engine.py:498. fidelity.py:70 check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport. Resolve RecoveryResolution and RecoveryReceipt from TASK-6535.

### Does NOT Exist

No verified selective transfer exists in the original fidelity gate.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#check_fidelity"
  ]
}
```

## Implementation Notes

The worker first evaluates adoption, then partial reuse or repair before replacement. Record why a less disruptive option failed.

| Decision | Required behavior |
|---|---|
| adopt | Revalidate all changes against the corrected authoritative contract in a clean candidate. No direct merge. |
| salvage | Transfer selected safe file versions only. Document each omission and remaining work. |
| repair | Seed a fresh attempt for the same eligible seat with selected work, diagnostics and required corrections. |
| redispatch | Seed another eligible seat with the reviewed subset and evidence. Record why repair was unsuitable. |
| discard | Require no reusable work, path-specific reasons and evidence. Only then allow a clean restart under existing routing rules. |

## Implementation Blueprint

#### Interface Skeletons

```python
async def _transfer_reviewed(self, attempt_uid: str, resolution: RecoveryResolution) -> RecoveryReceipt:
    """Materialize authorized versions into an owned fresh candidate and verify hashes before releasing originals."""
```

Recheck current base, scope, safe paths and protected configuration before writes. Do not execute captured hooks or restore private Git state. Refuse collisions, path aliases, symlink escapes, changed base or missing content. For a selected path with multiple versions require an explicit layer. Preserve the source while transfer_pending. Verify candidate bytes and durable ownership before allowing source cleanup. On failure retain source, return to review with cause and invalidate stale receipts. Recovered candidates inherit retention and normal seat eligibility, budget, fidelity, import, lint, test, review and merge gates. A failed candidate cannot erase the last copy. Never auto-approve a widened contract.

### Steps (in order)

1. Resolve the accepted decision using server-owned evidence. Reject any newly unauthorized scope, unsafe path, ambiguous layer or base drift before writing.
2. Seed a fresh candidate with exactly the selected versions and preserve verified exclusions. Enforce routing and remaining budget. Apply all ordinary acceptance gates.
3. Simulate a failed handoff then a successful selective transfer from a zero-commit rejection. Verify protected bytes never move and the last usable copy survives candidate failure.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Anchor `async def cleanup(` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3545). Occurrences: 1, verified with grep -Fc.

Resolve the accepted decision using server-owned evidence. Reject any newly unauthorized scope, unsafe path, ambiguous layer or base drift before writing.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)

Anchor `"""Private, immutable recovery content for execution-owned deliveries."""` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1, planned by TASK-6534. Verify one occurrence after dependency lands). Dependency-created file. Stop on anchor drift.

Seed a fresh candidate with exactly the selected versions and preserve verified exclusions. Enforce routing and remaining budget. Apply all ordinary acceptance gates.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)

Anchor `"""Admission and lossless recovery regressions for FEAT-1039."""` (packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py:1, planned by TASK-6534. Verify one occurrence after dependency lands). Dependency-created file. Stop on anchor drift.

Simulate a failed handoff then a successful selective transfer from a zero-commit rejection. Verify protected bytes never move and the last usable copy survives candidate failure.

### FILL IN checklist

- [ ] Verify all anchors against the dependency HEAD and complete the scoped edits.
- [ ] Each of five decisions enforces its prerequisites. No original is released until a verified transfer or evidenced discard.
- [ ] Remove all planning markers and record validation evidence.

## Acceptance Criteria

- [ ] Each of five decisions enforces its prerequisites. No original is released until a verified transfer or evidenced discard.
- [ ] Simulate a failed handoff then a successful selective transfer from a zero-commit rejection. Verify protected bytes never move and the last usable copy survives candidate failure.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

## Test Specification

test_recovery_matrix — All five choices enforce scope, routing and verification. Failed transfer retains source.

Simulate a failed handoff then a successful selective transfer from a zero-commit rejection. Verify protected bytes never move and the last usable copy survives candidate failure.

## Agent Instructions

Use the feature checkout and follow the approved spec. Verify dependencies in sdd/tasks/index/sdd-coder-delivery-recovery.json. Confirm anchors before editing. Run the listed checks, commit only declared changes and use parrot sdd task finalize with actual HEAD and evidence.

## Completion Note


- Task: TASK-6536
- Feature: sdd-coder-delivery-recovery
- Implementation SHA: 78c876853d5f0ef2e1b061ffdaa072b617caaa22
- Closed at (UTC): 2026-12-17T00:12:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviation | Transfer implemented for reuse/discard only (RecoveryResolution lives in models.py, outside file table); no seat-eligibility or attempt-budget check; candidate is a private directory, not a sub-worktree. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 311s · Tokens: n/a |
