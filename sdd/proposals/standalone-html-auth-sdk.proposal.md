---
id: FEAT-1067
title: AI-Parrot-owned standalone HTML authentication SDK with BasicAuth and OAuth2 Device Flow
slug: standalone-html-auth-sdk
type: feature
mode: enrichment
status: accepted
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-21
  summary_oneline: AI-Parrot-owned authentication for standalone HTML and the native login, with both C1 and C2
overall_confidence: medium
base_branch: dev
projects: [admin-ui, ai-parrot-server, docs]
tags: [authentication, navigator-auth, standalone-html, basicauth, device-flow, federated-sso]
research_state: sdd/state/FEAT-1067/
created: 2026-12-21
updated: 2026-12-21
---

# FEAT-1067 — Standalone HTML authentication and OAuth2 Device Flow in AI-Parrot

> **Mode** — enrichment. **Confidence** — medium. **Source** — inline.
> **Audit** — [research findings](../state/FEAT-1067/).
> **Upstream references** — Navigator Svelte FEAT-1129, FEAT-1130 (C1), FEAT-1137 (C2), FEAT-1135 (HTTP core); navigator-auth FEAT-117 and device grant implementation.

## 0. Origin

> Pues han cometido un error garrafal, y he tomado una decisión, vamos a mudar esa lógica para dentro de ai-parrot tal y como existe el /login y el /admin, vamos a mudar el proposal para acá, permitir a un HTML standalone la opción C1 (he guardado troc-auth-basic.js que era la versión antigua) y luego implementar C2, tanto en la propia UI de /login de ai-parrot como en el .js para el HTML standalone, revisa y lee codebase antes de lanzar un sdd-proposal

The decision is to bring ownership of browser authentication for AI-Parrot HTML consumers into this repository. C1 is a required sign-in option, and C2 is an additional capability in the native UI and standalone SDK. This supersedes Navigator's choice to remove its standalone password panel for AI-Parrot's SDK. The original source documents and code history are identified in F005. The existing bundles are user-provided references.

## 1. Synthesis Summary

AI-Parrot already owns a working `/login` page, the `/admin` SPA, `AuthStore`, a session-aware HTTP client, and an authenticated AgentTalk route. The two example bundles contain working reference implementations of different standalone authentication flows, and their TypeScript sources and tests can be recovered from Navigator Git history. Adopt a versioned framework-independent SDK in the server UI build, with C1 as an independently selectable BasicAuth/MFA provider and C2 as an OAuth2 device provider supporting Microsoft Azure and ADFS through navigator-auth federated device authorization. Extend the first-party login to use the same protocol logic and to support the device flow's initiation and approval continuation, including the configured federated sign-in methods. navigator-auth remains the identity authority and OAuth2 provider. The user confirms that the current local HTML already accepts device-flow tokens through AgentTalk. Use that working example as a baseline for regression coverage after the dependency upgrade and SDK migration. (F002–F010)

## 2. Codebase Findings

### 2.1 Localization

