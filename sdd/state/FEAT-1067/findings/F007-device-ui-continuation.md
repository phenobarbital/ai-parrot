---
id: F007
query_id: Q007
type: read
intent: "Check how the existing Navigator verification page resumes after login"
executed_at: 2026-12-21T16:06:49Z
parent_id: null
depth: 0
---

# F007 — Check how the existing Navigator verification page resumes after login

## Summary

Navigator uses SvelteKit server hooks and a device code cookie in /auth/device, then sends the user to fixed /oauth2/device. AI-Parrot is a Vite SPA, uses Bearer/localStorage and configurable cookie transport. The equivalent continuation must work with a real upstream browser session and consent. The SPA token alone does not establish a session for a top-level verification navigation. Use upstream consent/decision, validate only user_code and safe fixed destinations, and prove password/MFA/passkey/SSO session behavior before claiming seamless approval.

## Citations

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/src/routes/auth/device/+page.server.ts`
  lines: "16-64"
  symbol: `CODE_COOKIE / verification target`
  excerpt: |
    SvelteKit cookie preserves device code; fixed API /oauth2/device.

- path: `/home/jesuslara/proyectos/navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: "598-612,888-930"
  symbol: `check_session / _session_auth_context`
  excerpt: |
    Browser session and MFA assurance binding.

- path: `packages/ai-parrot-server/ui/src/pages/Login.svelte`
  lines: "36-43"
  symbol: `nextTarget`
  excerpt: |
    Only in-app path, excluding login.

- path: `packages/ai-parrot-server/ui/src/lib/config.ts`
  lines: "39-74"
  symbol: `apiBaseUrl / apiWithCredentials`
  excerpt: |
    Configurable API host and credentials.
