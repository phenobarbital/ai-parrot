# TASK-6777: Bind candidate writes to the owning execution

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6774
**Assigned-to**: unassigned

## Context

Add the scoped recording entry point next to record_feedback. Use _resolve_feature and _require_execution_owns before constructing UtilityCandidate. Resolve the persisted feature from the execution; validate all direct engine arguments again. See spec §3 and §5. TASK-6774 supplies CoderFeedbackStore.record_candidate and UtilityCandidate.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

Deliver bind candidate writes to the owning execution. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Bind candidate writes to the owning execution |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import asyncio`
- `from pydantic import ValidationError as PydanticValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2035` — `def _require_execution_owns(self, ctx: _FeatureCtx, execution_id: str) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3924` — `async def feedback_report(self, feature: str, worktree: str) -> CoderReviewReport:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1404` — `async def bg_status(`

### Does NOT Exist

UtilityCandidate and coder_record_candidate are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._require_execution_owns"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add the scoped recording entry point next to record_feedback. Use _resolve_feature and _require_execution_owns before constructing UtilityCandidate. Resolve the persisted feature from the execution; validate all direct engine arguments again.
2. Open the shared CoderFeedbackStore.from_root through asyncio.to_thread and await record_candidate. Map absent execution, wrong scope, malformed evidence, conflicting replay and storage failure to execution_not_found, execution_scope_mismatch, evidence_invalid, observation_conflict and evidence_persistence_failed respectively.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Verbatim anchor at line 618, 1 exact occurrence.

```text
class SddCoderEngine:
```

Apply the ordered edits above within this module. Use the existing engine ownership checks and typed failure boundary.

### FILL IN checklist

- [ ] A foreign execution cannot persist candidate metadata.
- [ ] The first valid receipt survives a retry and engine restart.

## Acceptance Criteria

- [ ] A foreign execution cannot persist candidate metadata.
- [ ] The first valid receipt survives a retry and engine restart.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py::test_restart_rejects_unknown_uid_and_wrong_durable_scope`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6777
- Feature: sdd-coder-utility-seat
- Implementation SHA: 26e1dc649b3fec8917e4ebaf9dd3256d704e8516
- Closed at (UTC): 2026-12-23T01:15:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 95s · Tokens: 99508 total |
