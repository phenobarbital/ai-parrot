# TASK-6113: Documentation — wiki/server/agenttalk-streaming.md (M5)

**Feature**: FEAT-973 — AgentTalk stream failure contract — typed errors and turns that outlive the client
**Spec**: `sdd/specs/agenttalk-stream-failure-contract.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6108, TASK-6109, TASK-6110, TASK-6111, TASK-6112
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5, §10 (docs policy `required`, page `wiki/server/agenttalk-streaming.md`, API module
`parrot.exceptions`), AC16. The page currently states that every failure ends with the fixed
`"Internal streaming error"` (lines 99-101, the `error` row at line 139, the gotcha at line 270) and
says nothing about client disconnects. This task documents what TASK-6107..6112 shipped.

---

## Scope

**Ladder**: R6 · edits the existing page only (no new page) · est. two new sections + edits of three existing lines

Per spec §10, the page must cover:
- the `error` frame and the raw trailer for a public error (keys `message`, `code`, `details` and, in SSE, `turn_id`; one example of each);
- the non-streaming response (its status 400–599 and body), the agent-method and HITL resume responses, and that `background=true` methods keep their acknowledgement (Q7);
- how an agent raises `PublicAgentError` (`from parrot.exceptions import PublicAgentError`; `code` pattern `^[a-z][a-z0-9_]{0,63}$`, `status` 400–599 default 422) and what must never go in it (secrets, internal identifiers, raw exception text);
- the precedence of the typed replies (Q5: a typed-reply exception wins over a public error found in its chain);
- that a public error raised inside the model stream ends the stream as `error` (not `message` + `done`), and that with a resilience policy it is never absorbed by the fallback model;
- the raw vs SSE terminal shapes (AC20);
- that the REST voice endpoint inherits all of it while the WebSocket / realtime voice handlers, `A2UIHandler` and `InfographicTalk` do not;
- a "Client disconnects" section: the default (turn abandoned), the `finish_turn_on_disconnect` opt-in, what is and is not written afterwards (no chunk, tool_event, keep-alive, message, auth_required, suggestions, done, error; no `write_eof` by the handler), deferred suggestions cancelled, the `handler_cancellation` limit, and that the server sets no time limit on such a turn (the agent needs its own deadline).

**NOT in scope**: any code; other wiki pages; changing the frame names.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/agenttalk-streaming.md` | MODIFY | public-error responses + client-disconnect section |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.exceptions import PublicAgentError, find_public_error   # created by TASK-6107 — document as the public API
```

### Existing Signatures to Use
```text
Sources the page documents (read them after TASK-6108..6112 merged; do not edit):
  packages/ai-parrot/src/parrot/exceptions.py                     PublicAgentError, find_public_error, typed_reply_errors (TASK-6107)
  packages/ai-parrot/src/parrot/bots/base.py                      ask_stream re-raise of a public error (TASK-6108)
  packages/ai-parrot/src/parrot/bots/abstract.py                  should_switch_on guard (TASK-6109); finish_turn_on_disconnect (TASK-6112)
  packages/ai-parrot/src/parrot/bots/mixins/model_switching.py    contrastive re-raise (TASK-6109)
  packages/ai-parrot-server/src/parrot/handlers/agent.py          _public_error / error frame (TASK-6110); _public_error_response (TASK-6111);
                                                                  client_gone + detach on _sse_tool_events (TASK-6112)
  packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py   executable examples of every documented behaviour


wiki/server/agenttalk-streaming.md (279 lines)
  #### Error frame            line 99  (chunked framing; text at line 101 says the message is always fixed)
  #### Event table            line 129 (the `error` row at line 139)
  #### Keep-alive             line 178
  ## Gotchas                  line 262 ("Error messages" bullet at line 270)
  ## Related                  line 276
```

### Does NOT Exist
- ~~a "Client disconnects" section~~ / ~~any mention of `PublicAgentError` or `finish_turn_on_disconnect`~~ on the page (`grep -c "PublicAgentError\|finish_turn_on_disconnect" wiki/server/agenttalk-streaming.md` → 0).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/server/agenttalk-streaming.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged code of TASK-6107..6112 (exact keys, statuses, log behaviour) — *why*: document what shipped, not the plan.
2. Update the `error` row, the chunked "Error frame" paragraph and the "Error messages" gotcha — *why*: they claim the message is always fixed.
3. Add a "Public errors" subsection (after "Error frame") and a "Client disconnects" section (after "Keep-alive") — *why*: spec §10.
4. Run the techwiki check — *why*: AC16.

### `wiki/server/agenttalk-streaming.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF '| `error` | `{"error": "Internal streaming error", "turn_id": "..."}` | last frame of a failed stream; no `done` follows |' wiki/server/agenttalk-streaming.md) -->
<!-- REPLACE (verified: agenttalk-streaming.md:139) -->
| `error` | `{"error": "Internal streaming error", "turn_id": "..."}`, or for a public error `{"message": "...", "code": "...", "details": {...}, "turn_id": "..."}` | last frame of a failed stream; no `done` follows |
```
Then edit line 101 (chunked "Error frame") and line 270 (gotcha "Error messages") in the same sense
(`grep -n "Internal streaming error" wiki/server/agenttalk-streaming.md` lists them).
**Why**: the fixed message stays the answer for every non-public failure.

---

## Acceptance Criteria

- [ ] AC16 — the page documents both behaviours; `parrot sdd techwiki check --spec sdd/specs/agenttalk-stream-failure-contract.spec.md --root .` passes.
- [ ] Every item of spec §10 is covered.
- [ ] No other file changes.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

Also run the documentation check: parrot sdd techwiki check --spec sdd/specs/agenttalk-stream-failure-contract.spec.md --root .

---

## Test Specification

Docs task — no new tests. The pytest command above re-checks the streaming wire format the page documents; the M2–M4 behaviour itself is covered by `test_agenttalk_stream_failures.py` (TASK-6110..6112).

---

## Agent Instructions

1. Work in the feature worktree, never on `dev`. TASK-6108..TASK-6112 must be `done`.
2. Verify the anchor (grep -c = 1) before editing.
3. Edit the page; run the Validation Commands and the techwiki check; commit only the page.
4. Close with `parrot sdd task close TASK-6113 agenttalk-stream-failure-contract verified`; fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Page updated; techwiki check ok. The SSE error frame keeps the key `error` (message) as implemented, not `message` as the task's table row said; page documents the shipped keys.

**Deviations from spec**: none
