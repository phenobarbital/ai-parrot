# TASK-6769: Stamp ledger eligibility at issue creation

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6766, TASK-6767
**Assigned-to**: unassigned

## Context

In open_issue evaluate eligibility from the originating repository before building IssueOpenedPayload. Use the same primary-checkout switch and tracker/project gate as prepare. Read blocking configuration off the event loop.

## Scope

**Ladder**: | M2: Ledger integration | R7 | MergePlan at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:38`. Does NOT Exist: first-group eligibility in the shared delivery plan (query: `rg -n 'jira_auto_create' packages/ai-parrot/src/parrot/knowledge/wiki/ledger`) | G2, G3, AC3–AC5 | eligibility flag and batch integration | ~75 |

TASK-6766 supplies IssueOpenedPayload.jira_auto_eligible; TASK-6767 supplies primary-checkout configuration reader

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | Stamp ledger eligibility at issue creation |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing file imports. No new import is required by the blueprint.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:271` — `async def open_issue(` (LedgerService.open_issue).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:35` — `class IssueOpenedPayload(BaseModel):` (IssueOpenedPayload).

### Does NOT Exist

Origin-time Jira eligibility on LedgerService.open_issue on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.open_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#IssueOpenedPayload"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. In open_issue evaluate eligibility from the originating repository before building IssueOpenedPayload. Use the same primary-checkout switch and tracker/project gate as prepare. Read blocking configuration off the event loop.
2. Pass the marker into the payload before event creation, hashing, durable append or sealing. Disabled/malformed/unconfigured producers must still record their source issue and diagnose configuration errors without granting eligibility. Keep compute_issue_id inputs, public signature and ordering of index synchronization intact.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` (MODIFY)

Anchor (1 occurrence): async def open_issue(

```text
Inside the existing open_issue body, calculate origin eligibility before IssueOpenedPayload(...). Include jira_auto_eligible in the payload constructor before the existing payload.model_dump() and append_durably calls.
```

### FILL IN checklist

- [ ] Only a configured and enabled origin stamps true. Delivery after enablement cannot upgrade a disabled or legacy event. A Jira configuration problem does not lose the source issue.

## Acceptance Criteria

- [ ] Only a configured and enabled origin stamps true. Delivery after enablement cannot upgrade a disabled or legacy event. A Jira configuration problem does not lose the source issue.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py::test_push_then_close_then_push -q`

## Test Specification

Pass the marker into the payload before event creation, hashing, durable append or sealing. Disabled/malformed/unconfigured producers must still record their source issue and diagnose configuration errors without granting eligibility. Keep compute_issue_id inputs, public signature and ordering of index synchronization intact.

## Completion Note


- Task: TASK-6769
- Feature: sdd-jira-auto-create
- Implementation SHA: 92ba30159793857ba791d08875ee9c12c9527bd2
- Closed at (UTC): 2026-12-23T01:07:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
