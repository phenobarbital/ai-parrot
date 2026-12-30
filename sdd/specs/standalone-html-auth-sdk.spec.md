---
type: feature
base_branch: dev
projects: [admin-ui, ai-parrot-server, docs, ai-parrot]
tags: [authentication, navigator-auth, standalone-html, basicauth, device-flow, federated-sso]
docs:
  policy: required
  pages: [wiki/server/standalone-html-auth-sdk.md, wiki/server/admin-ui.md]
e2e:
  policy: required
  scenario_ids: [auth-sdk-local-and-embedded, auth-sdk-native-login]
---

# Feature Specification: Standalone HTML authentication SDK and federated device login

**Feature ID**: FEAT-1069
**Date**: 2026-12-21
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: next compatible ai-parrot-server release (current 3.1.0)

**Exploration**: [accepted proposal](../proposals/standalone-html-auth-sdk.proposal.md), [research evidence](../state/FEAT-1067/). FEAT-1067 was the provisional research ID; the SDD reservation allocated FEAT-1069. FEAT-1068 is the companion AgentTalk widget feature, whose reference to FEAT-1067 means this accepted proposal.

## 1. Motivation & Business Requirements

### Problem Statement

AI-Parrot has its own native `/login` and `/admin` UI and a working authenticated AgentTalk API. HTML report authors need one portable script with C1 (BasicAuth and MFA) and C2 (OAuth2 Device Authorization, including Microsoft ADFS and Azure). Navigator Svelte replaced C1 with C2 in FEAT-1137; the user explicitly requires both in AI-Parrot. The saved basic and device bundles and the typed source/tests in Navigator provide the implementation baseline. The user confirms AgentTalk accepts device-flow bearers from the current real local HTML. Use this as a behavioral baseline and rerun regression coverage against the migrated SDK.

### Goals

- G1. Ship a single versioned browser SDK usable with a script tag in standalone and embedded HTML. Offer BasicAuth, Device Flow, ADFS and Azure when configured; allow an author to restrict allowed methods, and switch between enabled methods safely.
- G2. Preserve C1 username/password, TOTP/email/backup MFA, resend, cancellation, reauthentication and logout. Share the protocol with the native Svelte login and preserve passkey, ordinary external providers and the existing BasicAuth session envelope.
- G3. Implement C2 with navigator-auth's public-client PKCE device authorization, explicit consent, bounded polling, renewal and revocation. ADFS/Azure use its existing federated callback and the same original pairing; the HTML receives the navigator-auth access token through polling.
- G4. Integrate initiation and verification continuation into AI-Parrot `/login`; verify native browser session/consent, and keep server-side authorization authoritative for the resulting tokens. Preserve current `/admin`, formdesigner and AgentTalk behavior for existing native sessions.
- G5. Preserve the `TrocAuth.ready/refresh/http/agent/query/configure/signOut` integration surface for the example and compatible parent mode; supply an explicit trusted parent contract, origin-limited bearer injection, sanitized errors and lifecycle cleanup. Provide an access-token/request integration for FEAT-1068 without depending on its chat widget.
- G6. Publish the SDK with the server wheel and a reproducible HTML reference, independent of the admin UI switch. Document deployment, supported browser contexts, navigator-auth upgrade, client registration, migration, scopes, CORS and SSO callbacks. Exercise native and standalone sign-in with actual protocol contracts.

### Non-Goals (explicitly out of scope)

- The reusable AgentTalk chat widget and presentation-specific report UI belong to FEAT-1068; consume AgentTalk's existing API.
- New OAuth authorization server, token relay, Microsoft-specific browser SDK, bespoke Microsoft callback, or changes to navigator-auth internals. Use installed upstream capabilities and configuration.
- Changes to ordinary external login integrations, passkey enrollment, AgentTalk agent permissions, MCP OAuth, or automatic credential handoff to arbitrary embedding hosts.
- Deferred: persistent standalone authentication state across browser reloads — requires a separate privacy and lifecycle decision.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:8a5f66e48b579abfb583ee8d370acfc8a047823f6b960e8b434cca8f93318ba7 evaluation_digest=sha256:0f3b023e5b0e20f14b3d48a13dbc6d089f24c98bc60b44e61e8591f91707cebb rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One classic IIFE bundle at /sdk/auth/v1/parrot-auth.js exposes window.ParrotAuth and the compatible window.TrocAuth alias to the same instance. A standalone or embedded HTML author loads it with a script tag, no NPM or host framework required. Svelte and the SDK import the same framework-independent TypeScript C1 and C2 clients. Recover the typed source and tests from Navigator Git, adapting configuration and lifecycle to one selected provider per attempt. Render the standalone panel within Shadow DOM with keyboard navigation, focus restoration, accessible labels and status. Native login uses existing shadcn components and AuthStore.

```html
<script src="https://agents.example.com/sdk/auth/v1/parrot-auth.js"
        data-api-base="https://agents.example.com"
        data-auth-base="https://agents.example.com"
        data-login-base="https://agents.example.com"
        data-agent="analyst"
        data-methods="basic,device,azure,adfs"></script>
<script>
  ParrotAuth.ready().then(({ agent }) => { /* host can call AgentTalk */ });
</script>
```

Default API/auth/login origin is the HTTP(S) script URL's origin; an offline copy requires explicit API base. Explicit configuration before first authentication wins over script attributes, then public deployment configuration. Recognize existing data-api-base, data-agent-api-base, data-agent, data-login-base, plus data-auth-base, data-methods, data-method, data-device-client-id, data-device-scope, data-parent-origin. The agent API defaults to API base. Normalize and validate absolute HTTPS bases (HTTP loopback development only); reject personal credentials in URLs, query/fragment in bases and unexpected redirects in auth transport. API/resource origin allow-list is independent from login and identity origins. No TROC-specific defaults.

```mermaid
flowchart LR
  H[Standalone or embedded HTML] --> SDK[ParrotAuth SDK]
  SPA[AI-Parrot login] --> C1[Shared BasicAuth/MFA client]
  SPA --> C2[Shared device client/controller]
  SDK --> C1
  SDK --> C2
  C1 --> NAV[navigator-auth]
  C2 -->|PKCE and token polling| NAV
  C2 -->|HTTPS verification tab| V[Native login / upstream consent]
  V --> IDP[Azure / ADFS / local login]
  IDP --> NAV
  SDK -->|Bearer| AT[AgentTalk]
  SPA --> AS[AuthStore]
  AS --> AT
```

**Deployment and discovery.** Register exact GET/HEAD /sdk/auth/v1/config.json on AI-Parrot. Return only effective non-secret methods and device profiles, querying configured AuthHandler backend map and named OAuth routes at request time (default app key auth). Intersect actual enabled upstream Azure/ADFS service names with OAUTH_UPSTREAM_IDP_BACKENDS. C2 disabled if route, client ID, scope or secure base absent. Remote navigator-auth without this public endpoint can be configured explicitly by a trusted page author or deployment; effective methods are restricted to configured allowed methods and actual server capability, server errors fail closed. BasicAuth-only explicit configuration works without OAuth2 config; existing native BasicAuth fallback remains on discovery failure. Do not make protected /api/v1/auth/methods public. Fetch public config without cookies or bearer.

