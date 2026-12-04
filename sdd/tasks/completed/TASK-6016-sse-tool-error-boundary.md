# TASK-6016: Verify failed tool events conceal exception details

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6000
**Discovered-from**: `issue:6eb581e4a80d`

## Context

Approved FEAT-952 ledger follow-up for issue:6eb581e4a80d.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Retain the shared sanitized _tool_event_frame contract and add AgentTalk lifecycle-to-wire coverage for failed tools. Assert raw exception text never appears in failed tool_event frames.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Verify failed tool events conceal exception details |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Verify failed tool events conceal exception details |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/agent.py:177`: `def _publish(event: Any) -> None:` (1 occurrences).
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
2. Retain the shared sanitized _tool_event_frame contract and add AgentTalk lifecycle-to-wire coverage for failed tools. Assert raw exception text never appears in failed tool_event frames.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```text
Anchor: def _publish(event: Any) -> None:
Occurrences: 1
Apply: Retain the shared sanitized _tool_event_frame contract and add AgentTalk lifecycle-to-wire coverage for failed tools. Assert raw exception text never appears in failed tool_event frames.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)

```text
Anchor: class _FailureBot:
Occurrences: 1
Apply: Retain the shared sanitized _tool_event_frame contract and add AgentTalk lifecycle-to-wire coverage for failed tools. Assert raw exception text never appears in failed tool_event frames.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Retain the shared sanitized _tool_event_frame contract and add AgentTalk lifecycle-to-wire coverage for failed tools. Assert raw exception text never appears in failed tool_event frames.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6016
- Feature: agent-talk-streaming-sse
- Implementation SHA: 71ece7bc6f2398f6d426743179607ceb7fab9660
- Closed at (UTC): 2026-12-04T01:45:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 27 tests pass including real failed-tool lifecycle dispatch into sanitized AgentTalk SSE; lint passes. |
| tests | passed |
