---
id: FEAT-952
title: Server-Sent Events framing for AgentTalk HTTP streaming
slug: agent-talk-streaming-sse
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-04
  summary_oneline: Dar soporte a Server-Sent Events (SSE) a AgentTalk en el modo streaming HTTP
overall_confidence: medium
base_branch: dev
projects: [ai-parrot-server]
tags: [agenttalk, streaming, sse, handlers, tool-events]
research_state: sdd/state/FEAT-952/
created: 2026-12-04
updated: 2026-12-04
---

# FEAT-952 — Server-Sent Events framing for AgentTalk HTTP streaming

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-952/`](../state/FEAT-952/)

---

## 0. Origin

The original request, preserved verbatim. The full source is at
`sdd/state/FEAT-952/source.md`.

> agent-talk-streaming-sse -- darle Soporte a Server-Sent-Events (SSE) a AgentTalk en el modo streaming HTTP

**Initial signals** (extracted, not interpreted):
- Verbs: "darle soporte" → additive, feature-shaped
- Named entities: AgentTalk, Server-Sent Events (SSE), streaming HTTP
- Components / labels: none (inline source)
- Acceptance criteria provided: no

---

## 1. Synthesis Summary

AgentTalk streams today only as chunked `text/plain` with a private NUL-separator
grammar (`X-Parrot-Stream: chunked-aimessage`); it has no `text/event-stream` branch.
The request is to let a client ask the same endpoint for standard SSE frames. The work
is confined to `AgentTalk.post` and `AgentTalk._handle_stream_response` in
`packages/ai-parrot-server/src/parrot/handlers/agent.py`, plus the two trailer writers
that hard-code the NUL framing. SSE is added as an opt-in framing inside the existing
`bot.ask_stream` loop, so the default wire format, the bot contract and the admin UI
stay unchanged. Per the Q&A, SSE is selected by a body field or by
`Accept: text/event-stream`, uses named events, and carries `tool_event` frames in v1.
Recommended next step: `/sdd-spec FEAT-952`.

---

## 2. Codebase Findings

> All entries in this section are grounded in the research findings persisted
> at `sdd/state/FEAT-952/findings/`. Each cites the finding ID(s) that justify
> its inclusion. **No fabricated paths or symbols.**

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot-server/src/parrot/handlers/agent.py` | `AgentTalk.post` | 1809-1869, 2015-2024 | parses the `stream` / `suggestions_trailer` body flags, force-disables streaming for INFOGRAPHIC/INTERACTIVE, dispatches to the stream path | F001 |
| 2 | `packages/ai-parrot-server/src/parrot/handlers/agent.py` | `AgentTalk._handle_stream_response` | 2856-3021 | the only `StreamResponse` writer in AgentTalk: headers, text loop over `bot.ask_stream`, NUL-framed envelope, error frame, avatar and bifurcation side effects | F001, F008 |
| 3 | `packages/ai-parrot-server/src/parrot/handlers/agent.py` | `AgentTalk._write_auth_required_trailer` | 2812-2829 | writes the FEAT-777 `auth_required` trailer with hard-coded NUL framing | F002 |
| 4 | `packages/ai-parrot-server/src/parrot/handlers/agent.py` | `AgentTalk._write_suggestions_trailer` | 2831-2854 | writes the FEAT-752 `suggestions` trailer with hard-coded NUL framing | F002 |
| 5 | `packages/ai-parrot-server/src/parrot/handlers/stream.py` | `StreamHandler.stream_sse` | 114-187 | existing SSE endpoint over `bot.ask_stream`; reference for headers and for the tool-event subscription | F003, F009 |
| 6 | `packages/ai-parrot-server/src/parrot/handlers/stream.py` | `_tool_event_frame` | 21-55 | module-private builder of the `tool_event` frame body | F003 |
| 7 | `packages/ai-parrot-server/src/parrot/handlers/stream.py` | `_drain` | 58-63 | module-private writer that flushes queued `tool_event` frames | F003 |
| 8 | `packages/ai-parrot/src/parrot/bots/abstract.py` | `AbstractBot.ask_stream` | 5748-5775 | bot stream contract: `str` chunks, then exactly one final `AIMessage`; no tool events in the iterator | F004, F011 |
| 9 | `packages/ai-parrot-server/ui/src/lib/api/stream.ts` | `streamChatWithAgent` | 179-214 | admin UI consumer of the chunked grammar (fetch + `getReader`, splits on NUL) | F005 |
| 10 | `packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py` | source-regex guard | 30 | pins the literal `X-Parrot-Stream` header assignment | F006, F013 |
| 11 | `packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py` | header assertions | 143-158 | pins both `X-Parrot-Stream` values and the trailer framing | F006 |
| 12 | `packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py` | `test_agenttalk_stream_auth_required_trailer` | 38-58 | pins the NUL-prefixed `auth_required` trailer | F006 |
| 13 | `packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py` | SSE tool-event tests | 99-146 | existing test pattern for SSE frames with tool events | F006, F009 |

