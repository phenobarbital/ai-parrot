# TASK-6766: Preserve eligibility on new ledger opening payloads

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Add the optional boolean marker to IssueOpenedPayload. Omit only this field during serialization when absent, including ordinary model_dump() calls, so legacy producers keep the same event bytes and IDs.

## Scope

**Ladder**: | M2: Ledger integration | R7 | MergePlan at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:38`. Does NOT Exist: first-group eligibility in the shared delivery plan (query: `rg -n 'jira_auto_create' packages/ai-parrot/src/parrot/knowledge/wiki/ledger`) | G2, G3, AC3–AC5 | eligibility flag and batch integration | ~75 |

Independent payload schema in events.py.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | Preserve eligibility on new ledger opening payloads |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing file imports. No new import is required by the blueprint.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:35` — `class IssueOpenedPayload(BaseModel):` (IssueOpenedPayload).

### Does NOT Exist

IssueOpenedPayload.jira_auto_eligible on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#IssueOpenedPayload"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add the optional boolean marker to IssueOpenedPayload. Omit only this field during serialization when absent, including ordinary model_dump() calls, so legacy producers keep the same event bytes and IDs.
2. Verify omitted, true and explicit false separately. Preserve all unrelated fields, canonical event hashing and prior event parsing.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` (MODIFY)

Anchor (1 occurrence): class IssueOpenedPayload(BaseModel):

```python
jira_auto_eligible: bool | None = Field(default=None, exclude_if=lambda value: value is None)
```

### FILL IN checklist

- [ ] An unmarked legacy opening round-trips with the same payload and identifier. The boolean values survive serialization.

## Acceptance Criteria

- [ ] An unmarked legacy opening round-trips with the same payload and identifier. The boolean values survive serialization.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py::test_push_creates_epic_once_per_group -q`

## Test Specification

Verify omitted, true and explicit false separately. Preserve all unrelated fields, canonical event hashing and prior event parsing.

## Completion Note


- Task: TASK-6766
- Feature: sdd-jira-auto-create
- Implementation SHA: e60f483e17cc9c764833c094174d73c23f412fc2
- Closed at (UTC): 2026-12-23T00:47:50+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
