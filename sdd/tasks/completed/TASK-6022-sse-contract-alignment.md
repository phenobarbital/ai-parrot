# TASK-6022: Align documented streaming contract with implemented behavior

**Feature**: FEAT-952 — AgentTalk streaming follow-ups
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6001, TASK-6019, TASK-6021
**Discovered-from**: `issue:e88f4459dda8`

## Context

Approved FEAT-952 ledger follow-up for issue:e88f4459dda8.

## Scope

**Ladder**: R7 · reuses existing handler and regression harness · est. 60 LOC

Document server-minted event scope versus client-visible turn ID, invalid-selector validation for all requests, and AgentTranscribeOnly overriding post without streaming. Align wiki and handler comments with amended spec.

**NOT in scope**: unrelated handlers, provider clients, dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Align documented streaming contract with implemented behavior |
| `wiki/server/agenttalk-streaming.md` | MODIFY | Align documented streaming contract with implemented behavior |

| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Contract assertions for selector and subclasses |

## Codebase Contract

### Verified Imports

Existing modules already import asyncio, pytest, SimpleNamespace and unittest.mock test doubles; use aiohttp.web from the installed stack. Preserve the existing handler imports. No new external dependency.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/agent.py:2000`: `# FEAT-952: framing selector,` (1 occurrences).
- `wiki/server/agenttalk-streaming.md:6`: `#` (77 occurrences).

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
      "path": "wiki/server/agenttalk-streaming.md",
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
2. Document server-minted event scope versus client-visible turn ID, invalid-selector validation for all requests, and AgentTranscribeOnly overriding post without streaming. Align wiki and handler comments with amended spec.
3. Run the task validation and inspect the wire output and cleanup assertions before committing.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```text
Anchor: # FEAT-952: framing selector,
Occurrences: 1
Apply: Document server-minted event scope versus client-visible turn ID, invalid-selector validation for all requests, and AgentTranscribeOnly overriding post without streaming. Align wiki and handler comments with amended spec.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### `wiki/server/agenttalk-streaming.md` (MODIFY)

```text
Anchor: #
Occurrences: 77
Select the occurrence in the relevant streaming exception handler or page heading, using its enclosing method/section; do not globally replace.
Apply: Document server-minted event scope versus client-visible turn ID, invalid-selector validation for all requests, and AgentTranscribeOnly overriding post without streaming. Align wiki and handler comments with amended spec.
```

**Why**: preserve existing interfaces while covering the reported behavior at the request/wire boundary.

### test_agenttalk_sse_stream.py (MODIFY)

Anchor `def test_sse_frame_shape() -> None:` occurs once in the feature worktree. Add assertions of the documented selector and subclass contract alongside the existing selector tests.

### FILL IN checklist

- [ ] Implement the scoped behavior and assertions above; preserve unrelated request handling.

## Acceptance Criteria

- [ ] Document server-minted event scope versus client-visible turn ID, invalid-selector validation for all requests, and AgentTranscribeOnly overriding post without streaming. Align wiki and handler comments with amended spec.
- [ ] Task tests and changed-file lint pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Exercise the cases listed in Scope through existing offline harnesses. Assert both the successful path and rejection/cleanup behavior; no live provider calls.

## Agent Instructions

Implement only declared files in the feature worktree. Record real validation and semantic review evidence, then finalize with parrot sdd task finalize.

## Completion Note

- Task: TASK-6022
- Feature: agent-talk-streaming-sse
- Implementation SHA: b173c7d26155f2ee5a63280082b1f3cd6611fef9
- Closed at (UTC): 2026-12-04T01:54:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint | passed |
| summary | 47 tests pass; docs and code align on invalid-selector validation, server event scope, and nonstreaming AgentTranscribeOnly; lint passes. |
| tests | passed |
