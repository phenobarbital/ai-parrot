---
id: FG-003
query_id: Q032
type: git_log
intent: "Commits mentioning streaming/SSE repo-wide, to find related features."
executed_at: 2026-12-04T00:10:00Z
duration_ms: 1200
parent_id: null
depth: 0
---

# FG-003 — Repo-wide streaming commits (120 days): provider ask_stream work, no AgentTalk SSE feature

## Summary

25 non-merge commits match `sse|ask_stream|streaming` since ~2026-08-06 (window shown: 2026-10-16 → 2026-12-03).
They cluster on the client/bot side of `ask_stream` (Groq tool loop FEAT-896, Gemini chunk fidelity, tool-loop
capability flag FEAT-848, tenant/`use_tools` kwargs, deferred suggestions FEAT-752). The only "SSE" hit is
documentation for FEAT-777 connections-web-slack. Nothing in the window adds, plans or reverts SSE for AgentTalk.

## Citations

- commit: `6bf4e87a9d` (2026-10-28) — feat(followup-suggestion-chips): TASK-4806 — deferred suggestions in ask_stream
  note: bot-side counterpart of the AgentTalk trailer (`defer_suggestions=` kwarg passed from `_handle_stream_response`).
- commit: `aab9bc2023` (2026-10-28) — feat(followup-suggestion-chips): TASK-4800 — bot wiring, provider registry, ask/ask_stream attach
- commit: `d3ab7a7e65` (2026-12-01) — feat(groq-client-fixes): TASK-5778 — Groq ask_stream() runs the tool loop (FEAT-896)
- commit: `4376c62d03` (2026-11-09) — feat(client-tool-loop-capability): TASK-5383 — documentation for supports_tool_loop flag (FEAT-848)
- commit: `235ba562a4` (2026-10-30) — fix(google-client-fixes): TASK-4912 — return Gemini stream chunks verbatim
- commit: `c829ac36a1` (2026-12-03) — fix(gemini4): preserve pre-token steps on unstored continuation tool replays
- commit: `ae9c82fe25` (2026-10-19) — feat(per-tenant-skills): TASK-4496 — tenant parameter and binding hooks in ask()/ask_stream()
- commit: `c6541d544d` (2026-10-16) — fix(bots): honour use_tools=False in ask/ask_stream/conversation and its prompt
- commit: `a6c863e35f` / `6c916eab72` (2026-11-13) — fix(durable-conversation-memory): one shared "finalize then persist" step for every entry point / ask() saves and publishes the turn as one shielded unit
- commit: `0195132f88` (2026-10-31) — feat(connections-web-slack): TASK-5059 — document panel, SSE, Slack linking, retry, PBAC, O365 consolidation
  files: `docs/auth/connections.md` (+113), `docs/auth/jira-credential-ownership.md`, `docs/integrations/office365-oauth2.md` (docs only)
- path: `packages/ai-parrot/src/parrot/bots/base.py`, `packages/ai-parrot/src/parrot/bots/abstract.py`
  commit: `bb2b8240ba` (2026-05-15) — feat(homologate-llm-clients-askstream): update consumers to handle AIMessage from ask_stream (FEAT-181)
  note: defines the contract every consumer relies on — `ask_stream` yields text chunks and a final `AIMessage`.

## Notes

- Provider `ask_stream` behaviour is still moving (Groq tool loop landed 2026-12-01, Gemini fix 2026-12-03); an SSE
  encoder in the handler should depend only on the homologated contract (str chunks + final AIMessage), not on
  per-provider chunk shapes.
- FEAT-777 documents an SSE surface for connections (`docs/auth/connections.md`) — a second in-repo SSE consumer
  contract besides `StreamHandler.stream_sse`.
- [cross-lane: type=grep, intent=find the connections SSE endpoint described in docs/auth/connections.md (event names, framing) as a third SSE pattern]
