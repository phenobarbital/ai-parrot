---
id: F009
query_id: Q031
type: git_log
intent: "Recent history of the SSE StreamHandler (who added tool_event frames and why)."
executed_at: 2026-12-04T00:10:00Z
duration_ms: 700
parent_id: null
depth: 0
merged_from: [FG-002]
---

# F009 — StreamHandler history: SSE tool_event frames from FEAT-573, quiet since 2026-09-18

## Summary

9 commits touched `handlers/stream.py` in the last 180 days, none after 2026-09-18. The SSE `tool_event` frames
were added by FEAT-573 new-ui-cli-agents (TASK-3409, `c1ad97d510`): `stream_sse` subscribes to
Before/After/Failed tool-call lifecycle events scoped per request and interleaves them with text deltas.
Earlier commits are auth hardening (FEAT saas-auth-hardening, TASK-2324) and the add-then-delete of voice
control (TASK-1585 / TASK-1601).

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  commit: `06556eb3ea` (2026-09-18) — fix(new-ui-cli-agents): code review fixes for FEAT-573 (+10/-1)

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  commit: `ce86ab06ae` (2026-09-18) — style(new-ui-cli-agents): TASK-3409 — engine lint autofix (+96/-141, formatting only)

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  commit: `297b603626` (2026-08-24) — feat(saas-auth-hardening): TASK-2324 — close the streaming auth bypasses (stream.py, user.py) (+11/-6)

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  commit: `786076809d` (2026-08-24) — fix(saas-auth-hardening): restore WS subprotocol JWT auth + cross-ref docs (+80)
  symbol: `StreamHandler._ws_subprotocol_preauth_middleware`

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  commit: `233d127f8a` (2026-08-06) — fix: resolve CodeQL alerts — 2 real fixes + hardening (+9/-3)

- path: `packages/ai-parrot-server/src/parrot/handlers/stream.py`
  commits: `a9e4f425da` (2026-06-18) TASK-1585 StreamHandler voice control + channel delivery (+196); `5f8dc250c3` (2026-06-18) review fixes; `268a126adb` (2026-06-19) TASK-1601 deletes those endpoints (-209).

## Notes

- [FG-002] also references `packages/ai-parrot-server/src/parrot/handlers/stream.py`::`StreamHandler.stream_sse` — line-cited in F003.

  commit: `c1ad97d510` (2026-09-18, Jesus) — feat(new-ui-cli-agents): TASK-3409 — server SSE tool_event frames scoped per request
  files: stream.py (+81/-7), tests/handlers/test_stream_tool_events.py (new, 153 lines)
  excerpt: |
    Subscribes stream_sse to BeforeToolCallEvent/AfterToolCallEvent/ToolCallFailedEvent
    on the global lifecycle registry, scoped to the request via turn_scope/in_turn_scope
    (TASK-3402), and emits them as {"type": "tool_event", ...} SSE frames interleaved
    with text deltas. Subscriptions are unsubscribed in finally on every exit path.

**From FG-002:**
- The reusable SSE pieces (`_tool_event_frame`, `_drain`, per-request turn scope) come from one feature (FEAT-573)
  and have their own test file, `packages/ai-parrot-server/tests/handlers/test_stream_tool_events.py`.
- StreamHandler had streaming auth bypasses closed in TASK-2324; a new SSE mode on AgentTalk inherits AgentTalk's
  auth, not StreamHandler's — worth confirming GET/EventSource is not required (auth header on POST).
- [cross-lane: type=read, intent=read tests/handlers/test_stream_tool_events.py to capture the asserted SSE frame shape (type/turn_id/seq)]
- [cross-lane: type=grep, intent=locate turn_scope/in_turn_scope (TASK-3402) and check whether AgentTalk's stream path already runs inside a turn scope]