| Setting | Meaning / default |
|---|---|
| PARROT_AUTH_DEVICE_CLIENT_ID | dedicated public HTML client; empty disables standalone C2 |
| PARROT_AUTH_DEVICE_SCOPE | explicit space-separated least-privilege scope; default read; exclude offline_access |
| PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID | dedicated public native client; empty disables native C2 initiation |
| PARROT_AUTH_NATIVE_DEVICE_SCOPE | explicit configured scopes; default read profile; grants remain subject to server policy |
| PARROT_AUTH_LOGIN_BASE | trusted HTTPS UI origin for verification; defaults to same-origin deployment |
| OAUTH_UPSTREAM_IDP_BACKENDS | existing navigator-auth enabled Azure/ADFS names |
| OAUTH_DEVICE_REFRESH_CLIENT_ID | existing single-public-client refresh opt-in; other clients re-pair on expiry |
| OAUTH_DEVICE_VERIFICATION_URI | fixed HTTPS AI-Parrot /login or upstream default /oauth2/device |

Deployment registers public clients via navigator-auth existing mechanisms with allowed scope/grant types, PKCE S256, optional refresh, PostgreSQL/Redis and managed migrations. The first-party client is separately configured; its device token grants only API access allowed by server policy. A public client ID identifies configuration and does not authenticate a local document.

### C1 BasicAuth/MFA

- POST /api/v1/login with X-Auth-Method: BasicAuth and JSON {username,password}. Standalone credentials omit; native credentials include for same-origin session cookie and explicitly configured trusted cross-origin cookie deployments. Reject redirects. A 200 must contain a nonempty token; store native session envelope only after final success.
- A 401 mfa_required produces typed challenge with nonempty challenge, validated known providers, preferred method and deadline. Present TOTP, email and backup only when offered. POST /auth/mfa/verify with {challenge,provider,code}; POST /auth/mfa/challenge with {challenge} resends email without extending original deadline. Preserve upstream error/status distinctions. Unauthenticated auth calls bypass authenticated Axios interceptors. Password/OTP ephemeral; clear on transitions, expiry, reset or cancellation.
- C1 logout calls GET /api/v1/logout with established bearer where supported and clears local state even if the request fails. Standalone token expiry or 401 prompts explicit reauthentication. Preserve native BasicAuth and passkey storage keys and session behavior.

### C2 OAuth2 Device Authorization and federated SSO

1. Generate 32 random bytes with Web Crypto, base64url PKCE verifier and SHA-256 S256 challenge. POST /oauth2/device_authorization form with configured public client_id, scope, code_challenge and method. Credentials omit, redirect error, bounded timeout. Validate device_code, user_code, expiry, interval and verification URI.
2. Show comparison code and user-activated link to a fixed trusted HTTPS verification tab with noopener noreferrer. Generic Device Flow uses validated verification_uri_complete or known /oauth2/device?user_code=... fallback. With AI-Parrot verification entry configured use /login?user_code=... and optional provider=azure|adfs. Only public code and validated provider enum travel in URL. Keep original HTML open.
3. Display independent Microsoft Azure and ADFS options when configured. For a selected provider, native verification entry presents code and link to fixed auth origin /oauth2/login?provider=azure|adfs&device_user_code=...; use this trusted upstream entry directly if only navigator-auth is deployed. FEAT-117 parks a browser-bound resume handle, sends browser to provider, validates callback and resumes /oauth2/device. Explicit review/consent remains with navigator-auth. Generic C2 may use local password/MFA or supported SSO. Preserve ordinary passkey login; device approval through passkey is limited to upstream-supported browser sessions.
4. Poll independently POST /oauth2/token form grant_type=urn:ietf:params:oauth:grant-type:device_code, client_id, device_code, code_verifier. Respect server interval plus small scheduling margin, add 5 s on slow_down, bounded exponential backoff on timeout/transient 429/5xx/network, deadline from issuance request start and expires_in. One outstanding poll. authorization_pending continues; access_denied, expiry, invalid client/scope/grant stop with recovery. Validate Bearer, nonempty access token and positive lifetime. Abort and generation-fence operations on cancel, logout, method switch and component destruction.
5. Where refresh token returned, renew before expiry in single flight using same client ID. Replace credentials atomically; retain previous refresh only if successful response omits replacement. Invalid grant clears credentials and prompts for pairing. Transient errors may retry within expiry with bounded backoff. Revoke refresh then access via /oauth2/revoke on sign-out, clear locally on failure. No tokens, verifiers or device_code in URLs, logs or persistent standalone storage. Internal timer milliseconds, public legacy expires_at Unix seconds. No application-specific token relay.

**Native verification and initiation.** Login.svelte interprets a single valid user_code and optional enabled enum provider as verification context; reject duplicates/invalid values and arbitrary destinations. Use native BasicAuth/MFA browser session cookies on configured auth host. After successful local login navigate to fixed upstream /oauth2/device?user_code=...; if upstream session is missing, its own login/consent flow handles recovery. No cookie reconstruction from JWT. ADFS/Azure follow step 3. Preserve regular native next path separately. The approval tab never starts another pairing or sends tokens to its opener.

Normal native /login offers C2 initiation when its dedicated client is configured. Original login page runs device controller and opens separate verification tab. On token grant, call existing GET /oauth2/userinfo with Bearer, validate sub, use verified profile/AMR for display. Normalize to AuthStore existing envelope with explicit device session marker and expiry. Native access token may use existing ai_parrot_token and ai_parrot_session keys for UI/formdesigner interoperability, only after validated userinfo; refresh token and pairing state stay in memory. Keep renewal controller in AuthStore across navigation. On reload a still-valid native device access token can be used until expiry; without in-memory refresh token, re-pair. Cancel old controller on logout, auth failure, session replacement or ordinary login; revoke available tokens on native device logout. Native access token must satisfy existing API policies; preserve existing native BasicAuth/passkey sessions. Proactively refresh before request/expiry, no automatic unsafe POST replay.

**Embedded parent and HTTP.** Recover Navigator v1 handshake constants, boot nonce and denial semantics for explicitly opted-in trusted parent. Require configured exact HTTPS origin, exact window source, protocol version and nonce, validate grants, constrain returned API bases to caller/deployment's explicit origin allow-list; exact targetOrigin. Boot handshake denial/timeout terminal for that path. An ordinary frame without opt-in uses local C1/C2; no probing or credentials to opaque or untrusted parent. Refresh trusted parent via new handshake. Retain query-not-found notification for compatible trusted parent only, containing only slug. Do not publish a second mutable bearer global; use ready/refresh. Existing HTML using alias needs no rewrite. Keep safe API response/error contract, scope bearer only to explicitly configured resource origins, strip secrets from diagnostics including Axios config/headers. Replay safe GET/HEAD at most once after successful refresh; never automatically replay POST/PATCH/DELETE or streams. Policy denial/403 does not trigger reauth.

### Integration Points

| Existing component | Integration type | Contract |
|---|---|---|
| Login.svelte, AuthStore, ProviderButtons.svelte | extend | C1/MFA and native C2, normal passkey/external methods |
| api/http.ts | extend | native proactive refresh and device expiry; existing policy handling |
| setup_admin_ui, BotManager.setup | reuse helpers, add independent mount | exact public SDK/config routes with startup exclusions even when SPA disabled |
| navigator-auth BasicAuth, MfaHandler, Oauth2Provider, Azure/ADFS | use | existing HTTP routes, sessions, provider callbacks and consent |
| FEAT-1068 AgentTalk SDK | consumer | getAccessToken: () => ParrotAuth.getAccessToken(), or injected request; no circular runtime dependency |
| AgentTalk and compatible QuerySource API | use | existing contracts scoped to configured origin; no additional query server |

### Data Models and New Public Interfaces

