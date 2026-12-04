# TASK-6001: Documentation — wiki/server/agenttalk-streaming.md (M4)

**Feature**: FEAT-952 — Server-Sent Events framing for AgentTalk HTTP streaming
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6000
**Assigned-to**: unassigned

---

## Context

The AgentTalk stream contract lives today only in the `post()` docstring and a comment in
`ui/src/lib/api/stream.ts`; `wiki/bots/agent.md` never mentions streaming and
`wiki/server/API_ENDPOINTS.md` has no `agents/chat` entry. The spec's `docs.policy` is `required`
with one page. This task writes that page, covering both framings — the existing
`chunked-aimessage` and the new SSE mode delivered by TASK-5998 / TASK-5999 / TASK-6000.
Implements spec §3 Module 4 and §10. It runs last so the page describes the code as merged.

---

## Scope

**Ladder**: R7 · reuses the page template `sdd/templates/techwiki-page.md:1` · est. 0 LOC (docs)

- Create `wiki/server/agenttalk-streaming.md` from `sdd/templates/techwiki-page.md`, with every topic
  §10 of the spec lists (see the outline in the blueprint).
- Run `parrot sdd techwiki check --spec sdd/specs/agent-talk-streaming-sse.spec.md --root .` and fix
  what it reports.

**NOT in scope**: editing `wiki/bots/agent.md`, `wiki/server/API_ENDPOINTS.md` or any other page;
any code or test change; documenting deferred items as if they existed (GET / `EventSource` endpoint,
`Last-Event-ID`, a `paused` event).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/agenttalk-streaming.md` | CREATE | AgentTalk stream contract: chunked and SSE framings |

---

## Codebase Contract (Anti-Hallucination)

Verified against `origin/dev` at `b7f35c6779`, plus the symbols TASK-5998 / 5999 / 6000 add.

### Verified Imports
```python
# Documentation only — no imports. `ref:` targets must be MODULES that exist:
#   ref:parrot.handlers.agent      (packages/ai-parrot-server/src/parrot/handlers/agent.py; already linked from
#                                   wiki/server/handlers-and-manager.md:38)
#   ref:parrot.handlers.stream     (packages/ai-parrot-server/src/parrot/handlers/stream.py)
#   ref:parrot.handlers.agent_voice (packages/ai-parrot-server/src/parrot/handlers/agent_voice.py)
```

### Existing Signatures to Use
```python
# Facts the page states — check each against the merged code before writing it down:
# Route:  router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)        # manager/manager.py:2546
# Trigger: body "stream": true                                                # handlers/agent.py:1810 (use_stream)
# Selector: body "stream_format": "chunked" | "sse" (case-insensitive); else Accept: text/event-stream; body wins;
#           other values → HTTP 400                                           # AgentTalk._resolve_stream_format (TASK-5999)
# Forced off: OutputMode.INFOGRAPHIC / INTERACTIVE                            # handlers/agent.py:1866
# Chunked headers: Content-Type text/plain; charset=utf-8, Transfer-Encoding chunked, Cache-Control no-cache,
#   Connection keep-alive, X-Accel-Buffering no, X-Parrot-Stream chunked-aimessage
#   (chunked-aimessage+suggestions with "suggestions_trailer": true)          # handlers/agent.py:2891-2901
# Chunked body: raw text deltas, then b"\n\x00" + JSON envelope {input, output, metadata{model, provider, session_id,
#   turn_id, user_id, response_time, usage, finish_reason, stop_reason}, sources, tool_calls, [a2ui_envelope],
#   [suggestions]}, then optional "\n\x00" trailers {auth_required, turn_id, retry_safe} and {suggestions, turn_id};
#   failure: "\n\x00" + {"error": "<text>"}                                    # handlers/agent.py:2930-3015
# SSE headers: Content-Type text/event-stream, Cache-Control no-cache, Connection keep-alive, X-Accel-Buffering no,
#   X-Parrot-Stream sse                                                       # TASK-5998
# SSE events: chunk {"text"} · tool_event {call_id, tool_name, turn_id, seq, at, event started|finished|failed, …} ·
#   message <envelope> · auth_required <trailer> · suggestions <trailer> · done {} ·
#   error {"error": "Internal streaming error", "turn_id"}                    # spec §2 frame grammar table
# Keep-alive (SSE): the comment `: keep-alive` is written when KEEPALIVE_SECONDS (25 s) pass with no tool event while
#   the agent runs; clients must ignore comment lines                     # _sse_tool_events (TASK-6000), connection_events.py:15
# Turn id (SSE): body "message_id", else a generated uuid; equals message.metadata.turn_id and tool_event.turn_id
# tool_event fields beyond the common five: started → args_summary; finished → duration_ms, result_status,
#   result_size_bytes; failed → duration_ms, error_type, error_message      # handlers/stream.py:21-55 (_tool_event_frame)
# Voice: AgentVoiceTalk inherits the stream path (handlers/agent_voice.py:222, post wraps super().post() at :575);
#   AgentTranscribeOnly (:664) only transcribes and never streams
```

### Does NOT Exist
- ~~a GET stream endpoint or browser `EventSource` support~~ — POST only; `EventSource` cannot send a body or an `Authorization` header (deferred)
- ~~`id:` / `retry:` SSE fields, `Last-Event-ID` resume~~ — deferred; do not document them as available
- ~~keep-alives in chunked mode or after the `message` frame~~ — SSE only, and only while the agent runs
- ~~a `paused` stream event for HITL~~ — deferred
- ~~`wiki/server/agenttalk-streaming.md`~~ — created by this task
- ~~an AgentTalk streaming section in `wiki/bots/agent.md`~~ — none; do not add one here (out of scope)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/server/agenttalk-streaming.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- **Frontmatter title without a hyphen** (e.g. `title: "AgentTalk Streaming"`): a hyphen in any wiki page title
  makes `page_name()` reject it, which drops every authored page from the techwiki bundle and hides
  dangling links. Write a FEAT id as `(FEAT 952)` in the title if you mention one; the H1 may keep the hyphen.
- **`ref:` links name a module**, never a class or function (`ref:parrot.handlers.agent`).
- Describe the merged code, not the plan: re-read TASK-5998/5999/6000's diffs and correct any line here that
  disagrees with them.
- `api_modules: [parrot.handlers.agent]` in the spec frontmatter — the page's Public API section links that module.

---

## Implementation Blueprint

### Steps (in order)
1. Copy the template structure — *why*: `parrot sdd techwiki check` expects the techwiki page shape.
2. Fill each section from the outline below, checking every fact against the merged code — *why*: the page is the only written contract of the stream.
3. Run the techwiki check and fix its findings — *why*: AC15.

### `wiki/server/agenttalk-streaming.md` (CREATE)
```markdown
---
title: "AgentTalk Streaming"
summary: "How to stream an AgentTalk reply over HTTP: the default chunked-aimessage framing and the opt-in Server-Sent Events framing, their headers, frames, order, turn ids and limits."
---

