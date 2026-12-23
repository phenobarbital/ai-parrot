# TASK-6775: Define strict request schemas for both utility tools

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Insert the two scoped argument derivatives before CoderRecordFeedbackArgs. Inherit absolute-worktree and execution UUID validation plus forbidden extras. Require a UUID action ID on both requests. See spec §3 and §5. Independent changes to packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py; uses existing repository contracts.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver define strict request schemas for both utility tools. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | Define strict request schemas for both utility tools |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple`
- `from uuid import UUID`
- `from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:888` — `class CoderPlanArgs(_Args):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:858` — `class _Args(BaseModel):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:828` — `class CoderResult(BaseModel):`

### Does NOT Exist

coder_record_candidate and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#CoderPlanArgs"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6775",
  "spec_path": "sdd/specs/sdd-coder-utility-seat.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "modify",
      "expected_sha256": "cf4f0ba1a6856d026e2a0dca4dde127384125f52c3c54e28a062c5188dd8aa91",
      "planned_changes": "Insert the two request schemas immediately before CoderRecordFeedbackArgs.",
      "blocks": [
        "request-schemas"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "request-schemas"
  ],
  "acceptance_criteria": [
    "A relative worktree, malformed UUID or extra field fails validation.",
    "Only the recording request accepts action and origin. Only the condensation request accepts bg_handle."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_registered_schemas_require_execution_identity"
    ]
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Insert the two scoped argument derivatives before CoderRecordFeedbackArgs. Inherit absolute-worktree and execution UUID validation plus forbidden extras. Require a UUID action ID on both requests.
2. Constrain the candidate action and origin. Condensation accepts only the opaque background handle alongside scope and action ID. Leave CoderPlanArgs and the legacy response envelope compatible.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)

Verbatim anchor at line 828, 1 exact occurrence.

```text
class CoderResult(BaseModel):
```

Apply the ordered edits above within this module.

Insert before `class CoderRecordFeedbackArgs(CoderPlanArgs):` (1 occurrence). Existing UUID, Literal, Field and field_validator imports suffice.

```python id=request-schemas
class CoderRecordCandidateArgs(CoderPlanArgs):
    """Record a scoped local worker action."""
    action_id: str
    action: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    origin: Literal["self", "fallback"]

    @field_validator("action_id")
    @classmethod
    def _action_uuid(cls, value: str) -> str:
        """Normalize the action identifier for replay."""
        return str(UUID(value))


class CoderCondenseValidationArgs(CoderPlanArgs):
    """Request condensation for a registered validation handle."""
    action_id: str
    bg_handle: str = Field(min_length=1)

    @field_validator("action_id")
    @classmethod
    def _action_uuid(cls, value: str) -> str:
        """Normalize the action identifier for replay."""
        return str(UUID(value))
```

### FILL IN checklist

- [ ] A relative worktree, malformed UUID or extra field fails validation.
- [ ] Only the recording request accepts action and origin. Only the condensation request accepts bg_handle.

## Acceptance Criteria

- [ ] A relative worktree, malformed UUID or extra field fails validation.
- [ ] Only the recording request accepts action and origin. Only the condensation request accepts bg_handle.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_registered_schemas_require_execution_identity`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6775
- Feature: sdd-coder-utility-seat
- Implementation SHA: dd5a00ea7f269c4a19787bc86825e30fd6541114
- Closed at (UTC): 2026-12-23T01:04:29+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 218s · Tokens: n/a |
