# TASK-6781: Persist utility call starts and terminal receipts

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6774
**Assigned-to**: unassigned

## Context

Add UtilityCall with the spec §3 M2 signature: scoped feature, execution_id and action_id, fixed condense_validation_log operation, nullable bounded backend/model, nullable nonnegative input/output tokens, ok/fallback outcome and bounded reason code. Reject extras and raw text. See spec §3 and §5. TASK-6774 supplies candidate ledger schema and shared serialization in coder_feedback.py.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver persist utility call starts and terminal receipts. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | Persist utility call starts and terminal receipts |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `from parrot.knowledge.wiki.ledger.events import InsightRecordedPayload, LedgerEvent`
- `from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably`

- `import asyncio`
- `from typing import Annotated, Literal`
- `from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:78` — `class CoderFeedbackReceipt(BaseModel):`
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84` — `class CoderFeedbackStore:`
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:100` — `async def record(self, feedback: CoderFeedback) -> CoderFeedbackReceipt:`

### Does NOT Exist

UtilityCall and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#CoderFeedbackStore"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add UtilityCall with the spec §3 M2 signature: scoped feature, execution_id and action_id, fixed condense_validation_log operation, nullable bounded backend/model, nullable nonnegative input/output tokens, ok/fallback outcome and bounded reason code. Reject extras and raw text.
2. Add async record_utility_call(self, call: UtilityCall) -> CoderFeedbackReceipt. Persist one terminal utility_call per scoped action, including skips. Protect a distinct durable started subject before invocation. Make replay and crash recovery distinguish started, terminal, and never attempted; protect concurrent store instances and workers.
3. Use the repository ledger to serialize reservation, started receipt and exposure accounting for a feature. Preserve uncertainty after interruption. Never release exposure as unused when billing is unknown. A candidate and a call may share IDs.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` (MODIFY)

Verbatim anchor at line 84, 1 exact occurrence.

```text
class CoderFeedbackStore:
```

Apply the ordered edits above within this module. Keep ledger identities repository-scoped and write through the durable append path.

### FILL IN checklist

- [ ] A restart or concurrent request cannot authorize another paid attempt for an action with a started receipt.
- [ ] Fallbacks before provider access and calls without usage can be represented without fabricating tokens.

## Acceptance Criteria

- [ ] A restart or concurrent request cannot authorize another paid attempt for an action with a started receipt.
- [ ] Fallbacks before provider access and calls without usage can be represented without fabricating tokens.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py::test_durable_identity_conflicts_and_corruption_fail_closed`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6781
- Feature: sdd-coder-utility-seat
- Implementation SHA: d8b4bb6e6e2a1ea554bf0ab65977d3ae2730406f
- Closed at (UTC): 2026-12-23T01:16:03+00:00
- Fix commits: e0773f5303d294362329df3532d2687443bd4b11

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_notes | coder-feedback:f675799bfc484b7a29c7a75c - added missing exposure reservation |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 208s · Tokens: 124193 total |
