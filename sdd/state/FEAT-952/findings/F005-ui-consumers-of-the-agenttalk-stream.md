---
id: F005
query_id: Q022
type: grep
intent: "Find client-side consumers of the AgentTalk stream (admin UI) to gauge the breaking-change surface."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-008]
---

# F005 — Admin UI parses the NUL-separated chunked format; no EventSource anywhere

## Summary

The admin UI consumes AgentTalk streaming through `ui/src/lib/api/stream.ts`: `fetch()` POST + `response.body.getReader()`, splitting on `SEPARATOR = "\x00"`; frame #1 after the first NUL is the envelope, later frames are trailers (`suggestions`, `auth_required`). `streamChatWithAgent` posts to `/api/v1/agents/chat/{agentName}` with `stream: true`; AgentChat.svelte builds those payloads. There is no `EventSource` usage in the UI (zero hits); the only SSE consumer is `connections.ts`, which reads `text/event-stream` via fetch + getReader with an Authorization header. The UI does not call `/bots/{id}/stream/sse`. Changing AgentTalk's default stream format would break this parser; an opt-in SSE mode would not.

## Citations

- path: `packages/ai-parrot-server/ui/src/lib/api/stream.ts`
  lines: 8-17
  symbol: `stream.ts` (module doc)
  excerpt: |
    * The backend streaming endpoint (X-Parrot-Stream: chunked-aimessage) emits:
    *   <utf8 text chunks...>\x00{...AIMessage JSON...}
    * ...
    *   <text...>\x00{envelope}\x00{"suggestions": [...], "turn_id": "..."}
    * Every NUL starts a new JSON frame; frame #1 is the envelope, later frames are
    * trailers. A trailer may instead carry `{"auth_required": {...}, "turn_id"?, "retry_safe"?}`

- path: `packages/ai-parrot-server/ui/src/lib/api/stream.ts`
  lines: 29-35
  symbol: `StreamChunk`
  excerpt: |
    export type StreamChunk =
      | { type: "chunk"; text: string }
      | { type: "done"; message: AgentChatResponse | BotChatResponse }
      | { type: "suggestions"; suggestions: AgentChatSuggestion[]; turn_id?: string }
      | { type: "auth_required"; payload: AuthRequiredPayload; turn_id?: string; retry_safe?: boolean };
    const SEPARATOR = "\x00";

- path: `packages/ai-parrot-server/ui/src/lib/api/stream.ts`
  lines: 179-214
  symbol: `streamChatWithAgent`
  excerpt: |
    const url = `${baseUrl ?? config.apiBaseUrl}/api/v1/agents/chat/${agentName}`;
    response = await fetch(url, { method: "POST", headers: getAuthHeaders(), body: JSON.stringify(request), signal });
    ...
    yield* consumeStream(response);

- path: `packages/ai-parrot-server/ui/src/lib/components/agents/AgentChat.svelte`
  lines: 983-997
  symbol: `AgentChat` (stream payload)
  excerpt: |
    const payload: AgentChatRequest & { stream: true } = {
      ...
      stream: true,

- path: `packages/ai-parrot-server/ui/src/lib/api/connections.ts`
  lines: 85-97
  symbol: `connections.ts` (SSE via fetch)
  excerpt: |
    headers: { Accept: "text/event-stream", ...getAuthHeaders() },
    ...
    const reader = response.body.getReader();

## Notes

**From FC-008:**
The server writes `\n\x00` while the UI splits on `\x00` only (the leading newline stays at the tail of the text). `consumeStream` (stream.ts ~L62-175) was not read line by line. AgentChat.svelte L1247 mentions a documented "no \x00 separator" case (backend force-disabled streaming). External consumers outside this repo (navigator frontends) are not visible from here.
[cross-lane: type=wiki_query, intent=find external/front-end guides describing the chunked-aimessage contract (wiki/server/frontend/structured-artifacts-frontend-guide.md, wiki/bots/agents/followup-suggestion-chips.md) and any consumer outside packages/ai-parrot-server/ui]
