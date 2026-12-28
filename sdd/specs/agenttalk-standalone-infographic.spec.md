---
type: feature
base_branch: dev
depends_on: [FEAT-1068]
projects: [admin-ui, ai-parrot-server, docs]
tags: [agenttalk, standalone-html, infographic, dashboard, toolbar, artifacts]
docs:
  policy: required
  pages: [wiki/server/agenttalk-standalone-infographic.md]
---

# Feature Specification: Standalone AgentTalk Infographic Panel

**Feature ID**: FEAT-1070
**Date**: 2026-12-21
**Author**: Jesus / Codex
**Status**: approved
**Target version**: next ai-parrot-server release following FEAT-1068
**Dependency**: [FEAT-1068 Standalone AgentTalk JavaScript SDK](agenttalk-standalone-sdk.spec.md) must land first.

## 1. Motivation & Business Requirements

### Problem Statement

HTML dashboards connected to an AI-Parrot analyst need a second toolbar action to create a shareable infographic from selected dashboard widgets and the same underlying data. The local `examples/auth_ui/ask-the-data-dashboard-v7.html` reference already displays the Create Infographic button, selected-widget checkboxes, context field and Generate button; the submit handler currently displays demo text. The approved FEAT-1068 toolbar provides custom panels, and AI-Parrot already generates and persists HTML infographics through agent tools.

### Goals

- G1. Add an opt-in Create Infographic action to the FEAT-1068 right-edge toolbar, with the same side-panel navigation and accessible lifecycle as Ask the Data.
- G2. Allow the host dashboard to describe widgets, their datasets, metrics and active filters. Let the user select widgets, optionally specify a title, template, theme, language and additional instructions, and capture the current context at generation time.
- G3. Invoke the configured analyst through its existing authenticated AgentTalk API with infographic output mode. Reuse its permitted sources, analysis and InfographicToolkit.
- G4. Present the resulting interactive HTML artifact in a large accessible modal and provide Save to download the HTML document from the existing artifact endpoint.
- G5. Provide an ordinary HTML example and integration instructions, including dashboard checkboxes, authenticated requests, failure states and deployment settings.

### Non-Goals (explicitly out of scope)

- Deferred: A2UI standalone renderer and infographic editor — requires a separate renderer/editor contract.
- Deferred: PDF/image export, publishing/share links and saving recipes — requires separate product requirements.
- Deferred: scraping arbitrary DOM/chart data or discovering dataset permissions client-side — hosts register semantic context, the agent queries authorized data.
- No new backend generation endpoint, new auth implementation, LLM provider calls from the browser, or new artifact storage.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:12a652638a5bbda3fb7f9ed64fe807c3e0c64b3de56d7e0f51b574d30684af01 evaluation_digest=sha256:f23ab3a6c7f2ba42157c21b90d413398b33f8f1e736dfb2dcfe837998eae0cf7 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Extend the existing `ParrotAgentTalk.create()` options with `infographic`. When enabled, register the panel using the FEAT-1068 `addPanel()` contract, in the same Shadow DOM and toolbar. The configured agent, API base and authentication adapter come from that instance. The panel renders a list of selectable widgets and synchronizes optional host-provided checkbox controls. The dashboard owns the semantic data description and filters. No network request is made until the panel opens (catalog discovery) or the user requests generation.

The first release uses the AgentTalk non-stream JSON path. It requests infographic output explicitly and snapshots the selected widget descriptors plus host context. The agent analyzes authorized data and calls the existing infographic render tool. The JSON envelope identifies the persisted artifact and its signed preview URL. Open the modal only after a valid response; show the original HTML through the server's CSP-protected public HTML endpoint in an iframe. Save uses the authenticated artifact download route. This supports both inline and non-inline responses without copying potentially large HTML from chat output into the host page.