```ts
type AuthMethod = "basic" | "device" | "azure" | "adfs";
interface DeviceProfile { clientId: string; scope: string; }
interface PublicAuthConfig {
  methods: AuthMethod[];
  loginBase: string | null;
  standaloneDevice: DeviceProfile | null;
  nativeDevice: DeviceProfile | null;
}
interface AuthOptions {
  apiBase?: string; authBase?: string; loginBase?: string;
  agentApiBase?: string; agent?: string;
  methods?: AuthMethod[]; method?: AuthMethod;
  deviceClientId?: string; deviceScope?: string; parentOrigin?: string;
}
interface AuthCredentials {
  token: string; token_type: "Bearer"; expires_at: number | null;
  api_base: string; agent: { name: string | null; api_base: string };
  source: "parent" | "standalone";
}
interface AgentOptions { agent?: string; session_id?: string; output_mode?: string; }
interface ParrotAuthApi {
  readonly version: string;
  ready(): Promise<AuthCredentials>;
  refresh(): Promise<AuthCredentials>;
  getAccessToken(): Promise<string>;
  readonly http: AxiosInstance;
  query(slug: string, params?: Record<string, unknown>): Promise<unknown>;
  agent(message: string, context?: unknown, options?: AgentOptions): Promise<unknown>;
  configure(options: AuthOptions): void;
  selectMethod(method: AuthMethod): Promise<void>;
  signOut(): Promise<void>;
  readonly TrocAuthError: typeof TrocAuthError;
  readonly ApiError: typeof ApiError;
}
```

configure throws typed provider_locked after session/attempt starts; selectMethod validates against effective methods, cancels and clears an active attempt, signs out any existing selected-provider session best-effort, and starts a fresh one. ready/refresh single-flight. When multiple methods are offered and no method specified, present chooser. http Axios-compatible including fetch stream adapter. Agent calls POST /api/v1/agents/chat/{agent_id} with query/context/session_id/output_mode. Query calls legacy GET /api/v2/services/queries/{slug} on configured API. Validate path segments; preserve response/status and sanitized errors. The alias uses the same object; existing major version signature and compatibility fields remain intact. Error codes preserve upstream codes for parent denials, invalid configuration, unauthorized and safe transport failures.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Shared config and C1 clients | R7 | AuthStore verified: packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:70; upstream C1 typed code at da4afef6a; fetch. Does NOT Exist auth SDK password client (query: rg loginWithPassword packages/ai-parrot-server/ui/src) | G1,G2,G5; AC1,AC2 | Port client/config/MFA | ~360 |
| M2: C1 standalone SDK | R7 | Source FEAT-1129/1130/1135 core HTTP/panel; browser DOM, Axios. Does NOT Exist ParrotAuth (query: rg ParrotAuth packages/ai-parrot-server/ui/src) | G1,G2,G5; AC1,AC3,AC4 | Adapt portable entry, core, HTTP, panel | ~850 |
| M3: Native C1 and MFA | R7 | Login and AuthStore verified: packages/ai-parrot-server/ui/src/pages/Login.svelte:69, packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84. Does NOT Exist native MFA verify client (query: rg /auth/mfa/verify packages/ai-parrot-server/ui/src) | G2,G4; AC2,AC5 | shared client integration, Svelte MFA challenge UI | ~220 |
| M4: SDK build, public defaults, deployment | R7 | Vite build, dist/* wheel data, startup helper verified: packages/ai-parrot-server/src/parrot/server/ui/serving.py:98. Does NOT Exist setup_auth_sdk (query: rg setup_auth_sdk packages/ai-parrot-server/src) | G1,G6; AC6,AC7 | IIFE build, config route, precise asset mount, dependency floor | ~180 |
| M5: Shared C2 device client and SDK integration | R7 | FEAT-1137 device-client/provider tests from Navigator; navigator-auth endpoints verified in §6. Does NOT Exist createDeviceProvider (query: rg createDeviceProvider packages/ai-parrot-server/ui/src) | G1,G3,G5; AC8,AC9,AC10 | Port device client/controller, shared provider selection, UI states and federated links | ~540 |
| M6: Native C2 initiation and verification | R7 | Native AuthStore, Login, existing routes and navigator-auth device consent/userinfo. Does NOT Exist native device initiation (query: rg oauth2/device_authorization packages/ai-parrot-server/ui/src) | G3,G4; AC5,AC8,AC9,AC11 | Native continuation, device session lifecycle and preflight refresh | ~300 |
| M7: Reference HTML and regression evidence | R7 | User-saved example and AgentTalk route verified: packages/ai-parrot-server/src/parrot/manager/manager.py:2905; browser fixtures. Does NOT Exist standalone_auth.html (query: rg --files examples -g standalone_auth.html) | G1,G5,G6; AC3,AC7,AC12 | Copyable reference page, deterministic browser integration | ~100 |
| M8: Documentation | R7 | Existing guide wiki/server/admin-ui.md:43; upstream federated device guide. Does NOT Exist SDK guide (query: rg --files wiki/server -g standalone-html-auth-sdk.md) | G6; AC7,AC13 | New guide and existing guide updates | ~120 |

Totals: 8 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 8 · deferred 1 · est. new LOC 2670

Estimates include recovered/adapted source. Prefer upstream source and tests; no additional frontend auth library.

#### Delegation-eligible modules

| Module | Eligible? | Exact contracts | Why not |
|---|---|---|---|
| M1 | yes | Typed outcomes, config schema and HTTP contracts | — |
| M2 | yes | Alias, panel controls, request origin and lifecycle | — |
| M3 | yes | Existing AuthStore envelope, MFA state machine and Svelte runes | — |
| M4 | yes | Exact routes, settings, Vite output and startup mount | — |
| M5 | yes | Recovered protocol client, pairing/refresh lifecycle and federated links | — |
| M6 | no | Native continuation, cookies and device session handling | Verify real upstream session and scope behavior |
| M7 | yes | Copyable example, test scenarios and fixtures | — |
| M8 | yes | Documentation list and configuration/usage contract | — |

Module Path lists are repository-relative and include their test files. New TypeScript contracts use signatures and docstrings only.

### Module 1: Shared config and C1 clients

- **Path**: `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.test.ts`.
- **Depends on**: browser fetch, Navigator C1 da4afef6a:src/lib/troc-auth/standalone/login-client.ts and tests. Recover via Git from Trocdigital/navigator-svelte or its local checkout; no runtime repository access.
- **Interface Skeleton**:
```ts
type LoginOutcome =
  | { kind: "session"; envelope: Record<string, unknown>; token: string; expiresAt: number | null }
  | { kind: "mfa"; challenge: MfaChallenge }
  | { kind: "refused"; reason: string };
interface MfaChallenge { challenge: string; providers: string[]; preferred: string | null; expiresAt: number; }
interface ResolvedAuthConfig { apiBase: string; authBase: string; loginBase: string; agentApiBase: string; agent: string | null; methods: AuthMethod[]; method: AuthMethod | null; standaloneDevice: DeviceProfile | null; nativeDevice: DeviceProfile | null; parentOrigin: string | null; }
interface LoginTransport { base: string; credentials: "omit" | "include"; fetchImpl?: typeof fetch; signal?: AbortSignal; }
/** Validated config. Reject insecure/untrusted origins or unknown methods. */
declare function resolveAuthConfig(options: AuthOptions, defaults?: PublicAuthConfig): ResolvedAuthConfig;
/** Public config fetch, safe optional discovery; no cookies or bearer. */
declare function fetchPublicAuthConfig(apiBase: string, signal?: AbortSignal): Promise<PublicAuthConfig | null>;
/** JSON BasicAuth, classify MFA separately; never log credentials or raw response. */
declare function loginWithPassword(transport: LoginTransport, username: string, password: string): Promise<LoginOutcome>;
/** Verify only an offered provider on a live challenge; validate the final envelope. */
declare function verifyMfa(transport: LoginTransport, challenge: MfaChallenge, provider: string, code: string): Promise<LoginOutcome>;
/** Request email resend; never extend original challenge expiry. */
declare function resendMfaCode(transport: LoginTransport, challenge: MfaChallenge): Promise<LoginOutcome>;
/** Established BasicAuth logout; best effort, no raw secret errors. */
declare function logoutPassword(transport: LoginTransport, token: string): Promise<boolean>;
```
ResolvedAuthConfig contains normalized auth/api/agent/login bases, effective methods, selected method, optional device/native profiles and parent origin. Return safe refusal reasons covering invalid credentials, network/timeout, invalid/expired challenge, no factor, disabled/strong factor required, rate limit, unavailable and unknown. C1 is the initial enabled standalone provider.

### Module 2: C1 standalone SDK

- **Path**: `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/protocol.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/errors.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/http.test.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts`.
- **Depends on**: M1, original FEAT-1129/1130 and FEAT-1135 HTTP core. Port required utilities; single shared standalone/parent HTTP interceptor. Public interface as §2.
- **Interface Skeleton**:
```ts
interface AuthCore {
  ready(): Promise<AuthCredentials>;
  refresh(): Promise<AuthCredentials>;
  selectMethod(method: AuthMethod): Promise<void>;
  signOut(): Promise<void>;
  current(): AuthCredentials | null;
  allowedOrigins(): readonly string[];
}
type AuthPanelAction =
  | { kind: "select"; method: AuthMethod }
  | { kind: "password"; username: string; password: string }
  | { kind: "verify"; provider: string; code: string }
  | { kind: "resend" | "cancel" | "signOut" | "newCode" };