### 2.2 Constraints Discovered

- **The default stream contract is pinned.** `text/plain` chunked,
  `X-Parrot-Stream: chunked-aimessage`, `\n\x00` + JSON envelope and NUL-framed trailers
  are asserted by four tests (one is a source-regex guard on the header literal) and
  parsed by the admin UI.
  *Implication*: SSE must be opt-in; default bytes and the header literal stay untouched.
  *Evidence*: F001, F005, F006, F008, F013

- **Precedent for wire extensions.** FEAT-752 added a body flag popped before the bot
  call plus a distinct `X-Parrot-Stream` value.
  *Implication*: the SSE opt-in follows the same compatibility strategy.
  *Evidence*: F001, F002, F008

- **Tool events are out of band.** `bot.ask_stream` yields only `str` chunks and one
  final `AIMessage`; tool lifecycle events exist only on the global lifecycle registry,
  scoped by `turn_scope` / `in_turn_scope`.
  *Implication*: text and final message need no bot change; `tool_event` frames need the
  registry subscription of `stream.py`, which `agent.py` does not use today.
  *Evidence*: F003, F004, F011

- **Side effects live in the stream loop.** The loop feeds the avatar TTS speaker per
  chunk and publishes bifurcated structured output (shared with `openai_compat.py`).
  *Implication*: the SSE branch belongs inside the same loop, not in a parallel handler.
  *Evidence*: F001, F014

- **Payload parity.** Stream mode carries four payload kinds — text chunk, final envelope
  (a hand-built dict, not `AIMessage.to_dict()`), `auth_required` trailer, `suggestions`
  trailer — plus an error frame carrying `str(e)`.
  *Implication*: SSE needs one event per kind.
  *Evidence*: F001, F002

- **No SSE library, no house grammar.** Every existing SSE producer hand-rolls
  `web.StreamResponse` frames; named events appear only in the planogram handler,
  comment keep-alives in `a2ui.py` and `connection_events.py`.
  *Implication*: no new dependency; the grammar had to be chosen (see §5).
  *Evidence*: F003

- **POST + auth header.** AgentTalk is a POST endpoint with a JSON body; the UI has no
  `EventSource` usage and reads its only SSE stream through fetch + `getReader`.
  *Implication*: SSE over POST fits; browser `EventSource` (GET-only) is not a consumer.
  *Evidence*: F003, F005

- **HITL pause in stream mode.** A `HumanInteractionInterrupt` raised inside the loop is
  caught by the generic `except Exception` of `_handle_stream_response`, so no
  `PausedEnvelope` reaches a streaming client.
  *Implication*: pre-existing gap inferred from control flow, not covered by a test; SSE
  inherits it (see Non-Goals).
  *Evidence*: F002

- **Active file, undocumented contract.** `handlers/agent.py` had 25 commits in 90 days
  (cancellation handling changed on 2026-12-01); streaming is absent from
  `wiki/bots/agent.md`.
  *Implication*: keep the diff inside the stream path small; docs need a new section.
  *Evidence*: F007, F008, F012

### 2.3 Recent History (Relevant)