| Path | Symbol / role | Evidence |
| --- | --- | --- |
| `sdd/specs/passkey-support.spec.md` | FEAT-772 (1-100) | F001 |
| `packages/ai-parrot-server/ui/src/pages/Login.svelte` | handleSubmit / nextTarget / onMount (34-90) | F002 |
| `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts` | AuthStore._storeLoginEnvelope / login / loginWithPasskey / handle401 (64-155) | F002 |
| `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte` | providers (28-83) | F002 |
| `packages/ai-parrot-server/ui/src/lib/api/http.ts` | apiClient (110-153) | F002 |
| `packages/ai-parrot-server/src/parrot/server/ui/serving.py` | SPA_SECTIONS / setup_admin_ui / _register_auth_exclusions_on_startup (40,98-147,232-337) | F003 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | BotManager.setup (3193) | F003 |
| `app.py` | AuthHandler setup (298-299) | F003 |
| `packages/ai-parrot-server/ui/vite.config.ts` | defineConfig (45-99) | F003 |
| `packages/ai-parrot-server/pyproject.toml` | tool.setuptools.package-data (138-151) | F003 |
| `packages/ai-parrot-server/ui/src/lib/config.ts` | config (52-74) | F003 |
| `packages/ai-parrot-server/ui/src/App.svelte` | routes (20-80) | F003 |
| `examples/auth_ui/troc-auth-basic.js` | BasicAuth bundle (2-88) | F004 |
| `examples/auth_ui/troc-auth.js` | TrocAuthBundle / device provider (10,75-88) | F004 |
| `examples/auth_ui/verizon_visits_executive_narrative.html` | askAgent / vcStream (14,723-736,984-1098) | F004 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | AgentTalk route (2905-2906) | F004 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | AgentTalk (440-461,2379) | F004 |
| `/home/jesuslara/proyectos/navigator/navigator-svelte/sdd/specs/html-dashboards-standalone-login.spec.md` | FEAT-1130 (50-55,107-118) | F005 |
| `/home/jesuslara/proyectos/navigator/navigator-svelte/sdd/specs/html-dashboards-navigator-login.spec.md` | FEAT-1137 G1/G6/U3 (52-74,625-628) | F005 |
| `/home/jesuslara/proyectos/navigator/navigator-svelte/src/lib/troc-auth/standalone/device-client.ts` | device client (156-277) | F005 |
| `uv.lock` | navigator-auth (9956-9960) | F006 |
| `packages/ai-parrot/pyproject.toml` | navigator-auth dependency (105-116) | F006 |
| `/home/jesuslara/proyectos/navigator-auth/navigator_auth/backends/oauth2/backend.py` | Oauth2Provider / device_authorization / device_verification (289,3258-3365,3366-3550) | F006 |
| `/home/jesuslara/proyectos/navigator-auth/navigator_auth/backends/oauth2/backend.py` | check_session / _session_auth_context (598-612,888-930) | F007 |
| `packages/ai-parrot-server/ui/src/pages/Login.svelte` | nextTarget (36-43) | F007 |
| `packages/ai-parrot-server/ui/src/lib/config.ts` | apiBaseUrl / apiWithCredentials (39-74) | F007 |
| `packages/ai-parrot-server/tests/test_admin_ui_serving.py` | serving tests (188-255) | F008 |
| `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts` | AuthStore tests (1-40) | F008 |
| `packages/ai-parrot-server/ui/src/lib/api/http.ts` | createApiClient (119-191) | F008 |
| `packages/ai-parrot-server/ui/package.json` | build/test dependencies (12-14,33,83) | F008 |
| `examples/auth_ui/verizon_visits_executive_narrative.html` | vcStream (1023-1045) | F008 |

### 2.2 Constraints discovered

- Native SPA session storage uses existing `ai_parrot_token` and `ai_parrot_session` keys, shared with formdesigner and autonomous admin. BasicAuth and passkey already converge on the login envelope. Login/MFA requests need a public transport that can distinguish a challenge from an expired authenticated session; the current generic 401 interceptor would otherwise redirect and clear state. (F001, F002)
- `/login` and `/admin` are served by aiohttp from a Vite-built SPA; route patterns and auth exclusions are registered by `setup_admin_ui`, including deferred startup registration. Publish the standalone SDK with the server wheel under a stable versioned URL and wire its build/test into the existing pipeline. (F003)
- The example chat depends on `TrocAuth.ready()`, `TrocAuth.http`, `TrocAuth.agent()`, `api_base`/agent configuration and session IDs. It includes a real streaming POST consumer. Keep those documented contracts available as compatibility entry points during migration. (F004)
- The installed dependency and lock are navigator-auth 0.29.0, and the declared core floor is 0.28.8. Navigator's device implementation relies on 0.29.6 capabilities and the local navigator-auth source is 0.29.8. Verify release availability and choose a supported minimum that includes federated device flow, token CORS, device refresh and current consent/session security before changing the lock. (F006)
- The first-party verification flow must establish an upstream browser session that navigator-auth recognizes. Its device review and consent checks require user, session and nonce binding; the SPA's stored Bearer alone cannot accompany ordinary top-level navigation. Verify the supported session bridge or upstream login continuation with the actual deployment. (F007)
- A local file may carry `Origin: null`, which is shared by other opaque origins. Standalone login, device pairing and resource API access require explicit credential-free CORS behavior on the required routes and actual browser checks. Use HTTPS with an explicit localhost development exception. (F006, F008)

### 2.3 Relevant history

