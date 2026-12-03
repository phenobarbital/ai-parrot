---
id: F008
query_id: Q030
type: git_log
intent: "Recent history of the AgentTalk handler (streaming-related changes)."
executed_at: 2026-12-04T00:10:00Z
duration_ms: 900
parent_id: null
depth: 0
merged_from: [FG-001]
---

# F008 — AgentTalk handler history: stream contract is `chunked-aimessage`, extended by FEAT-752

## Summary

25 commits touched `handlers/agent.py` on origin/dev in the last 90 days (2026-10-09 → 2026-12-02); the file is
very active (dataset router, durable memory, HTTP tool scopes, agent-brain, connections). Only three touch the
stream wire format, all FEAT-752 (followup-suggestion-chips, 2026-10-28). The stream contract itself
(`X-Parrot-Stream: chunked-aimessage`, text deltas then a `\n\x00` + JSON AIMessage envelope) dates from
FEAT-181 homologate-llm-clients-askstream (`bb2b8240ba`, 2026-05-15). No commit adds SSE to AgentTalk.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  commit: `cb6e9801d2` (2026-10-28) — feat(followup-suggestion-chips): TASK-4802 — AgentTalk passthrough of suggestions
  symbol: `_suggestions_payload`

- path: `packages/ai-parrot/src/parrot/handlers/agent.py` (pre-workspace-split location)
  commit: `bb2b8240ba` (2026-05-15, Jesus) — feat(homologate-llm-clients-askstream): update consumers to handle AIMessage from ask_stream
  files: bots/abstract.py (+10), bots/base.py (+30), handlers/agent.py (+177), handlers/stream.py (+43)
  note: first commit carrying the string `X-Parrot-Stream` in agent.py (`git log -S`); origin of the stream path.

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  commits (non-stream, same file, show churn): `bc195f2e7c` 2026-12-02 TASK-5859 executors-policy-fixes; `56634ccc06`/`b3b00f61d2`/`b3960ab200` 2026-12-02 pandas-agent-latency-and-dataset-router (TASK-5854/5852/5850); `3cdd82fd9c`/`5828bdf98c` 2026-12-01 TASK-5832 HTTP tool scopes through request completion / background caller cancellation; `5640e4c48b` 2026-12-01 TASK-5831; `73f0252fc2`/`328916dc48` 2026-12-01 agent-brain FEAT-889; `9bad607cd5`/`b230a688ee`/`8c5dcb419d` 2026-11-12..13 durable-conversation-memory (TASK-5584 "persistence-free AgentTalk"); `3ce7e03bfa` 2026-11-02 agenttalk-oauth-hydration hotfix; `981eb467e7`/`00dc0e5d16` 2026-10-22 parrot-telemetry-event-fanout TASK-4552.

## Notes

- [FG-001] also references `packages/ai-parrot-server/src/parrot/handlers/agent.py`::`AgentTalk._handle_stream_response` — line-cited in F001.

  commit: `b2d88d94af` (2026-10-28, Jesus Lara) — feat(followup-suggestion-chips): TASK-4807 — AgentTalk stream suggestions trailer
  files: agent.py (+45), tests/handlers/test_suggestions_passthrough.py, tests/handlers/test_suggestions_trailer.py (new, 220 lines)
  excerpt: |
    +        suggestions_trailer: bool = bool(data.pop("suggestions_trailer", False))
    -                "X-Parrot-Stream": "chunked-aimessage",
    +                "X-Parrot-Stream": ("chunked-aimessage+suggestions" if suggestions_trailer else "chunked-aimessage"),
                     separator = b"\n\x00"
                     await stream_resp.write(separator + json_encoder(envelope).encode("utf-8"))
    +                if suggestions_trailer:
    +                    await self._write_suggestions_trailer(stream_resp, bot, ai_message)

- [FG-001] also references `packages/ai-parrot-server/src/parrot/handlers/agent.py`::`AgentTalk._write_suggestions_trailer` — line-cited in F002.

  commit: `b2d88d94af`
  excerpt: |
    trailer = {"suggestions": payload, "turn_id": str(getattr(ai_message, "turn_id", "") or "")}
    await stream_resp.write(b"\n\x00" + json_encoder(trailer).encode("utf-8"))

- [FG-001] also references `packages/ai-parrot-server/src/parrot/handlers/agent.py`::`AgentTalk._handle_stream_response` — line-cited in F001.

  commit: `38b045bbeb` (2026-10-28, Jesus Lara) — fix(followup-suggestion-chips): keep the literal X-Parrot-Stream default header
  excerpt: |
    The A2UI stream wire-contract guard (quote-agnostic since dev) expects the literal
    "X-Parrot-Stream": "chunked-aimessage" assignment; the TASK-4807 conditional
    expression broke it. Build the headers dict with the literal and override it only
    when the suggestions trailer is requested.

**From FG-001:**
- A source-level guard test pins the literal `"X-Parrot-Stream": "chunked-aimessage"` assignment (per `38b045bbeb`
  message: "A2UI stream wire-contract guard"). An SSE mode must keep that literal intact or update the guard.
- FEAT-752 established the precedent for opt-in wire extensions: a body flag (`suggestions_trailer`) popped
  before reaching the bot + a distinct `X-Parrot-Stream` value (`chunked-aimessage+suggestions`).
- `5828bdf98c`/`3cdd82fd9c` (TASK-5832) changed request-completion/cancellation handling around HTTP tool scopes
  days ago — the stream path's `CancelledError` handling is a live area.
- [cross-lane: type=grep, intent=locate the "A2UI stream wire-contract guard" test that asserts the literal X-Parrot-Stream header (packages/ai-parrot-server/tests)]
- [cross-lane: type=read, intent=read tests/handlers/test_suggestions_trailer.py — asserts the \n\x00 trailer framing an SSE mode must map to events]