| Commit | When | Message | Touched files |
|--------|------|---------|---------------|
| `38b045bbeb` | 2026-10-28 | fix(followup-suggestion-chips): keep the literal X-Parrot-Stream default header | `handlers/agent.py` |
| `b2d88d94af` | 2026-10-28 | feat(followup-suggestion-chips): TASK-4807 — AgentTalk stream suggestions trailer | `handlers/agent.py`, `tests/handlers/test_suggestions_trailer.py` |
| `c1ad97d510` | 2026-09-18 | feat(new-ui-cli-agents): TASK-3409 — server SSE tool_event frames scoped per request | `handlers/stream.py`, `tests/handlers/test_stream_tool_events.py` |
| `bb2b8240ba` | 2026-05-15 | FEAT-181 homologate-llm-clients-askstream — origin of the `chunked-aimessage` contract | `handlers/agent.py` (pre-split location) |

No commit adds, plans or reverts SSE for AgentTalk; `stream.py` is unchanged since
2026-09-18. *Evidence*: F008, F009, F010

---

## 3. Probable Scope

### What's New

- **SSE framing branch in AgentTalk's stream path** — answers `text/event-stream` and
  writes each payload as an SSE frame while reusing the existing `ask_stream` loop.
  *If not built*: the source request stays unmet; SSE clients keep parsing the NUL grammar.
- **Frame-writer seam (chunked vs SSE)** — one place that writes text, envelope,
  `auth_required`, `suggestions` and error for each framing.
  *If not built*: the envelope and both trailer writers hard-code `\n\x00`, so SSE clients
  lose `auth_required` and `suggestions`.
- **`tool_event` SSE frames from a per-request lifecycle subscription** — tool
  started/finished/failed events interleaved with text, scoped to the turn.
  *If not built*: the v1 requirement set in Q&A (U3) is unmet; SSE clients see no tool
  activity during long tool runs.
- **SSE mode tests** — content type, frame order, payload parity with chunked mode, and a
  byte-identical default mode.
  *If not built*: the new wire contract is unpinned while the old one has four guards.
- **Documentation of the stream contract including SSE** — `post()` docstring plus a wiki
  section.
  *If not built*: consumers cannot discover the opt-in or the event grammar.

### What Changes

- **`packages/ai-parrot-server/src/parrot/handlers/agent.py`::`AgentTalk.post`** — read the
  SSE selector (`stream_format: "sse"` in the body or `Accept: text/event-stream`; body wins) and pass it to the
  stream path; update the docstring.  *Evidence*: F001
- **`packages/ai-parrot-server/src/parrot/handlers/agent.py`::`AgentTalk._handle_stream_response`**
  — headers and writes go through the selected framing; loop, avatar feed, bifurcation and
  cancellation handling stay as they are.  *Evidence*: F001
- **`packages/ai-parrot-server/src/parrot/handlers/agent.py`::`AgentTalk._write_auth_required_trailer`
  and `AgentTalk._write_suggestions_trailer`** — emit through the framing seam.  *Evidence*: F002
- **`packages/ai-parrot-server/src/parrot/handlers/stream.py`::`_tool_event_frame`** — make
  the frame builder reusable from AgentTalk (import or move to a shared place; decided in
  the spec).  *Evidence*: F003

### What's Untouched (Non-Goals)

- Default `chunked-aimessage` wire format, its header literal and the tests that pin it.
- `bot.ask_stream` and client contracts.
- `StreamHandler` routes under `/bots/{bot_id}/stream/*`.
- `openai_compat.py`, `a2ui.py`, `connection_events.py`, A2A and MCP SSE producers.
- Non-stream JSON responses; INFOGRAPHIC / INTERACTIVE modes (streaming stays force-disabled).
- Admin UI (`stream.ts`, `AgentChat.svelte`) — stays on the chunked default (U4).
- Deferred: shared SSE helper module consolidating the eight hand-rolled producers — a second feature needing the same frame grammar.
- Deferred: GET endpoint consumable by browser `EventSource` — a consumer that cannot send POST + Authorization header.
- Deferred: `Last-Event-ID` resume, `id:` and `retry:` fields — a requirement to resume interrupted turns.
- Deferred: keep-alive comment frames during long tool runs — evidence that a proxy drops idle AgentTalk streams (the chunked mode sends none today).
- Deferred: `paused` event for HITL suspend in stream mode — confirmation by test that the interrupt is swallowed in stream mode, tracked as its own fix.

### Patterns to Follow

