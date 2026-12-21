---
type: feature
base_branch: dev
projects: [admin-ui, ai-parrot-server, docs]
tags: [agenttalk, standalone-html, javascript, chat-widget, sse, authentication]
docs:
  policy: required
  pages: [wiki/server/agenttalk-standalone-sdk.md]
---

# Feature Specification: Standalone AgentTalk JavaScript SDK

**Feature ID**: FEAT-1068
**Date**: 2026-12-21
**Author**: AI-Parrot / Codex
**Status**: approved
**Target version**: next ai-parrot-server release (current 3.1.0)

## 1. Motivation & Business Requirements

### Problem Statement

The locally supplied `examples/auth_ui/verizon_visits_executive_narrative_15.html`
implements a working side-panel conversation with AgentTalk. Its styles (77–110),
markup (203–216), and streaming/chat logic (982–1117) are coupled to Verizon
report state, DOM IDs, presentation layout and the TrocAuth SDK. Every HTML
author currently needs to reproduce this integration to offer conversations.

### Goals

1. Ship a single versioned browser JavaScript bundle exposing an AgentTalk chat
   panel which any HTML page can open with a button or programmatically.
2. Preserve multi-turn conversations, incremental Markdown answers, tool activity,
   suggestions, cancel, retry, new chat, context injection and mobile layout.
3. Accept host-provided authorization, including the TrocAuth-compatible SDK
   planned in FEAT-1067. Work with existing same-origin cookie sessions.
4. Serve the bundle from AI-Parrot independently of the admin UI and include it
   in release wheels. Provide a copyable, working standalone HTML example.
5. Isolate chat instances and host styles, safely render untrusted output, and
   preserve server-side authorization and AgentTalk protocol semantics.
6. Expose a standalone Markdown-to-HTML function for host dashboards rendering
   AgentTalk responses in their own elements, without creating a chat instance.

### Non-Goals (explicitly out of scope)

- Authentication login UI, BasicAuth, device flow, refresh and SSO implementation
  belong to FEAT-1067.
- Changes to AgentTalk, agent memory, server-side access policies, or report
  content generation.
- Deferred: voice, attachments, A2UI, interactive tool authorization and charts —
  require their own defined widget interaction contracts.
- Deferred: persistent browser transcript storage — requires explicit privacy
  and account lifecycle requirements.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:dde8e7df1bc8af09db4b89426fe876a588025d8852f13249b0c32ed90d5997fe evaluation_digest=sha256:eb7840c278f8180b9faa2f33c7a0ccc2f0716a6503d6674d817e13dff45375bf rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

The public global `window.ParrotAgentTalk` exposes a side-effect-free factory.
A classic script loaded from the AI-Parrot server can be used without NPM,
a host framework, or a second stylesheet. The instance owns a responsive chat
panel and optional floating tool bar, scoped in a Shadow DOM root. The host can
open the same panel using an existing button anywhere in its document.
The panel overlays the page by default, leaving report layout under host control.

```html
<script src="https://agents.example.com/sdk/agenttalk/v1/agenttalk.js"></script>
<button id="ask">Ask the analyst</button>
<script>
  const chat = ParrotAgentTalk.create({
    apiBase: "https://agents.example.com",
    agent: "analyst",
    title: "Ask the analyst",
    getContext: () => ({ text: "Reporting period: " + currentPeriod() }),
    toolbar: true
  });
  document.getElementById("ask").addEventListener("click", () => chat.open());
</script>
```

The example assumes the host implements currentPeriod and configures a valid
authentication mode. For an authenticated cross-origin API the host supplies
`getAccessToken` or `request`; for an existing same-origin cookie session these
options may be omitted. No network request is made until a question is sent. The host can register
additional toolbar entries immediately after creation, for example:

```js
const removeExport = chat.addAction({
  id: "export", label: "Export report", icon: "↓", onClick: () => exportReport()
});
```

