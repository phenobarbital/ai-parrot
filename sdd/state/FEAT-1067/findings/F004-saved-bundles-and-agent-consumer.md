---
id: F004
query_id: Q004
type: read
intent: "Compare the preserved standalone C1 and C2 implementations and dashboard usage"
executed_at: 2026-12-21T16:06:49Z
parent_id: null
depth: 0
---

# F004 — Compare the preserved standalone C1 and C2 implementations and dashboard usage

## Summary

The untracked user-saved troc-auth-basic.js contains X-Auth-Method BasicAuth, login, MFA verify/resend, and logout. troc-auth.js contains device authorization, token refresh/revoke and data-login-base; it matches the current Navigator artifact by SHA-256. The HTML calls TrocAuth.ready(), agent(), and http.post() for streaming; its side chat parses SSE and owns session_id/filter context. Preserve this SDK contract and exercise it against AgentTalk; the HTML is an integration consumer.

## Citations

- path: `examples/auth_ui/troc-auth-basic.js`
  lines: "2-81"
  symbol: `BasicAuth bundle`
  excerpt: |
    Contains /api/v1/login, /auth/mfa/verify, /auth/mfa/challenge and /api/v1/logout.

- path: `examples/auth_ui/troc-auth.js`
  lines: "10,75-88"
  symbol: `TrocAuthBundle / device provider`
  excerpt: |
    Device authorization, token, revoke, code and link panel.

- path: `examples/auth_ui/verizon_visits_executive_narrative.html`
  lines: "14,723-736,984-1098"
  symbol: `askAgent / vcStream`
  excerpt: |
    TrocAuth.agent and TrocAuth.http.post with session_id, stream:true, stream_format:sse.

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: "2905-2906"
  symbol: `AgentTalk route`
  excerpt: |
    router.add_view('/api/v1/agents/chat/{agent_id}', AgentTalk)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: "440-461,2379"
  symbol: `AgentTalk`
  excerpt: |
    Authenticated conversation handler.
