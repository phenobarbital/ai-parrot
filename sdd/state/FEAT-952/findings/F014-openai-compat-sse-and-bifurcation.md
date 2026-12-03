---
id: F014
query_id: Q006
type: wiki_page
intent: "Follow-up: OpenAI-compatible SSE endpoint as a third SSE precedent backed by ask_stream."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: FW-006
depth: 2
merged_from: [FW-009]
---

# F014 — openai_compat.py is an SSE endpoint over ask_stream that shares AgentTalk's bifurcation path

## Summary

`handlers/openai_compat.py` (FEAT-247) exposes `POST /v1/chat/completions/{session_id}`; with `stream=true` it emits OpenAI `chat.completion.chunk` SSE deltas backed by `AbstractBot.ask_stream`, terminated by `data: [DONE]`. Structured output on the final `AIMessage` is published through the shared FEAT-249 function `avatar_fullmode.publish_bifurcated_output` — the same one `AgentTalk._maybe_publish_bifurcated_output` delegates to. So an AgentTalk SSE mode must keep the `avatar_bifurcate` side-channel behaviour of `_handle_stream_response` intact, and there is precedent for a POST-body, `stream`-flag-selected SSE response in the same package.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/openai_compat.py`
  symbol: `OpenAIChatCompletions`
  excerpt: |
    ``stream=true`` (LiveAvatar's mode) emits OpenAI
    ``chat.completion.chunk`` SSE deltas backed by
    :meth:`AbstractBot.ask_stream`, flattened through
    :class:`SpeakableFlattener` ... and terminates with ``data: [DONE]``.

- path: `packages/ai-parrot-server/src/parrot/handlers/openai_compat.py`
  symbol: `_publish_bifurcated_output`
  excerpt: |
    (``avatar_fullmode.publish_bifurcated_output``) so it still reaches
    the AgentChat WS side channel — the SAME function
    ``AgentTalk._maybe_publish_bifurcated_output`` (``handlers/agent.py``)
    delegates to, so the logic lives in exactly one place.

## Notes

**From FW-009:**
Wiki id: `file:packages/ai-parrot-server/src/parrot/handlers/openai_compat.py` (score 0.71); module page gives an API outline without line numbers. Related: `sdd/tasks/completed/TASK-1874-openai-compat-streaming-endpoint.md` (0.50). `sdd/specs/unified-voice-control-streamhandler.spec.md` (FEAT-244) was checked and concerns only the StreamHandler WebSocket control plane — no SSE content, not relevant.
