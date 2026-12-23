# TASK-6785: Expose handle-only condensation over MCP

**Feature**: FEAT-1048 - SDD worker utility seat and candidate recording
**Spec**: `sdd/specs/sdd-coder-utility-seat.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6775, TASK-6778, TASK-6784
**Assigned-to**: unassigned

## Context

Register the condensation request schema under coder_condense_validation. Add async coder_condense_validation(self, feature: str, worktree: str, execution_id: str, action_id: str, bg_handle: str) -> CoderResult. See spec §3 and §5. TASK-6775 supplies condensation request schema. TASK-6778 supplies existing candidate registration in toolkit.py. TASK-6784 supplies condensation engine entry point.

## Scope

**Ladder**: M2 condensation · R7 · `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) · AC3–6 · bounded operation, reporting and worker rules · 155

Deliver expose handle-only condensation over MCP. Limit edits to the declared files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | Expose handle-only condensation over MCP |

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

UtilityCall and coder_condense_validation are absent from the base implementation. Use the dependency contracts above for interfaces introduced by this feature.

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

1. Register the condensation request schema under coder_condense_validation. Add async coder_condense_validation(self, feature: str, worktree: str, execution_id: str, action_id: str, bg_handle: str) -> CoderResult.
2. Use _run to forward the five fields. Document checked text as an aid to reading the log. Preserve status=ok with data.outcome ok/fallback for scoped results and the error envelope for invalid ownership or failed persistence.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` (MODIFY)

Verbatim anchor at line 92, 1 exact occurrence.

```text
class SddCoderToolkit(AbstractToolkit):
```

Apply the ordered edits above within this module. Update the arg_models mapping and the matching public coroutine together.

### FILL IN checklist

- [ ] Discovery exposes a handle and scoped IDs; callers cannot supply prompt, model, tools, paths or log text.
- [ ] Fallback and errors remain distinct and the caller can retrieve authoritative evidence.

## Acceptance Criteria

- [ ] Discovery exposes a handle and scoped IDs; callers cannot supply prompt, model, tools, paths or log text.
- [ ] Fallback and errors remain distinct and the caller can retrieve authoritative evidence.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py::test_bg_status_pre_execute_validates_schema`

## Test Specification

Use the validation command above and verify the feature-specific cases in the acceptance criteria. Use fixture data for any ledger, usage or provider inputs.

## Agent Instructions

Read the spec and dependency contracts before editing. Record actual verification in the completion note.

## Completion Note

Pending implementation.