The host owns the exportReport callback and the placement of its Ask button.
The widget emits onOpenChange so external controls can synchronize aria-expanded.

### Component Diagram

```mermaid
flowchart LR
  H[Host button / JavaScript API] --> W[Widget instance]
  T[Right-edge toolbar] --> W
  W --> P[Conversation panel]
  W --> C[AgentTalk transport]
  A[Host auth adapter / FEAT-1067] --> C
  C -->|POST + SSE| S[Existing AgentTalk API]
  P --> M[Sanitized Markdown]
  T --> X[Host-defined actions / panels]
```

### Integration Points

| Component | Contract |
|---|---|
| AgentTalk | POST `/api/v1/agents/chat/{agent_id}`, existing SSE, JSON and legacy chunked response contracts |
| Auth | FEAT-1067 accepted proposal maintains TrocAuth-compatible ready/http/agent API. The widget accepts a host transport independently of its delivery date. |
| Admin UI | Reuse existing pnpm/Vite, Markdown utility and sanitizer. Bundle standalone in an IIFE. |
| Server | Exact public GET/HEAD SDK route; existing startup exclusion helper. API authorization remains enforced. |
| Verizon report | Pass filter context as a callback, wire report button to open(), and invoke host layout fitting when desired. Local file is an extraction reference. |
| Ask-the-data dashboard | Reuse the right-edge toolbar visual design and selected-panel behavior from the supplied v7 HTML. |

### Data Models and New Public Interfaces

```ts
type Context = { text: string };
type AgentTalkRequest = (url: string, init: RequestInit) => Promise<Response>;
type ToolbarAction = {
  id: string;
  label: string;
  icon?: string | (() => Element); // glyph or trusted host-created icon DOM
  onClick: (widget: AgentTalkWidget) => void;
};
type ToolbarPanel = {
  id: string;
  label: string;
  icon?: string | (() => Element);
  render: (container: HTMLElement) => void | (() => void);
};
type WidgetOptions = {
  agent: string;
  apiBase: string;
  title?: string;
  placeholder?: string;
  welcome?: string;
  suggestions?: string[];
  getContext?: () => Context | null;
  getAccessToken?: () => Promise<string | null>;
  request?: AgentTalkRequest;
  timeoutMs?: number;
  toolbar?: boolean; // default true
  accentColor?: string; // validated CSS color
  panelWidth?: number; // default 380 CSS pixels, clamped to viewport
  zIndex?: number;
  onOpenChange?: (open: boolean) => void;
};
interface AgentTalkWidget {
  open(): void;
  close(): void;
  toggle(): void;
  send(question: string): Promise<void>;
  newConversation(): void;
  stop(): void;
  destroy(): void;
  addAction(action: ToolbarAction): () => void;
  addPanel(panel: ToolbarPanel): () => void;
  openPanel(id: string): void;
}
interface ParrotAgentTalkSDK {
  create(options: WidgetOptions): AgentTalkWidget;
  markdownToHtml(markdown: string | null | undefined): string;
  readonly version: string;
}
```

The toolbar and all external buttons act on the same instance and session.
The host can disable the toolbar while retaining the programmatic API. A host
can append actions such as export or a custom infographic panel, with no
dependency on AgentTalk internals. Action/Panel IDs are unique per instance,
with the reserved ID `agenttalk`. Duplicate IDs fail synchronously. Removing
an active custom panel closes it and calls its cleanup. Host panels are trusted
host-created DOM; model content is never passed to their render callbacks.

### Standalone Markdown rendering

After loading the same SDK script, a host can render the Markdown string from
an AgentTalk answer into any element in its page:

```html
<div id="agent-answer"></div>
<script>
  const markdown = "## Summary\n\n- **42** completed visits\n- Sales increased 8%";
  document.getElementById("agent-answer").innerHTML =
    ParrotAgentTalk.markdownToHtml(markdown);
</script>
```

