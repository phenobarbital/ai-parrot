---
id: F007
query_id: Q024
type: grep
intent: "Find AgentTalk streaming docs/examples outside the source tree."
executed_at: 2026-12-04T00:20:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-010]
---

# F007 — Docs that mention the chunked-aimessage / NUL contract

## Summary

A filename-only grep for `chunked-aimessage|X-Parrot-Stream|\x00` under docs/ and wiki/ returned 9 files; none was opened in this lane. They are the documents that would need an SSE section (or a note that SSE is an alternative framing).

## Citations

- path: `wiki/server/frontend/structured-artifacts-frontend-guide.md`
  lines: n/a
  symbol: n/a
  excerpt: |
    (matched by filename-only grep)

- path: `wiki/bots/agents/followup-suggestion-chips.md`
  lines: n/a
  symbol: n/a
  excerpt: |
    (matched by filename-only grep)

- path: `wiki/security/auth/delegated-auth-web-deployment.md`
  lines: n/a
  symbol: n/a
  excerpt: |
    (matched by filename-only grep)

- path: `wiki/security/auth/connections.md`
  lines: n/a
  symbol: n/a
  excerpt: |
    (matched by filename-only grep)

- path: `wiki/bots/frontend/agentdashboard-a2ui-reference.md`
  lines: n/a
  symbol: n/a
  excerpt: |
    (matched by filename-only grep)

- path: `wiki/bots/outputs/a2ui-agent-functions.md`
  lines: n/a
  symbol: n/a
  excerpt: |
    (matched by filename-only grep)

- path: `docs/postman/a2ui-agentdashboard.postman_collection.json`
  lines: n/a
  symbol: n/a
  excerpt: |
    (matched by filename-only grep)

## Notes

**From FC-010:**
Also matched: wiki/outputs/report-builder/inventory/P1-parrot-endpoints.md and wiki/outputs/report-builder/inventory/_core.md. The pattern includes a bare `\x00`, so some hits may be unrelated to AgentTalk.
[cross-lane: type=wiki_page, intent=read wiki/server/frontend/structured-artifacts-frontend-guide.md and wiki/bots/agents/followup-suggestion-chips.md for the documented public stream contract]
