# TASK-6015: Honor explicit bot opt-in for stream model overrides

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6014
**Discovered-from**: `issue:45839bb7cd67`

## Context

Approved FEAT-952 ledger follow-up for issue:45839bb7cd67.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Allow llm/model only for a superuser or allow_custom_llm is True; preserve max_tokens clamping and the body allowlist. Test exact True versus truthy values across stream transports.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Honor explicit bot opt-in for stream model overrides |
| `packages/ai-parrot-server/tests/handlers/test_stream_identity.py` | MODIFY | Honor explicit bot opt-in for stream model overrides |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/stream.py:257`: `def _restrict_ask_kwargs(` (1 occurrences).
- `packages/ai-parrot-server/tests/handlers/test_stream_identity.py:150`: `async def test_non_superuser_cannot_override_identity_or_server_context` (1 occurrences).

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
2. Allow llm/model only for a superuser or allow_custom_llm is True; preserve max_tokens clamping and the body allowlist. Test exact True versus truthy values across stream transports.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/src/parrot/handlers/stream.py` (MODIFY)

```text
Anchor: def _restrict_ask_kwargs(
Occurrences: 1
Apply: Allow llm/model only for a superuser or allow_custom_llm is True; preserve max_tokens clamping and the body allowlist. Test exact True versus truthy values across stream transports.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### `packages/ai-parrot-server/tests/handlers/test_stream_identity.py` (MODIFY)

```text
Anchor: async def test_non_superuser_cannot_override_identity_or_server_context
Occurrences: 1
Apply: Allow llm/model only for a superuser or allow_custom_llm is True; preserve max_tokens clamping and the body allowlist. Test exact True versus truthy values across stream transports.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Allow llm/model only for a superuser or allow_custom_llm is True; preserve max_tokens clamping and the body allowlist. Test exact True versus truthy values across stream transports.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_stream_identity.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6015
- Feature: agent-talk-streaming-sse
- Implementation SHA: 0d2e43d2495dd58eccdc450dec8ef6936ba4c24d
- Closed at (UTC): 2026-12-04T01:43:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 60 tests pass; exact-True bot opt-in is honored on all four transports without relaxing token limits; lint passes. |
| tests | passed |
