---
id: F008
query_id: Q008
type: read
intent: "Locate tests, transport and deployment hazards"
executed_at: 2026-12-21T16:06:49Z
parent_id: null
depth: 0
---

# F008 — Locate tests, transport and deployment hazards

## Summary

Existing admin serving tests cover missing builds, root mounting and startup auth exclusions. The UI uses Vitest/axios, with AuthStore and passkey tests. Device flows require exact trust origins, credentials omitted for standalone, PKCE, one polling/refresh request, timeout/backoff and cleanup. An opaque file origin is not an authenticated origin; support file:// only with explicit cookie-less CORS for defined API routes, and provide a hosted HTTPS path otherwise. The existing dashboard uses two API origins; token forwarding must be scoped to explicit origins and verify issuer/audience/tenant/agent permissions. Existing POST replay on refresh needs review for non-idempotent chat.

## Citations

- path: `packages/ai-parrot-server/tests/test_admin_ui_serving.py`
  lines: "188-255"
  symbol: `serving tests`
  excerpt: |
    AuthHandler setup after UI mounting.

- path: `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts`
  lines: "1-40"
  symbol: `AuthStore tests`
  excerpt: |
    Existing UI auth test suite.

- path: `packages/ai-parrot-server/ui/src/lib/api/http.ts`
  lines: "119-191"
  symbol: `createApiClient`
  excerpt: |
    Bearer injection and 401 handling.

- path: `packages/ai-parrot-server/ui/package.json`
  lines: "12-14,33,83"
  symbol: `build/test dependencies`
  excerpt: |
    pnpm build, axios and vitest.

- path: `/home/jesuslara/proyectos/navigator-auth/docs/oauth2_federated_device_authorization.md`
  lines: "88-100"
  symbol: `Browser and deployment checklist`
  excerpt: |
    Opaque Origin:null requires explicit cookie-less CORS; hosted fallback.

- path: `examples/auth_ui/verizon_visits_executive_narrative.html`
  lines: "1023-1045"
  symbol: `vcStream`
  excerpt: |
    Agent chat streaming POST carries session_id; caller owns cancellation.
