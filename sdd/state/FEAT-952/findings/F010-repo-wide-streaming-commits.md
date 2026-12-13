---
id: F010
query_id: Q032
type: git_log
intent: "Commits mentioning streaming/SSE repo-wide, to find related features."
executed_at: 2026-12-04T00:10:00Z
duration_ms: 1200
parent_id: null
depth: 0
merged_from: [FG-003]
---

# F010 — Repo-wide streaming commits (120 days): provider ask_stream work, no AgentTalk SSE feature

## Summary

25 non-merge commits match `sse|ask_stream|streaming` since ~2026-08-06 (window shown: 2026-10-16 → 2026-12-03).
They cluster on the client/bot side of `ask_stream` (Groq tool loop FEAT-896, Gemini chunk fidelity, tool-loop
capability flag FEAT-848, tenant/`use_tools` kwargs, deferred suggestions FEAT-752). The only "SSE" hit is
documentation for FEAT-777 connections-web-slack. Nothing in the window adds, plans or reverts SSE for AgentTalk.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/base.py`, `packages/ai-parrot/src/parrot/bots/abstract.py`
  commit: `bb2b8240ba` (2026-05-15) — feat(homologate-llm-clients-askstream): update consumers to handle AIMessage from ask_stream (FEAT-181)
  note: defines the contract every consumer relies on — `ask_stream` yields text chunks and a final `AIMessage`.

## Notes

**From FG-003:**
- Provider `ask_stream` behaviour is still moving (Groq tool loop landed 2026-12-01, Gemini fix 2026-12-03); an SSE
  encoder in the handler should depend only on the homologated contract (str chunks + final AIMessage), not on
  per-provider chunk shapes.
- FEAT-777 documents an SSE surface for connections (`docs/auth/connections.md`) — a second in-repo SSE consumer
  contract besides `StreamHandler.stream_sse`.
- [cross-lane: type=grep, intent=find the connections SSE endpoint described in docs/auth/connections.md (event names, framing) as a third SSE pattern]
