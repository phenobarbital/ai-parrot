# TASK-6774: Persist and replay utility candidates

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Define UtilityCandidate(BaseModel) with forbidden extras, resolved feature, validated UUID strings execution_id and action_id, action matching ^[a-z][a-z0-9_]{0,47}$, and origin Literal["self","fallback"]. Canonicalize UUID identity before keying. See spec §3 and §5. Independent changes to packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py; uses existing repository contracts.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

Deliver persist and replay utility candidates. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | Persist and replay utility candidates |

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

UtilityCandidate and coder_record_candidate are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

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

1. Define UtilityCandidate(BaseModel) with forbidden extras, resolved feature, validated UUID strings execution_id and action_id, action matching ^[a-z][a-z0-9_]{0,47}$, and origin Literal["self","fallback"]. Canonicalize UUID identity before keying.
2. Add async record_candidate(self, candidate: UtilityCandidate) -> CoderFeedbackReceipt on CoderFeedbackStore. Use the existing InsightRecordedPayload, LedgerEvent and append_durably route; key utility_candidate by category, execution and action ID. Scope duplicate lookup plus append to the shared repository, including concurrent store instances.
3. Replay the first valid event off the event loop. Identical replay returns its receipt; incompatible reuse yields observation_conflict. Distinguish invalid stored rows from an unreadable ledger; log no payload. Keep defect recall isolated.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` (MODIFY)

Verbatim anchor at line 84, 1 exact occurrence.

```text
class CoderFeedbackStore:
```

Apply the ordered edits above within this module. Keep ledger identities repository-scoped and write through the durable append path.

### FILL IN checklist

- [ ] A retry from a second worktree records one action. Conflicts and persistence failures are distinguishable.
- [ ] Old defect histories retain their existing interpretation.

## Acceptance Criteria

- [ ] A retry from a second worktree records one action. Conflicts and persistence failures are distinguishable.
- [ ] Old defect histories retain their existing interpretation.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py::test_replay_deduplicates_occurrences_and_isolates_models`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6774
- Feature: sdd-coder-utility-seat
- Implementation SHA: bc8da63792d91326a9e7cd15fdb7f006ede69aad
- Closed at (UTC): 2026-12-23T01:04:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 159s · Tokens: 99963 total |
