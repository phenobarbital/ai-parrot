---
id: F009
query_id: Q009
type: read
intent: "Verify the upstream parent handshake and existing AI-Parrot embedded contexts"
executed_at: 2026-12-21T16:12:30.500671+00:00
parent_id: null
depth: 0
---

# F009 — Embedded HTML integration

## Summary

Navigator's SDK distinguishes a trusted boot handshake from standalone, probes a frame without boot, and validates source and nonce for the parent reply. AI-Parrot has sandboxed HTML/infographic iframes and an OAuth callback helper with an origin check; the searches did not locate an AI-Parrot implementation of the Navigator boot/token protocol. Reuse standalone authentication in generic HTML; any parent compatibility protocol requires explicit trust configuration and cannot rely on the mere presence of a parent. Sandbox permissions and opaque origin CORS must be tested separately from top-level HTML.

## Citations

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/src/lib/troc-auth/core.ts`
  lines: "219-280"
  symbol: `probe / decide / parentHandshake`
  excerpt: |
    if (e.source !== root.parent || !isRecord(e.data)) return
    if (data.nonce !== nonce) return
    if (nonce === null) return // a token needs the boot nonce
- path: `packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.svelte`
  lines: "1690-1696"
  symbol: `iframe`
  excerpt: |
    sandbox="allow-scripts allow-forms allow-popups"
- path: `packages/ai-parrot-server/ui/src/lib/oauth/popup.ts`
  lines: "95-112"
  symbol: `awaitOAuthCallback`
  excerpt: |
    if (event.origin !== allowedOrigin) return
