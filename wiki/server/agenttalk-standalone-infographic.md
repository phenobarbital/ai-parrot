---
title: Standalone AgentTalk infographic panel
summary: Generate and save an infographic from selected dashboard widgets.
---

# Standalone AgentTalk infographic panel

## Purpose

The infographic panel is an opt-in toolbar action of the standalone AgentTalk SDK
([Standalone AgentTalk JavaScript SDK](agenttalk-standalone-sdk.md)). A host dashboard
describes its widgets and active filters, the user picks some widgets and asks for an
infographic, and the configured analyst agent builds one from the data it is authorized to
read. The result is shown in a sandboxed preview dialog and can be saved as an HTML file.

Use it when a dashboard built in plain HTML should let users turn the figures on screen into
a shareable, self-contained document. It is not a second SDK: the panel ships inside the same
`agenttalk.js` bundle and is enabled with one option on `ParrotAgentTalk.create()`.

What the panel does, in the order a user meets it:

1. Lists the widgets the host reports (and, when the host provides them, shows the host's own
   checkboxes while selection mode is active).
2. Lets the user set a title, template, theme, language and extra instructions. Template and
   theme come from the server catalogs; the default is "Automatic".
3. Sends one non-streaming AgentTalk request with `output_mode: "infographic"` for the
   configured agent. The agent queries its authorized datasets and calls the existing
   infographic render tool.
4. Opens a preview dialog with the signed HTML URL the server returns, in an iframe.
5. Saves the canonical HTML through the authenticated artifact download route when the user
   chooses Save.

The panel adds no endpoint, no credential store and no LLM call from the browser. Every request
goes through the same authenticated request path as the chat widget. The rest of this page
describes the code as merged in `packages/ai-parrot-server/ui/src/lib/sdk/`.

## Public API

The feature is enabled through the `infographic` member of `WidgetOptions`. Nothing else is
exported: the catalog, generation and download functions are internal to the SDK.

| Member | Signature | Behavior |
|---|---|---|
| `WidgetOptions.infographic` | `StandaloneInfographicOptions` | Enables the panel when present. Its absence leaves the chat widget unchanged. |
| `StandaloneInfographicOptions.getWidgets` | `() => readonly InfographicWidget[]` | Required. Called when the panel opens, on every refresh and at Generate. Must return the widgets as they are now. |
| `StandaloneInfographicOptions.getContext` | `() => {text: string} \| null` | Optional. Read at Generate. When omitted, the widget-level `getContext` is used. |
| `StandaloneInfographicOptions.onSelectionModeChange` | `(active: boolean) => void` | Optional. Called with `true` when the infographic panel becomes the visible panel and with `false` when it stops being visible, including when the widget is destroyed while it is visible. |
| `StandaloneInfographicOptions.timeoutMs` | `number` | Optional generation timeout. Default `300000`. Greater than 0, at most `3600000`. |

`InfographicWidget` describes one widget. Only the semantic fields leave the page:

| Field | Type | Rules |
|---|---|---|
| `id` | `string` | Required, non-blank, unique among the widgets returned by one call. The panel reconciles selection by this ID. |
| `title` | `string` | Required, non-blank. Shown in the panel as text. |
| `dataset` | `string` | Optional. The dataset name the agent should use. |
| `metrics` | `string[]` | Optional. Metric names. |
| `dimensions` | `string[]` | Optional. Dimension names. |
| `context` | `string` | Optional. Free-form description, for example a units note. |
| `selectionControl` | `HTMLInputElement` | Optional. A host checkbox kept in sync with the panel. It is never serialized. |

Invalid callback results (not an array, a widget without a valid ID or title, duplicate IDs,
wrong field types) make the panel show an actionable error. An invalid `timeoutMs` or
`onSelectionModeChange` makes `create()` throw the configuration error.

The reserved panel ID `infographic` exists only while the option is enabled, so
`openPanel("infographic")` selects the panel. The widget ID `agenttalk` stays reserved for the
chat panel.

The generated artifact is described by four fields the panel uses internally: `artifactId`,
`sessionId`, a verified `htmlUrl`, and the `template` and `theme` the agent reported when it
reported them. The page does not expose them to host code.

## Configuration & Parameters

### Enabling the panel

