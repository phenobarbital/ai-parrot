---
id: F010
query_id: Q010
type: read
intent: "Verify federated Device Flow and preserve user-confirmed current AgentTalk access"
executed_at: 2026-12-21T16:21:04.625312+00:00
parent_id: null
depth: 0
---

# F010 — Microsoft Azure and ADFS device authorization

## Summary

Navigator-auth FEAT-117 already implements the federated device continuation. The OAuth login GET dispatches `provider` and `device_user_code` to `_start_device_upstream_login`. The handler checks that the provider is explicitly enabled and is Azure or ADFS, validates the live device code, stores a browser-bound resume handle with the original expiry, and redirects to the configured provider login. The provider callback resumes the device verification page with consent still required; the initiating HTML obtains the bearer by polling the token endpoint with its PKCE verifier. The user confirms current AgentTalk acceptance of these tokens in the local HTML. This is a user-reported working baseline, without provider-specific test logs or new execution by the proposal author. Preserve it in migrated SDK regression tests, including both federated providers.

## Citations

- path: `/home/jesuslara/proyectos/navigator-auth/navigator_auth/backends/oauth2/backend.py`
  lines: "1335-1337,1399-1437,2134-2143"
  symbol: `_upstream_providers / _start_device_upstream_login / OAuth login GET`
  excerpt: |
    if provider not in self._upstream_providers() or provider not in {"azure", "adfs"}:
        raise web.HTTPBadRequest(reason="Unknown or disabled login provider.")
- path: `/home/jesuslara/proyectos/navigator-auth/sdd/specs/oauth2-federated-device-authorization.spec.md`
  lines: "137-140"
  symbol: `Module 1: Federated device continuation`
  excerpt: |
    Only after confirmed local session creation, return 303 to the named device GET with the stored public code.
- path: `/home/jesuslara/proyectos/navigator-auth/docs/oauth2_federated_device_authorization.md`
  lines: "1-75"
  symbol: `deployment / panel / optional renewal`
  excerpt: |
    Enable Oauth2Provider plus the upstream backends in Core. Set OAUTH_UPSTREAM_IDP_BACKENDS to the configured Azure and ADFS service names
- path: `sdd/state/FEAT-1067/source.md`
  symbol: `Federated SSO scope confirmation`
  excerpt: |
    Perfecto, ampliar C2 para incorporar Microsoft ADFS y Microsoft Azure, la ultima parte ("la aceptación de esos tokens por AgentTalk desde un HTML local real") ya está confirmada en el html.
