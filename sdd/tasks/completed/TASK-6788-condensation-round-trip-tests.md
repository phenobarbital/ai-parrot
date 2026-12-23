# TASK-6788: Exercise utility MCP and worker fallback end to end

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6785, TASK-6786
**Assigned-to**: unassigned

## Context

Add offline round trips with fake qwen/minimax clients and native Haiku. Cover unknown and foreign scope/handles, unfinished validation, path confinement, redaction, blank/injected logs and 7,999/8,000/64,000/64,001 characters including multibyte text. Assert zero provider calls on preflight failures. See spec §3 and §5. TASK-6785 supplies public MCP schemas and envelopes. TASK-6786 supplies worker rules and allowlist changes.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver exercise utility MCP and worker fallback end to end. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` | MODIFY | Exercise utility MCP and worker fallback end to end |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import pytest`
- `from pydantic import BaseModel, ValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py:57` — `def test_toolkit_exposes_execution_lifecycle_tools(three_seat_roster):`

### Does NOT Exist

UtilityCall and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py#test_toolkit_exposes_execution_lifecycle_tools"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add offline round trips with fake qwen/minimax clients and native Haiku. Cover unknown and foreign scope/handles, unfinished validation, path confinement, redaction, blank/injected logs and 7,999/8,000/64,000/64,001 characters including multibyte text. Assert zero provider calls on preflight failures.
2. Test exact model, unavailable seats, no retries/history/tools, 30-second timeout and cancellation, replay races and release. Exercise 4,000/4,001 output boundaries, section errors, invented IDs/counts, instructions and exit-status contradictions. Check receipts contain no payload and original evidence remains authoritative.
3. Add test_utility_worker_contract_matches_toolkit for the documented public interface. Assert one local fallback with the same action UUID and prompt parity across all variants, including MCP absent. Prove successful and fallback envelopes over the real toolkit boundary.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` (MODIFY)

Verbatim anchor at line 57, 1 exact occurrence.

```text
def test_toolkit_exposes_execution_lifecycle_tools(three_seat_roster):
```

Apply the ordered edits above within this module.

### FILL IN checklist

- [ ] All tests use sanitized generated logs, deterministic IDs and fake clients.
- [ ] A replay after restart cannot spend twice; provider failure leaves the seat available.

## Acceptance Criteria

- [ ] All tests use sanitized generated logs, deterministic IDs and fake clients.
- [ ] A replay after restart cannot spend twice; provider failure leaves the seat available.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Run all new cases offline using the temporary fixtures in the blueprint.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6788
- Feature: sdd-coder-utility-seat
- Implementation SHA: 87f44416df8dec5907782b36da3b10ae71f86812
- Closed at (UTC): 2026-12-23T15:23:27+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review_notes | Defects its xfail exposed are fixed in fc5b6ec52d (TASK-6784 review fix). |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 359s · Tokens: 181411 |
