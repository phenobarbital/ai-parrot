# TASK-6784: Run and check one bounded condensation attempt

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6783, TASK-6781
**Assigned-to**: unassigned

## Context

Implement the condensation engine entry point with feature, worktree, execution_id, action_id and bg_handle. Reject invalid scope/handle with the existing error envelope. For a scoped skip return a terminal fallback reason. Serialize action replay; an interrupted start yields already_started. Never persist untrusted scope. See spec §3 and §5. TASK-6783 supplies owned log, pricing checks and atomic admission helpers. TASK-6781 supplies started and terminal receipts.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver run and check one bounded condensation attempt. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Run and check one bounded condensation attempt |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import asyncio`
- `from pydantic import ValidationError as PydanticValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2035` — `def _require_execution_owns(self, ctx: _FeatureCtx, execution_id: str) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3924` — `async def feedback_report(self, feature: str, worktree: str) -> CoderReviewReport:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1404` — `async def bg_status(`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:391` — `async def admit(self, task_id: str, key: ModelKey, *, wait: bool = True) -> str:`
- `packages/ai-parrot/src/parrot/clients/base.py:2251` — `async def ask(`
- `packages/ai-parrot/src/parrot/clients/factory.py:257` — `def create(`

### Does NOT Exist

UtilityCall and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Implement the condensation engine entry point with feature, worktree, execution_id, action_id and bg_handle. Reject invalid scope/handle with the existing error envelope. For a scoped skip return a terminal fallback reason. Serialize action replay; an interrupted start yields already_started. Never persist untrusted scope.
2. In roster order select the first free healthy MCP cheap identity with exact backend/model mapping using FEAT-1047. Skip native, busy, suspended or substituted seats. If the selected identity cannot be priced, persist budget_unverified before any call. Admit without waiting; skip unsupported clients before spending. Use the exact mapped AbstractClient once, fixed system instructions, explicit model, history=None, use_tools=False, temperature=0, max_tokens=1500, 30-second timeout, provider retries and model fallback disabled.
3. Validate plain text at most 4,000 Unicode characters with exactly one nonempty Result, Failures and Evidence section in order. Require referenced test IDs/counts in the input and consistency with authoritative exit status. Reject unsafe instructions. Persist terminal metadata without raw text; return checked text only in the live result. On cancellation finalize where possible, release in finally and propagate. Preserve raw log, decision authority and original verdict.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Verbatim anchor at line 618, 1 exact occurrence.

```text
class SddCoderEngine:
```

Apply the ordered edits above within this module. Use the existing engine ownership checks and typed failure boundary.

### FILL IN checklist

- [ ] The scoped reasons log_unavailable, log_too_small, log_too_large, unsafe_input, unavailable, budget_unverified, timeout, provider_error, invalid_output and already_started are representable; persistence failure surfaces as an error.
- [ ] Success creates no coder delivery. Replays, timeout and cancellation never cause an extra invocation or leak a seat.

## Acceptance Criteria

- [ ] The scoped reasons log_unavailable, log_too_small, log_too_large, unsafe_input, unavailable, budget_unverified, timeout, provider_error, invalid_output and already_started are representable; persistence failure surfaces as an error.
- [ ] Success creates no coder delivery. Replays, timeout and cancellation never cause an extra invocation or leak a seat.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_run_validation_routes_through_run`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6784
- Feature: sdd-coder-utility-seat
- Implementation SHA: 8592dc6981bb92f816bc98a58466abaf9a1f6b53
- Closed at (UTC): 2026-12-23T01:41:40+00:00
- Fix commits: 3c12a8ad4338bfd70d07b9d0ab50d2ded8e6c377

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_notes | coder-feedback:8aa7d73d77c3a498b7a953d6 - mixed failed-run summary now accepted; no repository test reaches condense_validation yet (TASK-6788) |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 470s · Tokens: n/a |