type AuthPanelState =
  | { kind: "choose"; methods: AuthMethod[] }
  | { kind: "password"; message?: string }
  | { kind: "mfa"; challenge: MfaChallenge; message?: string }
  | { kind: "pair"; userCode: string; verificationUrl: string; expiresAt: number; message?: string }
  | { kind: "signedIn" | "waiting" | "error"; message?: string };
interface AuthPanel { render(state: AuthPanelState): void; destroy(): void; }
interface ProviderContext {
  method: AuthMethod; signal: AbortSignal;
  render(state: AuthPanelState): void;
  publish(token: string, expiresAt: number | null): void;
}
interface AuthProvider {
  start(context: ProviderContext): Promise<void>;
  handle(action: AuthPanelAction): Promise<void>;
  reauthenticate(context: ProviderContext): Promise<void>;
  cancel(): void;
  signOut(): Promise<void>;
}
/** Register one global API and its compatibility alias; repeated installs reuse the first valid instance. */
declare function installParrotAuth(root: Window, script: HTMLScriptElement | null): ParrotAuthApi;
/** One selectable provider and generation; cancellation settles waiters and clears transient secrets. */
declare function createAuthCore(config: ResolvedAuthConfig): AuthCore;
/** Bearer to allowed origin only, sanitize failures and respect safe request replay. */
declare function createAuthHttp(core: AuthCore): AxiosInstance;
/** Accessible Shadow DOM panel; owns listeners, focus and method selection, cleans up on destroy. */
declare function mountAuthPanel(document: Document, onAction: (action: AuthPanelAction) => void): AuthPanel;
/** C1 attempt controller; validate challenge before publishing credentials, cancel stale attempts. */
declare function createPasswordProvider(transport: LoginTransport): AuthProvider;
```
Internal AuthProvider contract start, reauthenticate, cancel and signOut; C1 and C2 implement it. Core handles pending/active/signed-in/reset and trusted parent handshake. Panel action types cover method selection, password submit, MFA verify/resend, cancel, sign-out; M5 adds pairing states. Core exposes ready/refresh and current grant to HTTP. Public error classes carry safe code/status/message fields and sanitized raw metadata. Native app imports shared clients, not the DOM panel. Escape user/server strings; use style isolation.

### Module 3: Native C1 and MFA

- **Path**: `packages/ai-parrot-server/ui/src/pages/Login.svelte`, `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`, `packages/ai-parrot-server/ui/src/lib/components/auth/MfaStep.svelte`, `packages/ai-parrot-server/ui/src/pages/Login.test.ts`, `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts`.
- **Depends on**: M1. Existing Login handleSubmit and AuthStore _storeLoginEnvelope anchors in §6.
- **Interface Skeleton**:
```ts
type NativeLoginResult = { success: true } | { success: false; error?: string; mfa?: MfaChallenge };
/** Complete BasicAuth or expose MFA as a typed outcome. Preserve existing success/error callers. */
declare function login(username: string, password: string): Promise<NativeLoginResult>;
/** Complete MFA and persist the existing session envelope, or expose retryable failure. */
declare function completeMfa(challenge: MfaChallenge, provider: string, code: string): Promise<NativeLoginResult>;
/** Resend using shared transport; never reset deadline. */
declare function resendMfa(challenge: MfaChallenge): Promise<NativeLoginResult>;
interface MfaStepProps {
  challenge: MfaChallenge; busy: boolean; error: string;
  onVerify: (provider: string, code: string) => void;
  onResend: () => void; onCancel: () => void;
}
```
Login switches forms for MFA, preserves validated nextTarget and normal external provider/passkey behavior. Clear challenge on cancel, expiry, new login or navigation. Existing shadcn Input/Button/Label and Svelte 5 runes. Native shared auth client uses same-origin cookies where authorized. Never let challenge trigger global 401 interceptor.

### Module 4: SDK build, public defaults and deployment

- **Path**: `packages/ai-parrot-server/ui/vite.auth.config.ts`, `packages/ai-parrot-server/ui/package.json`, `packages/ai-parrot-server/src/parrot/server/ui/serving.py`, `packages/ai-parrot-server/src/parrot/manager/manager.py`, `packages/ai-parrot/pyproject.toml`, `uv.lock`, `packages/ai-parrot-server/tests/test_auth_sdk_serving.py`, `packages/ai-parrot-server/tests/test_wheel_layout.py`.
- **Depends on**: M1/M2, existing server UI startup and release assets. Build IIFE into existing dist/parrot-auth.js after SPA, preserve sibling dist/agenttalk.js and hashed assets (emptyOutDir false). Existing dist/* wheel glob covers artifact.
- **Interface Skeleton**:
```python
# serving.py, verified _dist_dir:51, _register_auth_exclusions_on_startup:98
def setup_auth_sdk(app: web.Application) -> bool:
    """Register exact GET/HEAD SDK and public-config routes if packaged; no catch-all."""

async def _auth_sdk_config(request: web.Request) -> web.Response:
    """Publish allow-listed non-secret method/client config, check configured backends/routes."""
```
Import setup_auth_sdk from ..server.ui.serving in BotManager and register beside setup_admin_ui independently of its early admin/SPA return. Fixed FileResponse path, JS MIME, nosniff, no-cache/revalidation, exact per-app startup exclusion. Config JSON no-store, only fields in §2. No resource route or arbitrary SDK directory exclusion. Raise existing navigator-auth floor to >=0.29.6 (required capabilities verified in upstream FEAT-1137), resolve compatible patched release including FEAT-117, CORS/refresh and device consent fixes, regenerate uv.lock with uv and test resolved version. Verify release availability; local upstream 0.29.8 source is reference. No package install/DB changes at spec stage. Document existing migrations, registered public client configuration; no automatic broad grant or production DB mutation at startup.

### Module 5: Shared C2 device client and SDK integration

- **Path**: `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.test.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.test.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts`, `packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts`.
- **Depends on**: M1/M2/M4. Recover Navigator 22ae438dc:src/lib/troc-auth/standalone/{device-client,index,panel}.ts and tests including HOTFIX-PR2660 resilience.
- **Interface Skeleton**:
```ts
interface DevicePairing {
  deviceCode: string; userCode: string; verificationUriComplete: string | null;
  expiresAt: number; intervalMs: number;
}
interface DeviceTokens { accessToken: string; refreshToken: string | null; expiresAt: number; }
type DevicePoll =
  | { kind: "tokens"; tokens: DeviceTokens }
  | { kind: "pending" | "slow_down" | "denied" | "expired" }
  | { kind: "failed"; reason: "network" | "config" | "unexpected" };
