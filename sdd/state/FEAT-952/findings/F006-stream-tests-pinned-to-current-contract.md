---
id: F006
query_id: Q017
type: glob
intent: "List streaming tests in the server package and read the AgentTalk streaming test (covers Q018)."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-009]
---

# F006 — Tests pinned to the current stream contracts

## Summary

19 `*stream*` test files exist across packages/ai-parrot and packages/ai-parrot-server. Those pinning AgentTalk's chunked format: `tests/unit/test_agenttalk_auth_required_stream.py` (asserts the trailer starts with `b"\n\x00"` and its JSON keys), `tests/handlers/test_suggestions_trailer.py` (asserts both `X-Parrot-Stream` header values), `tests/handlers/test_agent_a2ui_stream.py` (source-regex assertion on the header literal) and `tests/ui/test_vitest_suggestion_stream_trailer.py`. The SSE endpoint is covered by `tests/handlers/test_stream_tool_events.py` (POST /bots/a/stream/sse) plus auth tests. Handler tests build AgentTalk via `object.__new__(AgentTalk)` with mocked `write`/`drain`.

## Citations

- path: `packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py`
  lines: 16-20
  symbol: `_handler`
  excerpt: |
    def _handler() -> AgentTalk:
        """Build the minimal AgentTalk instance needed by the response helpers."""
        handler = object.__new__(AgentTalk)
        handler.logger = Mock()
        return handler

- path: `packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py`
  lines: 38-58
  symbol: `test_agenttalk_stream_auth_required_trailer`
  excerpt: |
    stream_resp = SimpleNamespace(write=AsyncMock(), drain=AsyncMock())
    ...
    trailer = stream_resp.write.await_args.args[0]
    assert trailer.startswith(b"\n\x00")
    data = json.loads(trailer[2:])
    assert data["auth_required"]["user_code"] == "ABCD-EFGH"
    assert data["retry_safe"] is True

- path: `packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py`
  lines: 143-158
  symbol: `test_suggestions_trailer` (header assertions)
  excerpt: |
    assert resp.headers["X-Parrot-Stream"] == "chunked-aimessage"
    ...
    assert resp.headers["X-Parrot-Stream"] == "chunked-aimessage+suggestions"

- path: `packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py`
  lines: 30
  symbol: `test_agent_a2ui_stream` (source regex)
  excerpt: |
    assert _has(r"{q}X-Parrot-Stream{q}:\s*{q}chunked-aimessage{q}")

- path: `packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py`
  lines: 99-146
  symbol: `test_stream_tool_events`
  excerpt: |
    handler.configure_routes(app)  # verified: stream.py registers POST /bots/{bot_id}/stream/sse
    resp = await client.post("/bots/a/stream/sse", json={"prompt": "hi"})

- path: `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py`
  lines: 192-194
  symbol: `test_saas_auth_hardening` (route list)
  excerpt: |
    ("post", "/bots/bot-1/stream/sse"),
    ("post", "/bots/bot-1/stream/ndjson"),
    ("post", "/bots/bot-1/stream/chunked"),

## Notes

**From FC-009:**
Other files from the glob (not read): tests/handlers/test_stream_cli_roundtrip.py, tests/unit/test_stream_auth.py, packages/ai-parrot/tests/bots/test_suggestion_stream_deferred.py, packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py. Test function names in test_suggestions_trailer.py / test_agent_a2ui_stream.py / test_stream_tool_events.py were not read — the symbols above are file-level labels, only the cited lines are verified. No test asserts `text/event-stream` for AgentTalk.
