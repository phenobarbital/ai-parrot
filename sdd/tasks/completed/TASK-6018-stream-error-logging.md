# TASK-6018: Preserve original streaming failure when error delivery fails

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6016
**Discovered-from**: `issue:1fb97252ae6f`

## Context

Approved FEAT-952 ledger follow-up for issue:1fb97252ae6f.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Log the original stream exception with traceback before attempting error-frame delivery. Contain secondary write and EOF failures; preserve cancellation semantics. Test SSE and chunked response failures.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Preserve original streaming failure when error delivery fails |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Preserve original streaming failure when error delivery fails |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/agent.py:3242`: `self._cancel_suggestions_task(ai_message)` (2 occurrences).
- `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:121`: `class _FailureBot:` (1 occurrences).

### Does NOT Exist

- No separate public AgentTalk SSE controller or new authentication backend is declared; extend these existing paths.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and existing behavior before editing, because the parent feature already has implementation commits.
2. Log the original stream exception with traceback before attempting error-frame delivery. Contain secondary write and EOF failures; preserve cancellation semantics. Test SSE and chunked response failures.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```text
Anchor: self._cancel_suggestions_task(ai_message)
Occurrences: 2
Select the occurrence in the relevant streaming exception handler or page heading, using its enclosing method/section; do not globally replace.
Apply: Log the original stream exception with traceback before attempting error-frame delivery. Contain secondary write and EOF failures; preserve cancellation semantics. Test SSE and chunked response failures.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)

```text
Anchor: class _FailureBot:
Occurrences: 1
Apply: Log the original stream exception with traceback before attempting error-frame delivery. Contain secondary write and EOF failures; preserve cancellation semantics. Test SSE and chunked response failures.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Log the original stream exception with traceback before attempting error-frame delivery. Contain secondary write and EOF failures; preserve cancellation semantics. Test SSE and chunked response failures.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6018
- Feature: agent-talk-streaming-sse
- Implementation SHA: fc241cea4cc4e29cfd79878d1030442bceaee815
- Closed at (UTC): 2026-12-04T01:47:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 29 tests pass; original stream exception is logged with traceback before failed error/EOF delivery in SSE and chunked modes; lint passes. |
| tests | passed |