The panel uses the widget's own `apiBase`, `agent`, authentication option and session. Set
those as for the chat widget (see [the SDK guide](agenttalk-standalone-sdk.md#widgetoptions)),
then add `infographic`:

```js
const widget = ParrotAgentTalk.create({
  apiBase: window.location.origin,
  agent: "analyst",
  title: "Ask the Data",
  toolbar: true,
  getContext,
  infographic: { getWidgets, getContext, onSelectionModeChange }
});
```

`toolbar` must not be `false` if the user should reach the panel from the edge toolbar. With
`toolbar: false`, drive it from host controls with `openPanel("infographic")`.

### Authentication choices

The panel uses the same three modes as the chat widget. The mode is chosen once in
`create()`, and the infographic requests follow it.

1. **Same-origin cookie session** (default). Omit `getAccessToken` and `request`. Requests
   use `credentials: "same-origin"`. No `Authorization` header is added.
2. **Bearer callback** (`getAccessToken`). Called before each request. A non-null token is
   sent as `Authorization: Bearer <token>`, only to the configured `apiBase` origin. The token
   must be printable ASCII.
3. **Host request adapter** (`request`). The SDK calls `request(url, init)` with the validated
   URL, the `RequestInit` (`credentials: "same-origin"`, `redirect: "error"`) and the abort
   signal. The adapter owns authentication and must honor the signal.

The SDK does not store tokens; it obtains one per request from the callback and passes it only to the configured origin. The
`examples/agenttalk_infographic_dashboard.html` example reads an optional host script,
`window.agentTalkHostAuth`, and passes it to the widget as one of the two modes above. It
writes no credentials into the page. It attaches them only when the API base has the origin in
`window.agentTalkHostAuth.origin` (by default the page origin), because the base is user input. The SDK does not require the separate auth SDK; a host
can supply any credential source through either callback.

The preview iframe never receives the bearer token. It loads a signed URL with no headers.

### Agent, data and toolkit prerequisites

The configured agent must be able to produce an infographic. The server checks none of this in
the browser, so the panel reports what the server returns:

- The agent needs the infographic render tool (`InfographicToolkit`) enabled. Without it, the
  agent answers in text and the panel shows: "The agent did not return an infographic. Adjust
  the instructions or selected widgets and try again."
- The agent needs access to the datasets the widgets name. Widget `dataset`, `metrics` and
  `dimensions` are hints in the request. The agent decides what it queries, and the server's
  permissions decide what it may read. The dashboard cannot widen them.
- If the server requires an extra authorization the chat cannot collect, the panel shows the
  `auth-required` message from the SDK's sanitized error policy.

The generation request is not streamed. The agent must finish the turn with the render tool.

### Request contents

Each Generate sends one `POST /api/v1/agents/chat/{agent}` with JSON body fields:

| Field | Value |
|---|---|
| `query` | A fixed instruction to create an infographic with the render tool, followed by one JSON object with `title`, `template`, `theme`, `language`, `instructions`, `filters` and `widgets`. |
| `output_mode` | `"infographic"` |
| `output_format` | `"json"` |
| `stream` | `false` |
| `use_conversation_history` | `false` |
| `session_id` | The widget's current session ID. |
| `message_id` | A new UUID for each Generate. |

The `widgets` array holds only `id`, `title`, `dataset`, `metrics`, `dimensions` and `context`
for the widgets selected at submit time. The page sends no DOM nodes, raw HTML, access tokens
or user IDs.

### Widgets and selection

- The panel lists the widgets from `getWidgets()`. It re-reads them when the panel opens and
  again at Generate, and reconciles selection by `id`.
- Generate needs at least one current widget. If the selected widgets disappear, Generate
  shows "Select at least one current dashboard widget." and sends nothing.
- A host `selectionControl` checkbox is kept in sync with the panel list. Selection mode
  (`onSelectionModeChange(true)`) is requested when the panel is active. The host decides how
  to show its checkboxes, for example by hiding its labels when `active` is `false`.
- The panel list works without host checkboxes.

### Active filters

`getContext()` is read at Generate, not when the panel opens. Its `text` is sent in the
request's `filters` field. When `getContext` is not given in `infographic`, the widget-level
`getContext` is used. If it returns `null`, no filter text is sent. A thrown error shows
"Could not read dashboard filters." and sends nothing.

### Template, theme, language and instructions

- Template and theme catalogs load when the panel opens, from
  `GET /api/v1/agents/infographic/templates?detailed=true` and
  `GET /api/v1/agents/infographic/themes?detailed=true`. Each catalog can fail on its own.
  A failed catalog shows "Could not load templates…; Automatic remains available. Reopen the
  panel to retry." Reopening the panel is the retry. Changing a field never sends a request.
- **Automatic** (the default) leaves the field out of the request, so the agent chooses. A chosen name is sent as an
  instruction to use that catalog name. The agent may still deviate, which is why the preview
  title shows the template and theme the server reported.
- Language defaults to the document language (`<html lang>`). An empty field means the agent's
  default.
- Additional instructions are free text and are sent in the request.

Catalog names and descriptions are shown as text, never as HTML.

### Generation timeout and cancel

- `infographic.timeoutMs` (default `300000`, five minutes) aborts a generation that takes too
  long, with the message "The infographic took too long to generate." This is separate from the
  chat widget's `timeoutMs`, which is a silence timer with a default of `120000`.
- **Cancel** is shown during a generation. It aborts the browser request and returns the panel
  to its idle state. The server may already have finished the turn.
- Only one generation runs per widget instance. A chat turn in progress blocks Generate, and a
  running generation blocks chat sends, with a busy status on both sides.
- Closing the panel, switching to another panel or destroying the widget cancels a running
  generation. A late response from that generation is ignored.

### Preview

On a valid response, the dialog opens and the iframe loads the server's signed HTML URL. The
iframe has:

- `sandbox="allow-scripts"`, without `allow-same-origin`, so the document runs in an opaque
  origin. It cannot read the host page or the API origin's cookies, and it cannot submit forms,
  open popups or navigate the top window.
- `referrerpolicy="no-referrer"` and a meaningful `title`.

The server's CSP still applies to the document (see [Frame policy](#frame-policy-and-csp)).

**Retry preview** is always available. It reloads the same signed URL and never regenerates the
infographic. Browsers do not expose cross-origin frame HTTP or CSP errors to scripts, and a blocked
frame usually still fires `load`, so the panel cannot detect that failure: if the preview is blank,
check the frame policy and retry. If nothing loads within 15 seconds, the dialog also says "The
preview did not load. Check the frame policy, then retry."

The dialog has a title, Close and Save. Focus stays inside it, Escape closes it, and focus returns to
the element that opened it.

### Save

Save downloads the canonical HTML, not the preview URL:

`GET /api/v1/threads/{session_id}/artifacts/{artifact_id}?agent_id={agent_id}&download=1`

`agent_id` is the one named in the signed preview URL, under which the server filed the artifact. It
can differ from the agent name in the chat route. The configured name is used when the URL names none.

- The request uses the same authenticated path as generation. The session ID and artifact ID
  are encoded path segments.
- The response must be `text/html` with a non-empty body. Otherwise nothing is saved.
- The file name is the artifact ID with `.html`, reduced to safe characters.
- The download uses a temporary object URL, revoked shortly after the click.
- Save does not need the preview to load. It is disabled only while a download runs.
- A failed download keeps the dialog open, shows a sanitized error message and leaves Save enabled for a manual retry.

The agent already persisted the infographic. Save means a local browser download.

## Usage Examples

### Dashboard wiring from the example

The tracked example is
[`examples/agenttalk_infographic_dashboard.html`](https://github.com/phenobarbital/ai-parrot/blob/19a0e8e7e282604603c9b113380ca5863403da81/examples/agenttalk_infographic_dashboard.html)
at commit `19a0e8e7e2`. The three callbacks below are copied from it:

```js
// Semantic descriptors: what each widget means, not its markup. `selectionControl` stays in the page.
function getWidgets() {
  return [
    { id: "visits", title: "Visits", dataset: "visits", metrics: ["count"], dimensions: ["region"],
      selectionControl: document.getElementById("visits") },
    { id: "revenue", title: "Revenue", dataset: "sales", metrics: ["revenue"], dimensions: ["region", "month"],
      selectionControl: document.getElementById("revenue") },
    { id: "satisfaction", title: "Satisfaction", dataset: "surveys", metrics: ["average_score"],
      context: "Scores range from 1 to 5.", selectionControl: document.getElementById("satisfaction") }
  ];
}

// Read on every request, so the current filters are sent.
function getContext() {
  return { text: "Region: " + document.getElementById("region").value +
    "; Period: " + document.getElementById("period").value };
}

function onSelectionModeChange(active) {
  document.body.classList.toggle("selecting", active);
  for (const item of getWidgets()) item.selectionControl.closest("label").hidden = !active;
}
```

The widget is created with the panel enabled:

```js
const options = {
  apiBase: baseInput.value.trim() || window.location.origin,
  agent: agentInput.value.trim() || "analyst",
  title: "Ask the Data",
  toolbar: true,
  getContext,
  infographic: { getWidgets, getContext, onSelectionModeChange }
};
widget = ParrotAgentTalk.create(options);
```

The example uses same-origin cookies unless the page defines `window.agentTalkHostAuth`. It sets
no `timeoutMs`, so the five-minute default applies. Each widget's `id` is stable across calls,
which is what lets the panel keep the user's selection.

### Host checkbox hiding in CSS

The example's selection mode is styled by the page, not by the SDK:

```css
body.selecting .widgets section { border-style: dashed; border-color: #555; }
body.selecting .widgets section:has(input:checked) { border-style: solid; outline: 3px solid #2563eb; }
```

### Opening the panel from a host button

```js
document.getElementById("make-infographic").addEventListener("click", () => {
  widget.openPanel("infographic");
});
```

This requires the widget to exist and the `infographic` option to be set. It throws if the
panel is not registered.

## Gotchas

### CORS for cross-origin dashboards

Same-origin dashboards need no CORS setup. For a dashboard on another origin, check the three
browser calls separately, because they are served by different handler classes:

- **Chat, catalogs and generation.** `AgentTalk` is `AgentTalkCorsMixin, SafeUploadMixin,
  BaseView` (`packages/ai-parrot-server/src/parrot/handlers/agent.py`). `InfographicTalk`, which
  serves the template and theme catalogs, is a subclass of `AgentTalk`. Navigator's `BaseView`
  has a default CORS rule for `"*"` that allows credentials, and Navigator's app setup registers
  every non-static route with CORS. Without further configuration, browsers on any origin can
  call these routes, with credentials when the browser sends them. Authentication still applies,
  but CORS does not restrict the caller.
- **Restricting them.** Set `AGENTTALK_CORS_ORIGINS` to a comma-separated list of origins
  (`https://reports.example.com,https://portal.example.com`). The mixin answers preflight
  requests for only those origins and refuses unlisted cross-origin requests with `403` before
  the view runs. Same-origin and non-browser requests pass. `none` refuses all cross-origin
  browser calls. A blank value, or one that contains only `*`, keeps the Navigator default.
- **Save is not covered by that setting.** The download route, `ArtifactDetailView`, is a
  `BaseView` without the AgentTalk mixin. `AGENTTALK_CORS_ORIGINS` does not restrict it. Its CORS
  behavior is Navigator's app-wide default, so a cross-origin Save depends on that default or on
  a restriction added at the proxy.
- **Preview.** The preview is a document loaded by the iframe, not a fetch, so CORS does not
  apply to it. The SDK does not read its response.

A proxy in front of the server must pass the preflight and allow `Content-Type`, `Accept` and,
for bearer calls, `Authorization`. The SDK sends `credentials: "same-origin"`. Cross-origin
cookies need a host request adapter that sets `credentials: "include"` itself.

### Frame policy and CSP

The preview is an iframe. The browser applies two policies to it:

- **Server side.** The signed HTML route and the download route send
  `Content-Security-Policy` with `default-src 'self'`, `script-src 'self' 'unsafe-inline'` plus
  trusted CDN origins from the template's bundles, `object-src 'none'`, `base-uri 'self'`,
  `form-action 'none'` and `frame-ancestors`. They also send `X-Content-Type-Options: nosniff`
  and `Referrer-Policy: no-referrer`
  (`packages/ai-parrot-server/src/parrot/handlers/csp.py`).
- **Frame ancestors.** The `frame-ancestors` value comes from the `INFOGRAPHIC_FRAME_ANCESTORS`
  environment variable. The default is `'self'`, which blocks any embedding from another origin.
  Set it to the dashboard origins, comma-separated, with scheme and host and no path:

  ```bash
  INFOGRAPHIC_FRAME_ANCESTORS=https://dashboard.example.com,https://reports.example.com
  ```

  The server turns the commas into spaces. A blank value falls back to `'self'`. Do not use `*`.
- **Host page.** If the dashboard has its own CSP, `frame-src` must allow the API origin for the
  preview iframe. `connect-src` must allow the API origin for the catalog, generation and Save
  requests, and `script-src` must allow the origin that serves `agenttalk.js`.

Fix these in the deployment, not by widening auth exclusions or adding broad CSP exceptions.
The SDK cannot detect a blocked frame, so **Retry preview** and Save are the user-visible recovery.

### Signed preview URLs

- The preview URL is a capability: anyone with it can read the HTML until the signature
  expires. The SDK does not log or store it. Do not add it to your own logs or analytics.
- The public HTML route checks the HMAC signature (`INFOGRAPHIC_SIGNING_KEY`, required in
  production) and answers `403` for an invalid or expired signature. It is not an
  authenticated route. The download route is authenticated, and it still works after the
  preview URL expires.
- The SDK accepts a returned URL only when it is on the configured API origin, uses the signed
  HTML route for this artifact (its file name must be the artifact ID plus `.html`), has no
  credentials or fragment, and carries no `session_id` query value other than the envelope's
  session ID.
  Otherwise the generation is rejected with "The server returned a preview link this page cannot use." Relative URLs resolve against the API origin and keep the path prefix of `apiBase`.

### A cancelled or timed-out generation can still save an artifact

Cancel, the generation timeout, closing the panel and destroying the widget abort the browser
request. The server may already have run the turn, rendered the infographic and persisted it.
The user then sees no preview, but the artifact exists in the session. An explicit retry is a
new POST and may create a second artifact. Retry is always manual, and the panel never replays
the POST automatically.

### Plain answers are failures

A response that does not contain an infographic envelope (for example, because the render tool
never ran) is shown as "The agent did not return an infographic. Adjust the instructions or
selected widgets and try again." Check the agent's toolkit and datasets first, not the
browser. A response with `output_mode` other than `infographic`, a missing artifact ID or a
mismatched artifact ID is also rejected.

### The template and theme may differ from the choice

The agent is asked to use the chosen catalog names, but it can deviate. The preview title shows
the template and theme the server reported, when it reports them. Treat the title as the
authoritative result.

### Selection and filters are a snapshot at Generate

The request uses the widgets and filters at the moment Generate is pressed. Changing a filter
or a checkbox afterwards does not change an artifact already generated. A request that is
running ignores later changes.

### Single in-flight request per widget

A chat turn blocks Generate, and a generation blocks chat sends, with the message "Wait for the
current AgentTalk request to finish." Switching to Ask the Data keeps the chat transcript, and
the infographic does not add entries to it. The server may still save the generation turn in the
agent session, so the server-side history can contain it even though the visible transcript does not.

### Host callbacks run in the page

`getWidgets`, `getContext` and `onSelectionModeChange` are trusted host code. The panel reads
their return values, but it cannot make them safe. Build labels from `textContent` and do not
return model output from them.

## Related

- [Standalone AgentTalk JavaScript SDK](agenttalk-standalone-sdk.md) — the chat widget, the
  `WidgetOptions` table, credentials, CSP for the bundle and the standalone example. This page
  extends it.
- [AgentTalk Streaming](agenttalk-streaming.md) — the chat endpoint's framings, which this
  panel's non-streaming request does not use.
- [AgentTalk Scoped Agents](agenttalk-scoped-agents.md) — how the agent instance and session
  are scoped per tenant, agent, user and session.
- [Standalone SDK example](../../examples/agenttalk_standalone.html) — the chat-only example.
- [Infographic dashboard example](https://github.com/phenobarbital/ai-parrot/blob/19a0e8e7e282604603c9b113380ca5863403da81/examples/agenttalk_infographic_dashboard.html)
  — the tracked example at commit `19a0e8e7e2`, with checkboxes, filters and both toolbar actions.
