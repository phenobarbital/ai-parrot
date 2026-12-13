---
id: F012
query_id: Q006
type: wiki_query
intent: "Find documentation of the AgentTalk HTTP API (stream parameter, output modes)."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FW-006]
---

# F012 — AgentTalk docs: the guide never mentions streaming; the contract lives in the post() docstring

## Summary

`wiki/bots/agent.md` ("AgentTalk Integration Guide", score 1.00) documents `POST /api/v1/agents/chat/` with JSON/HTML/Markdown output and content negotiation, but a scan of the whole page for stream/sse/event/chunk/ndjson/websocket returns no hit — streaming is undocumented there. The only prose description of the stream wire format is the `AgentTalk.post` docstring (FW-001) and the header comment of the UI client `ui/src/lib/api/stream.ts` (FW-008). Any SSE mode needs new documentation rather than an edit to an existing streaming section.

## Citations

- path: `wiki/bots/agent.md`
  lines: 89-146
  symbol: `## API Endpoints`
  excerpt: |
    POST /api/v1/agents/chat/
    "output_format": "json",  // optional: json, html, markdown, text
    **Response (Markdown/Text format):**
    Plain text response with optional source citations.

- path: `wiki/bots/agent.md`
  lines: 341-349
  symbol: `### Format Negotiation`
  excerpt: |
    ### Format Negotiation

## Notes

**From FW-006:**
The guide's request body uses `output_format` while the handler docstring uses `output_mode` — the guide is dated. Line numbers are wiki-page-render positions (approximate).
[cross-lane: type=grep, intent=search docs/ and wiki/ for any other description of the chunked-aimessage stream contract]
