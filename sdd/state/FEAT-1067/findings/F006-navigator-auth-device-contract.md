---
id: F006
query_id: Q006
type: read
intent: "Verify installed dependency and upstream device protocol"
executed_at: 2026-12-21T16:06:49Z
parent_id: null
depth: 0
---

# F006 — Verify installed dependency and upstream device protocol

## Summary

AI-Parrot's lock and installed virtualenv are navigator-auth 0.29.0, core floor >=0.28.8. The local upstream checkout reports 0.29.8 (129f40d); the Navigator spec identifies 0.29.6 as the minimum providing token CORS and opt-in rotating device refresh. Reuse Oauth2Provider; a supported released dependency must be checked and locked before implementation. Upstream device authorization requires a registered public client, allowed scopes, PKCE S256, user consent, Redis and managed migrations. The verification route validates the browser session, owner, scopes, nonce and access gate. No AI-Parrot-specific authorization server is needed.

## Citations

- path: `uv.lock`
  lines: "9956-9960"
  symbol: `navigator-auth`
  excerpt: |
    version = 0.29.0

- path: `packages/ai-parrot/pyproject.toml`
  lines: "105-116"
  symbol: `navigator-auth dependency`
  excerpt: |
    navigator-auth>=0.28.8

- path: `/home/jesuslara/proyectos/navigator-auth/navigator_auth/version.py`
  lines: "7"
  symbol: `__version__`
  excerpt: |
    0.29.8 in local checkout.

- path: `/home/jesuslara/proyectos/navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: "289,3258-3365,3366-3550"
  symbol: `Oauth2Provider / device_authorization / device_verification`
  excerpt: |
    PKCE, public client allow-list, device code, review and decision checks.

- path: `/home/jesuslara/proyectos/navigator-auth/navigator_auth/conf.py`
  lines: "879-900"
  symbol: `device configuration`
  excerpt: |
    OAUTH_DEVICE_REFRESH_CLIENT_ID, verification URI, poll interval and TTL.

- path: `/home/jesuslara/proyectos/navigator-auth/navigator_auth/migrations/sql/oauth2/001_oauth2_schema.sql`
  lines: "117-194"
  symbol: `managed OAuth schema`
  excerpt: |
    refresh/access grants and oauth_device_codes.

- path: `/home/jesuslara/proyectos/navigator-auth/docs/oauth2_federated_device_authorization.md`
  lines: "1-100"
  symbol: `deployment, panel, renewal, browser checklist`
  excerpt: |
    PKCE, fixed origin, no secrets stored, explicit CORS, device refresh opt-in.

- path: `/home/jesuslara/proyectos/navigator-auth/navigator_auth/handlers/mfa.py`
  lines: "121,220"
  symbol: `MFA verification and resend`
  excerpt: |
    POST /auth/mfa/verify and /auth/mfa/challenge.
