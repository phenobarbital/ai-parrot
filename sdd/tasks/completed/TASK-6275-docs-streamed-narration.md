# TASK-6275: Documentation — voice-stt-tts-endpoints (streamed narration)

**Feature**: FEAT-997 — Streamed (append-mode) narration on `/ws/speak`
**Spec**: `sdd/specs/speak-ws-append-mode.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6272, TASK-6274
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 and §10. Documents the append-mode protocol for client authors (navigator-svelte FEAT-1110).

---

## Scope

**Ladder**: R6 · reuses `wiki/server/frontend/voice-stt-tts-endpoints.md` · est. — (docs)

- Under `### TTS over WebSocket: /ws/speak/{agent_id}`, add "Streamed narration (append mode)": the client frame
  table (`speak` + `stream:true`, `speak_append`, `speak_end`, `cancel`), the unchanged server frames
  (`speech_complete.truncated`), the limits (`MAX_APPEND_CHARS` 4000, `MAX_STREAM_CHARS` 20000,
  `MAX_STREAM_SEGMENTS` 120, look-ahead 2, idle 180 s), the error rules (fixed messages on both paths, G7), the
  recently-closed rule and the client recipe (spec §2 "Client recipe").
- Add a Gotchas line: legacy `speak` now sends fixed error messages; HTTP still leaks (ledger `issue:45990f2314d7`).

**NOT in scope**: code changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/frontend/voice-stt-tts-endpoints.md` | MODIFY | new subsection + gotcha |

---

## Codebase Contract (Anti-Hallucination)

### Existing Signatures to Use
```text
wiki/server/frontend/voice-stt-tts-endpoints.md
  ## Configuration & Parameters                         line 26
  ### TTS over WebSocket: `/ws/speak/{agent_id}`        line 205
  ### End-to-End Flow                                   line 240
  ## Gotchas                                            line 251
```

### Does NOT Exist
- ~~a separate wiki page for `/ws/speak` streaming~~ — extend the existing page only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/server/frontend/voice-stt-tts-endpoints.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Insert the subsection after the existing `/ws/speak` example, before `### End-to-End Flow` — *why*: readers of the
   legacy section find the streamed one next to it.
2. Add the Gotchas bullet.
3. Run `parrot sdd techwiki check`.

### `wiki/server/frontend/voice-stt-tts-endpoints.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '^### End-to-End Flow' voice-stt-tts-endpoints.md) -->
<!-- BEFORE — insert above `### End-to-End Flow` (verified: :240) -->
#### Streamed narration (append mode, FEAT-997)

<!-- FILL IN: frame table, limits, errors, recently-closed rule, client recipe — bounded by spec §2 Overview -->
```

### FILL IN checklist
- [ ] subsection body
- [ ] Gotchas bullet

---

## Acceptance Criteria

- [ ] Spec §5 "Documentation page in §10 updated (`parrot sdd techwiki check`)".

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/speak-ws-append-mode.spec.md --root .`

---

## Test Specification

None (documentation).

---

## Agent Instructions

1. Work in the feature worktree; TASK-6272 and TASK-6274 must be `done` (document the shipped behaviour).
2. Commit only the wiki page; close with `parrot sdd task close TASK-6275 speak-ws-append-mode verified`.

---

## Completion Note

**Completed**: 2026-12-09 — implemented directly by sdd-worker (MCP coder server unavailable → sequential fallback).

Added "Streamed narration (append mode, FEAT-997)" before `### End-to-End Flow` (frame table, unchanged server frames,
chunking-independence, limits, error/recently-closed rules, cancellation, client recipe) and two Gotchas bullets (fixed
`/ws/speak` error messages with the HTTP leak ledger ref; look-ahead cost). `parrot sdd techwiki check` → "Docs: required — ok".

