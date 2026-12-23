# TASK-6765: Configure automatic Jira issue types

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Extend the existing JiraSyncSettings model beside the manual exporter settings. Define feature_issue_type, enhancement_issue_type, hotfix_issue_type and bug_issue_type as string settings so repository mappings can vary.

## Scope

**Ladder**: | M1: Eligibility and delivery | R7 | JiraWriter at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:29`. Does NOT Exist: automatic publication or shared receipts (query: `rg -n 'sdd_jira_auto_create\|sdd-jira-receipts' packages/ai-parrot/src`) | G1–G4, AC1–AC6 | settings, intent, dispatch and reconciliation | ~260 |

Independent Jira settings in config.py.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | Configure automatic Jira issue types |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing file imports. No new import is required by the blueprint.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/config.py:49` — `class JiraSyncSettings(BaseModel):` (JiraSyncSettings).

### Does NOT Exist

Automatic ticket type mappings on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/config.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#JiraSyncSettings"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extend the existing JiraSyncSettings model beside the manual exporter settings. Define feature_issue_type, enhancement_issue_type, hotfix_issue_type and bug_issue_type as string settings so repository mappings can vary.
2. Retain strict extra-key handling, project validation and all manual-export defaults. Round-trip a configuration with only the pre-existing fields and one with four explicit overrides.

### `packages/ai-parrot/src/parrot/sdd/config.py` (MODIFY)

Anchor (1 occurrence): class JiraSyncSettings(BaseModel):

```python
feature_issue_type: str = "Feature"
enhancement_issue_type: str = "Enhancement"
hotfix_issue_type: str = "Hotfix"
bug_issue_type: str = "Bug"
```

### FILL IN checklist

- [ ] The four defaults are Feature, Enhancement, Hotfix and Bug. A configured override reaches the model and existing Epic/Task settings retain their values.

## Acceptance Criteria

- [ ] The four defaults are Feature, Enhancement, Hotfix and Bug. A configured override reaches the model and existing Epic/Task settings retain their values.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py::test_push_parent_field_custom -q`

## Test Specification

Retain strict extra-key handling, project validation and all manual-export defaults. Round-trip a configuration with only the pre-existing fields and one with four explicit overrides.

## Completion Note


- Task: TASK-6765
- Feature: sdd-jira-auto-create
- Implementation SHA: 8050db6d48b1a6092e1462a24d2896b87752d302
- Closed at (UTC): 2026-12-23T00:47:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
