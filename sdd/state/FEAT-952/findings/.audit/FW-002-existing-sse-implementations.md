---
id: FW-002
query_id: Q002
type: wiki_query
intent: "Orient: every existing SSE implementation in the workspace."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-002 — Three SSE producers already exist; none belongs to AgentTalk

## Summary

The graph surfaces three hand-rolled SSE producers, all built on `aiohttp.web.StreamResponse` with manual `data: …\n\n` framing (no SSE helper library surfaced): `StreamHandler.stream_sse` (score 0.95), `PlanogramComplianceHandler._sse_stream` (score 1.00) and `OpenAIChatCompletions._stream_response` in `handlers/openai_compat.py` (FEAT-247, score 0.71 on Q006). Each uses its own frame grammar: default-event JSON frames + `[DONE]`, named events (`event: status`), and OpenAI `chat.completion.chunk` + `data: [DONE]` respectively.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 114-187
  symbol: `StreamHandler.stream_sse`
  excerpt: |
    Server-Sent Events (SSE) streaming endpoint
    Best for: Unidirectional streaming, HTTP/1.1 compatible

- path: `packages/ai-parrot-pipelines/src/parrot_pipelines/handlers/planogram_compliance.py`
  lines: 261-296
  symbol: `PlanogramComplianceHandler._sse_stream`
  excerpt: |
    Stream Server-Sent Events for job status until terminal state.

- path: `packages/ai-parrot-server/src/parrot/handlers/openai_compat.py`
  symbol: `OpenAIChatCompletions._stream_response`
  excerpt: |
    Stream the completion as OpenAI ``chat.completion.chunk`` SSE frames.

- path: `packages/ai-parrot-server/src/parrot/handlers/openai_compat.py`
  symbol: `_sse_chunk`
  excerpt: |
    def _sse_chunk(completion_id, created, model): Build one OpenAI ``chat.completion.chunk`` SSE frame.

## Notes

Line numbers for `openai_compat.py` symbols were not returned by the module page (API outline only).
[cross-lane: type=grep, intent=confirm no aiohttp_sse / sse helper dependency exists and list any other text/event-stream producer]
