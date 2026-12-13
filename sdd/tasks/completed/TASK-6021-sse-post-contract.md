# TASK-6021: Exercise SSE selection through AgentTalk.post

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6020
**Discovered-from**: `issue:8c1cb45ff593`

## Context

Approved FEAT-952 ledger follow-up for issue:8c1cb45ff593.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Drive AgentTalk.post through the real request section with offline bot/session fakes. Verify invalid selector 400 before bot execution; body/Accept precedence; no stream_format or sse kwargs reach ask or ask_stream; non-stream, forced JSON and HITL paths obey the selector validation contract.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Exercise SSE selection through AgentTalk.post |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:168`: `def test_sse_frame_shape() -> None:` (1 occurrences).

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
2. Drive AgentTalk.post through the real request section with offline bot/session fakes. Verify invalid selector 400 before bot execution; body/Accept precedence; no stream_format or sse kwargs reach ask or ask_stream; non-stream, forced JSON and HITL paths obey the selector validation contract.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)

```text
Anchor: def test_sse_frame_shape() -> None:
Occurrences: 1
Apply: Drive AgentTalk.post through the real request section with offline bot/session fakes. Verify invalid selector 400 before bot execution; body/Accept precedence; no stream_format or sse kwargs reach ask or ask_stream; non-stream, forced JSON and HITL paths obey the selector validation contract.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Drive AgentTalk.post through the real request section with offline bot/session fakes. Verify invalid selector 400 before bot execution; body/Accept precedence; no stream_format or sse kwargs reach ask or ask_stream; non-stream, forced JSON and HITL paths obey the selector validation contract.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6021
- Feature: agent-talk-streaming-sse
- Implementation SHA: 34ec647eb86e6fb8143677c33a7724db33fef978
- Closed at (UTC): 2026-12-04T01:53:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 46 tests pass including the decorated post path: invalid selector 400, precedence, no leaked framing kwargs, forced JSON and HITL resume behavior; lint passes. |
| tests | passed |