`ParrotAgentTalk.markdownToHtml` is synchronous and independent of `create()`,
agent configuration, authentication and network access. It returns a sanitized
HTML fragment for `innerHTML`, with empty string for null, undefined or empty
input. Other runtime input types are rejected with TypeError. Reuse the AgentChat
Markdown utility, including GFM tables (and normalization of LLM-generated
table formatting), headings, lists, emphasis, links, blockquotes, fenced code,
and line breaks. The panel and the global function use the same safe renderer.
The host controls final styling through its own CSS, including the existing
`chat-table-wrapper` class around Markdown tables. The function injects no
styles or DOM elements, and it may be called repeatedly with accumulated
streaming text. The strict sanitizer contract in M2 applies to every return
path, including malformed Markdown and parser fallbacks. If safe rendering
cannot be guaranteed, return an empty fragment.

### Visual and interaction contract

The reference is `examples/auth_ui/ask-the-data-dashboard-v7.html:165–173`,
407–410 and 489–504. Reproduce the compact vertical toolbar attached to the
right edge, vertically centered, white background, thin neutral border with
no right border, 10px rounded left corners, subtle left shadow, 4px padding,
2px gap, blue icon-only square buttons (34px, 8px radius), tinted hover and
selected backgrounds, left-side tooltips. Use the same sparkle-style AI icon
from the supplied reference. The toolbar follows the left edge of the 380px
panel while open, and returns to the viewport's right edge when closed. The
slide transition is approximately 200ms with reduced-motion support. At narrow
widths keep a usable close control and reachable toolbar, with minimum 44px
touch targets. Use neutral typography with configurable accent.

One active panel at a time; clicking the selected icon collapses it.
Switching a host panel preserves the chat transcript and active request.
External `open()` selects AgentTalk even when another panel is open.
`close()` closes this active surface, `toggle()` toggles AgentTalk.
The toolbar uses role=toolbar, vertical orientation, labeled buttons,
aria-expanded/aria-controls for panels, focus-visible styling, arrow-key
navigation, Home/End, and accessible tooltips. Escape collapses the active
panel with focus returned to its trigger, including an external button.
Hidden panels are inert. Chat log status updates are announced without
announcing each token; input Enter sends and Shift+Enter inserts a newline,
respect IME composition. Print hides the SDK completely.

### Transport contract

Each turn sends query (with explicit current host context appended when supplied),
output_format=json, session_id, stream=true, stream_format=sse, message_id.
Generate random conversation and message IDs; accept a nonempty server-returned
metadata.session_id only for the current conversation generation. Validate agent,
HTTPS API base (HTTP only for localhost development or same-origin HTTP),
timeout and input. Encode the agent path segment. A single in-flight turn per
instance, no automatic POST replay on refresh, HTTP failure or uncertain delivery.
A manual retry is an explicit new send and may duplicate a server-committed turn.

Use Fetch with credentials same-origin and redirect error by default. Allow
explicit host-supplied request (e.g. bridge TrocAuth's authenticated streaming POST
into a Response) or token callback, mutually exclusive. Attach a token only to
the validated configured API origin. No token in URLs, DOM, persistent storage
or logs. The adapter receives only the configured endpoint, RequestInit and abort
signal; it must respect that signal, reject redirected credentialed requests,
and normalize streaming responses/status. Document deployment CORS allowlists,
credentials settings and preflight for cross-origin hosts and script embedding.
Cross-origin bearer transport may work from a standalone local HTML if the
deployment explicitly permits that origin; cookie cross-origin behavior depends
on host policy. Never broaden server CORS or auth exclusions for conversations.