# AgentTalk Streaming

## Purpose

<!-- FILL IN: one paragraph — POST /api/v1/agents/chat/{agent_id} with "stream": true streams the reply; two
     framings exist; when to pick which (SSE for standard parsers and live tool activity). -->

## Public API

- [`parrot.handlers.agent`](ref:parrot.handlers.agent) — `AgentTalk`: `post()` selects the framing; `_handle_stream_response()` writes it.
- [`parrot.handlers.stream`](ref:parrot.handlers.stream) — `_tool_event_frame()`, the shape of each `tool_event` payload.
- [`parrot.handlers.agent_voice`](ref:parrot.handlers.agent_voice) — `AgentVoiceTalk` inherits the same stream path.

## Configuration & Parameters

<!-- FILL IN: request fields table — stream, stream_format ("chunked" default | "sse", case-insensitive),
     message_id (turn id), suggestions_trailer; the Accept: text/event-stream rule and its precedence (body wins);
     the HTTP 400 case; what is never streamed (INFOGRAPHIC / INTERACTIVE output modes, the HITL resume branch). -->

### Chunked framing (default)

<!-- FILL IN: headers (both X-Parrot-Stream values); body grammar: text deltas, "\n\x00" + envelope (list its keys),
     optional "\n\x00" trailers auth_required then suggestions; the error frame. -->

### Server-Sent Events framing