/** Web Crypto generated verifier and S256 challenge; fail closed if unavailable. */
declare function createPkce(): Promise<{ verifier: string; challenge: string }>;
/** Pair with configured public client; validate response, reject unexpected redirects. */
declare function requestDeviceCode(config: ResolvedAuthConfig, profile: DeviceProfile, challenge: string, signal: AbortSignal): Promise<DevicePairing>;
/** Single exchange with private code/verifier; distinguish protocol and transient failures. */
declare function pollDeviceToken(config: ResolvedAuthConfig, profile: DeviceProfile, pairing: DevicePairing, verifier: string, signal: AbortSignal): Promise<DevicePoll>;
/** Rotate refresh safely in single-flight controller; reject invalid_grant. */
declare function refreshDeviceToken(config: ResolvedAuthConfig, profile: DeviceProfile, refreshToken: string, signal: AbortSignal): Promise<DeviceTokens>;
/** Revoke authorized credentials with bounded deadline. */
declare function revokeDeviceToken(config: ResolvedAuthConfig, profile: DeviceProfile, token: string, hint: "refresh_token" | "access_token"): Promise<boolean>;
/** Fixed trusted verification URL containing validated public code and optional enabled IdP. */
declare function deviceVerificationUrl(config: ResolvedAuthConfig, pairing: DevicePairing, method: "device" | "azure" | "adfs"): string;
interface DeviceController {
  start(method: "device" | "azure" | "adfs", onPairing: (pairing: DevicePairing, url: string) => void, signal: AbortSignal): Promise<DeviceTokens>;
  refresh(): Promise<DeviceTokens>;
  current(): DeviceTokens | null;
  cancel(): void;
  signOut(): Promise<void>;
}
/** Shared pairing, polling and renewal; cancellation fences all callbacks. */
declare function createDeviceController(config: ResolvedAuthConfig, profile: DeviceProfile): DeviceController;
/** Adapter to existing standalone provider interface, use the same controller. */
declare function createDeviceProvider(config: ResolvedAuthConfig, profile: DeviceProfile): AuthProvider;
```
Add three C2 choices to existing C1 panel, one provider instance with method selection. Code and verification link readable, expiry/status and new code/cancel available. Device client has configurable client ID/scope instead of TROC constants. Keep C1 registration, cancellation and logout. Server binding and explicit consent are upstream responsibility, SDK does not implement callbacks or relay.

### Module 6: Native C2 initiation and verification

- **Path**: `packages/ai-parrot-server/ui/src/pages/Login.svelte`, `packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts`, `packages/ai-parrot-server/ui/src/lib/api/http.ts`, `packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte`, `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte`, `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts`, `packages/ai-parrot-server/ui/src/pages/Login.test.ts`, `packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts`, `packages/ai-parrot-server/ui/src/lib/api/http.test.ts`.
- **Depends on**: M3/M4/M5. Existing login path handles both modes. Keep ordinary external provider links and passkey in normal login; give distinct device sign-in choices and avoid duplicated device buttons in approval context.
- **Interface Skeleton**:
```ts
interface DeviceApproval { userCode: string; provider: "azure" | "adfs" | null; }
/** Parse single public code/provider; reject duplicate or arbitrary target, preserve regular nextTarget separately. */
declare function parseDeviceApproval(search: string, methods: AuthMethod[]): DeviceApproval | null;
/** Fixed auth-origin continuation; upstream cookie/session/consent remain authoritative. */
declare function approvalUrl(config: ResolvedAuthConfig, approval: DeviceApproval): URL;
/** Validate bearer via userinfo and persist only native access token and verified envelope. */
declare function adoptDeviceSession(tokens: DeviceTokens, controller: DeviceController, config: ResolvedAuthConfig, profile: DeviceProfile): Promise<NativeLoginResult>;
/** Return current native token, renew live device profile before expiry; failure clears device session. */
declare function ensureAccessToken(): Promise<string | null>;
/** Cancel and revoke device session if present; never dispatch native logout with stale bearer. */
declare function logout(): Promise<void>;
interface DeviceSignInProps {
  config: ResolvedAuthConfig; profile: DeviceProfile;
  onSuccess: (tokens: DeviceTokens, controller: DeviceController) => Promise<void>; onCancel: () => void;
}
```
First-party controller handed to AuthStore on success, continues renewal across route changes; ordinary login cancels it. Existing authenticated Axios interceptor awaits native access token prior to request. Non-policy 401 clears state, policy errors remain visible, no unsafe replay. Device marker in session envelope carries expiry milliseconds, profile ID and verified subject; no refresh token. Persist enough device origin/client metadata to revoke access token after reload only if matches current trusted configuration. On reload expire/re-pair; logout clears keys/memory and revokes available credentials. Existing parser/guard and localStorage consumers stay compatible. In approval tab present code, validate optional method and link directly to trusted upstream verification/login; BasicAuth/MFA success within tab uses native browser cookie with upstream login fallback if unavailable. Only navigator-auth authenticates and approves.

### Module 7: Reference HTML and regression evidence

- **Path**: `examples/standalone_auth.html`, `packages/ai-parrot-server/tests/e2e/test_auth_sdk.py`.
- **Depends on**: M2–M6.
- **Interface Skeleton**: host usage as shown in §2, plus await ParrotAuth.agent(question, context, {session_id}) and buttons to sign out or select method. Simple safe DOM text output. Configurable endpoint, client/scope and agent, default public server config, token-free status. Demonstrate downloaded and embedded use. Preserve existing user-saved dashboard/bundles as inputs.
- Deterministic browser fixture hosts contract-level fake authorization server with browser login/consent and simulated Azure/ADFS callbacks, real built SDK and HTTP calls, controlled AgentTalk response. Use existing browser E2E facilities, isolated fixtures, no real LLM. Document live validation against actual navigator-auth and existing HTML with user's successful baseline.

### Module 8: Documentation

- **Path**: `wiki/server/standalone-html-auth-sdk.md`, `wiki/server/admin-ui.md`.
- **Depends on**: M4–M7.
- **Interface Skeleton**: copyable script usage with config, native login option and verification UX, deployment setup for BasicAuth/MFA and Device Flow/Azure/ADFS, fixed callback URLs, migrations, public client/grant/scope registration, token lifecycle, server-side authorization, file/iframe/hosted CORS/browser requirements and troubleshooting. No new application interfaces.

## 4. Test Specification

### Unit Tests

| Test file / behavior | Module | Contract |
|---|---|---|
| src/lib/auth-sdk/config.test.ts | M1 | Normalization, allow-list, default/explicit precedence, insecure/null origins, public config validation, disabled modes |
| src/lib/auth-sdk/password-client.test.ts | M1 | BasicAuth envelope, 401 MFA, verify/resend offered factors, malformed response, timeout, redirects, refusal, cancellation/redaction |
| src/lib/auth-sdk/core.test.ts | M2 | single-flight ready, method switch, cancel/logout, exact parent origin/source/nonce, denial/timeout, repeated install/alias |
| src/lib/auth-sdk/http.test.ts | M2 | Axios streaming, scoped bearer, sanitize errors, policy denial, GET/HEAD retry at most once, no POST replay |
| src/lib/auth-sdk/panel.test.ts | M2/M5 | chooser, C1 forms/MFA, focus/escape, C2 code, enabled SSO options, cleanup, no secrets |
| src/pages/Login.test.ts, src/lib/stores/auth.test.ts | M3/M6 | password/MFA states, native envelope persistence, next path, passkey/SSO, expiry, safe continuation, device adoption/logout |
| tests/test_auth_sdk_serving.py | M4 | exact route/startup exclusion, missing dist/admin disabled, secret-free config, enabled-backend checks, no broadened exclusions |
| src/lib/auth-sdk/device-client.test.ts, src/lib/auth-sdk/device-provider.test.ts | M5 | PKCE, pair/poll/slow_down/backoff, invalid response, expiry, rejection, refresh rotation/missing replacement, concurrent refresh, revoke and late-response fencing |
| src/lib/components/auth/DeviceSignIn.test.ts, src/lib/api/http.test.ts | M6 | initiation vs approval, provider link, native userinfo, expiry, refresh once, no duplicate posts or session elevation |
| tests/test_wheel_layout.py | M4 | wheel contains SDK when built, build order and package glob |
| tests/e2e/test_auth_sdk.py | M7 | real build and browser navigation from file/embedded and native UI |
| parrot sdd techwiki check | M8 | documentation link and index validation; no executable logic |

Port upstream tests and add regression cases for coexistence, native integration and origin validation. Use deterministic fake timers for bounded polling tests. Never call external Azure/ADFS or a live LLM in deterministic tests.

### Integration Tests

- Build real classic bundle, serve exact routes with admin disabled and enabled. A standalone HTML loaded via file:// and an iframe without trusted parent sign in with C1 against a contract fixture and call AgentTalk; execute C2 generic, Azure and ADFS simulated providers with code comparison, consent and real polling. Assert no token in URLs or postMessage; test allowed and blocked origins separately.
- Native login uses same clients, MFA challenge updates and normal next path, native device initiation and approval continuation, userinfo, proactive renewal and logout. Exercise /admin and /agents after authorized login, disallowed API permissions, prior passkey and existing cookie session.
- Live deployment checks after navigator-auth update: actual local HTML with BasicAuth + MFA and Device Flow via each enabled Microsoft provider; code comparison, approval, token issuance, real AgentTalk SSE and denied-agent access; record browser, configured origins and client profiles, never real token contents. User's confirmed current example is baseline; provider-specific and migrated SDK results remain to verify.

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot-server/tests/test_auth_sdk_serving.py
  - packages/ai-parrot-server/tests/test_admin_ui_serving.py
  - packages/ai-parrot-server/tests/test_wheel_layout.py::TestWheelContainsAdminUI::test_auth_sdk_asset_present
  - packages/ai-parrot-server/tests/e2e/test_auth_sdk.py::test_auth_sdk_local_and_embedded
  - packages/ai-parrot-server/tests/e2e/test_auth_sdk.py::test_auth_sdk_native_login
  markers: none
- kind: vitest
  cwd: packages/ai-parrot-server/ui
  tests:
  - src/lib/auth-sdk/config.test.ts
  - src/lib/auth-sdk/password-client.test.ts
  - src/lib/auth-sdk/core.test.ts
  - src/lib/auth-sdk/http.test.ts
  - src/lib/auth-sdk/panel.test.ts
  - src/lib/auth-sdk/device-client.test.ts
  - src/lib/auth-sdk/device-provider.test.ts
  - src/pages/Login.test.ts
  - src/lib/stores/auth.test.ts
  - src/lib/components/auth/PasskeySignIn.test.ts
  - src/lib/components/auth/DeviceSignIn.test.ts
  - src/lib/api/http.test.ts
- kind: parrot-e2e
  plan: sdd/tasks/e2e/standalone-html-auth-sdk.md

### Test Data / Fixtures

New test paths created before feature validation. At task tier use relevant task tests; plan runner merge/feature only. Run pnpm build then existing wheel layout suite with wheel-build opt-in as documented in its fixture. Include negative CORS/authorization cases in deterministic tests. Store logs per project convention.

Fixed fake public client IDs and scopes, deterministic user profile/challenge/code, fake clock/RNG where appropriate and independently configured HTTP fixture origins. Real browser file and iframe tests allow only controlled cookie-less API CORS; verify absence of API calls for invalid config. Provider callback fixture may simulate upstream identity journey while actual installed navigator-auth behavior is covered by upstream tests and authorized live deployment checks. No external tenant credentials in test artifacts.

### E2E Scenarios

- **Policy**: required

| Scenario ID | Tier | Required | Target(s) | Notes |
|---|---|---|---|---|
| auth-sdk-local-and-embedded | deterministic | yes | browser + owned HTTP contract fixture | real built SDK in file/iframe, C1/MFA/C2/ADFS/Azure, cancel, origin/permissions and streamed AgentTalk |
| auth-sdk-native-login | deterministic | yes | browser + owned HTTP contract fixture | native login MFA/device and verification, redirect safety, session/renewal, access policies and existing login |
| auth-sdk-live-federated | live | no | configured deployment + browser | real navigator-auth and Microsoft providers; explicit environment opt-in, no real LLM requirement |

During task decomposition freeze scenario nodes from tests/e2e/test_auth_sdk.py, generate standard plan; run PARROT_TEST_E2E=1 parrot e2e run --plan sdd/tasks/e2e/standalone-html-auth-sdk.md and parrot e2e verify --plan ... . Live identity provider validation is a separate deployment check.

## 5. Acceptance Criteria

- [ ] AC1. One SDK script contains C1 and C2 independently selectable; C1-only works without OAuth config, enabling C2 preserves C1.
- [ ] AC2. BasicAuth, TOTP/email/backup MFA, resend, denial, expiry and cancellation operate in both UIs; challenge 401 does not clear unrelated session or break next target.
- [ ] AC3. Standalone/embedded HTML use same SDK and local flow, with safe opt-in parent communication. No bearer dispatched to arbitrary parent, foreign origin or URL; no pairing/refresh secret persists in standalone.
- [ ] AC4. Original TrocAuth methods/data attributes/error contracts support existing consumer; unified ParrotAuth and getAccessToken enable FEAT-1068, no unsafe replay/credential leak.
- [ ] AC5. Existing native BasicAuth/passkey, external login, /admin, /agents and forms interop work; policy denials remain visible.
- [ ] AC6. Exact versioned SDK/public config routes and build artifact work with admin disabled and packaged wheel; no broader auth exclusions or filesystem path parameters.
- [ ] AC7. Deployment settings validate methods, scopes and secure origins. Upgrade navigator-auth to compatible released version, verify migration/client setup and provide copyable reference and browser/CORS guide.
- [ ] AC8. Device PKCE, explicit review/consent, bounded polling, slow_down, expiry, refusal, concurrent renewal, refresh rotation, revocation and cleanup correct; cancelled/stale attempt cannot publish token.
- [ ] AC9. Microsoft Azure and ADFS appear when enabled/configured, use same pending device transaction and existing navigator-auth callback/consent flow, deliver bearer through polling; verify disabled provider, wrong/expired/replayed state and denial.
- [ ] AC10. Trusted resource origin injection, one safe GET/HEAD retry, no automatic replay of chat requests; no secrets/raw auth errors in console or diagnostics.
- [ ] AC11. Native /login initiates C2 and receives approval continuation without recursive pairing or open redirect. Device grants use verified userinfo and profile; MFA/browser session/consent upstream-bound, renewal/logout/expiry preserve allowed scope/session behavior.
- [ ] AC12. Browser regression coverage preserves user-confirmed current local HTML AgentTalk access, including streaming and denied agent authorization; distinguish deterministic fixtures from live provider validation.
- [ ] AC13. Tests, build, wheel checks and wiki documentation declared here pass; implementation stays within approved module contracts and edit sites; no additional dependency without spec reconciliation.

## 6. Codebase Contract

Verified AI-Parrot base ca15a1f99b; remote reservation commit is metadata-only. Upstream code research references Navigator Svelte 22ae438dc and navigator-auth 129f40d (local version 0.29.8). Research ID FEAT-1067 contains ten findings. Source and tests are recovered from typed Navigator modules.

### Verified Imports and Existing Signatures

| Symbol / import | Verified path |
|---|---|
| import axios from "axios", AuthMethodInfo, PasskeySignIn, authStore and shadcn components | packages/ai-parrot-server/ui/src/pages/Login.svelte:12-25 |
| AuthStore.login(username: string, password: string), _storeLoginEnvelope(data: Record<string, unknown>), loginWithPasskey, logout, handle401 | packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:64-155 |
| registerInterceptors(instance: AxiosInstance), createApiClient(baseURL?: string), ApiError | packages/ai-parrot-server/ui/src/lib/api/http.ts:114-191 |
| config.apiBaseUrl, apiWithCredentials, tokenStorageKey, sessionStorageKey, loginPath, homePath | packages/ai-parrot-server/ui/src/lib/config.ts:50-75 |
| isInAppPath(path: string): boolean, Router.guard(path: string = this.path) | packages/ai-parrot-server/ui/src/lib/router.svelte.ts:70-83,218 |
| from aiohttp import web, from navconfig import config, from navigator_auth.conf import AUTH_EXCLUDE_LIST_KEY | packages/ai-parrot-server/src/parrot/server/ui/serving.py:22-31 |
| _dist_dir() -> Path, async def _register_auth_exclusions_on_startup(app: web.Application, patterns: list[str]) -> None, setup_admin_ui | packages/ai-parrot-server/src/parrot/server/ui/serving.py:51,98,232 |
| from ..server.ui import setup_admin_ui, setup_admin_ui(self.app) | packages/ai-parrot-server/src/parrot/manager/manager.py:164,3193 |
| AgentTalk, authenticated POST /api/v1/agents/chat/{agent_id} | packages/ai-parrot-server/src/parrot/handlers/agent.py:440-461,2379; packages/ai-parrot-server/src/parrot/manager/manager.py:2905 |
| AuthHandler().setup(self.app) | app.py:298-299 |
| AuthHandler.backends, default app name auth, get_auth_backend, login and auth methods routes | navigator-auth/navigator_auth/auth.py:104,135-163,353-359,728-735,760-767 (local upstream checkout) |
| Oauth2Provider, device_authorization, device_verification, _start_device_upstream_login, userinfo, revoke | navigator-auth/navigator_auth/backends/oauth2/backend.py:289,1399,2893,3000,3258,3366 |
| MfaHandler, challenge envelope and verify/resend | navigator-auth/navigator_auth/handlers/mfa.py:116-121,220; navigator-auth/navigator_auth/exceptions.py:122 |
| OAUTH_DEVICE_REFRESH_CLIENT_ID, verification URI, interval/TTL, OAUTH_UPSTREAM_IDP_BACKENDS | navigator-auth/navigator_auth/conf.py:879-900,948-949; reverify resolved package |

### Integration Points and recovered source

| New component | Connection | Verified at |
|---|---|---|
| C1 browser client | existing AuthHandler JSON BasicAuth and MFA | upstream source above; Navigator da4afef6a:src/lib/troc-auth/standalone/login-client.ts and tests |
| SDK core and compatible API | existing Navigator protocol, Axios and DOM panel | Navigator da4afef6a:src/lib/troc-auth/{entry,core,protocol,http,api}.ts, 22ae438dc equivalent source/tests |
| C2 controller | existing navigator-auth device endpoints / federated login, existing source recovery | Navigator 22ae438dc:src/lib/troc-auth/standalone/{device-client,index,panel}.ts; upstream FEAT-117 and F010 |
| Native device user session | GET userinfo, scoped access, existing AuthStore envelope | upstream backend.py:2893-2976, native AuthStore above |
| SDK public asset | exact GET/HEAD FileResponse and startup exclusion | serving.py and BotManager above, Vite line 48–84, packages/ai-parrot-server/pyproject.toml:151 |
| SDK AgentTalk | same approved consumer API | AgentTalk route above; examples/auth_ui/verizon_visits_executive_narrative.html:1024-1045 user input |

### Does NOT Exist (Anti-Hallucination)

Scoped search on AI-Parrot: rg 'setup_auth_sdk|ParrotAuth|createDeviceProvider|loginWithPassword|MfaChallenge|oauth2/device_authorization|auth_sdk' packages/ai-parrot-server/ui/src packages/ai-parrot-server/src/parrot/server returned no implementation. rg '/auth/mfa/verify' packages/ai-parrot-server/ui/src returned no native client. rg --files examples -g standalone_auth.html and rg --files wiki/server -g standalone-html-auth-sdk.md returned no paths at verification time. Upstream typed source in separate Navigator checkout exists and is the reuse target. No AI-Parrot producer for Navigator boot protocol found; consumer compatibility only on explicitly configured trusted embeds. No new token relay or resource authorization endpoint.

### Edit Sites (Blueprint Anchors)

Verified against: ca15a1f99b. Recheck anchors at task decomposition; FEAT-1068 concurrently touches build/serving locations, serialize shared edits. Tests and new modules listed explicitly below.


| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| packages/ai-parrot-server/ui/src/pages/Login.svelte | MODIFY | `async function handleSubmit(event: Event) {` | packages/ai-parrot-server/ui/src/pages/Login.svelte:69 | 1 |
| packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts | MODIFY | `async login(username: string, password: string): Promise<{ success: boolean; error?: string }> {` | packages/ai-parrot-server/ui/src/lib/stores/auth.svelte.ts:84 | 1 |
| packages/ai-parrot-server/ui/src/lib/api/http.ts | MODIFY | `function registerInterceptors(instance: AxiosInstance): void {` | packages/ai-parrot-server/ui/src/lib/api/http.ts:113 | 1 |
| packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte | MODIFY | `const providers = $derived(` | packages/ai-parrot-server/ui/src/lib/components/ProviderButtons.svelte:47 | 1 |
| packages/ai-parrot-server/ui/package.json | MODIFY | `"build": "pnpm generate && vite build",` | packages/ai-parrot-server/ui/package.json:12 | 1 |
| packages/ai-parrot-server/src/parrot/server/ui/serving.py | MODIFY | `def setup_admin_ui(` | packages/ai-parrot-server/src/parrot/server/ui/serving.py:232 | 1 |
| packages/ai-parrot-server/src/parrot/manager/manager.py | MODIFY | `setup_admin_ui(self.app)` | packages/ai-parrot-server/src/parrot/manager/manager.py:3193 | 1 |
| packages/ai-parrot/pyproject.toml | MODIFY | `"navigator-auth>=0.28.8",` | packages/ai-parrot/pyproject.toml:116 | 1 |
| uv.lock | MODIFY | `name = "navigator-auth"` (full-line anchor between `[[package]]` and `version = "0.29.0"`) | uv.lock:9950 | 1 (grep -cxF) |
| packages/ai-parrot-server/ui/src/pages/Login.test.ts | MODIFY | `describe("Login", () => {` | packages/ai-parrot-server/ui/src/pages/Login.test.ts:10 | 1 |
| packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts | MODIFY | `describe("AuthStore", () => {` | packages/ai-parrot-server/ui/src/lib/stores/auth.test.ts:8 | 1 |
| packages/ai-parrot-server/ui/src/lib/api/http.test.ts | MODIFY | `describe("extractServerMessage", () => {` | packages/ai-parrot-server/ui/src/lib/api/http.test.ts:11 | 1 |
| packages/ai-parrot-server/tests/test_wheel_layout.py | MODIFY | `def test_dist_index_present(self, satellite_wheel_namelist):` | packages/ai-parrot-server/tests/test_wheel_layout.py:72 | 1 |
| wiki/server/admin-ui.md | MODIFY | `## Auth model` | wiki/server/admin-ui.md:43 | 1 |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/types.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/entry.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/core.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/http.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.css | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/protocol.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/errors.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/password-provider.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/password-client.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/core.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/http.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/panel.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/device-client.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/auth-sdk/device-provider.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/components/auth/MfaStep.svelte | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/vite.auth.config.ts | CREATE | — | — | — |
| packages/ai-parrot-server/tests/test_auth_sdk_serving.py | CREATE | — | — | — |
| packages/ai-parrot-server/tests/e2e/test_auth_sdk.py | CREATE | — | — | — |
| examples/standalone_auth.html | CREATE | — | — | — |
| wiki/server/standalone-html-auth-sdk.md | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- TypeScript strict, Svelte 5 runes, existing shadcn controls, native fetch/Axios and Web Crypto, no new auth library. Standalone modules free of Svelte aliases/runtime; share protocol logic with native Svelte by importing TypeScript clients.
- Follow project aiohttp and navconfig conventions. Reuse per-app startup auth exclusion registration, never write global exclusions for API resources. Keep exact public SDK routes and no arbitrary filesystem selectors.
- Recover C1/C2 typed source and tests; record provenance in source headers. Adapt TROC-specific hosts, client IDs, copy and configuration; preserve security behavior from later C2 resilience fixes.
- Token lifetimes, timer units, nonce/code validation, userinfo and callback trust explicit. No arbitrary redirect URLs or raw provider errors. Browser API origin comparisons after URL resolution prevent relative-path and absolute-target bypasses.
- One controller per attempt; status/errors typed, sanitize secrets from diagnostics including Axios config/headers. Credentials and PKCE secrets memory-only in standalone. Native stores only access token and verified envelope, never refresh/pairing secrets. Preserve method-specific cancellation, refresh and logout.

### Known Risks / Gotchas

| Risk | Mitigation |
|---|---|
| Existing lock/package predate federated refresh/CORS capabilities | Upgrade to supported released navigator-auth, verify installed API and upstream migration tooling and browser behavior. |
| Native SPA bearer vs browser session | Cookie-aware native C1, top-level continuation to upstream fixed verification route, upstream fallback when cookie missing. |
| Public device token scope differs from native admin session | Different configured clients/scopes, verify userinfo, preserve server authorization. No default administrator scope. |
| File:// opaque origin and CORS | Explicit credential-free allow-list/route review in deploy configuration, actual browser tests; current behavior confirmed by user. Hosted HTTPS alternative if opaque origin blocked. Never trust Origin:null as identity. |
| ADFS/Azure callback or consent failure | FEAT-117 browser-bound continuation and server consent; pending/expired/cancel UI, no custom callback/token relay. |
| Non-idempotent chat streaming | No automatic retry of unsafe requests; proactive refresh and explicit retry through host UI. |
| Shared build/serving changes with AgentTalk SDK FEAT-1068 | Coordinate package.json/manager/serving edits, append independent build commands/mounts, preserve both artifacts. Reference to research FEAT-1067 means formal FEAT-1069. |
| Native reload after optional device refresh | Refresh memory-only, persisted access token until expiry, re-pair afterwards. Logout revokes available credentials/clears local state; upstream chain limits apply. |

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| navigator-auth | existing core dependency; raise floor to >=0.29.6 with compatible patched release | BasicAuth/MFA and federated device PKCE, CORS and optional rotating refresh. Manifest packages/ai-parrot/pyproject.toml:116. |
| axios | existing ^1.16.1 | Existing HTTP contract, fetch adapter streaming; manifest packages/ai-parrot-server/ui/package.json:33. |
| svelte, vite | existing UI versions | Native UI and classic IIFE SDK build, existing manifests/config. |

No new dependencies. Use actual released navigator-auth API and relevant upstream tests/contract checks. Deployment requires existing auth PostgreSQL/Redis, managed migrations and registered public clients; configuration and migrations applied by deployer without silent production mutation by SDK.

## Worktree Strategy

- **Isolation**: per-spec, one worktree on dev, C1 first then C2.
- M1 → M2/M3 (separate source ownership), then M4 for publishable C1. M5 follows M1/M2/M4; M6 follows M3/M5. M7 and M8 complete validation and documentation once relevant contracts present.
- M2/M5 edit same SDK panel/core and must serialize; M3/M6 edit Login/AuthStore and must serialize. Shared build/serving/manager changes coordinate with FEAT-1068 to preserve build commands and mounts. No implementation worktree created at spec stage.

## Consequences

<!-- decision-audit: input_digest=sha256:8a5f66e48b579abfb583ee8d370acfc8a047823f6b960e8b434cca8f93318ba7 evaluation_digest=sha256:0f3b023e5b0e20f14b3d48a13dbc6d089f24c98bc60b44e61e8591f91707cebb rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/standalone-html-auth-sdk.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: authentication, basicauth, device-flow, federated-sso, navigator-auth, standalone-html
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "authentication",
      "basicauth",
      "device-flow",
      "federated-sso",
      "navigator-auth",
      "standalone-html"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/standalone-html-auth-sdk.spec.md"
    }
  ],
  "evaluation_digest": "sha256:0f3b023e5b0e20f14b3d48a13dbc6d089f24c98bc60b44e61e8591f91707cebb",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:8a5f66e48b579abfb583ee8d370acfc8a047823f6b960e8b434cca8f93318ba7",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] AI-Parrot owns this implementation and publication.
- [x] C1 BasicAuth must remain an available option; implement C2 in addition.
- [x] Implement the native login and standalone HTML integration together, with C1 delivered first.
- [x] Recover the old saved bundle and upstream typed source as reference.
- [x] U1 — Native /login supports initiation and approval continuation, as recommended in the preceding exchange and accepted under the user's affirmative reply.
- [x] U2 — One SDK with C1/C2 selection, importable in embedded HTML. User confirmation: “si, la idea es un unico SDK con los metodos y que un usuario pueda meter en un html embebido”.
- [x] U3 — C2 includes direct Microsoft ADFS and Azure choices through the existing federated Device Flow. The user confirms AgentTalk token acceptance from the current real local HTML.
- API naming, default scopes, native storage policy, and public asset path specified as design decisions in §2. Deployment credentials/client IDs and release-specific settings are operator inputs.

## 9. Design Research Cross-Check

Status: skipped. Accepted proposal contains ten persisted findings, upstream code/contracts and user confirmation. Optional independent reviewer was not invoked in this turn; main checkout shared with another active spec writer and design contracts re-verified directly.

## 10. Documentation

- **Policy**: required.
- wiki/server/standalone-html-auth-sdk.md — create: portable SDK API, both flows, federated provider configuration, script tag and embedding examples, native continuation, safe scopes/refresh, browser CORS and migration guide.
- wiki/server/admin-ui.md — update: native MFA, Device Flow and federated approval options, versioned SDK link and session behavior.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-21 | Jesus Lara / Codex | Formal spec from accepted FEAT-1067 proposal; reserved FEAT-1069. |