SSE parser handles fragmented UTF-8/CRLF, multi-line data and comments,
`chunk`, `tool_event`, `message`, `auth_required`, `suggestions`, `done`,
`error`. Render partial text as chunks arrive and show tool progress. Require a
valid final message and done for SSE success. auth_required is a terminal
actionable status even when a message precedes it; never auto-follow an auth URL.
Unknown events are ignored, malformed known frames fail safely. Unexpected EOF
is a failure. JSON fallback extracts output/response text or a plain structured
JSON representation; legacy NUL-separated chunks require a valid envelope and
handle trailer errors/auth_required. No success for an empty answer. Reader
cancellation/release, timeouts and animation callbacks are cleaned up on every
terminal path. Silence timeout defaults to 120 seconds and resets on bytes
(including heartbeat); Stop preserves partial answer. New chat aborts and
invalidates outstanding work immediately. Close preserves the session and lets
the active turn finish. Destroy aborts, unregisters listeners and removes DOM.
Async completions from a previous generation cannot mutate a new instance state.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Transport | R7 | HTTP SSE contract verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:3904; baseline vcStream; browser Fetch and TextDecoder. Does NOT Exist consumeAgentTalkResponse (query: rg consumeAgentTalkResponse packages/ai-parrot-server) | Goals 2,3,5 | isolated transport and parser | ~220 |
| M2: Widget and toolbar | R7 | Markdown utility verified: packages/ai-parrot-server/ui/src/lib/utils/markdown.ts:252; reference chat and edge toolbar. Does NOT Exist ParrotAgentTalk (query: rg ParrotAgentTalk packages/ai-parrot-server) | Goals 1,2,5,6 | instance, panel, actions, styling and reusable safe Markdown export | ~465 |
| M3: Bundle and serving | R7 | Vite build verified: packages/ai-parrot-server/ui/vite.config.ts:48; startup auth exclusion verified: packages/ai-parrot-server/src/parrot/server/ui/serving.py:98. Does NOT Exist setup_agenttalk_sdk (query: rg setup_agenttalk_sdk packages/ai-parrot-server) | Goals 1,4,5 | Vite IIFE config and exact route registration | ~65 |
| M4: Standalone example | R7 | Existing local HTML baselines and public factory contract. Does NOT Exist ParrotAgentTalk (query: rg ParrotAgentTalk packages/ai-parrot-server) | Goals 1,3,4,6 | portable HTML demo with external button, additional toolbar action and independent Markdown rendering | ~65 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 4 · deferred 2 · est. new LOC 815

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not |
|---|---|---|---|
| M1 | yes | request/response interface, strict terminal protocol, cancellation | — |
| M2 | yes | §2 public interfaces, exact toolbar layout, lifecycle and accessibility | — |
| M3 | yes | IIFE filename, server mount, package data and startup exclusion | — |
| M4 | yes | HTML snippet, callback and toolbar demo | — |

### Module 1: Transport

- **Path**: `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts`
- **Responsibility**: Normalize AgentTalk request and stream framing in plain browser TypeScript.
- **Depends on**: Existing AgentTalk handler and host authentication callback.
- **Interface Skeleton**:
```ts
/** Read authenticated response frames; validate terminal state and release reader. */
export function consumeAgentTalkResponse(response: Response, signal: AbortSignal,
  onEvent: (event: AgentTalkStreamEvent) => void, onActivity: () => void): Promise<AgentTalkResult>;
/** Send one validated turn; safe errors contain status/category only, not request headers. */
export function sendAgentTalkTurn(options: TransportOptions, turn: ChatTurn,
  signal: AbortSignal, onEvent: (event: AgentTalkStreamEvent) => void,
  onActivity: () => void): Promise<AgentTalkResult>;
```
Internal event union includes text, tool status, suggestions, and final envelope;
terminal errors distinguish unauthorized, forbidden, not-found, rate-limited,
auth-required, server, malformed/unfinished stream, timeout, network, stopped.
Preserve partial text and never include raw upstream exception detail.

### Module 2: Widget and toolbar

- **Path**: `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts`,
  `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.css`
