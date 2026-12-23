---
title: "Standalone HTML authentication SDK"
summary: "Deploy and use the browser SDK for BasicAuth/MFA and OAuth device sign-in."
---

# Standalone HTML authentication SDK

## Purpose

`parrot-auth.js` is the AI-Parrot-owned classic browser script for an HTML page that needs an
authenticated API, QuerySource, or AgentTalk request without adopting the Admin UI or an npm
package. It publishes one `window.ParrotAuth` object and the compatibility alias
`window.TrocAuth`; both names refer to the same object.

The SDK can show the accessible sign-in panel itself. It supports the server-advertised C1
BasicAuth/MFA flow and, when a public device profile is available, C2 OAuth device sign-in.
The device choices are generic device sign-in plus independently configured Microsoft Azure and
ADFS choices. C1 remains usable when no device profile is configured.

Use the SDK in a standalone page, a `file://` reference page, or an iframe. An iframe uses its
own local sign-in flow unless its author explicitly configures a trusted parent origin; it does
not probe or send credentials to an arbitrary parent. The SDK keeps bearer tokens in memory and
does not put them in URLs or ordinary `postMessage` payloads.

## Usage

The server serves the fixed script URL `/sdk/auth/v1/parrot-auth.js`. The script reads
non-secret capabilities from `/sdk/auth/v1/config.json` when the page has not supplied all of
its method/device configuration. Copy this minimal example, replacing the origin and agent name:

```html
<script
  src="https://parrot.example.com/sdk/auth/v1/parrot-auth.js"
  data-api-base="https://parrot.example.com"
  data-auth-base="https://parrot.example.com"
  data-agent="support-agent"></script>

<button id="sign-in" type="button">Sign in</button>
<button id="sign-out" type="button">Sign out</button>
<script>
  const auth = window.ParrotAuth;

  document.querySelector("#sign-in").addEventListener("click", async () => {
    await auth.ready();
  });
  document.querySelector("#sign-out").addEventListener("click", () => auth.signOut());

  async function askAgent(message) {
    return auth.agent(message, {}, { agent: "support-agent" });
  }
</script>
```

`ready()` opens the panel as necessary and resolves with credentials after a session is
available. `getAccessToken()` returns that session's bearer for a caller that must supply a token
to an allowed resource. `refresh()` renews the active session; a C2 session uses its in-memory
refresh grant when one exists and otherwise starts a new pairing. `signOut()` clears the local
session and performs best-effort revocation/logout.

The public object also provides:

| API | Use |
|---|---|
| `http` | Axios-compatible client with the authenticated request interceptor. It retries one safe `GET` or `HEAD` only after a successful refresh; it does not replay mutation or stream requests. |
| `query(slug, params?)` | Calls the configured legacy `GET /api/v2/services/queries/{slug}` endpoint. |
| `agent(message, context?, { agent?, session_id?, output_mode? }?)` | Calls `POST /api/v1/agents/chat/{agent}` using the selected or configured agent. |
| `configure(options)` | Sets bases, agent, allowed methods, device client/scope, or trusted parent origin before the first sign-in attempt. It raises `provider_locked` after an attempt starts. |
| `selectMethod(method)` | Selects an advertised `basic`, `device`, `azure`, or `adfs` method, cancels an active attempt, and begins a fresh one. |

Supported script data attributes map to `configure()` options: `data-api-base`,
`data-auth-base`, `data-login-base`, `data-agent-api-base`, `data-agent`, `data-methods`,
`data-method`, `data-device-client-id`, `data-device-scope`, and `data-parent-origin`.
Bases must be absolute HTTPS URLs and may carry a path prefix; HTTP is allowed only for
`localhost`, `127.0.0.1`, or `[::1]`. Do not include credentials, query strings, or fragments in a base. Explicit methods are
restricted to the methods advertised by the deployment when both are supplied.

For a local saved page, use the maintained [reference HTML](../../examples/standalone_auth.html)
as the baseline. A `file://` page has an opaque browser origin: it must set `data-api-base`
explicitly and the API deployment must allow that controlled page through CORS. An untrusted or
opaque iframe parent receives no credentials. A simple embedded page needs no special SDK code:

```html
<iframe src="standalone_auth.html" title="AI-Parrot assistant"></iframe>
```

### Reuse a Navigator session in HtmlContent