| Date | Commit / PR | Change |
| --- | --- | --- |
| 2026-12-17 | Navigator `cbff3f0a4`, [PR #2645](https://github.com/Trocdigital/navigator-svelte/pull/2645) | FEAT-1130 implements the BasicAuth/MFA standalone provider. |
| 2026-12-18 | Navigator `02d420375` | Documents replacement of C1 and trims FEAT-1135 to HTTP. |
| 2026-12-18 | Navigator `7b7552a24` | TASK-6471 removes login-client.ts and registers the device provider. |
| 2026-12-20 | Navigator `740f229ad`, [PR #2660](https://github.com/Trocdigital/navigator-svelte/pull/2660) | FEAT-1137 merges into dev. |

Recover C1 typed code and tests from `da4afef6a` or the parent of `7b7552a24`, retaining the saved `examples/auth_ui/troc-auth-basic.js` as a behavioral baseline. Recover C2 device client, provider and protocol tests from the current Navigator tree including subsequent resilience changes. Reuse the shared HTTP improvements from FEAT-1135 where they fit the AI-Parrot transport. (F004, F005)

## 3. Probable Scope

### C1 — BasicAuth and MFA

1. Recover and adapt the framework-independent password login transport and panel to AI-Parrot source ownership. Render username/password and MFA challenge/resend/verify states using the server-advertised methods and supported response contract. Preserve TOTP, email and backup-code flows covered by the original C1.
2. Use `POST /api/v1/login` with `X-Auth-Method: BasicAuth` and JSON credentials. Accept a successful token envelope only after all required factors. Route `401 mfa_required` into the challenge state with expiry, providers and preferred method, then verify or resend via navigator-auth's existing endpoints.
3. Reuse the same protocol layer in `Login.svelte` and the existing AuthStore session completion path. Preserve passkey and external provider integration, valid continuation targets, logout, and existing session-key interoperability.
4. Support HTML configured for C1 alone, including reauthentication on token expiry, rejection and sign-out. Keep standalone authentication state in memory.

### C2 — OAuth2 Device Authorization Flow with Microsoft ADFS and Azure

1. Port the typed device client and tested pairing logic from Navigator. Configure the authorization server, resource API origin(s), public client ID, allowed scope and verification URL per deployment. Supply AI-Parrot defaults in the spec so no TROC host, client ID or agent slug is required by the generic SDK.
2. Use Web Crypto PKCE S256 and navigator-auth's `/oauth2/device_authorization`, `/oauth2/token` and `/oauth2/revoke`. Show the user code and a validated verification link. Handle pending, slow_down, expiry, refusal, cancellation and transient network failures. Keep one poll and one rotating refresh in flight per active pairing; discard stale results when switching or signing out.
3. Add the AI-Parrot native login integration. Provide a Device Flow sign-in option when configured and a fixed verification continuation for codes generated by other clients. The native login authenticates through existing methods; navigator-auth owns the user comparison, consent, session binding, access checks and decision. Treat initiating and approving as separate browser contexts with appropriate client scope profiles (U1).
4. Register the dedicated public client with least-privilege scopes, appropriate grant types, PKCE and optional rotating refresh. Apply navigator-auth managed migrations using the supported migration tooling in deployment. Document configuration and provide an isolated working example. Device tokens must pass existing AgentTalk/PBAC/ABAC checks. A read-scoped external device token must not silently become an unrestricted admin session. Verify the intended first-party client scope/profile separately.
5. Offer **Sign in with Microsoft ADFS** and **Sign in with Microsoft Azure** independently when the corresponding upstream provider is enabled, alongside generic Device Flow. Start the same PKCE pairing and open the fixed HTTPS verification/login page in a separate browsing context. For a selected provider, preserve the public user code through navigator-auth’s existing federated device login (`/oauth2/login?provider=adfs|azure&device_user_code=...`), server-bound callback and explicit review/consent. Use provider availability from trusted server configuration or supported discovery; keep generic verification as the entry point when no provider is preselected. The original HTML polls `/oauth2/token`, then consumes the navigator-auth Bearer response. No application-specific token relay is needed. Use configured HTTPS callback URLs, Redis-backed flow state and `OAUTH_UPSTREAM_IDP_BACKENDS`; support only enabled providers. (F010)
6. Where a first-party device token can legitimately authorize the SPA, normalize the returned Bearer and verified user/session information through AuthStore; define renewal, expiry, revocation and logout for its distinct token contract. Retain the current native BasicAuth login path.

### SDK and integration design

Publish one portable versioned script with independently selectable C1 and C2 providers (U2), loadable by a normal `<script src="...">` in a standalone or embedded HTML document. An HTML author can configure the API base, allowed methods and agent using script attributes or the SDK configuration API, without a package manager or frontend build. Enable each provider according to deployment configuration and capability. Support explicit provider selection by the importing HTML and a choice in the panel when both are available. Bind the selected provider to a single active authentication attempt, including cleanup when switching. The native UI and SDK share low-level TypeScript protocol functions, timeouts, response validation and safe error mapping. The first-party Svelte UI uses the existing primitives and AuthStore; standalone renders an accessible panel without Svelte runtime requirements.

```text
Standalone HTML
  -> AI-Parrot versioned SDK -> BasicAuth + MFA -> navigator-auth
                           -> Device Flow + PKCE (Azure / ADFS / local login) -> navigator-auth OAuth2
                           -> authenticated HTTP / AgentTalk

AI-Parrot /login -> existing AuthStore + shared protocol clients
                 -> BasicAuth + MFA / Passkey / external providers
                 -> Device Flow and validated verification continuation
                     -> navigator-auth browser session + consent
```

Recover source modules, rather than maintaining a generated bundle as the source of truth. Use the existing pnpm/Vite build and wheel package-data mechanism, with a stable SDK asset route and precise public exclusion. Establish a reproducible downloadable bundle and example HTML, verify that it is included in the installed distribution, and keep the existing `TrocAuth` public surface as a compatibility alias if the SDK receives a new AI-Parrot name. For embedded documents, use the same local provider selection when no trusted parent grants a session. Preserve compatible Navigator parent handshake behavior only with a configured trusted origin, strict nonce/source validation and a host opt-in. Parent refusal is terminal for that authorization mode. An arbitrary or opaque parent must not receive a bearer; document sandbox permissions for interactive sign-in, and use the fixed HTTPS verification link for device approval. (F009) The API client must attach Bearer credentials only to configured, trusted resource origins, strip secrets from errors and logs, and preserve the SDK's current session and API calls. Do not retry an already-processed chat request solely because a refresh succeeds; specify safe retry behavior with tests. (F002–F008)

### What's new and why

| Capability | If omitted | Evidence |
| --- | --- | --- |
| AI-Parrot-owned versioned standalone SDK source, build and served artifact | HTML consumers depend on external releases and can lose C1 again. | F003–F005 |
| Independent C1 and C2 provider selection and lifecycle | Consumers cannot choose the requested flow, or switching creates concurrent authentication attempts. | F004–F006 |
| Native MFA and Device Flow integration and verification continuation | Existing login fails MFA challenges, and HTML cannot complete C2 through AI-Parrot's UI. | F002, F006, F007 |
| Deployment configuration/client registration and a reproducible example | A bundle can render but cannot authorize a real API call. | F006, F008 |
| Integration tests covering both providers and AgentTalk | Replacing a provider or breaking token authorization could pass isolated unit tests. | F004, F008 |

### What changes

- Existing SPA Login, AuthStore HTTP handling, provider rendering and routing/serving integration. (F002, F003, F007)
- Core dependency floor and lock when required, server configuration/documentation, and server UI package build. (F003, F006)
- Example consumer wiring, with a tested migration path for the existing `TrocAuth` methods and both preserved saved bundles. (F004)

### Non-goals

Extracting the dashboard-specific chat panel into a generic chat widget is a separate feature. The dashboard remains an integration consumer of the SDK and the existing AgentTalk API. Auth provider server internals, MCP-specific OAuth servers and unrelated OAuth connection flows remain outside the scope. Cross-repository modifications to Navigator are outside this AI-Parrot proposal.

### Reuse assessment and integration risks

| Behavior | Reuse decision | Verification required |
| --- | --- | --- |
| Basic password/MFA | Recover C1 typed client and tests, reuse native AuthStore envelope and UI primitives. | MFA error distinction, no credential leakage, password/passkey regression. |
| Device flow | Recover C2 provider/client and upstream OAuth2 endpoints, reuse PKCE and timer behavior. | Public client/scopes, one poll, slow_down, revocation, refresh rotation, code expiry. |
| Native approval | Adapt Navigator's fixed verification continuation to the existing SPA and navigator-auth session/consent process. | Real login cookies across configured hosts, session owner/nonce, no open redirects, approve/deny. |
| Serving | Extend existing server UI mount/build/package data. | Wheel artifact, public stable route and auth exclusions after startup. |
| Agent access | Reuse AgentTalk and existing auth middleware, with the original example API contract. | JWT audience/issuer/tenant, permission denials, SSE, cross-origin credential scoping. |

## 4. Confidence Map

| Claim | Confidence | Evidence |
| --- | --- | --- |
| The saved C1 bundle implements BasicAuth and MFA, and C2 source is recoverable. | high | F004, F005 |
| AI-Parrot already owns a login session store, admin UI mount and AgentTalk route. | high | F002, F003, F004 |
| The current navigator-auth dependency predates the C2 refresh/CORS capabilities. | high | F006 |
| A shared auth client layer and provider selection can serve both browser UIs. | medium | F002, F003, F004, F005, F007 |
| Current local HTML accepts device-flow Bearers at AgentTalk, as confirmed by the user. | high (user confirmation) | F010 |
| AgentTalk access after SDK migration requires CORS and authorization regression coverage. | medium | F006, F008, F010 |
| navigator-auth already implements Azure and ADFS device callback continuation. | high | F010 |

## 5. Open Questions

### Resolved

- [x] AI-Parrot owns this implementation and publication.
- [x] C1 BasicAuth must remain an available option; implement C2 in addition.
- [x] Implement the native login and standalone HTML integration together, with C1 delivered first.
- [x] Recover the old saved bundle and upstream typed source as reference.

- [x] U1 — Native `/login` supports initiation and approval continuation, as recommended in the preceding exchange and accepted under the user's affirmative reply.
- [x] U2 — One SDK with C1/C2 selection, importable in embedded HTML. User confirmation: “si, la idea es un unico SDK con los metodos y que un usuario pueda meter en un html embebido”.

- [x] U3 — C2 includes direct Microsoft ADFS and Azure choices through the existing federated Device Flow. The user confirms AgentTalk token acceptance from the current real local HTML.

### Unresolved

No remaining product choice for the proposal. Exact SDK URL/name, configuration schema, and browser-session implementation are design contracts for the spec.

## 6. Recommended Next Step

Proceed to `$sdd-spec standalone-html-auth-sdk` with U1–U3 recorded as resolved. The spec should define C1 and C2 provider contracts, publication path, configuration schema, first-party vs standalone session policies, and release/migration requirements.

Acceptance coverage to include:

- C1 credential success/failure, MFA TOTP/email/backup and resend, expiry and logout in standalone and native UI.
- C2 initiate, approve/deny, browser session sign-in, expiry, slow_down, transient errors, cancellation, refresh/revocation, repeated attempts and method switching, with C1 available after C2 is enabled.
- Microsoft ADFS and Azure each complete the provider-specific browser callback, resume the same device pairing, present code comparison/consent, and deliver an access token to the original HTML through polling. Disabled providers are not offered. Exercise success, cancellation, provider failure, wrong/expired/replayed state and denial.
- Preserve the user-confirmed working AgentTalk access from the existing local HTML as a baseline. Regression-test the migrated SDK with C1 and C2 (including each federated provider), existing authorization policies, denied agent access and streamed responses. The user confirmation establishes the current behavior, while new SDK/provider-specific tests verify the delivered feature.
- A single script tag works in hosted HTML and HTML embedded in an iframe with no trusted parent; explicit C1/C2 configuration and the combined selector are exercised. If the trusted parent compatibility path is enabled, verify host opt-in, origin/source/nonce validation, denial and no bearer transfer to arbitrary frames.
- Same-origin HTTPS and configured cross-origin HTTPS; file:// with actual browser Web Crypto, OPTIONS and error visibility, credential-free explicit CORS, and a hosted alternative where opaque origins are disabled.
- Existing native /login, /admin, passkey and formdesigner interop; SDK asset shipped in wheel, compatibility with existing HTML consuming ready/http/agent, no unbounded retry or token leakage.
- Device consent and session binding tested against navigator-auth; use a test client and isolated database/Redis with managed migrations.

## 7. Research Audit

See the persisted source, research plan, ten evidence records, synthesis and state in [FEAT-1067](../state/FEAT-1067/). Research compared AI-Parrot HEAD `57d40a543f`, Navigator Svelte HEAD `22ae438dc` and navigator-auth HEAD `129f40d`. Static inspection by the proposal author; the user independently confirmed the current HTML works with AgentTalk tokens (F010). No dependency changes, installation, DB migration or new end-to-end test have been performed. The user-saved HTML and JavaScript files are local untracked inputs, and their provenance is recorded in F004/F005. The migration proposal intentionally leaves the existing upstream specs as historical evidence.

## 8. Provenance

Derived from the user's direct request and verified repository source. Navigator historical artifacts and code are external research inputs; no Navigator repository edits are involved. The feature identity in this proposal is provisional until the formal SDD spec reservation.