- Opt-in body flag popped before the bot call + distinct `X-Parrot-Stream` value (FEAT-752).  *Evidence*: F001, F008
- SSE headers and JSON-encoded `data:` payloads on `web.StreamResponse`, as in `StreamHandler.stream_sse`.  *Evidence*: F003
- Per-request tool-event subscription via `turn_scope` / `in_turn_scope` with unsubscribe in `finally` (FEAT-573).  *Evidence*: F003, F009
- Handler tests built with `object.__new__(AgentTalk)` and mocked `write` / `drain`.  *Evidence*: F006

### Integration Risks

- **Breaking the pinned default contract while refactoring the writers**: default path
  byte-identical, header literal kept, the four guard tests run.  *Evidence*: F006, F008
- **Multi-line text chunks in SSE**: JSON-encode every `data` payload so a chunk never
  contains a raw newline.  *Evidence*: F003
- **Error frame leaks `str(e)`**: the SSE `error` event carries a generic message (U9);
  the chunked error frame is left as it is.  *Evidence*: F001, F003
- **Tool-event subscription in a live area**: it adds a registry subscribe/unsubscribe and
  a late-event drain race to a loop whose cancellation handling changed days ago; copy the
  unsubscribe-in-`finally` and final-drain pattern of `stream_sse` and test it after
  `test_stream_tool_events.py`.  *Evidence*: F003, F008, F009
- **Voice endpoint inherits the SSE mode**: `AgentVoiceTalk` reuses `AgentTalk.post`, so
  `stream_format: "sse"` reaches it too; the spec covers it with a test. `A2UIHandler` and
  `InfographicTalk` are unaffected (U6).  *Evidence*: F003
- **Concurrent edits to `agent.py`**: small diff confined to the stream path; rebase
  before merge.  *Evidence*: F008

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | AgentTalk has no SSE today: stream mode is `text/plain` chunked with `X-Parrot-Stream: chunked-aimessage` and a NUL-framed JSON envelope | F001, F008 | high | read of `_handle_stream_response`; `text/event-stream` absent from `agent.py` (probe) |
| C2 | Streaming is triggered only by the body flag `stream: true`; `Accept` is consulted only for output format | F001 | high | direct read of `post()` and `_get_output_format` |
| C3 | `auth_required` and `suggestions` travel as NUL-framed trailers written by two helpers that hard-code the framing | F002 | high | direct read of both helpers |
| C4 | The default format is pinned by four tests and by the admin UI parser | F005, F006, F013 | high | cited test lines and `stream.ts` read; files verified |
| C5 | `bot.ask_stream` yields `str` chunks then one `AIMessage` and no tool events | F004, F011 | high | type signature plus the homologation spec; `base.py` body only sampled |
| C6 | An SSE endpoint with `tool_event` frames exists at `/bots/{bot_id}/stream/sse` but runs none of AgentTalk's PBAC, session tools, auth collection, suggestions or avatar logic | F003, F009 | high | direct read of `stream_sse` |
| C7 | No server-side SSE library is in use; all producers hand-roll frames | F003 | high | grep with zero hits, re-checked inline |
| C8 | SSE can be added as an opt-in framing inside the existing stream loop without changing the bot contract | F001, F004 | medium | follows from C1–C5; not prototyped |
| C9 | Emitting `tool_event` frames from AgentTalk needs the lifecycle-registry subscription, which `agent.py` does not use today | F003 | high | no `get_global_registry` / `tool_event` in `agent.py` (probe); code check confirmed only `stream.py` and `cli/session.py` open a lifecycle `turn_scope` (U5) |
| C10 | A HITL interrupt raised mid-stream becomes an error frame instead of a `PausedEnvelope` | F002 | low | inferred from control flow; no test confirms it |
| C11 | The in-repo UI is the only consumer of the chunked format | F005 | low | external frontends are not visible from this repository |
| C12 | `AgentVoiceTalk` inherits the stream path through `AgentTalk.post`; `A2UIHandler` and `InfographicTalk` do not stream through it | F003 | high | code check: no override of `_handle_stream_response`, no caller outside `agent.py` (U6) |

Distribution: **9** high, **1** medium, **2** low.

> Neither low claim supports the recommendation: C10 is a deferred non-goal and C11 is
> neutralised by keeping the default format.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **U1 — How should a client select SSE on AgentTalk?** — *Resolved*: both — a body
  field and `Accept: text/event-stream` (with `stream: true`); the body field wins on conflict.
  *Resolves claims*: C8
