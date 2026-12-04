# TASK-6019: Stop the SSE pump without cancelling shared backpressure

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6018
**Discovered-from**: `issue:d41f2951ae7e`

## Context

Approved FEAT-952 ledger follow-up for issue:d41f2951ae7e.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Extend private _sse_tool_events with keyword-only transport: asyncio.Transport | None = None and pass the current request transport; add a private five-second shutdown timeout constant. Stop normal and error-path pumping with a queue sentinel and a bounded graceful wait; finish the active write before terminal frames. On timeout abort the transport before cancellation and prevent further writes. Consolidate write handling. Reproduce the shared drain waiter and exercise timeout and client cancellation cleanup.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Stop the SSE pump without cancelling shared backpressure |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Stop the SSE pump without cancelling shared backpressure |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/agent.py:148`: `async def _sse_tool_events(` (1 occurrences).
- `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:527`: `class _StalledToolWriteRecorder(_Recorder):` (1 occurrences).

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
2. Extend private _sse_tool_events with keyword-only transport: asyncio.Transport | None = None and pass the current request transport; add a private five-second shutdown timeout constant. Stop normal and error-path pumping with a queue sentinel and a bounded graceful wait; finish the active write before terminal frames. On timeout abort the transport before cancellation and prevent further writes. Consolidate write handling. Reproduce the shared drain waiter and exercise timeout and client cancellation cleanup.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```text
Anchor: async def _sse_tool_events(
Occurrences: 1
Apply: Extend private _sse_tool_events with keyword-only transport: asyncio.Transport | None = None and pass the current request transport; add a private five-second shutdown timeout constant. Stop normal and error-path pumping with a queue sentinel and a bounded graceful wait; finish the active write before terminal frames. On timeout abort the transport before cancellation and prevent further writes. Consolidate write handling. Reproduce the shared drain waiter and exercise timeout and client cancellation cleanup.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)

```text
Anchor: class _StalledToolWriteRecorder(_Recorder):
Occurrences: 1
Apply: Extend private _sse_tool_events with keyword-only transport: asyncio.Transport | None = None and pass the current request transport; add a private five-second shutdown timeout constant. Stop normal and error-path pumping with a queue sentinel and a bounded graceful wait; finish the active write before terminal frames. On timeout abort the transport before cancellation and prevent further writes. Consolidate write handling. Reproduce the shared drain waiter and exercise timeout and client cancellation cleanup.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Extend private _sse_tool_events with keyword-only transport: asyncio.Transport | None = None and pass the current request transport; add a private five-second shutdown timeout constant. Stop normal and error-path pumping with a queue sentinel and a bounded graceful wait; finish the active write before terminal frames. On timeout abort the transport before cancellation and prevent further writes. Consolidate write handling. Reproduce the shared drain waiter and exercise timeout and client cancellation cleanup.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6019
- Feature: agent-talk-streaming-sse
- Implementation SHA: 23d8e10497f4e80201bded21a200c8802f5bfd98
- Closed at (UTC): 2026-12-04T01:50:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 32 tests pass; real aiohttp shared drain waiter survives normal/error cleanup, timeout closes transport before cancellation, and no pump tasks survive; lint passes. |
| tests | passed |
