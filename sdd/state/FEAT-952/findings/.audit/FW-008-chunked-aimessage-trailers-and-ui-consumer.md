---
id: FW-008
query_id: Q001
type: wiki_page
intent: "Follow-up: trailer frames on the AgentTalk stream and the client that parses them."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: FW-001
depth: 2
---

# FW-008 — The chunked-aimessage stream already multiplexes 3 frame kinds via NUL framing; the admin UI parses it

## Summary

After the text and the `\n\x00{AIMessage}` envelope, AgentTalk may append further NUL-framed JSON trailers: `{"suggestions", "turn_id"}` (FEAT-752 rev 0.3, opt-in via the `suggestions_trailer` request flag, header becomes `chunked-aimessage+suggestions`) and `{"auth_required", "turn_id", "retry_safe"}` (FEAT-777, TASK-5051). The admin UI client `ui/src/lib/api/stream.ts` consumes exactly this grammar with fetch + ReadableStream and maps it to a `StreamChunk` union (`chunk` / `done` / `suggestions` / `auth_required`). An SSE mode must carry the same four payload kinds (plus optionally `tool_event`) and the UI client is the main in-repo consumer that would need an SSE parser or stay on the chunked default.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2831-2854
  symbol: `AgentTalk._write_suggestions_trailer`
  excerpt: |
    trailer = {"suggestions": payload, "turn_id": str(getattr(ai_message, "turn_id", "") or "")}
    await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))
    await stream_resp.drain()

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2812-2829
  symbol: `AgentTalk._write_auth_required_trailer`
  excerpt: |
    trailer = {
        "auth_required": payload.model_dump(mode="json"),
        "turn_id": str(getattr(ai_message, "turn_id", "") or ""),
        "retry_safe": bool(retry_safe),
    }
    await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))

- path: `packages/ai-parrot-server/ui/src/lib/api/stream.ts`
  symbol: `StreamChunk`
  excerpt: |
    export type StreamChunk =
      | { type: "chunk"; text: string }
      | { type: "done"; message: AgentChatResponse | BotChatResponse }
      | { type: "suggestions"; suggestions: AgentChatSuggestion[]; turn_id?: string }
      | { type: "auth_required"; payload: AuthRequiredPayload; turn_id?: string; retry_safe?: boolean };
    const SEPARATOR = "\x00";

- path: `sdd/tasks/completed/TASK-5051-agenttalk-auth-required-both-modes.md`
  symbol: `TASK-5051`
  excerpt: |
    **Feature**: FEAT-777 — Connections — Web + Slack
    - **streaming**: after the envelope frame, one trailer `b"\n\x00" + json({"auth_required": payload, "turn_id": …, "retry_safe": …})`

- path: `sdd/tasks/completed/TASK-4807-handler-suggestions-trailer.md`
  symbol: `TASK-4807`
  excerpt: |
    TASK-4807: `AgentTalk` stream suggestions trailer (`suggestions_trailer: true`)

## Notes

Both trailer writers hard-code the NUL framing against a `web.StreamResponse`; an SSE mode needs a frame-writer abstraction (or parallel SSE writers) rather than reuse as-is. Precedent for opt-in framing: FEAT-752 kept the default header literal and gated the new frame behind a request flag — the same compatibility strategy fits an SSE opt-in. Wiki ids: `file:packages/ai-parrot-server/ui/src/lib/api/stream.ts` (1.00), `#AgentTalk._write_auth_required_trailer` (0.67), `file:sdd/tasks/completed/TASK-4807-…` (0.89). No line numbers were returned for `stream.ts` symbols.
[cross-lane: type=grep, intent=find other consumers of the chunked-aimessage stream (CLI parser TASK-3408, integrations, external frontends) outside ui/src]
[cross-lane: type=read, intent=check how PausedEnvelope (HITL suspend) is delivered when stream=true]
