# TASK-6773: Documentation — wiki/sdd-tooling/sdd/ledger-jira-sync.md

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6765, TASK-6766, TASK-6767, TASK-6768, TASK-6769, TASK-6770, TASK-6771, TASK-6772
**Assigned-to**: unassigned

## Context

Update the existing page using sdd/templates/techwiki-page.md. Add local switch examples and project type overrides with the four defaults, including primary-checkout behavior. Explain eligibility at first publication and origin-time marking of ledger openings.

## Scope

**Ladder**: | M1: Eligibility and delivery | R7 | JiraWriter at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:29`. Does NOT Exist: automatic publication or shared receipts (query: `rg -n 'sdd_jira_auto_create\|sdd-jira-receipts' packages/ai-parrot/src`) | G1–G4, AC1–AC6 | settings, intent, dispatch and reconciliation | ~260 |

**Ladder**: | M2: Ledger integration | R7 | MergePlan at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:38`. Does NOT Exist: first-group eligibility in the shared delivery plan (query: `rg -n 'jira_auto_create' packages/ai-parrot/src/parrot/knowledge/wiki/ledger`) | G2, G3, AC3–AC5 | eligibility flag and batch integration | ~75 |

**Ladder**: | M3: Authoring procedures | R2 | Spec and brief commit steps at `.claude/commands/sdd-spec.md:733`, `.claude/commands/sdd-brief.md:163` | G1, AC1–AC2 | invoke the shared entry point at publication | ~20 |

TASK-6765 supplies JiraSyncSettings mappings; TASK-6766 supplies origin eligibility marker; TASK-6767 supplies prepare and activation policy; TASK-6768 supplies dispatch and recovery statuses; TASK-6769 supplies LedgerService.open_issue origin gating; TASK-6770 supplies published group intent; TASK-6771 supplies authoring CLI invocation; TASK-6772 supplies tested three-issues/two-groups example

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/ledger-jira-sync.md` | MODIFY | Documentation — wiki/sdd-tooling/sdd/ledger-jira-sync.md |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing file imports. No new import is required by the blueprint.

### Existing Signatures to Use

Use the verified publication or documentation anchors below.

### Does NOT Exist

Operator guidance for automatic group and artifact tickets on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/ledger-jira-sync.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Update the existing page using sdd/templates/techwiki-page.md. Add local switch examples and project type overrides with the four defaults, including primary-checkout behavior. Explain eligibility at first publication and origin-time marking of ledger openings.
2. Use the tested three-issues/two-groups example and describe standalone hotfix, enhancement, Jira adoption and group repair behavior. Keep the existing manual Epic/Task workflow usable.
3. Show ref-scoped retry, receipt inspection, unique-match adoption, ambiguous outcomes and independent link repair. Explain which actions are safe after a search error, rejected type or lost POST response. Verify all examples against the implemented CLI.

### `wiki/sdd-tooling/sdd/ledger-jira-sync.md` (MODIFY)

Anchor (1 occurrence): ## Usage Examples

```text
Under Configuration & Parameters, add repository activation and issue type mappings.
Under Usage Examples, add first publication, two groups from three openings, and retry.
Under Gotchas, explain historical suppression, claim recovery and independent source linking.
```

### FILL IN checklist

- [ ] The guide documents activation, overrides, automatic and manual operations, and reproducible recovery; the spec-scoped techwiki check passes.

## Acceptance Criteria

- [ ] The guide documents activation, overrides, automatic and manual operations, and reproducible recovery; the spec-scoped techwiki check passes.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/sdd-jira-auto-create.spec.md --root .`

## Test Specification

Show ref-scoped retry, receipt inspection, unique-match adoption, ambiguous outcomes and independent link repair. Explain which actions are safe after a search error, rejected type or lost POST response. Verify all examples against the implemented CLI.

## Completion Note


- Task: TASK-6773
- Feature: sdd-jira-auto-create
- Implementation SHA: a67a7b0d790be3754267c2f12f52a9c61d84deb9
- Closed at (UTC): 2026-12-23T11:43:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 196s · Tokens: 134583 total |
