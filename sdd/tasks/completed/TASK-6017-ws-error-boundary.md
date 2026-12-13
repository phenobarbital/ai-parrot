# TASK-6017: Verify WebSocket failures conceal exception details

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6015
**Discovered-from**: `issue:c264d6663d5f`

## Context

Approved FEAT-952 ledger follow-up for issue:c264d6663d5f.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Retain fixed public WebSocket error messages, document the boundary, and assert exception details stay in server logs across distinct exception types with correlated session and turn IDs.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Verify WebSocket failures conceal exception details |
| `packages/ai-parrot-server/tests/handlers/test_stream_identity.py` | MODIFY | Verify WebSocket failures conceal exception details |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/stream.py:823`: `async def _handle_message(` (1 occurrences).
- `packages/ai-parrot-server/tests/handlers/test_stream_identity.py:121`: `class _WebSocket:` (1 occurrences).

### Does NOT Exist

- No separate public AgentTalk SSE controller or new authentication backend is declared; extend these existing paths.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/stream.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_stream_identity.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and existing behavior before editing, because the parent feature already has implementation commits.
2. Retain fixed public WebSocket error messages, document the boundary, and assert exception details stay in server logs across distinct exception types with correlated session and turn IDs.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/src/parrot/handlers/stream.py` (MODIFY)

```text
Anchor: async def _handle_message(
Occurrences: 1
Apply: Retain fixed public WebSocket error messages, document the boundary, and assert exception details stay in server logs across distinct exception types with correlated session and turn IDs.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### `packages/ai-parrot-server/tests/handlers/test_stream_identity.py` (MODIFY)

```text
Anchor: class _WebSocket:
Occurrences: 1
Apply: Retain fixed public WebSocket error messages, document the boundary, and assert exception details stay in server logs across distinct exception types with correlated session and turn IDs.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Retain fixed public WebSocket error messages, document the boundary, and assert exception details stay in server logs across distinct exception types with correlated session and turn IDs.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_stream_identity.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6017
- Feature: agent-talk-streaming-sse
- Implementation SHA: 17177d52ed35073642f2a3a3367b9b55d6058ede
- Closed at (UTC): 2026-12-04T01:46:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 63 tests pass; three exception types retain traceback in server logs and expose only a generic correlated WebSocket error; lint passes. |
| tests | passed |
