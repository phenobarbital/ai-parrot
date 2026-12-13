# TASK-6020: Keep SSE response recorders local to each request

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6019
**Discovered-from**: `issue:afd1b21cdd48`

## Context

Approved FEAT-952 ledger follow-up for issue:afd1b21cdd48.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Remove class-level recorder state; capture response instances per invocation and use local observers for concurrent tests. Keep all existing isolation and cleanup tests effective.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Keep SSE response recorders local to each request |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:25`: `class _Recorder:` (1 occurrences).

### Does NOT Exist

- No separate public AgentTalk SSE controller or new authentication backend is declared; extend these existing paths.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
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
2. Remove class-level recorder state; capture response instances per invocation and use local observers for concurrent tests. Keep all existing isolation and cleanup tests effective.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)

```text
Anchor: class _Recorder:
Occurrences: 1
Apply: Remove class-level recorder state; capture response instances per invocation and use local observers for concurrent tests. Keep all existing isolation and cleanup tests effective.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Remove class-level recorder state; capture response instances per invocation and use local observers for concurrent tests. Keep all existing isolation and cleanup tests effective.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6020
- Feature: agent-talk-streaming-sse
- Implementation SHA: 0bd60bd02de8aa44c59a56728d051fc170604a08
- Closed at (UTC): 2026-12-04T01:51:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 32 tests pass with local response observers and distinct concurrent stream return values; shared class recorder state removed; lint passes. |
| tests | passed |
