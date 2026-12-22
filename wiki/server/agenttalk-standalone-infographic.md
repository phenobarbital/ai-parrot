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
3. Submits the selected widget descriptors and filter snapshot to the dedicated infographic endpoint.
4. Displays the returned HTML in a sandboxed iframe.
5. Saves the same HTML when the user chooses **Save**.

The panel adds no endpoint, no credential store and no LLM call from the browser. Every request
goes through the same authenticated request path as the chat widget. The rest of this page
describes the code as merged in `packages/ai-parrot-server/ui/src/lib/sdk/`.

## Public API

Enable the panel through `WidgetOptions.infographic`. For dashboards with marked widgets,
`ParrotAgentTalk.createWidgetSelection(root)` provides the selection adapter.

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

The panel retains the rendered HTML for preview and download.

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

### Generation contract

The SDK sends one authenticated `POST /api/v1/agents/infographic/{agent}?format=html` with
`Accept: text/html`. The handler checks access to the agent and calls its `get_infographic()`
method with the requested template and theme.

| JSON field | Value |
|---|---|
| `query` | Instructions followed by the selected widget IDs, titles, data references, displayed values, current filters, language and requested title. |
| `template` | Selected catalog name, defaulting to `basic`. |
| `theme` | Selected catalog name, omitted to use the template default. |
| `session_id` | The current widget session. |
| `use_vector_context`, `use_conversation_history` | Both false to keep generation scoped to the selection. |

The successful response contains the rendered UTF-8 HTML document.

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
- **Automatic** uses the endpoint's default template and lets the template supply its theme.
  Explicit selections are passed as top-level generation parameters.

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

The preview dialog displays the returned HTML using iframe `srcdoc`, an opaque sandbox with
`allow-scripts`, and an inline content policy for self-contained charts. **Retry preview**
reloads the retained document. Escape closes the preview.

### Save

**Save** downloads the returned HTML locally using the chosen title as the filename,
or `infographic.html` when the title is empty. Preview and Save use the same generation response.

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

Cross-origin dashboards use the AgentTalk CORS settings for catalog and generation requests.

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

Preview and Save operate locally after the generation request succeeds.

A proxy in front of the server must pass the preflight and allow `Content-Type`, `Accept` and,
for bearer calls, `Authorization`. The SDK sends `credentials: "same-origin"`. Cross-origin
cookies need a host request adapter that sets `credentials: "include"` itself.

### Preview isolation

The iframe runs inline chart code in an opaque origin. Its content policy allows embedded
scripts, styles, data images and data fonts. Templates used in this preview should be self-contained.

### Cancellation

Aborting the browser request dismisses pending generation in the SDK. The server may finish
work already started. A manual retry sends a new POST.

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