- **Responsibility**: Implement factory and instance methods in §2. Bundle CSS via Vite
  inline import into Shadow DOM. Use existing markdownToHtml followed by strict
  DOMPurify HTML-only allowlist for paragraphs, headings, lists, tables (including
  the table wrapper), code, emphasis, blockquotes, line breaks and
  safe links; forbid remote images, SVG, inline styles, executable URLs and
  raw HTML interactivity, event handlers, and untrusted id/name attributes that
  could clobber host DOM properties. Sanitize even on markdownToHtml fallback;
  never return raw input if safe rendering fails. Export the same sanitized
  rendering function at the SDK global so host DIVs and the panel share it.
- **Depends on**: M1, existing markdown utility, declared marked/DOMPurify.
- **Interface Skeleton**:
```ts
/** Mount isolated closed widget; validate config; register optional toolbar. */
export function create(options: WidgetOptions): AgentTalkWidget;
/** Convert Markdown to a sanitized HTML fragment without mounting a widget. */
export function markdownToHtml(markdown: string | null | undefined): string;
/** The version exported by the standalone IIFE global. */
export const version: string;
```
All methods in AgentTalkWidget (§2) are implemented by the factory result.
Session generation fences protect reset/destroy and retries. User/context text
is rendered with textContent. For host CSP, document inline style policy and
support applying a host-provided script nonce to injected style when available.

### Module 3: Bundle and serving

- **Path**: `packages/ai-parrot-server/ui/vite.agenttalk.config.ts`,
  `packages/ai-parrot-server/ui/package.json`,
  `packages/ai-parrot-server/src/parrot/server/ui/serving.py`,
  `packages/ai-parrot-server/src/parrot/manager/manager.py`
