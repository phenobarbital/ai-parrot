# TASK-6772: Verify shared ledger delivery and manual export compatibility

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6770
**Assigned-to**: unassigned

## Context

Extend the existing recording FakeJira-based suite with temporary bare Git remotes, two producer checkouts and sealed batches. Exercise LedgerService.open_issue through shared delivery, then recover with dispatch. Assert request counts, issue types, group identities, ledger acknowledgement, immutable intent and receipt contents.

## Scope

**Ladder**: | M1: Eligibility and delivery | R7 | JiraWriter at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:29`. Does NOT Exist: automatic publication or shared receipts (query: `rg -n 'sdd_jira_auto_create\|sdd-jira-receipts' packages/ai-parrot/src`) | G1–G4, AC1–AC6 | settings, intent, dispatch and reconciliation | ~260 |

**Ladder**: | M2: Ledger integration | R7 | MergePlan at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:38`. Does NOT Exist: first-group eligibility in the shared delivery plan (query: `rg -n 'jira_auto_create' packages/ai-parrot/src/parrot/knowledge/wiki/ledger`) | G2, G3, AC3–AC5 | eligibility flag and batch integration | ~75 |

TASK-6770 supplies verified shared push, group intent and dispatch in LedgerIntegrator._attempt

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` | MODIFY | Verify publication boundaries |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing file imports. No new import is required by the blueprint.

### Existing Signatures to Use

- `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py:36` — `class FakeJira:` (FakeJira).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:86` — `def plan_sync(` (plan_sync).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:387` — `async def _attempt(self, batch: LedgerBatch, attempt: int) -> LedgerDeliveryReport | None:` (LedgerIntegrator._attempt).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:271` — `async def open_issue(` (LedgerService.open_issue).

### Does NOT Exist

End-to-end tests for automatic first-group publication on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py#FakeJira",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#plan_sync",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#LedgerIntegrator._attempt",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.open_issue"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the existing recording FakeJira-based suite with temporary bare Git remotes, two producer checkouts and sealed batches. Exercise LedgerService.open_issue through shared delivery, then recover with dispatch. Assert request counts, issue types, group identities, ledger acknowledgement, immutable intent and receipt contents.
2. Cover three issues in two groups, same-group concurrent first deliveries, conflicted pushes, direct/task/review sources and unassigned openings. Replay closed/archived history, a disabled first member delivered late, duplicate or reopened issues, a rebuilt index and unresolved historical ownership. Verify deferred work cannot cause speculative writes.
3. Run existing manual-export coverage alongside auto scenarios. Confirm automatic group Bugs never feed per-issue links or Epic labels. With an automatically linked spec verify the same metadata lookup used by manual export recognizes its key.
4. Capture canonical event bytes and IDs before and after archive replay, including absence, explicit false and explicit true for the origin marker.

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` (MODIFY)

Anchor (1 occurrence): def test_labels() -> None:

```python
async def test_prior_feature_membership(tmp_path: Path) -> None:
    """Publish a new opening against archive and terminal history and count Bug requests."""
    # FILL IN: use the real sealed-batch and verified-push path with a recording writer.
```

### FILL IN checklist

- [ ] One Bug per new named group across clones. No POST for prior groups, unassigned sources, replay, disabled origins or unknown history. Failed pushes cannot touch Jira; Jira failure after push cannot redeliver the ledger.
- [ ] Manual plan_sync still plans per issue and uses its existing labels. Spec metadata exposes the automatic key to manual export.

## Acceptance Criteria

- [ ] One Bug per new named group across clones. No POST for prior groups, unassigned sources, replay, disabled origins or unknown history. Failed pushes cannot touch Jira; Jira failure after push cannot redeliver the ledger.
- [ ] Manual plan_sync still plans per issue and uses its existing labels. Spec metadata exposes the automatic key to manual export.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py -q`

## Test Specification

Capture canonical event bytes and IDs before and after archive replay, including absence, explicit false and explicit true for the origin marker.

## Completion Note


- Task: TASK-6772
- Feature: sdd-jira-auto-create
- Implementation SHA: f940b7c9bb771e9632723cbb0085f78df7809738
- Closed at (UTC): 2026-12-23T01:37:49+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 · Duration: 679s · Tokens: n/a |