Set the Navigator widget's `params.auth` to `"bearer"`. Its HtmlContent component
renders the report in a sandboxed iframe and adds the v1 boot script. Configure the
report with the exact deployed frontend origin and the API origins returned by
Navigator (including the dashboard's configured agent). For example:

```html
<script src="https://verizon-analyst.trocdigital.io/sdk/auth/v1/parrot-auth.js"
        data-parent-origin="https://front.trocdigital.io"
        data-api-base="https://api.trocdigital.io"
        data-agent-api-base="https://verizon-analyst.trocdigital.io"></script>
```

With a live host session, `await ParrotAuth.ready()` resolves with `source === "parent"`.
The SDK waits for the boot script, obtains the bearer through the host bridge, and uses
it for `ParrotAuth.query()` and `ParrotAuth.agent()`. A denied or timed-out handshake
rejects the request. Opening the report directly still uses standalone sign-in;
set `data-auth-base` and the standalone options for that deployment as needed.
A plain div in the host document does not implement the HtmlContent bridge.

An explicit `data-agent-api-base` decides the agent host in this mode too: the SDK takes only the
token and `api_base` from Navigator and ignores the agent host of its reply. Set `data-agent` with it
to name the agent; otherwise the dashboard's agent name is used. Navigator's agent-host allowlist
(`PUBLIC_AGENT_HOSTS`) does not apply to a declared host, so declare only hosts trusted with the
user's token; that host must also accept tokens issued by `data-api-base`. Without the attribute,
the agent host in the reply must match the origin of `data-api-base`, or `ready()` rejects with
`bad_reply`. The `api_base` in the reply must always match a declared origin.

## Deployment and configuration

Build and package the Admin UI's auth bundle before deploying it. The SDK routes are independent
of the SPA switch, but `/sdk/auth/v1/parrot-auth.js` is registered only when the packaged bundle
exists. The public configuration response is `no-store`; it contains only enabled methods, a
login base, and public device profiles, never cookies, tokens, or client secrets.

The implementation requires `navigator-auth>=0.29.6`; the repository lock currently resolves
the compatible `0.29.8` release. Apply navigator-auth's managed database migrations and register
public OAuth clients through navigator-auth's normal deployment process. Do not have the SDK
create clients, widen grants, or mutate production data at startup.

| Setting | Purpose |
|---|---|
| `PARROT_AUTH_LOGIN_BASE` | Optional trusted origin for device verification links. It must be an HTTPS origin (or loopback HTTP) with no path, credentials, query, or fragment. |
| `PARROT_AUTH_DEVICE_CLIENT_ID` / `PARROT_AUTH_DEVICE_SCOPE` | Public standalone C2 client and scope. An empty or invalid client/profile disables standalone C2; `offline_access` is not accepted by either device profile; client IDs are up to 200 of `A-Za-z0-9._~:-`. |
| `PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID` / `PARROT_AUTH_NATIVE_DEVICE_SCOPE` | Separate public client/profile that enables native Admin UI device initiation. |
| `OAUTH_UPSTREAM_IDP_BACKENDS` | Existing navigator-auth upstream service names. `azure` and `adfs` are advertised only when configured here, installed as corresponding backends, and at least one device profile (standalone or native) is available. |

For every device client, configure only the grant types and API scopes the server policy permits,
including PKCE S256 and refresh only where the client is allowed to use it. Device authorization
must be registered upstream; without its route, client ID, valid scope, or secure login base, the
relevant C2 profile is omitted. PostgreSQL and Redis remain deployment requirements for
navigator-auth's session/device lifecycle, along with its managed migrations.

Browsers need HTTPS outside loopback and CORS that permits the specific controlled standalone
origins and headers used by the page. Do not use wildcard origins with bearer credentials. Test
the final origin, reverse-proxy scheme, CORS policy, public client profiles, and allowed agent
policy in the deployed browser; the checked-in reference page is a local baseline, not evidence
that a particular production IdP configuration has been exercised.

## Lifecycle and failure recovery

C1 starts with BasicAuth and may transition to an offered MFA factor. MFA verification accepts
only a live, offered factor; a resend never extends the original challenge deadline. Expired,
cancelled, unavailable, rate-limited, or refused outcomes are rendered as safe status messages
without exposing raw server responses or credentials.

C2 requests a public device code with an in-memory PKCE verifier and polls until approval,
denial, expiry, or cancellation. The pairing lifetime begins when the code is requested. The
panel shows the user code and fixed trusted verification link; Azure and ADFS selection uses the
same pending device transaction and navigator-auth's existing callback and consent flow. Compare
the displayed code before approving. Cancel an obsolete pairing or use **new code** after expiry.

The generic device link opens the Admin UI `/login` page (or `PARROT_AUTH_LOGIN_BASE`). When the
deployment has neither, it opens navigator-auth's own `/oauth2/device` page instead.

Refresh and revocation are local lifecycle operations: refresh tokens and pairing state stay in
memory, and sign-out attempts to revoke available grants before clearing local state. A failed
refresh that leaves no usable grant returns to pairing rather than treating an old token as valid.
An authorization-policy denial (`403`) does not start reauthentication.

For troubleshooting, first inspect the public capability document from the same browser origin:

```text
GET https://parrot.example.com/sdk/auth/v1/config.json
```

If only `basic` is advertised, check the installed BasicAuth backend and use C1. If C2 choices
are absent, verify the device authorization route, the matching public client/profile, secure
origin, and (for Azure/ADFS) the configured upstream backend. If a local file cannot reach the
API, correct its explicit base and the deployment's narrow CORS policy. Do not log, paste into a
ticket, or add to a URL an access token, refresh token, MFA code, device code, or server error
body.

## Related

- [Admin UI](admin-ui.md) — native C1/MFA and C2 sign-in behavior.
- [Standalone authentication reference HTML](../../examples/standalone_auth.html) — copyable local and iframe baseline.