Use the current FEAT-1068 instance session ID and a new message ID per generation, with `use_conversation_history: false`. This preserves access to the agent's session-configured datasets and tools while focusing the request on the current dashboard context. The backend may persist the generation turn in that session; the SDK keeps the visible infographic interaction in its panel and does not append it to the visible chat transcript. The parent session-generation fence also invalidates pending requests after New Chat. No client chooses a user or tenant identity.

### Component Diagram

```mermaid
flowchart LR
    H[Host HTML widgets and filters] --> P[Infographic panel]
    T[FEAT-1068 toolbar] --> P
    P -->|authenticated JSON| A[AgentTalk]
    A --> B[Configured analyst]
    B --> D[Authorized datasets]
    B --> I[InfographicToolkit]
    I --> S[ArtifactStore]
    A -->|artifact ID and signed HTML URL| P
    P --> M[Preview dialog]
    S -->|CSP-protected HTML| M
    M -->|authenticated download| S
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| FEAT-1068 toolbar and panel | extends | `addPanel`, `openPanel`, close/switch cleanup, widget destroy, same visual design |
| FEAT-1068 auth and transport | reuses | Shared origin validation and authenticated request handling for catalog, generation and download; no SDK duplication |
| FEAT-1069 ParrotAuth | optional consumer | Host can supply the parent's existing `getAccessToken` or `request` callback; FEAT-1069 is required only by hosts using that auth SDK |
| AgentTalk | consumes | `POST /api/v1/agents/chat/{agent_id}`; non-stream JSON |
| InfographicTalk | consumes | GET `/api/v1/agents/infographic/templates?detailed=true` and `/themes?detailed=true` |
| InfographicToolkit | reuses | Agent tool selection, data processing, template validation, render and persistence |
| ArtifactPublicHTMLView / ArtifactDetailView | consumes | Signed preview URL; owner-scoped HTML download with `agent_id` |
| InfographicCanvas | reference | Existing artifact response handling and HTML preview behavior |

### Data Models and New Public Interfaces

```ts
interface InfographicWidget {
  id: string;
  title: string;
  dataset?: string;
  metrics?: readonly string[];
  dimensions?: readonly string[];
  context?: string;
  selectionControl?: HTMLInputElement; // optional trusted host checkbox
}
interface StandaloneInfographicOptions {
  getWidgets: () => readonly InfographicWidget[];
  getContext?: () => { text: string } | null;
  onSelectionModeChange?: (active: boolean) => void;
  timeoutMs?: number; // generation default 300000; positive finite value
}
// Add optional infographic?: StandaloneInfographicOptions to FEAT-1068 WidgetOptions.
// Reserved panel ID "infographic" only when enabled; openPanel("infographic") works.
interface InfographicConfig {
  title: string;
  template: string | null;
  theme: string | null;
  language: string;
  instructions: string;
}
interface InfographicArtifact {
  artifactId: string;
  sessionId: string;
  htmlUrl: URL;
  template?: string;
  theme?: string;
}
```

Host callbacks are trusted code. Validate callback return shapes, unique nonempty widget IDs, nonempty titles, and checkbox element type; invalid configuration gives an actionable panel error. No selector evaluation or inferred data lineage. Use only declared semantic fields in the request; never serialize DOM nodes, raw HTML, access tokens or user IDs. Render all host and response labels with textContent. Submit requires at least one current widget. Re-evaluate `getWidgets()` at open and submit, reconcile by stable ID, and reject submission if the selection became empty or stale. Use `getContext()` at submit (fallback to the parent widget's `getContext`); do not retain stale filters. Optional checkboxes are synchronized with the panel list and visible while selection mode is active via the host callback. The panel list is usable without host checkbox controls. Clear host selection-mode styling and detach listeners on close, panel switch and destroy even after an error.

### Configuration and interaction

Follow the supplied v7 design (right toolbar, Create Infographic panel, selected widgets and context). In addition to the widget list, provide title, template, theme, language and instructions, with a Generate Infographic button. Default template/theme are automatic, language defaults to the dashboard document language or agent default. Fetch catalogs lazily, validate `templates`/`themes` lists, expose names/descriptions as safe text, and show retryable catalog errors while allowing the automatic choices. Changing a field does not make a generation request. Disable Generate during a request, provide a Cancel control and polite status announcements. Snapshot all configuration and selected descriptors before calling the API. The input state survives panel switching; outstanding generation is cancelled on switch/close/destroy and fenced against late completion. Cancelling an HTTP request may leave a committed artifact on the server. An explicit retry is a new request only. Single in-flight generation per SDK instance; prevent concurrent agent chat and generation requests on the same instance using the parent widget's turn state, with a clear busy status and controls restored on completion. No chat transcript entries are added for infographic generation.

### Generation contract

Use the existing same-origin cookie/bearer/injected request policy. Encode the configured agent as one URL segment and send:

```json
{
  "query": "Create an infographic using the provided widget descriptors, active filters, title, requested template/theme, language and instructions. Analyze the data using your authorized datasets and complete the turn with the infographic render tool.\n<serialized request context>",
  "output_mode": "infographic",
  "output_format": "json",
  "stream": false,
  "use_conversation_history": false,
  "session_id": "<current SDK session ID>",
  "message_id": "<new UUID>"
}
```

The template and theme choices are agent instructions referencing actual catalog names (automatic means leave selection to agent); `InfographicToolkit.render` accepts these names. Titles, language, widget context and filters are instructions in the same query. Generation requires an agent equipped with the infographic render tools and access to the relevant data. No guarantees about LLM adherence beyond the existing tool result; show the actual template/theme returned by the agent when present. A plain response when no tool runs is a generation failure with a concise actionable message. Require a JSON object with `output_mode=infographic`, nonempty `artifact_id`, server-returned nonempty `metadata.session_id`, and valid `metadata.html_url`. Explicitly validate URL scheme/origin against the configured API, the expected signed artifact HTML route and matching encoded artifact ID. Resolve relative URLs against the API origin, not the dashboard origin, keeping the configured API path prefix (the server signs the route without it). Reject credentials, fragments, unexpected routes and URL schemes, malformed or wrong-mode responses and conflicting artifact identity. No HTML detection heuristics or raw response HTML in the host DOM. Treat HTTP errors and interactive auth-required responses as terminal statuses using the SDK's sanitized error policy. Do not retry POST automatically. Apply configurable generation timeout, AbortController and stale-generation fencing for all async operations.

### Preview and Save

Use a native modal dialog mounted with the SDK's isolated styles, with a title, Close and Save controls, keyboard focus confinement, Escape handling, focus restoration to the initiating panel, responsive viewport limits and scrollable iframe. On valid response, open dialog and display the signed artifact URL via `iframe src`, `sandbox="allow-scripts"`, `referrerpolicy="no-referrer"`, meaningful title and no `allow-same-origin`, top navigation, forms or popups. Preserve backend CSP headers and frame ancestor enforcement. Use loading status and show actionable recovery for iframe load failures/timeouts; browser cross-origin frames cannot reliably report HTTP/CSP errors, so document the deployment policy and provide a safe retry preview action without regenerating. Save is available independently of preview loading, using:

`GET /api/v1/threads/{session_id}/artifacts/{artifact_id}?agent_id={configured_agent}&download=1`

Use the returned session ID and artifact ID as encoded segments; adopt a returned session ID in the parent only under the same current-conversation fence as FEAT-1068. Use the shared authenticated request path. Validate successful `text/html` response and nonempty body; download a Blob using a sanitized filename derived from the artifact ID with `.html`, via an ephemeral object URL, revoking it after dispatch. The authenticated endpoint checks ownership and retrieves canonical HTML even after the signed preview expires. Never download the URL string or silently save an error page. Save failures retain the dialog and permit explicit retry; closing/destroying aborts fetch and releases resources. The generated artifact is already persisted by the agent; Save means local browser download. The stored document retains the renderer's original scripts/data/assets; external assets remain subject to the existing renderer's dependencies and browser policies. Signed URLs are capability-bearing, never logged or persistently stored. No bearer token is passed to the preview iframe. For external dashboards document CORS, host CSP `frame-src`, and server `INFOGRAPHIC_FRAME_ANCESTORS` configuration with explicit trusted host origins; no broad auth or CSP exclusions.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Infographic requests | R7 | AgentTalk JSON envelope at `packages/ai-parrot-server/src/parrot/handlers/agent.py:4480`, catalog at `packages/ai-parrot-server/src/parrot/handlers/infographic.py:688`, download at `packages/ai-parrot-server/src/parrot/handlers/artifacts.py:291`; parent SDK auth contract. Does NOT Exist `generateStandaloneInfographic` (query: `rg 'generateStandaloneInfographic' packages/ai-parrot-server/ui/src`) | G2–G4 | typed request/response functions and context validation | ~150 |
| M2: Panel and preview | R7 | FEAT-1068 `addPanel`/`openPanel` at `sdd/specs/agenttalk-standalone-sdk.spec.md:159`, iframe isolation at `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/InfographicCanvas.svelte:368`. Does NOT Exist `attachInfographicPanel` (query: `rg 'attachInfographicPanel' packages/ai-parrot-server/ui/src`) | G1–G4 | panel, selection, dialog, lifecycle, parent integration and styles | ~330 |
| M3: Standalone example and documentation | R7 | FEAT-1068 standalone example contract at `sdd/specs/agenttalk-standalone-sdk.spec.md:374` and local v7 reference. Does NOT Exist `StandaloneInfographicOptions` (query: `rg 'StandaloneInfographicOptions' packages/ai-parrot-server/ui/src examples`) | G5 | standalone example and wiki integration guide | ~100 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 3 · est. new LOC 580

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | JSON request, response shape, authenticated origin policy, catalog and download paths, errors and cancellation | — |
| M2 | yes, after FEAT-1068 | Native dialog, panel registration, widget descriptor and lifecycle contracts; refresh pending parent edit anchors | — |
| M3 | yes | Ordinary HTML, host checkbox hooks, same SDK asset and auth callback, documentation | — |

### Module 1: Infographic requests

- **Path**: `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.ts`, `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts` (parent-owned file, minimal shared authenticated fetch extraction if needed), `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.test.ts`.
- **Responsibility**: Reuse the parent API base, authorization, error and cancellation policy; build request context, get catalogs, validate artifact envelopes, download HTML.
- **Depends on**: FEAT-1068 transport; existing endpoints. No new Python code.
- **Interface Skeleton** (new internal SDK functions; `AuthenticatedRequest` denotes the existing parent request contract, or the shared helper extracted from it after merge):

```ts
/** Retrieve and validate both catalogs using the same authenticated origin policy; allow independent failure. */
export function loadInfographicCatalogs(request: AuthenticatedRequest, signal: AbortSignal): Promise<InfographicCatalogs>;
/** Validate current selected descriptors, construct the prompt and submit one JSON turn; return only a verified artifact or sanitized error. */
export function generateStandaloneInfographic(request: AuthenticatedRequest, agent: string, sessionId: string, widgets: readonly InfographicWidget[], context: string, config: InfographicConfig, signal: AbortSignal): Promise<InfographicArtifact>;
/** Fetch canonical HTML from the owner's authenticated session route; validate type and body, reject redirects and propagate abort. */
export function downloadInfographicHtml(request: AuthenticatedRequest, agent: string, artifact: InfographicArtifact, signal: AbortSignal): Promise<Blob>;
```

### Module 2: Panel and preview

- **Path**: `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts`, `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic.css`, `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts`, `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts`, `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts`.
- **Responsibility**: Extend widget options and mount the opt-in panel, match toolbar styling, implement selection/configuration, accessible isolated dialog and Save. Wire parent active-turn and destroy lifecycle; preserve chat and avoid duplicates. Use `addPanel` and existing Shadow DOM internally. No second standalone bundle.
- **Depends on**: M1, FEAT-1068 widget. FEAT-1068 CSS is inline bundled by its existing Vite path; load infographic CSS the same way.
- **Interface Skeleton** (module-internal class/function names are proposed; parent integration anchor checked after merge):

```ts
/** Registers the optional infographic tool in the existing widget and returns a disposer. Uses trusted host callbacks and validated artifact URLs; all pending work aborts on disposal. */
export function attachInfographicPanel(widget: AgentTalkWidget, options: StandaloneInfographicOptions, integration: InfographicPanelIntegration): () => void;
```

`InfographicPanelIntegration` is internal and carries only the parent agent, authenticated request, current session accessor, Shadow DOM mount, context fallback and existing busy-state/lifecycle hooks. `create(options: WidgetOptions)` remains the sole public factory, now accepting `infographic`. The panel registration reserves ID `infographic` while enabled and uses the existing duplicate-ID policy. Dialog closes before panel teardown, no global event handlers left active, and object URLs are revoked. No untrusted HTML is inserted in the parent document.

### Module 3: Standalone example and documentation

- **Path**: `examples/agenttalk_infographic_dashboard.html`, `wiki/server/agenttalk-standalone-infographic.md`.
- **Responsibility**: Copyable dashboard with HTML widgets, checkbox selection mode, filters and both toolbar actions, using the existing FEAT-1068 shared bundle loaded from its versioned URL. Configurable API base and agent; demonstrate host authentication callback and same-origin use. Document deployment, agent capability prerequisites and save path. The local v7 mockup is a visual reference, not a tracked implementation source.
- **Depends on**: M2.
- **Interface Skeleton** (HTML example wiring):

```ts
/** Return current host-owned widget descriptors including optional checkbox controls. */
function getWidgets(): readonly InfographicWidget[];
/** Read active dashboard filters at generation time. */
function getContext(): { text: string };
/** Toggle checkbox visibility when the infographic panel is active. */
function onSelectionModeChange(active: boolean): void;
```

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| catalog parsing and failures | M1 | Valid catalogs, empty automatic choices, malformed payload and independently failed catalog calls |
| generation request and envelope | M1 | Correct same-agent and current-session request, fresh message ID, filters, selected widgets, no DOM/identity serialization; inline and URL-only outputs; plain response, missing IDs, wrong mode, malformed/foreign URL and mismatched artifact IDs rejected |
| authenticated artifact download | M1 | Encoded owner route, HTML MIME/body validation, HTTP denial, abort, redirect protection; token sent only to configured origin |
| optional toolbar panel | M2 | Disabled by default, enabled registration, reserved ID, openPanel, switching with existing chat state untouched |
| selection and snapshot | M2 | Host/panel checkboxes synchronized, dynamic widget changes, at least one selection, latest filters, safe labels, selection mode cleanup |
| generation lifecycle | M2 | Busy mutual exclusion, double-click prevention, timeout/cancel, stale response, close/switch/new chat/destroy, manual retry and actionable feedback |
| example host callbacks | M3 | Exercise the example's widget descriptors, checkbox visibility callback and current filter callback in the deterministic standalone dashboard flow |
| modal and Save | M2 | Dialog a11y, sandbox restrictions, correct relative URL, Save uses canonical HTML route, failure retains modal, object URL and listener cleanup |

### Integration Tests

| Test | Description |
|---|---|
| standalone dashboard flow | Deterministic mocked HTTP responses in browser DOM: select widgets, change filters, generate, open modal, download correct HTML bytes, close, resume chat |
| browser smoke check | Serve the built IIFE and example against deterministic endpoints; verify keyboard/mobile behavior and an interactive chart fixture within the sandbox; check host DOM inaccessible from iframe; cross-origin frame policy configured explicitly |
| live verification (manual) | Authorized configured agent with InfographicToolkit and shared demo datasets; generate from selected widgets and inspect filters and downloaded file. Requires deployment and available provider, excluded from automated test gate |

### Validation Contract

runners:
- kind: vitest
  cwd: packages/ai-parrot-server/ui
  tests:
  - src/lib/sdk/agenttalk-infographic-api.test.ts
  - src/lib/sdk/agenttalk-infographic-panel.test.ts
  - src/lib/sdk/agenttalk-widget.test.ts
  - src/lib/sdk/agenttalk-transport.test.ts
  - src/lib/components/agents/canvas/infographic-tab-builder.test.ts
- kind: pytest
  tests:
  - packages/ai-parrot-server/tests/test_agenttalk_infographic_explanation.py
  - packages/ai-parrot-server/tests/test_agenttalk_dual_emit.py
  markers: none

### Test Data / Fixtures

Use two synthetic widgets sharing a dataset with different dimensions, a third unselected widget, a region/date filter, deterministic catalog responses, small inline and larger URL-only artifact envelopes, an HTML chart fixture, mocked abort-aware requests and unauthorized/invalid responses. No real credentials or paid LLM calls in automated tests.

## 5. Acceptance Criteria

- [ ] AC1. Existing FEAT-1068 SDK usage remains compatible. Enabling `infographic` adds the Create Infographic toolbar button, opens the right panel and supports the existing panel navigation and keyboard behavior.
- [ ] AC2. User selects dashboard widgets from the panel or optional widget checkboxes, sets title/template/theme/language/context and sees Generate enabled only for valid selections. Current widget and filter context is snapshotted at submission.
- [ ] AC3. The same configured agent receives an authenticated JSON request specifying infographic output and selected semantic context. No new backend endpoint or credential store. Agent without infographic capability yields an actionable error.
- [ ] AC4. Valid generated artifact (both inline and URL-only envelope variants) opens a responsive accessible modal with interactive HTML in a sandboxed iframe using the verified signed route. Invalid responses cannot inject HTML or navigate the host.
- [ ] AC5. Save downloads the canonical HTML through the authenticated existing artifact endpoint, including when inline HTML was omitted. Failed download leaves dialog open for retry. Closing/destroying cleans resources.
- [ ] AC6. Generation is cancellable, bounded, and protected against concurrent/duplicate or late requests. Switching to Ask the Data preserves its conversation; errors are sanitized and explicit retry is manual.
- [ ] AC7. Standalone HTML example and wiki instructions explain widget descriptors, auth, data access, template/theme preferences, frame policy and Save semantics. Deterministic tests and regression tests pass, built SDK serves through FEAT-1068's route.

## 6. Codebase Contract

### Verified Imports and Existing Class Signatures

| Symbol | Verified anchor | Contract |
|---|---|---|
| `InfographicRenderResult` | `packages/ai-parrot/src/parrot/tools/infographic_toolkit.py:177` | artifact_id, html_url, optional html_inline, template_name, theme, optional a2ui_envelope |
| `InfographicToolkit.render` | `packages/ai-parrot/src/parrot/tools/infographic_toolkit.py:460` | validates and persists infographic, accepts template/theme, mode/data variables and blocks |
| `PandasAgent._finalize_infographic_response` | `packages/ai-parrot/src/parrot/bots/data.py:1976` | output inline HTML or signed URL, metadata and artifact ID |
| `AgentTalk._format_infographic_response` | `packages/ai-parrot-server/src/parrot/handlers/agent.py:4480` | JSON envelope includes metadata.session_id, artifact_id and html_url |
| `InfographicTalk._handle_templates_get` | `packages/ai-parrot-server/src/parrot/handlers/infographic.py:688` | `templates` list, detailed flag |
| `InfographicTalk._handle_themes_get` | `packages/ai-parrot-server/src/parrot/handlers/infographic.py:707` | `themes` list, detailed flag |
| `ArtifactDetailView.get` | `packages/ai-parrot-server/src/parrot/handlers/artifacts.py:291` | authenticated owner-scoped artifact GET, required agent_id, `download=1` yields HTML attachment at line 357 |
| `ArtifactPublicHTMLView` | `packages/ai-parrot-server/src/parrot/handlers/artifacts.py:530` | signature-checked HTML with CSP |
| `build_public_html_url` | `packages/ai-parrot/src/parrot/storage/artifact_signing.py:99` | relative signed preview URL with optional scope query params |
| `build_csp_headers` | `packages/ai-parrot-server/src/parrot/handlers/csp.py:116` | allowed script origins, frame ancestors, CSP and referrer policy |
| `buildInfographicTabData` | `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/infographic-tab-builder.ts:45` | existing admin selection of HTML/URL/A2UI preview |
| FEAT-1068 `ToolbarPanel`, `WidgetOptions`, `AgentTalkWidget` | `sdd/specs/agenttalk-standalone-sdk.spec.md:136–180` | approved parent interface; source pending merge |
| FEAT-1068 transport and widget paths | `sdd/specs/agenttalk-standalone-sdk.spec.md:303–342` | approved parent design, source anchors unverified until dependency lands |

### Integration Points

| Reference | Verified location |
|---|---|
| Dashboard side panel, selection and demo submit | local `examples/auth_ui/ask-the-data-dashboard-v7.html:438–449,506–521` (untracked reference supplied by user) |
| AgentTalk and infographic route registration | `packages/ai-parrot-server/src/parrot/manager/manager.py:2905,3038–3067` |
| Existing HTML envelope UI and isolated inline preview | `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/InfographicCanvas.svelte:127–150,360–378` |
| JSON output negotiation | `packages/ai-parrot-server/src/parrot/handlers/agent.py:771–800` |
| Vitest and TypeScript | `packages/ai-parrot-server/ui/package.json:81–83` |

### Does NOT Exist (Anti-Hallucination)

Searches `rg 'generateStandaloneInfographic' packages/ai-parrot-server/ui/src`, `rg 'attachInfographicPanel' packages/ai-parrot-server/ui/src`, and `rg 'StandaloneInfographicOptions' packages/ai-parrot-server/ui/src examples` returned no matching implementation. Existing admin Svelte canvas is coupled to admin canvas state. FEAT-1068 is approved, and its SDK source files are absent on the verified base. Do not invent its internal request or lifecycle signatures; use its actual merged implementation and update the edit anchors before decomposition.

### Edit Sites (Blueprint Anchors)

Verified against: 5c4e706f67. Parent files marked MODIFY are planned by FEAT-1068; actual unique lines and occurrence counts require verification after merge before `sdd-task` creates blueprints.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts | MODIFY | (unverified — check before use) | Parent transport contract, spec line 303 | pending |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic.css | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts | CREATE | — | — | — |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts | MODIFY | (unverified — check before use) | Parent factory contract, spec line 338 | pending |
| packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts | MODIFY | (unverified — check before use) | Parent validation contract, spec line 429 | pending |
| examples/agenttalk_infographic_dashboard.html | CREATE | — | — | — |
| wiki/server/agenttalk-standalone-infographic.md | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

Ladder: reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 3 · est. new LOC 580

### Worktree Strategy

One feature worktree based on dev after FEAT-1068 merges. M2 depends on M1 (catalog, artifact and download functions), M3 depends on M2 (public factory option). No shared edit files between modules, no exclusive resource modifications. The parent SDK is a strict cross-feature dependency; verify its actual public contracts and file anchors before task decomposition. FEAT-1069 is an optional auth provider behind the parent contract, allowing same-origin cookies or a host-supplied adapter when it is unavailable. Use existing build and release machinery, no additional script bundle.

### Patterns to Follow

- Match the FEAT-1068 browser TypeScript, Shadow DOM, teardown and accessible toolbar patterns. Keep SDK independent of framework runtime and admin stores.
- Use existing API authorization, artifact ownership, bearer origin checks and CSP. All generation/catalog/download URLs derived from the configured API, with redirects rejected by the authenticated adapter.
- Use the existing Vitest configuration, TypeScript strict checks and SDK build command after parent merge. No provider SDK, new npm dependency or changes to backend output contracts.

### Known Risks / Gotchas

| Risk | Mitigation |
|---|---|
| Agent lacks datasets or infographic tools | Document prerequisites and reject plain output; use existing permissions and configured sources |
| Dashboard filters drift between click and response | Snapshot descriptors and filter context at submit; preserve the generated artifact as that snapshot |
| LLM chooses a different template or theme | Pass exact catalog names in prompt, show actual metadata |
| Signed URL expires or remote embed blocked | Existing deployment CSP/CORS settings, retry preview, authenticated Save independent of iframe |
| Request may complete after client abort | Generation fencing prevents late DOM mutation; manual retry is a new turn |
| Session-scoped data and chat history | Reuse current SDK session for configured data; disable history for generation; document that the server may persist the turn |
| Parent SDK code not merged | Refresh exact anchors and contract tests after FEAT-1068 lands |

### External Dependencies

None newly required. Reuse browser Fetch, AbortController, URL, Blob, native dialog, existing TypeScript and Vitest.

### Known Shortcuts

HTML artifact preview uses the existing signed endpoint; A2UI rendering and editing remain separate capabilities. Generation uses non-stream JSON so it receives the complete artifact envelope and avoids treating partial tokens as HTML.

### Design Decisions

- D1. FEAT-1070 is a separate follow-up with hard dependency on FEAT-1068. Extend its existing toolbar and auth bridge.
- D2. Use AgentTalk `output_mode=infographic` to let the configured agent query data and generate a persisted artifact. Use catalog endpoints only for template/theme discovery.
- D3. The host supplies widget metadata and filters; server permissions remain authoritative.
- D4. Preview in isolated signed HTML iframe; Save downloads canonical HTML through authenticated artifact detail route.

## Consequences

<!-- decision-audit: input_digest=sha256:12a652638a5bbda3fb7f9ed64fe807c3e0c64b3de56d7e0f51b574d30684af01 evaluation_digest=sha256:f23ab3a6c7f2ba42157c21b90d413398b33f8f1e736dfb2dcfe837998eae0cf7 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/agenttalk-standalone-infographic.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: agenttalk, artifacts, dashboard, infographic, standalone-html, toolbar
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
      "artifacts",
      "dashboard",
      "infographic",
      "standalone-html",
      "toolbar"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/agenttalk-standalone-infographic.spec.md"
    }
  ],
  "evaluation_digest": "sha256:f23ab3a6c7f2ba42157c21b90d413398b33f8f1e736dfb2dcfe837998eae0cf7",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:12a652638a5bbda3fb7f9ed64fe807c3e0c64b3de56d7e0f51b574d30684af01",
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

- [x] Feature placement — follow-up to FEAT-1068, extending its toolbar and side panel with infographic creation.
- [x] UX — selected widgets, configuration, generation by the configured analyst, modal preview and Save.
- [x] Save semantics — download the generated HTML artifact to the browser; backend already persists the original.
- [x] Initial renderer — existing interactive HTML artifact, including URL-only responses; A2UI editor deferred.
- [x] Authentication — reuse parent SDK transport; FEAT-1069 is an optional host integration.

## 9. Design Research Cross-Check

Status: skipped (direct feature request with prior in-session codebase verification; no standalone accepted exploration document). Existing contracts are anchored in §6; parent SDK edit anchors must be verified after it lands.

## 10. Documentation

- Policy: required.
- Create `wiki/server/agenttalk-standalone-infographic.md` describing API option, ordinary HTML example, selection callbacks, agent capability and dataset access requirements, current filters, template/theme, authenticated catalog/generation/download requests, timeout/cancellation, iframe CSP/CORS and troubleshooting.

## Revision History

| Date | Author | Change |
|---|---|---|
| 2026-12-21 | Jesus / Codex | Initial follow-up specification |