<!-- FILL IN: headers; frame shape `event: <name>` / `data: <one-line JSON>` / blank line; table of the seven events
     with their data and when they occur; order (chunk / tool_event interleaved → message → [auth_required] →
     [suggestions] → done); exactly one of done / error ends the stream; the error event never carries exception
     text; tool_event is real time and every tool_event precedes message; keep-alive comments (when, interval,
     ignore them); turn id rules. -->

## Usage Examples

<!-- FILL IN: a fetch + ReadableStream client in JavaScript that POSTs with an Authorization header and parses SSE
     frames by event name; a curl example with -N and "stream_format": "sse". State that browser EventSource cannot
     be used (GET only, no body, no Authorization header). -->

## Gotchas

<!-- FILL IN: X-Parrot-Stream tells the client which grammar it got; the suggestions_trailer flag does not change the
     header in SSE mode; Accept: text/event-stream with stream false returns the normal JSON reply; keep-alives exist
     only in SSE mode and only until the message event (the chunked framing sends none); the admin UI still uses the chunked framing;
     AgentTranscribeOnly never streams. -->

## Related

- [Server Layer: BotManager and HTTP Handlers](handlers-and-manager.md) — where AgentTalk is routed.
- [AgentTalk](../bots/agent.md) — the agent model behind the endpoint.
```
**Why this shape**: the template's six sections, with §10's topics placed where a reader looks for them.

### FILL IN checklist
- [ ] Purpose paragraph; bounded by spec §1 Problem Statement / §2 Overview
- [ ] Request fields, selection rule, 400, not-streamed cases; bounded by spec §2 "Selection" and AC2–AC6
- [ ] Chunked grammar; bounded by the merged `_handle_stream_response` (unchanged bytes, AC1)
- [ ] SSE grammar, event table, order, terminators, keep-alive, turn id; bounded by spec §2 frame grammar table, AC7–AC12 and AC18
- [ ] Usage examples (fetch + ReadableStream, curl); bounded by spec §10
- [ ] Gotchas; bounded by spec §7 Known Risks and §1 Non-Goals

---

## Acceptance Criteria

- [ ] AC15 — `wiki/server/agenttalk-streaming.md` exists and `parrot sdd techwiki check --spec sdd/specs/agent-talk-streaming-sse.spec.md --root .` reports it with no dangling links
- [ ] Every topic of spec §10 is covered; nothing deferred is described as available
- [ ] Frontmatter title has no hyphen; every `ref:` names an existing module
- [ ] `test_agent_a2ui_stream.py` still passes — it pins the chunked header literal and separator the page documents

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py -q`

---

## Test Specification

No test file for documentation. Run the documentation check directly and inspect its output:

```bash
parrot sdd techwiki check --spec sdd/specs/agent-talk-streaming-sse.spec.md --root .
```

Confirm the page is listed as authored and no `ref:` link is dangling. An exit code of zero with zero
authored pages proves nothing.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug agent-talk-streaming-sse --feature-id FEAT-952`)
2. **Read the spec** at the path listed above, especially §2 and §10
3. **Check dependencies** — TASK-6000 (and through it TASK-5998, TASK-5999) must be `"done"` in `sdd/tasks/index/agent-talk-streaming-sse.json`
4. **Verify the Codebase Contract** — read the merged `_handle_stream_response`, `_resolve_stream_format` and `_sse_tool_events` before writing any fact down
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `FILL IN` marker
7. **Verify** — run the techwiki check above and the Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit** — stage only `wiki/server/agenttalk-streaming.md`
9. **Close the task** with `parrot sdd task close TASK-6001 agent-talk-streaming-sse verified` (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6001
- Feature: agent-talk-streaming-sse
- Implementation SHA: 0cda5b6e2b62db6e7afcd83a2b2b84e3a6602cdb
- Closed at (UTC): 2026-12-04T01:08:02+00:00
- Fix commits: 0cda5b6e2b62db6e7afcd83a2b2b84e3a6602cdb

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review | Corrected false statements, ref: targets and the client example. feedback_id coder-feedback:93e1e96c1d4a442ba3a49249, coder-review:4580ff4cd2c3a93b26dcd9a5. Techwiki check passed; merge-tier targets were green-cached (docs-only change). |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 2 (attempt 1 on minimax failed output validation) · Duration: 180.9s · Tokens: in 1448672 / out 10367 |
