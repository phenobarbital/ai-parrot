# TASK-6014: Resolve subprotocol identity before URI authorization

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Discovered-from**: `issue:77ab3bd99304`

## Context

Approved FEAT-952 ledger follow-up for issue:77ab3bd99304.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Adapt a validated WebSocket subprotocol JWT into the downstream Authorization bearer header on a cloned request; do not mark it authenticated ahead of native auth. Retain the handler URI defense. Prove group allow, group deny, invalid/revoked tokens, missing users, and both setup orders with real middleware and PDP.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Resolve subprotocol identity before URI authorization |
| `packages/ai-parrot-server/tests/integration/test_stream_ws_subprotocol_abac.py` | MODIFY | Resolve subprotocol identity before URI authorization |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/stream.py:774`: `async def _ws_subprotocol_preauth_middleware` (1 occurrences).
- `packages/ai-parrot-server/tests/integration/test_stream_ws_subprotocol_abac.py:160`: `class TestSubprotocolOnlyUriPolicy:` (1 occurrences).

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
      "path": "packages/ai-parrot-server/tests/integration/test_stream_ws_subprotocol_abac.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and existing behavior before editing, because the parent feature already has implementation commits.
2. Adapt a validated WebSocket subprotocol JWT into the downstream Authorization bearer header on a cloned request; do not mark it authenticated ahead of native auth. Retain the handler URI defense. Prove group allow, group deny, invalid/revoked tokens, missing users, and both setup orders with real middleware and PDP.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/src/parrot/handlers/stream.py` (MODIFY)

```text
Anchor: async def _ws_subprotocol_preauth_middleware
Occurrences: 1
Apply: Adapt a validated WebSocket subprotocol JWT into the downstream Authorization bearer header on a cloned request; do not mark it authenticated ahead of native auth. Retain the handler URI defense. Prove group allow, group deny, invalid/revoked tokens, missing users, and both setup orders with real middleware and PDP.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### `packages/ai-parrot-server/tests/integration/test_stream_ws_subprotocol_abac.py` (MODIFY)

```text
Anchor: class TestSubprotocolOnlyUriPolicy:
Occurrences: 1
Apply: Adapt a validated WebSocket subprotocol JWT into the downstream Authorization bearer header on a cloned request; do not mark it authenticated ahead of native auth. Retain the handler URI defense. Prove group allow, group deny, invalid/revoked tokens, missing users, and both setup orders with real middleware and PDP.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Adapt a validated WebSocket subprotocol JWT into the downstream Authorization bearer header on a cloned request; do not mark it authenticated ahead of native auth. Retain the handler URI defense. Prove group allow, group deny, invalid/revoked tokens, missing users, and both setup orders with real middleware and PDP.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_stream_ws_subprotocol_abac.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_stream_identity.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6014
- Feature: agent-talk-streaming-sse
- Implementation SHA: 87f420861847568048a91851a3008ba449780b99
- Closed at (UTC): 2026-12-04T01:41:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 58 tests pass; native identity precedes URI ABAC in both setup orders, with revoked and unresolved credentials rejected; lint passes. |
| tests | passed |