- [x] **U2 — Which SSE frame grammar should AgentTalk emit?** — *Resolved*: named events
  (`event: chunk / message / auth_required / suggestions / error / done`), each with a JSON `data`.
  *Resolves claims*: C8
- [x] **U3 — Should the SSE mode emit `tool_event` frames in this feature?** — *Resolved*:
  yes, in v1.
  *Resolves claims*: C9
- [x] **U4 — Who consumes the SSE mode?** — *Resolved*: server only; the admin UI stays on
  the chunked default.
  *Resolves claims*: C11

- [x] **U5 — Does AgentTalk's turn already run inside the lifecycle `turn_scope`, and which
  `turn_id` scopes the tool-event subscription?** — *Resolved*: it does not — `turn_scope` /
  `in_turn_scope` are used only by `handlers/stream.py` and `cli/session.py` (code check,
  2026-12-04). The SSE branch opens its own `turn_scope` around the `ask_stream` loop, keyed
  by the request's `client_message_id` (the `turn_id` already passed to `ask_stream`), with
  a generated uuid when the request carries none.
  *Resolves claims*: C9
- [x] **U6 — Do `agent_voice.py` / `infographic.py` override or inherit
  `_handle_stream_response`?** — *Resolved*: nobody overrides it and nothing outside
  `handlers/agent.py` calls it (code check, 2026-12-04). `AgentVoiceTalk` and
  `AgentTranscribeOnly` reuse `AgentTalk.post` unchanged, so they gain the SSE mode
  automatically; `A2UIHandler` overrides `post`/`get` fully and is unaffected;
  `InfographicTalk` has no stream handling and INFOGRAPHIC mode already forces
  `stream=False`. The spec must cover the voice endpoint in its tests.
  *Resolves claims*: C12
- [x] **U7 — Name and values of the body selector** — *Resolved*: `stream_format`, with
  `"chunked"` (default) and `"sse"`, used together with `stream: true`; `stream` stays boolean.
- [x] **U8 — `X-Parrot-Stream` value for SSE responses** — *Resolved*: `X-Parrot-Stream: sse`;
  the default literal `chunked-aimessage` is not touched.
- [x] **U9 — Content of the SSE `error` event** — *Resolved*: a generic message plus the
  `turn_id`; exception detail stays in the server log. The chunked error frame keeps its
  current behaviour.

### Unresolved (defer to spec / implementation)

None.

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-952`** — *Rationale*: localization is high-confidence and confined to
one handler; every open question, product and code, is resolved in §5.

### Alternatives

- **`/sdd-brainstorm FEAT-952`** — to compare the in-loop framing seam against a shared
  SSE helper or a separate endpoint before committing to a design.
- **`/sdd-task FEAT-952`** — not suitable: the change spans the selector, the writers,
  the tool-event subscription, tests and docs.
- **Manual review** — not needed: research was not truncated.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-952/state.json` |
| Source (raw) | `sdd/state/FEAT-952/source.md` |
| Research plan | `sdd/state/FEAT-952/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-952/findings/F001-*.md` … `F014-*.md` |
| Lane originals | `sdd/state/FEAT-952/findings/.audit/` (22 lane findings merged into 14) |
| Synthesis (JSON) | `sdd/state/FEAT-952/synthesis.json` |

**Budget consumed** (profile `default`, three parallel lanes):
- Files read: 13 / 40
- Grep calls: 14 / 25
- Git calls: 10 / 10
- Wall time: 181 s for the longest lane / 300 s (the wiki lane, quota-free, ran to 161 s)
- Truncated: **no**

**Citation probe**: 39 checks, 39 verified, 0 stale, 0 missing (9 class-qualified or
TypeScript checks were re-run inline because the probe pattern could not match them).

**Mode determination**: `auto` → resolved to `enrichment` (additive verb in source:
"darle soporte").

**Side observation, not in scope**: `handlers/stream.py:182` writes
`error: Internal streaming error`, which is not an SSE `data` field, so standard SSE
parsers drop it (F003).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Claude Code (Claude Fable 5.2) for Jesus Lara |
