---
title: Standalone AgentTalk JavaScript SDK
summary: Embed the AgentTalk chat widget and render safe Markdown in a plain HTML host.
---

# Standalone AgentTalk JavaScript SDK

## Purpose

The standalone SDK is one classic browser script that gives any HTML page an AgentTalk
chat panel, with no npm install, no host framework and no second stylesheet. Use it when
a page outside the AI-Parrot admin UI needs to ask an agent questions, or when a host
dashboard needs to render an AgentTalk Markdown answer in its own elements.

The SDK has two parts that share one renderer:

- **Chat widget** (`ParrotAgentTalk.create()`): a Shadow DOM chat panel with an optional
  right-edge toolbar. Nothing is sent over the network until `send()` is called, or the
  user submits a question in the panel.
- **Markdown helper** (`ParrotAgentTalk.markdownToHtml()`): a synchronous function that
  returns a sanitized HTML fragment. It needs no widget, no authentication and no network
  access.

The bundle is served by the AI-Parrot server at
`/sdk/agenttalk/v1/agenttalk.js`. It talks to the existing AgentTalk chat endpoint,
`POST /api/v1/agents/chat/{agent}`; it does not add a new server API.

Companion authentication work is not part of this SDK. The accepted FEAT-1067 proposal
([`standalone-html-auth-sdk.proposal.md`](https://github.com/phenobarbital/ai-parrot/blob/0f5fc5522bd887c307eebc4cd10bd9fd03d7b1a3/sdd/proposals/standalone-html-auth-sdk.proposal.md))
and the FEAT-1069 formal spec
([`standalone-html-auth-sdk.spec.md`](https://github.com/phenobarbital/ai-parrot/blob/5c4e706f673a88f146aee0ef44308f98e7d3f029/sdd/specs/standalone-html-auth-sdk.spec.md))
describe a planned TrocAuth-compatible auth SDK. That SDK is not shipped by this page's
feature. The widget accepts any host credential source through `getAccessToken` or
`request`, so it does not depend on that SDK.

## Public API

Loading the script defines one global, `window.ParrotAgentTalk`, with four members.

| Member | Signature | Behavior |
|---|---|---|
| `create` | `create(options: WidgetOptions): AgentTalkWidget` | Validates `options` synchronously, mounts an isolated (Shadow DOM) widget and returns it. Makes no request. |
| `markdownToHtml` | `markdownToHtml(markdown: string \| null \| undefined): string` | Returns a sanitized HTML fragment. Synchronous. Creates no DOM and no widget. |
| `version` | `string` (`"1.0.0"`) | Version of the bundle. |
| `createWidgetSelection` | `createWidgetSelection(root: HTMLElement)` | Returns selection callbacks for the `.widget` elements under `root`. See Explain selected KPIs. |

### `markdownToHtml(markdown)`

- Returns `""` for `null`, `undefined` or `""`.
- Throws `TypeError` for any other non-string input.
- Returns `""` when the browser cannot sanitize (DOMPurify unsupported) or when rendering
  throws. It never returns the raw input as HTML.
- Accepts accumulated streaming text; call it again with the longer string each time.
- Injects no styles, scripts or wrapper elements beyond the Markdown output itself.

Tables are wrapped in `<div class="chat-table-wrapper">`. The output keeps only these
tags: `p`, `br`, `h1`–`h6`, `ul`, `ol`, `li`, `strong`, `em`, `b`, `i`, `del`, `code`,
`pre`, `blockquote`, `a`, `hr`, `table`, `thead`, `tbody`, `tr`, `th`, `td`, `div`. The
allowed attributes are `href`, `title`, `class`, `align`, `colspan` and `rowspan`. No
`style`, `id`, `name`, `src`, `srcset` or event-handler attributes survive. Only the classes
`chat-table-wrapper` and `language-*` are kept. Inside the widget, links open in a new tab.

### `create(options)` and the `AgentTalkWidget` instance

`create()` throws an `Error` named `AgentTalkError` with the message
`The AgentTalk configuration is invalid.` when an option is invalid. The error's name
is `AgentTalkError`, but the class itself is not exported on the global. Check
`error.name` and show `error.message`.

| Method | Behavior |
|---|---|
| `open()` | Shows the chat panel and focuses the composer. Selects AgentTalk even when a host panel is open. |
| `close()` | Hides the active surface and keeps the session. An active turn keeps running to completion. |
| `toggle()` | Opens AgentTalk if it is not the active panel, otherwise closes it. |
| `send(question)` | Sends one turn. Resolves when the turn finishes, succeeds or fails. See the failure note in Gotchas. |
| `newConversation()` | Aborts any in-flight turn, clears the transcript and starts a new session ID. |
| `stop()` | Aborts the in-flight turn. The partial answer is kept and a Retry is offered. |
| `destroy()` | Aborts any turn, runs host panel cleanups, removes listeners and removes the host element. Idempotent. |
| `addAction(action)` | Adds a host toolbar button. Returns a function that removes it. |
| `addPanel(panel)` | Adds a host toolbar panel and calls `render` at once. Returns a function that removes it. |
| `openPanel(id)` | Selects a panel by ID. Throws `Error` for an unknown ID or an action ID. The reserved ID `agenttalk` selects the chat panel. |

`send()` rejects (instead of resolving) in three cases: a non-string argument (`TypeError`),
an empty question after trimming (`AgentTalkError` with the configuration message), and a
turn already in progress or a destroyed instance (`Error`). A failed model or network turn
is not a rejection.

`addAction()` and `addPanel()` throw `Error` for a duplicate ID, an ID that is not
`[A-Za-z][\w-]{0,63}`, the reserved ID `agenttalk`, an invalid label (1–120 characters), a
missing callback, or a call after `destroy()`. `addPanel()` rethrows any error from `render`
after removing the panel it had added.

## Configuration & Parameters

### Loading the bundle

```html
<script src="https://agents.example.com/sdk/agenttalk/v1/agenttalk.js"></script>
```

Use the origin of the AI-Parrot server. For a same-origin page, a relative `src` works.

### `WidgetOptions`

| Option | Type | Default | Rules |
|---|---|---|---|
| `agent` | `string` | required | Non-blank, at most 200 characters, no surrounding whitespace, no control characters. Sent as one URL path segment (`encodeURIComponent`). |
| `apiBase` | `string` | required | An absolute URL. `https:` is allowed. `http:` is allowed only for `localhost`, `127.0.0.1`, `[::1]` or the page's own origin. No username, password, query or hash. A path prefix is kept (`https://host/prefix` calls `https://host/prefix/api/v1/agents/chat/{agent}`). |
| `title` | `string` | `"AgentTalk"` | At most 120 characters. |
| `subtitle` | `string` | none | At most 120 characters. Second, smaller header line, for example the report name. |
| `placeholder` | `string` | `"Ask a question"` | At most 120 characters. |
| `welcome` | `string` | none | At most 2000 characters. Shown above the suggestions until the first question. |
| `suggestions` | `string[]` | `[]` | At most 8 items, each at most 120 characters. Shown as full-width buttons. |
| `getContext` | `() => {text: string} \| null` | none | Called on every `send()`. Non-blank `text` is appended to the query (see Context). |
| `getAccessToken` | `() => Promise<string \| null>` | none | Bearer token source. Mutually exclusive with `request`. |
| `request` | `(url: string, init: RequestInit) => Promise<Response>` | none | Host request adapter. Mutually exclusive with `getAccessToken`. |
| `timeoutMs` | `number` | `120000` | Silence timeout, greater than 0 and at most `3600000`. Reset by every byte received (see Response framing). |
| `toolbar` | `boolean` | `true` | Shows or hides the whole right-edge toolbar. |
| `accentColor` | `string` | theme blue | `#rgb` to `#rrggbbaa`, or an `rgb()`, `rgba()`, `hsl()` or `hsla()` value. |
| `panelWidth` | `number` | `380` | CSS pixels, from 240 to 1200. The panel is clamped to the viewport. |
| `zIndex` | `integer` | `2147483000` | From 0 to 2147483647. |
| `onOpenChange` | `(open: boolean) => void` | none | Called when the surface opens or closes, and on `destroy()` if it was open. Not called when switching between panels. |
| `infographic` | `StandaloneInfographicOptions` | none | Opt-in Create infographic panel. Takes the selection callbacks `getWidgets`, `getContext`, `onSelectionModeChange` and `onWidgetsChanged`. See [the infographic page](agenttalk-standalone-infographic.md). |
| `explain` | `Pick<StandaloneInfographicOptions, "getWidgets" \| "getContext" \| "onSelectionModeChange" \| "onWidgetsChanged">` | none | Opt-in Explain panel that uses the same four callbacks. Works without `infographic`. Its `getContext` falls back to the top-level one. See Explain selected KPIs. |

Passing both `request` and `getAccessToken` throws the configuration error.

### Credentials

Choose one of three modes.

1. **Same-origin cookie session** (default). Omit `getAccessToken` and `request`. Requests
   use `credentials: "same-origin"`, so the page's cookies are sent to same-origin
   endpoints only. No `Authorization` header is added.
2. **Bearer callback** (`getAccessToken`). Called before each POST. A returned non-null
   token is sent as `Authorization: Bearer <token>` to the configured `apiBase` only. The
   token must be printable ASCII, otherwise the turn fails with a configuration error. A
   rejected callback fails the turn as unauthorized. A `null` result sends no header.
3. **Host request adapter** (`request`). The widget calls
   `request(url, init)` with the validated endpoint, a `RequestInit` (POST, JSON body,
   `Accept: text/event-stream`, `credentials: "same-origin"`, `redirect: "error"`) and the
   abort signal. The adapter owns authentication and must respect the signal. It may
   return a streaming `Response`. The widget reads its body and does not add an
   `Authorization` header in this mode.

Never put a token, password or client secret in the page source, a URL or the
transcript. Tokens are passed only to the request and are not stored by the widget.

### Explain selected KPIs

The `explain` option adds an **Insights** toolbar panel above **Create Infographic** when both are enabled. The reader checks one KPI, a subset or
all of them on the report, and the configured agent explains the values on screen. Explain is
optional and independent: set `explain` alone for Explain only, or pass the same object as
`infographic` to share one selection between Explain and the infographic panel.

The report marks each KPI with a `.widget` element. `ParrotAgentTalk.createWidgetSelection(root)`
(also exported on the global) reads these attributes under `root`:

- `data-widget-id` and `data-widget-title`, both required. A missing value makes the whole
  list unreadable, so the panel shows "Could not read dashboard widgets."
- `data-widget-value`, plain text or serialized JSON. Without it, a `table` inside the
  `.widget` is serialized row by row and cell by cell. A `.widget` with neither makes the whole
  list unreadable in the same way.

The adapter prepends a checkbox to each `.widget`. Call `refresh()` after replacing the report
content. The same adapter object is used for both actions, so one checkbox per KPI drives the
infographic and Explain panels.

Explain works like this:

1. Opening the panel turns on selection mode (`onSelectionModeChange(true)`) and starts with
   **no** KPIs selected. Checking KPIs and opening or closing the panel send nothing. The
   panel subscribes to `onWidgetsChanged` only while it is visible; closing it or switching to
   chat releases that subscription and the checkboxes.
2. Readers can enter an optional question or focus for the explanation. **Explain selected** takes the snapshot synchronously at submit. It re-reads the widgets,
   keeps the selected IDs in report order, reads `getContext()` and then builds the question.
   The selected values and filters are the ones on screen at that moment.
3. The submit stops without sending, and shows a message, in these cases:
   - A checked KPI is no longer on the report: "The dashboard widgets changed. Review the
     selection and click Explain selected again." The list is updated for review.
   - A selected KPI has no value: "No data is available for: <titles>. Adjust the selection
     and try again." Explain never drops or truncates a selected KPI to get around this.
   - The filter callback throws or returns something other than `{text: string}`: the panel
     shows the callback's message or "Could not read dashboard filters."
   - A chat turn is already running: "Could not send the question. Wait for any current
     request, then try again."
4. Otherwise the question is one string: the fixed instruction (plain language, distinguish
   facts from interpretation, no invented definitions), then a newline and one JSON object.
   The object includes `focus` when the reader enters text. It has `filters` (the `getContext()` text, omitted when empty) and `widgets`, one
   entry per selected KPI with its `id`, `title` and `context`, plus `dataset`, `metrics` and
   `dimensions` when the descriptor supplies them. When the page has a `lang` attribute, the
   instruction adds "Answer in the report language: <lang>."

**Selected data is sent to the configured chat agent.** Each Explain submit sends the selected
KPIs' values, the serialized data each `.widget` provides (for example all series, columns and
rows of a table) and the filter text to the agent named by `agent`, as the turn's question on
the server. The page is never scraped, and unchecked KPIs are not included. The transcript
shows `Insights: <titles>` followed by the optional focus, and the answer streams beneath it.

Follow-up questions are ordinary chat turns. They use the same session, so the agent keeps the
Explain answer as context, and they get the top-level `getContext()` text as usual.

**Retries.** A Retry on an Explain turn replays the exact question built at submit, including
the original filters and values, with a new message ID and the same session. It does not read
the report or `getContext()` again. A new Explain submission reads fresh data. A Retry on an
ordinary chat turn rebuilds the question and calls `getContext()` again. If the server
rejects an Explain question as too large (HTTP 413), the widget shows "Select fewer widgets and
try again." and offers no Retry. Nothing is resent automatically; the reader must change the
selection and submit again.

Example opt-in configuration for a host that shows the same KPI report to a signed-in user,
with one selection adapter shared by both panels:

```html
<main id="report">
  <section class="widget" data-widget-id="cover-store-visits" data-widget-title="Store visits"
           data-widget-value='{"value":"4,910","detail":"2,810 stores, 111 IFLs"}'>
    <!-- KPI content -->
  </section>
</main>
<script src="https://agents.example.com/sdk/agenttalk/v1/agenttalk.js"></script>
<script>
  const report = document.getElementById("report");
  const apiBase = "https://agents.example.com";
  const agent = "analyst";
  // Live label of the report on screen. Read at every send and at every Explain submit.
  const getContext = () => ({ text: currentPeriodLabel() + " · " + currentScopeLabel() });

  const selection = ParrotAgentTalk.createWidgetSelection(report);
  const dashboardWidgets = { ...selection, getContext };
  const widget = ParrotAgentTalk.create({
    apiBase,
    agent,
    getContext,
    infographic: dashboardWidgets,
    explain: dashboardWidgets,
  });
  // currentPeriodLabel() and currentScopeLabel() are host functions, for example
  // "December 2026" and "Overall". A signed-in host usually passes getAccessToken or request
  // here (see Credentials); the Verizon example uses a request adapter.
</script>
```

The labels are host functions. `currentPeriodLabel()` should return the period on screen,
for example `"December 2026"`, and `currentScopeLabel()` the scope, for example `"Overall"`.
Their joined text becomes the `filters` field, for example `"December 2026 · Overall"`.

The Verizon executive narrative example
([`examples/auth_ui/verizon_visits_executive_narrative.html`](../../examples/auth_ui/verizon_visits_executive_narrative.html))
uses this pattern, with a bearer-token request adapter and the signed-in `agent.api_base`.

An acceptable answer for the Store visits card, with the period and scope taken from the
filters, looks like this:

> In December 2026, the report recorded 4,910 store visits across 2,810 stores. A store can be
> visited more than once, so the two counts answer different questions. The card also lists
> 111 IFLs; it doesn't define that term.

**The card does not define IFL.** Explain sends only the instruction, the filters and the
selected values, and the instruction says not to invent definitions. So the answer may note that the
card does not define the term, though the SDK does not ask for that explicitly. To have the agent explain IFL, put the definition in the
configuration of the agent named by `agent`, not in `getContext()` or the `.widget` markup. The
agent uses the report language from the `lang` attribute, as described above.

### Context

`getContext()` is called once per turn, including a Retry. A non-blank `text` is appended to the
question sent to the server as:

```text
<question>

Context:
<text>
```

The transcript shows only the question, not the appended context. A `null` return, an
empty text or a thrown error does not send extra context. A thrown error fails the turn
with the configuration message.

The Explain panel does not use this append. It reads `explain.getContext`, or the top-level
`getContext` when that is omitted, at each **Explain selected** submit, and puts the text in the
`filters` field of the Explain question (see Explain selected KPIs). A `null` return or an empty
text omits `filters`. A frozen Explain Retry reuses the filters captured at submit and does not
call the callback again.

### Session and request fields

Each turn sends this JSON body:

```json
{
  "query": "<question with optional context>",
  "output_format": "json",
  "session_id": "<server session ID, or a random conversation ID>",
  "stream": true,
  "stream_format": "sse",
  "message_id": "<random per turn>"
}
```

The conversation ID is random per widget conversation and changes on `newConversation()`.
The widget switches to the server's `metadata.session_id` from the last successful turn
of the same conversation. A turn never replays automatically: one user action is one POST.

### Response framing

The transport reads the response by `Content-Type`:

| Content-Type | Mode | Success requires |
|---|---|---|
| `text/event-stream` | SSE | A `message` event followed by `done`. |
| `application/json` | JSON | One JSON object. Its `output` or `response` text is shown, or a plain value or structured JSON is shown as text. |
| anything else | Legacy NUL-separated | A valid envelope trailer after the `\n\0` separator. |

SSE events handled: `chunk` (text delta), `tool_event` (`started`, `finished` or `failed`
with a tool name), `message` (final envelope, once), `suggestions`, `auth_required`
(terminal), `done` (terminal, needs a prior `message`) and `error` (terminal). Comments and
heartbeats count as activity. Unknown events are ignored. An `auth_required` event never
opens a URL. A stream that ends without `done` is a malformed failure.

A successful turn needs a non-blank answer, taken from `output` or `response` in the final
envelope or, if absent, from the accumulated text. An empty answer is a failure; the widget
never reports success for it.

### Error categories shown to the user

The widget shows a fixed message for each category. Raw upstream detail is never shown.

| Category | Shown message | When |
|---|---|---|
| `config` | The AgentTalk configuration is invalid. | Invalid options, empty question, failing `getContext`. |
| `unauthorized` | Your session is not authorized for this agent. Sign in again, then retry. | HTTP 401, or `getAccessToken` rejects. |
| `forbidden` | Your account does not have access to this agent. | HTTP 403. |
| `not-found` | This server does not have the requested agent. | HTTP 404. |
| `rate-limited` | Too many questions in a short time. Wait a moment, then try again. | HTTP 429. |
| `auth-required` | The agent needs an extra authorization that this chat cannot collect. | `auth_required` event or trailer. |
| `bad-request` | The agent rejected the request. | Other 4xx. |
| `server` | The agent could not answer right now. | HTTP 5xx, or an `error` event. |
| `malformed` | The agent response was incomplete or invalid. | Bad frame, unknown terminal state, EOF without `done`. |
| `timeout` | The agent took too long to answer. | No bytes within `timeoutMs`. |
| `network` | The agent could not be reached. Check your connection. | Fetch failure, unreadable body. |
| `stopped` | The answer was stopped. | `stop()`, `newConversation()` or `destroy()` during a turn. |
| `redirect` | The agent request was redirected, which is not allowed. | A 3xx or redirected response that the adapter returns to the widget. |
| `empty` | The agent sent an empty answer. | No answer text in a complete turn. |

## Usage Examples

### Classic script with an external button

```html
<button id="ask" type="button" aria-expanded="false">Ask the analyst</button>
<script src="https://agents.example.com/sdk/agenttalk/v1/agenttalk.js"></script>
<script>
  const chat = ParrotAgentTalk.create({
    apiBase: "https://agents.example.com",
    agent: "analyst",
    title: "Ask the analyst",
    welcome: "Ask a question about the current report.",
    suggestions: ["Summarize this period", "Show the top regions"],
    getContext: () => ({ text: "Reporting period: " + currentPeriod() }),
    toolbar: true,
    onOpenChange: (open) => {
      document.getElementById("ask").setAttribute("aria-expanded", String(open));
    }
  });
  document.getElementById("ask").addEventListener("click", () => chat.open());
</script>
```

`currentPeriod()` is a host function. The example uses same-origin cookies; for a
cross-origin API see the bearer and adapter examples below.

### Programmatic questions

```js
const chat = ParrotAgentTalk.create({ apiBase: window.location.origin, agent: "analyst" });
chat.open();
chat.send("Which region grew fastest?").catch((error) => {
  // Only invalid input or a busy or destroyed instance rejects. Network and model failures
  // are shown in the widget's status line and Retry button instead.
  console.warn(error.message);
});
```

### Toolbar action and host panel

```js
const removeExport = chat.addAction({
  id: "export",
  label: "Export report",
  icon: "↓",
  onClick: () => exportReport()
});

chat.addPanel({
  id: "report-context",
  label: "Report context",
  icon: "☷",
  render: (container) => {
    const value = document.createElement("p");
    value.textContent = currentPeriod();
    container.append(value);
    return () => {
      // Runs when the panel is removed or the instance is destroyed.
    };
  }
});

// Later: remove the action and close the panel if it is active.
removeExport();
```

Host panels are trusted host DOM. Build them with `createElement` and `textContent`; never
pass model output to `render`.

### Host Markdown in a custom element

```html
<div id="agent-answer"></div>
<script src="https://agents.example.com/sdk/agenttalk/v1/agenttalk.js"></script>
<script>
  const markdown = "## Summary\n\n- **42** completed visits\n- Sales increased 8%";
  document.getElementById("agent-answer").innerHTML = ParrotAgentTalk.markdownToHtml(markdown);
</script>
```

No widget is created, so no request, authentication or toolbar is involved. During
streaming, call `markdownToHtml()` on the accumulated text each time it grows.

### Bearer callback from a host auth state

```js
const chat = ParrotAgentTalk.create({
  apiBase: "https://agents.example.com",
  agent: "analyst",
  getAccessToken: async () => {
    // hostAuth is the host's own auth module. Return null for an anonymous session.
    return hostAuth.currentAccessToken();
  }
});
```

Cross-origin bearer calls need the server to allow the page origin and the
`Authorization` header (see Configuration & Parameters, CORS).

### Host request adapter

```js
const chat = ParrotAgentTalk.create({
  apiBase: "https://agents.example.com",
  agent: "analyst",
  request: (url, init) => hostAuth.fetch(url, init)
});
```

The adapter must honor `init.signal`, must not follow redirects for credentialed requests,
and must return the server's response unchanged so the widget can read the stream.

### Teardown

```js
function teardown() {
  chat.destroy();   // aborts a turn, runs panel cleanups, removes the host element
}
```

### Standalone example

[`examples/agenttalk_standalone.html`](../../examples/agenttalk_standalone.html)
shows an external Ask button, the default toolbar, one extra action, one host panel, a live
context callback, teardown and a host `div` filled by `markdownToHtml()`. It has no
credentials. Its comments show where to wire `getAccessToken` or `request`.

### Host CSS for Markdown tables and code

The widget's own panel styles live in its Shadow DOM and cannot be restyled from the host.
For Markdown you render into your own elements, style the output with host rules scoped to
your container. These rules mirror the widget's panel styles:

```css
.agent-answer .chat-table-wrapper {
  max-width: 100%;
  overflow-x: auto;
}
.agent-answer .chat-table-wrapper table {
  border-collapse: collapse;
}
.agent-answer .chat-table-wrapper th,
.agent-answer .chat-table-wrapper td {
  padding: 4px 6px;
  border: 1px solid #d0d5dd;
  text-align: left;
}
.agent-answer pre {
  overflow-x: auto;
  padding: 6px 8px;
  border-radius: 6px;
  background: #101828;
  color: #f2f4f7;
}
.agent-answer code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
}
```

Output has no inline styles, so host CSS is the only styling for these elements.

## Gotchas

### Failures are shown in the widget, not thrown from `send()`

`send()` resolves when a turn fails. Network, timeout, stop, server, auth and empty-answer
failures do not reject the promise. The widget shows the failure message in its status line
and offers **Retry**. The SDK exposes no failure callback or status getter, so a host that
needs to know whether a turn succeeded cannot learn it from the returned promise. Use the
widget UI, or treat a resolved `send()` as "the turn finished".

### Retry can duplicate a question

Retry is not offered after an authorization interruption that the server marks
`retry_safe: false`. Otherwise Retry sends the same question again as a new turn with a new message ID and the same
session. A turn the server already saved will be saved again. The transcript shows this
notice before the retry: "Retrying can duplicate a question the server may already have
saved." The transport never replays a POST on its own, and a network failure does not
trigger a retry.

### Redirects surface as network errors

The widget sends `redirect: "error"`. A cookie session that redirects a POST to a login
page therefore fails at fetch, and the user sees the `network` message, not the `redirect`
message. The `redirect` message appears only when a host adapter returns a redirected or
3xx response to the widget.

### Lifecycle and generations

- `newConversation()` aborts the in-flight turn and invalidates its late events, so no
  output from the old turn reaches the new transcript.
- `close()` keeps the session and lets the active turn finish. `stop()` aborts it.
- `destroy()` aborts the turn, runs each host panel cleanup inside its own `try`/`catch` (a
  throwing cleanup logs a warning and does not stop the rest of teardown), removes listeners,
  removes the host element, and calls `onOpenChange(false)` if the surface was open. After
  `destroy()`, `open()`, `close()`, `toggle()` and `newConversation()` do nothing; `send()` and
  `addAction()`/`addPanel()` throw.
- Only one turn runs per instance. A second `send()` while one is running rejects. A
  submitted question while a turn is running shows "Wait for the current answer to finish, or
  press Stop." and is not sent.

### Silence timeout, not total time

`timeoutMs` (default 120 seconds) is a silence timer. Each byte received, including
heartbeat comments, restarts it. A long answer that keeps streaming does not time out.

### `toolbar: false` hides host actions and panels too

The toolbar contains the host-added buttons. With `toolbar: false`, `addAction()` and
`addPanel()` still work, but their buttons are hidden. Drive them from host controls through
`open()`, `close()`, `toggle()` and `openPanel(id)`.

### Safe HTML, and what Shadow DOM does not do

- Every user, context and host string is written with `textContent`. The widget's Markdown
  output is sanitized twice, once by the shared renderer and once by DOMPurify with the
  allowlist above. Remote images, SVG, MathML, forms, inline styles and event handlers are
  removed. Links keep `href` only for `http:`, `https:`, `mailto:` and relative URLs.
- The Shadow root is created in `open` mode. Shadow DOM keeps styles and DOM scoped; it is not
  an access-control boundary. Host scripts on the same page can reach the widget's DOM.
- Host panels run in the page document with full access to it. Do not pass model output to a
  panel's `render` function, and do not put secrets into host panels.

### Content Security Policy

- `script-src` must allow the origin that serves `agenttalk.js`.
- `connect-src` must allow the `apiBase` origin. For an adapter, the adapter's `fetch` is
  still subject to `connect-src`.
- `style-src`: the widget injects its stylesheet as one `<style>` element. If the page's CSP
  does not allow inline styles, the bundle applies the nonce of the first `script[nonce]`
  element in the document to that `<style>`. Put the same nonce on the SDK `<script>` tag and
  allow it in `style-src`. Without a nonce or `'unsafe-inline'`, the browser blocks the
  widget's stylesheet and the widget renders unstyled.
- The widget sets a few custom properties through `element.style` (for example the accent
  color and panel width). CSSOM writes are not blocked by `style-src`.
- Markdown rendered with `markdownToHtml()` into host elements contains no `<style>`, no
  `style` attributes and no scripts. It needs no nonce.
- This page documents the widget in the top-level document. Embedding it in a sandboxed
  iframe is not covered here.

### CORS for cross-origin hosts

Same-origin pages need nothing. For other origins, note that the server is not closed by
default: the AgentTalk handler is a Navigator `BaseView`, and Navigator registers CORS for
every non-static route with a default `"*"` rule that allows credentials and all methods and
headers. That default lets any web origin call the endpoint from a browser, with the user's
cookies if the browser sends them. Authentication still applies, but the CORS rule does not
restrict which pages may call.

Set `AGENTTALK_CORS_ORIGINS` to restrict the AgentTalk chat views (and the views derived from
them) to known hosts (other origins get a 403; same-origin and non-browser calls still run), for
example `https://reports.example.com,https://portal.example.com`.
Use `none` to refuse every cross-origin browser call. Unset or blank keeps the open default,
and `*` in the list is ignored. The setting covers these views only and does not replace
authentication. A refused response still carries the default CORS headers, with no agent data. A proxy in front of the server must pass
the preflight and allow `Content-Type`, `Accept` and, for bearer calls, `Authorization`.
The widget sends `credentials: "same-origin"`, so cross-origin cookies need a host adapter that
sets `credentials: "include"` itself.

Do not widen the auth exclusions to make a conversation work.

### Packaging and serving

- The bundle is built by `pnpm build` in `packages/ai-parrot-server/ui`. The build script runs
  the SPA build, then the SDK build (`vite.agenttalk.config.ts`), which writes
  `dist/agenttalk.js` as one IIFE with the global `ParrotAgentTalk`. CSS is inlined into the
  bundle, so there are no separate stylesheets or chunks.
- The wheel ships `parrot/server/ui/dist/*`, so `agenttalk.js` is included when it was built
  before packaging. A source checkout without the build has no file to serve.
- Route: `GET` and `HEAD` `/sdk/agenttalk/v1/agenttalk.js`. Response: `Content-Type:
  application/javascript`, `Cache-Control: no-cache`, `X-Content-Type-Options: nosniff`.
  It is served whether or not the admin UI is enabled, and it is excluded from authentication
  by this exact path only. There is no directory listing and no wildcard.
- If the file is missing at startup, the route is not registered and the server logs an info
  message. The `/v1/` path is a stable URL, not a content hash, so caches revalidate on each
  load.

### Versioning

`ParrotAgentTalk.version` is `"1.0.0"` in this bundle. The URL segment `v1` names the public
major version. Do not depend on exact build contents beyond the documented API.

## Related

- [AgentTalk Streaming](agenttalk-streaming.md) — the server side of the chat endpoint, its
  SSE and chunked framings, headers and turn IDs.
- [AgentTalk Scoped Agents](agenttalk-scoped-agents.md) — how AgentTalk instances are scoped per
  tenant, agent, user and session.
- [Admin UI](admin-ui.md) — the admin SPA that shares the same server build pipeline.
- [Standalone HTML authentication SDK proposal (FEAT-1067)](https://github.com/phenobarbital/ai-parrot/blob/0f5fc5522bd887c307eebc4cd10bd9fd03d7b1a3/sdd/proposals/standalone-html-auth-sdk.proposal.md) — the accepted proposal for the companion auth SDK.
- [Standalone HTML authentication SDK spec (FEAT-1069)](https://github.com/phenobarbital/ai-parrot/blob/5c4e706f673a88f146aee0ef44308f98e7d3f029/sdd/specs/standalone-html-auth-sdk.spec.md) — the formal spec for that SDK.
- [Standalone SDK example](../../examples/agenttalk_standalone.html) — a working HTML page using every pattern above.
- [Standalone AgentTalk infographic](agenttalk-standalone-infographic.md) — the Create infographic panel that shares the selection adapter with Explain.
