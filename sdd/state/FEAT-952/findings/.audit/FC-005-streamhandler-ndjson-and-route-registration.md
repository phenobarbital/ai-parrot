---
id: FC-005
query_id: Q013
type: read
intent: "Read the NDJSON/chunked variants and route registration of StreamHandler; find where AgentTalk and StreamHandler routes are registered."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-005 — StreamHandler variants and route registration (covers Q013 + Q016)

## Summary

StreamHandler exposes one route per transport (`/bots/{bot_id}/stream/sse|ndjson|chunked|ws`) — transport is chosen by URL, not negotiated. NDJSON uses typed lines `{"type":"content","data":chunk,"timestamp"}`, `{"type":"ai_message","data":...}`, `{"done":true}`. These routes rely on navigator-auth's global middleware (FEAT-446). AgentTalk is a class-based view registered by the bot manager at `/api/v1/agents/chat/{agent_id}` and `/api/v1/agents/chat/{agent_id}/{method_name}`; the same manager instantiates `StreamHandler()` and calls `configure_routes`. AgentTalk is imported (subclassed/reused) by agent_voice.py, a2ui.py and infographic.py.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 189-243
  symbol: `StreamHandler.stream_ndjson`
  excerpt: |
    "Content-Type": "application/x-ndjson",
    ...
    json_encoder({"type": "content", "data": chunk, "timestamp": asyncio.get_event_loop().time()}) + "\n"
    ...
    await response.write(json_encoder({"done": True}).encode("utf-8") + b"\n")

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  lines: 484-518
  symbol: `StreamHandler.configure_routes`
  excerpt: |
    app.router.add_post("/bots/{bot_id}/stream/sse", self.stream_sse)
    app.router.add_post("/bots/{bot_id}/stream/ndjson", self.stream_ndjson)
    app.router.add_post("/bots/{bot_id}/stream/chunked", self.stream_chunked)
    app.router.add_get("/bots/{bot_id}/stream/ws", self.stream_websocket)

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 2546-2547
  symbol: `AgentTalk` (route registration)
  excerpt: |
    router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)
    router.add_view("/api/v1/agents/chat/{agent_id}/{method_name}", AgentTalk)

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 2773-2774
  symbol: `StreamHandler` (route registration)
  excerpt: |
    st = StreamHandler()
    st.configure_routes(self.app)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py`
  lines: 47
  symbol: `AgentTalk` (import)
  excerpt: |
    from .agent import AgentTalk

- path: `packages/ai-parrot-server/src/parrot/handlers/a2ui.py`
  lines: 51
  symbol: `AgentTalk` (import)
  excerpt: |
    from parrot.handlers.agent import AgentTalk

- path: `packages/ai-parrot-server/src/parrot/handlers/infographic.py`
  lines: 27
  symbol: `AgentTalk` (import)
  excerpt: |
    from .agent import AgentTalk

## Notes

`stream_chunked` (L245-285) was not read in detail. Whether agent_voice.py / infographic.py subclass AgentTalk and inherit `_handle_stream_response` was not verified (only the import lines were seen) — a changed stream contract may propagate to them.
