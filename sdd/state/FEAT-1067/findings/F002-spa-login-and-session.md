---
id: F002
query_id: Q002
type: read
intent: "Inspect the current sign-in page and shared session state"
executed_at: 2026-12-21T16:06:49Z
parent_id: null
depth: 0
---

# F002 — Inspect the current sign-in page and shared session state

## Summary

Login.svelte always renders BasicAuth, discovers methods with bare axios, and delegates to AuthStore.login. AuthStore uses authenticated apiClient for BasicAuth; it stores a token and user envelope in localStorage. Passkey uses a dedicated unauthenticated transport. No MFA challenge state or verification call was found in the SPA auth code. An MFA 401 currently falls through the ordinary login failure/401 behavior.

## Citations

- path: `packages/ai-parrot-server/ui/src/pages/Login.svelte`
  lines: "34-90"
  symbol: `handleSubmit / nextTarget / onMount`
  excerpt: |
    Login calls authStore.login(username, password); nextTarget validates the SPA route.

- path: `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`
  lines: "64-155"
  symbol: `AuthStore._storeLoginEnvelope / login / loginWithPasskey / handle401`
  excerpt: |
    A token is required; token and session keys are persisted; login uses apiClient.

- path: `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte`
  lines: "28-83"
  symbol: `providers`
  excerpt: |
    BasicAuth and PasskeyAuth are excluded from generic buttons; external providers are links.

- path: `packages/ai-parrot-server/ui/src/lib/api/http.ts`
  lines: "110-153"
  symbol: `apiClient`
  excerpt: |
    Bearer injection; non-policy 401 calls authStore.handle401().
