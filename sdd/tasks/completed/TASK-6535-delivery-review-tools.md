# TASK-6535: Require complete recovery review through MCP

**Feature**: FEAT-1039 - SDD Coder delivery recovery
**Spec**: `sdd/specs/sdd-coder-delivery-recovery.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6534
**Assigned-to**: unassigned

## Context

A rejected hotfix left no committed diff. The worker could not reconstruct reusable work from branch history. TASK-6534 creates recovery.py, the snapshot schema and shared recovery tests.

## Scope

**Ladder**: R7 · reuses delivery_report, gap B in §6 · est. 145 LOC (M3 total, AC4, review tools and receipts)

Define strict resolution and receipt data. Register both tools with validated arguments and engine-owned identity. Limit redacted pages to the authorized snapshot. Bind the last page receipt to full coverage, owner, digest and revision. Atomically validate each path and layer, reason and evidence. Reject missing or inconsistent dispositions. Persist decisions and block replacement until review. Leave non-discard choices pending transfer. Test page skipping, replay and concurrent requests with different payloads.

**NOT in scope**: Changes outside the table, broadening sandbox access or bypassing fidelity.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Engine lifecycle |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | Validated data |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | MCP registration |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | Private recovery state |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | Regression scenarios |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Source root packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/ (parrot.flows.dev_loop.sdd_coder). SddCoderToolkit at toolkit.py:81, SddCoderEngine at engine.py:498, CoderResult and CoderDeliveryReportArgs at models.py:685 and :793. inspection.py:251 delivery_report is read-only.

### Existing Signatures to Use

SddCoderToolkit at toolkit.py:81, SddCoderEngine at engine.py:498, CoderResult and CoderDeliveryReportArgs at models.py:685 and :793. inspection.py:251 delivery_report is read-only.

### Does NOT Exist

No coder_recovery_report or coder_resolve_recovery registration exists at the verified base.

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
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py",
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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderDeliveryReportArgs",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/inspection.py#delivery_report"
  ]
}
```

## Implementation Notes

Register both tools alongside coder_delivery_report. Reuse execution ownership and evidence paging. Return changed paths, tracked layers, scope classification, original diagnostic, available checks, bounded redacted diff excerpts and a cursor. Include an explicit unavailable reason for non-previewable items. Bind the completed report receipt to its reviewer, attempt, revision and digest after all pages are retrieved. Require a disposition and rationale covering every path, including excluded paths. A receipt proves report retrieval, not human attention.

## Implementation Blueprint

#### Interface Skeletons

```python
async def coder_recovery_report(self, feature: str, worktree: str, task_id: str, execution_id: str,
                                attempt_uid: str, cursor: str | None = None) -> CoderResult:
    """Inspect one authorized snapshot without executing content. Reject foreign or stale cursors."""

async def coder_resolve_recovery(self, feature: str, worktree: str, task_id: str, execution_id: str,
                                 attempt_uid: str, resolution: RecoveryResolution) -> CoderResult:
    """Validate complete review evidence and atomically record a decision. Never merge or erase on error."""
```

RecoveryResolution requires report_ref, snapshot_digest, revision, request_id, decision, reason, review_evidence and per-path records (path, layer, reuse or exclude, reason). Identical retries return the receipt. Reject conflicting replays, stale bytes, wrong ownership and missing review as recovery_conflict, recovery_stale, recovery_scope_mismatch and recovery_review_required respectively. Serialize competing decisions with compare-and-swap. Block replacement, automatic retry, fallback and worker self-implementation while review is pending. Surface pending IDs to plan and resume.

### Steps (in order)

1. Define strict resolution and receipt data. Register both tools with validated arguments and engine-owned identity. Limit redacted pages to the authorized snapshot.
2. Bind the last page receipt to full coverage, owner, digest and revision. Atomically validate each path and layer, reason and evidence. Reject missing or inconsistent dispositions.
3. Persist decisions and block replacement until review. Leave non-discard choices pending transfer. Test page skipping, replay and concurrent requests with different payloads.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Anchor `async def cleanup(` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3545). Occurrences: 1, verified with grep -Fc.

Define strict resolution and receipt data. Register both tools with validated arguments and engine-owned identity. Limit redacted pages to the authorized snapshot.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)

Anchor `class TaskResult(BaseModel):` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:494). Occurrences: 1, verified with grep -Fc.

Define RecoveryResolution and RecoveryReceipt with strict path dispositions. Extend request validation beside CoderDeliveryReportArgs at line 793.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` (MODIFY)

Anchor `async def coder_delivery_report(self, feature: str, worktree: str, task_id: str, execution_id: str) -> CoderResult:` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:448). Occurrences: 1, verified with grep -Fc.

Register both tool methods and argument map entries at line 103. Use CoderResult and the existing engine wrapper.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)

Anchor `"""Private, immutable recovery content for execution-owned deliveries."""` (packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:1, planned by TASK-6534. Verify one occurrence after dependency lands). Dependency-created file. Stop on anchor drift.

Bind the last page receipt to full coverage, owner, digest and revision. Atomically validate each path and layer, reason and evidence. Reject missing or inconsistent dispositions.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)

Anchor `"""Admission and lossless recovery regressions for FEAT-1039."""` (packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py:1, planned by TASK-6534. Verify one occurrence after dependency lands). Dependency-created file. Stop on anchor drift.

Persist decisions and block replacement until review. Leave non-discard choices pending transfer. Test page skipping, replay and concurrent requests with different payloads.

### FILL IN checklist

- [ ] Verify all anchors against the dependency HEAD and complete the scoped edits.
- [ ] A foreign, partial or stale report cannot authorize disposal. Identical retries return one receipt.
- [ ] Remove all planning markers and record validation evidence.

## Acceptance Criteria

- [ ] A foreign, partial or stale report cannot authorize disposal. Identical retries return one receipt.
- [ ] Persist decisions and block replacement until review. Leave non-discard choices pending transfer. Test page skipping, replay and concurrent requests with different payloads.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py -q`

## Test Specification

test_review_binding — Incomplete, foreign, stale and competing decisions cannot release work. Exact replay has one receipt.

Persist decisions and block replacement until review. Leave non-discard choices pending transfer. Test page skipping, replay and concurrent requests with different payloads.

## Agent Instructions

Use the feature checkout and follow the approved spec. Verify dependencies in sdd/tasks/index/sdd-coder-delivery-recovery.json. Confirm anchors before editing. Run the listed checks, commit only declared changes and use parrot sdd task finalize with actual HEAD and evidence.

## Completion Note


- Task: TASK-6535
- Feature: sdd-coder-delivery-recovery
- Implementation SHA: 57a8779bfd42b46657fcb5623f77ce5c1fb872af
- Closed at (UTC): 2026-12-17T00:01:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviation | Orchestrator integrated by hand: test_toolkit.py, test_toolkit_exclusive.py, test_mcp_local.py (tool-set expectations) and sdd-worker.md prompt twins (host-applied) are outside the file table. coder_merge cannot settle: it validates the pool sub-worktree, which lacks these edits (2 red). Known gap: a hold from an in-progress run cannot be reviewed until its capture publishes a digest. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 775s · Tokens: n/a |
