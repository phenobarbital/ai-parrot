# TASK-6783: Bound validation inputs and price feature exposure

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6777, TASK-6781
**Assigned-to**: unassigned

## Context

Implement private preflight helpers in engine.py using the same execution and registry ownership checks as bg_status. Require finished coder_run_validation registration and its confined log path. Read off-loop with a bounded incremental UTF-8 decode; count 8,000–64,000 Unicode characters inclusive before any redaction or trimming. Reject blank, unsafe, oversized and unavailable logs without provider access. See spec §3 and §5. TASK-6777 supplies execution ownership binding in engine.py. TASK-6781 supplies durable start and shared feature reservation.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver bound validation inputs and price feature exposure. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Bound validation inputs and price feature exposure |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `from parrot.observability.cost.calculator import CostCalculator` — `packages/ai-parrot/src/parrot/observability/cost/calculator.py`
- `from parrot.security.redaction import redact_text` — `packages/ai-parrot/src/parrot/security/redaction.py`

- `import asyncio`
- `from pydantic import ValidationError as PydanticValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2035` — `def _require_execution_owns(self, ctx: _FeatureCtx, execution_id: str) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3924` — `async def feedback_report(self, feature: str, worktree: str) -> CoderReviewReport:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1404` — `async def bg_status(`
- `packages/ai-parrot/src/parrot/observability/cost/calculator.py:274` — `def price_call(`
- `scripts/sdd/token_audit.py:141` — `def parse_transcript(`
- `packages/ai-parrot/src/parrot/security/redaction.py:49` — `def redact_text(text: str) -> str:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:468` — `def _resolve_confined_log_path(self, log_path: Path | str, previous_log_bytes: int) -> Tuple[Path, int]:`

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
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.bg_status"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Implement private preflight helpers in engine.py using the same execution and registry ownership checks as bg_status. Require finished coder_run_validation registration and its confined log path. Read off-loop with a bounded incremental UTF-8 decode; count 8,000–64,000 Unicode characters inclusive before any redaction or trimming. Reject blank, unsafe, oversized and unavailable logs without provider access.
2. Redact and screen the bounded input with redact_text. Use measured comparable worker-only feature usage, excluding coder subagents and counting worker cache usage. Reprice the actual provider/model token categories through CostCalculator.price_call. Treat missing rates, incomplete measurements, missing fallback bounds or incomparable runs as budget_unverified. For Anthropic worker rows normalize inclusive input for the calculator: uncached input plus cache reads, with cache creation reported separately. Never use the token audit’s zero-price fallback.
3. Derive remaining exposure from priced baseline savings minus spent and outstanding reservations. Under the shared feature reservation include worst-case request and capped output, worker overhead and full priced local fallback. Do not double-count cache tokens or use a caller estimate. Reserve only immediately before the paid attempt.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

Verbatim anchor at line 618, 1 exact occurrence.

```text
class SddCoderEngine:
```

Apply the ordered edits above within this module. Use the existing engine ownership checks and typed failure boundary.

### FILL IN checklist

- [ ] Outside input bounds, unknown pricing and insufficient savings each produce zero provider calls.
- [ ] Two competing requests cannot reserve the same feature savings.

## Acceptance Criteria

- [ ] Outside input bounds, unknown pricing and insufficient savings each produce zero provider calls.
- [ ] Two competing requests cannot reserve the same feature savings.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_bg_status_routes_through_run`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6783
- Feature: sdd-coder-utility-seat
- Implementation SHA: 807bc5710e5d67601688aa304f8fde030947158d
- Closed at (UTC): 2026-12-23T01:30:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review_notes | No producer yet for utility-baselines/<feature>.json: paid attempts return budget_unverified |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 211s · Tokens: 185941 total |
