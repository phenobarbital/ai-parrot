# TASK-6778: Expose candidate recording over MCP

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6775, TASK-6777
**Assigned-to**: unassigned

## Context

Add coder_record_candidate to SddCoderToolkit.arg_models. Define async coder_record_candidate(self, feature: str, worktree: str, execution_id: str, action_id: str, action: str, origin: Literal["self","fallback"]) -> CoderResult. See spec §3 and §5. TASK-6775 supplies candidate request schema. TASK-6777 supplies scoped record_candidate engine entry point.

## Scope

**Ladder**: M1 candidates · R7 · `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC1–2 · typed events, tool, replay, worker instructions · 110

Deliver expose candidate recording over MCP. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | Expose candidate recording over MCP |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import asyncio`
- `from typing import Any, Awaitable, Dict, List, Literal, Optional, Union`
- `from pydantic import BaseModel, ConfigDict, Field, ValidationError`

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:97` — `arg_models: Dict[str, type[BaseModel]] = {`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:248` — `async def _run(`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:539` — `async def coder_feedback_report(self, feature: str, worktree: str) -> CoderResult:`

### Does NOT Exist

UtilityCandidate and coder_record_candidate are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit._run"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add coder_record_candidate to SddCoderToolkit.arg_models. Define async coder_record_candidate(self, feature: str, worktree: str, execution_id: str, action_id: str, action: str, origin: Literal["self","fallback"]) -> CoderResult.
2. Describe worker-generated IDs and allowed origins in the MCP docstring. Forward the validated arguments to the engine through _run, preserving its receipt and scoped errors. Keep the report tool on its existing read-only schema.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` (MODIFY)

Verbatim anchor at line 92, 1 exact occurrence.

```text
class SddCoderToolkit(AbstractToolkit):
```

Apply the ordered edits above within this module. Update the arg_models mapping and the matching public coroutine together.

### FILL IN checklist

- [ ] MCP discovery advertises only the declared fields.
- [ ] Recording returns the existing result envelope for success and scoped errors.

## Acceptance Criteria

- [ ] MCP discovery advertises only the declared fields.
- [ ] Recording returns the existing result envelope for success and scoped errors.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_toolkit_result_is_json_serialisable_via_post_execute`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note


- Task: TASK-6778
- Feature: sdd-coder-utility-seat
- Implementation SHA: 98730b7b04d7b5e117bd923fafb8c1f388a14605
- Closed at (UTC): 2026-12-23T13:24:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review_notes | Attempt 3 carries the adopted attempt-2 diff (gpt-5.6-sol). Attempts 1-2 failed only on the pinned tool list, fixed in f8b97161d0 with user approval. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 3 · Duration: n/a · Tokens: 73522 |