- **Responsibility**: Build the classic IIFE after existing SPA build into dist/agenttalk.js
  with no external JS/CSS chunks and global ParrotAgentTalk. Expose exact
  `GET/HEAD /sdk/agenttalk/v1/agenttalk.js` independent of ENABLE_UI_ADMIN
  and index.html, using web.FileResponse, JS MIME, no-cache/revalidation
  (major-version URL is mutable), nosniff, and precise startup auth exclusion.
  If artifact missing, avoid route registration and emit a helpful log.
  Existing dist/* package data already ships the artifact. Release pipeline
  calls pnpm build, so append the SDK build to that script and verify the wheel.
- **Depends on**: M2, existing server UI serving utilities.
- **Interface Skeleton**:
```python
def setup_agenttalk_sdk(app: web.Application) -> bool:
    """Register the exact public SDK asset if packaged; report whether mounted."""
```
Invoke beside setup_admin_ui in BotManager setup before auth startup. No
directory listing, filesystem path parameter or blanket /sdk wildcard exclusion.

### Module 4: Standalone example

- **Path**: `examples/agenttalk_standalone.html`
- **Responsibility**: A small HTML page demonstrating configurable endpoint/agent,
  same-origin session with external Ask button, default toolbar, one extra host
  action and one host panel, live context callback, teardown, and a host DIV
  populated via the global Markdown-to-HTML function. Documentation
  includes FEAT-1067/TrocAuth adapter wiring and sample bearer callback from
  host auth state. Keep deployment credentials out of examples.
- **Depends on**: M1–M3.
- **Interface Skeleton**: host usage as shown in §2; no additional SDK symbols.

## 4. Test Specification

### Unit Tests

| Test | Module | Expected |
|---|---|---|
| bytewise SSE (UTF-8, CRLF, multiple data lines), heartbeats, tool status | M1 | correct frames and progress |
| message then auth_required, error, missing done, malformed frames, JSON/legacy trailers | M1 | explicit terminal status; no false success |
| endpoint encoding, credentials, HTTP 401/403/404/429/5xx, abort, redirect | M1 | safe request and mapped error, no auto replay |
| toolbar and host button activate same panel; extra action/panel switch/remove | M2 | one instance/session and correct selected/aria state |
| reset during stream, stop, timeout, retry, destroy, multiple independent instances | M2 | no stale writes, cleanup, no duplicate automatic send |
| malicious Markdown/HTML, user and host strings; keyboard and focus | M2 | safe content and accessible interactions |
| standalone markdownToHtml with no widget, null/undefined/empty, headings, GFM tables (including malformed LLM table layout), lists, code, blockquotes and links | M2 | correctly formatted safe HTML fragment, no fetch, auth or DOM mount |
| standalone Markdown with scripts, event handlers, executable links, remote images, injected SVG, id/name clobbering and parser/sanitizer failures | M2 | returned fragment remains safe when assigned to an external div.innerHTML; no unsafe fallback |
| SDK route public even with admin disabled or SPA absent, missing asset, no broad exclusion | M3 | exact asset only, proper MIME and cache controls |
| smoke-load HTML with built IIFE and stubbed AgentTalk response | M4 | standalone toolbar and external trigger both functional |


### Integration Tests

- Build using pnpm build and inspect dist/agenttalk.js and wheel package contents.
- Load actual generated script in a plain HTML browser page, send two questions
  via fixture server, inspect session ID continuity and context updates. Open and
  close from both toolbar and external button. Add/switch/remove a host panel.
- With the built script, render Markdown in a host DIV before creating any
  widget; verify parsed headings, tables, list and code elements, safe links
  and absence of executable payloads or network requests.
- Verify authorized and denied AgentTalk calls against existing protected routes;
  cross-origin fixture with configured CORS, one host transport and same-origin
  session. Validate 380px desktop panel and narrow mobile behavior in browser.
- Regression-run existing AgentTalk SSE and admin serving tests.

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot-server/tests/test_agenttalk_sdk_serving.py
  - packages/ai-parrot-server/tests/test_admin_ui_serving.py
  - packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
  markers: none
- kind: vitest
  cwd: packages/ai-parrot-server/ui
  tests:
  - src/lib/sdk/agenttalk-transport.test.ts
  - src/lib/sdk/agenttalk-widget.test.ts

### Test Data / Fixtures

Use synthetic SSE byte chunks, JSON responses, abort-aware fetch doubles,
an auth exclusion fixture and a built SDK test asset. Browser integration uses
a deterministic fixture endpoint, with no external LLM or real token required.

## 5. Acceptance Criteria

- [ ] AC1. Include one classic script and create a widget for any accessible
  AgentTalk agent. No host dependency install or CSS import.
- [ ] AC2. Toolbar matches the supplied v7 visual reference: compact vertical
  edge attachment, icon buttons, hover/active appearance, tooltips and motion.
  It moves with the open panel, and accepts additional actions and panels.
- [ ] AC3. An arbitrary host button can call open(), close() or toggle() while
  the toolbar remains available. Both triggers control the same conversation.
- [ ] AC4. Send multiple turns with consistent session ID; display incremental
  Markdown, table, tool status and suggestions; append current context; stop,
  retry, reset and destroy with correct cancellation and state.
- [ ] AC5. Same-origin cookie auth, bearer callback and host transport work;
  errors are actionable and no secret leaks or unauthorized access occurs.
- [ ] AC6. Exact versioned SDK route works from installed wheel even with admin
  UI disabled. SDK asset has JS MIME and appropriate cache behavior.
- [ ] AC7. Host style and markup remain isolated; keyboard, touch, reduced motion
  and focus work; untrusted Markdown cannot execute code. No duplicate floating
  panels per instance, no cross-instance state leakage.
- [ ] AC8. Standalone example and documentation show both triggers, toolbar
  extensibility, auth integration and current-context callback.
- [ ] AC9. `ParrotAgentTalk.markdownToHtml(markdown)` renders AgentTalk Markdown
  directly into host elements, including normalized tables, lists and code,
  without widget initialization or authentication. Returned HTML is sanitized
  on every path and the same renderer is used by the chat panel.

## 6. Codebase Contract

Verified against local HEAD `0f5fc5522b` (unsynced dev).
The two HTML extraction references are untracked local user files; their
anchors are observational and must be captured in task packets or committed
before worktree implementation. They are not implementation edit sites.

### Verified Imports and Existing Class Signatures

| Verified symbol | Source |
|---|---|
| AgentTalk.post(), SSE framing and event order | packages/ai-parrot-server/src/parrot/handlers/agent.py:2379, 2421, 3904–3908, 4075, 4104, 4128 |
| AgentTalk route registration | packages/ai-parrot-server/src/parrot/manager/manager.py:2905–2906 |
| `markdownToHtml(markdown, options): string` | packages/ai-parrot-server/ui/src/lib/utils/markdown.ts:252; fallback at 270 needs sanitization |
| AgentChat uses the shared Markdown utility for answer content | packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.svelte:541 |
| `parseSseBlock(block): ConnectionEvent \| null` | packages/ai-parrot-server/ui/src/lib/api/connections.ts:56; specific to connections |
| `streamChatWithAgent(...)` | packages/ai-parrot-server/ui/src/lib/api/stream.ts:179; legacy NUL parser and SPA auth/config |
| `_dist_dir() -> Path` | packages/ai-parrot-server/src/parrot/server/ui/serving.py:51 |
| `_register_auth_exclusions_on_startup(app, patterns)` | packages/ai-parrot-server/src/parrot/server/ui/serving.py:98 |
| `setup_admin_ui(app, *, prefix, mount_root) -> bool` | packages/ai-parrot-server/src/parrot/server/ui/serving.py:232; early config gate at 279 |
| Vite SPA build and alias config | packages/ai-parrot-server/ui/vite.config.ts:48–84 |
| Package data | packages/ai-parrot-server/pyproject.toml:151 |
| Release build | .github/workflows/release.yml:340 |
| Local chat markup, CSS, transport and lifecycle | examples/auth_ui/verizon_visits_executive_narrative_15.html:77–110, 203–216, 982–1117 |
| Local toolbar CSS, DOM, panel toggle | examples/auth_ui/ask-the-data-dashboard-v7.html:165–173, 405–410, 489–504 |
| Auth integration proposal | sdd/proposals/standalone-html-auth-sdk.proposal.md:115–151 (FEAT-1067) |

### Integration Points

Existing connection SSE helper is event-specific; existing chat stream parser
handles legacy framing and couples fetch to SPA auth. Extract the example's
AgentTalk SSE behavior with explicit terminal validation instead of importing
SPA authentication state. The browser Markdown helper is reusable, with final
strict sanitization for the widget. Canonical SDK URL is served by existing
aiohttp app startup, and wheel packaging is already configured for dist/*.

### Does NOT Exist (Anti-Hallucination)

The searches `rg 'AgentTalkWidget|ParrotAgentTalk|setup_agenttalk_sdk|consumeAgentTalkResponse' packages/ai-parrot-server --glob '!pnpm-lock.yaml'`
returned no results. There is no verified standalone AgentTalk widget,
independent AgentTalk response reader or SDK route in server source. FEAT-1067
is an accepted proposal, and its standalone auth SDK is a planned integration.

### Edit Sites (Blueprint Anchors)

Verified against: 0f5fc5522b

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.css | CREATE | — | — | — |
| packages/ai-parrot-server/ui/vite.agenttalk.config.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/package.json | MODIFY | `"build": "pnpm generate && vite build",` | package.json:12 | 1 |
| packages/ai-parrot-server/src/parrot/server/ui/serving.py | MODIFY | `def setup_admin_ui(` | serving.py:232 | 1 |
| packages/ai-parrot-server/src/parrot/manager/manager.py | MODIFY | `setup_admin_ui(self.app)` | manager.py:3193 | 1 |
| examples/agenttalk_standalone.html | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

Ladder: reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 4 · deferred 2 · est. new LOC 815

### Worktree Strategy

One feature worktree based on dev after the source references and this
specification are published. M1 and M3 can prepare contracts independently,
M2 depends on M1 and M4 on the public bundle. Serial integration of shared
build and serving files with FEAT-1067. No changes to the supplied local
HTML references during the draft. Re-verify edit sites against synchronized base.

### Patterns to Follow

Browser TypeScript strict, Shadow DOM and native events; no Svelte store
dependency for the standalone entry. Existing Vite and pnpm infrastructure
with declared dependencies. Python serving is aiohttp async and type-hinted.

### Known Risks / Gotchas

- Requests may complete on the server after AbortController cancels the client.
  Never silently replay and tell the user when retry could duplicate a turn.
- The auth SDK proposal and this feature share Vite and serving locations;
  coordinate stable asset URLs and exact exclusions when both are implemented.
- Browser CSP, iframe sandbox and CORS can constrain cross-origin embedding;
  document settings and test configured deployments.
- Host scripts and host panels run in the same document. Shadow DOM isolates
  styling and component state; it is not a security sandbox.
- Preserve the reference toolbar look while making touch, keyboard and narrow
  layout usable. A host can choose toolbar=false if another widget owns the edge.

### External Dependencies

Already declared in packages/ai-parrot-server/ui/package.json:
vite, typescript, marked, dompurify, vitest, jsdom. No additions.

### Known Shortcuts

None.

## Consequences

<!-- decision-audit: input_digest=sha256:dde8e7df1bc8af09db4b89426fe876a588025d8852f13249b0c32ed90d5997fe evaluation_digest=sha256:eb7840c278f8180b9faa2f33c7a0ccc2f0716a6503d6674d817e13dff45375bf rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/agenttalk-standalone-sdk.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: agenttalk, authentication, chat-widget, javascript, sse, standalone-html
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
      "server"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "agenttalk",
      "authentication",
      "chat-widget",
      "javascript",
      "sse",
      "standalone-html"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/agenttalk-standalone-sdk.spec.md"
    }
  ],
  "evaluation_digest": "sha256:eb7840c278f8180b9faa2f33c7a0ccc2f0716a6503d6674d817e13dff45375bf",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:dde8e7df1bc8af09db4b89426fe876a588025d8852f13249b0c32ed90d5997fe",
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

- [x] Both launch modes coexist (user confirmed 2026-12-21): floating right toolbar and public API invoked by arbitrary host button.
- [x] Toolbar design source is ask-the-data-dashboard-v7.html, including additional buttons/panels.
- [x] Expose Markdown-to-HTML conversion independently of the widget for host-owned DIVs (user confirmed 2026-12-21).
- [ ] Confirm release version during review; draft uses next server release.
- [ ] Before phase 2, reconcile diverged dev and ensure both local example references
  are available to implementation worktrees. FEAT-1067 already holds local
  auth proposal identity; FEAT-1068 is the separately reserved chat ID.

## 9. Design Research Cross-Check

Skipped. Direct request with two supplied local source references; no independent
accepted exploration document for the widget. Source and adjacent FEAT-1067
proposal reviewed in this run.

## 10. Documentation

- **Policy**: required
- **Pages**:
  - wiki/server/agenttalk-standalone-sdk.md — create: embedding, programmatic
    triggers, toolbar actions/panels, lifecycle, authentication adapter,
    context, deployment CORS/CSP, supported response framing, wheel serving,
    standalone `markdownToHtml` usage in custom elements, safe content policy,
    and example host CSS for Markdown tables and code blocks.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-21 | Codex | Draft extraction, extensible edge toolbar and public controls |
| 0.2 | 2026-12-21 | Codex | Public standalone Markdown-to-HTML renderer shared with the chat panel |
