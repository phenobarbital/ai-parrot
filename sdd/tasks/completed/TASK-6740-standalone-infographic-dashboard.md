# TASK-6740: Runnable dashboard example and host callback tests

**Feature**: FEAT-1070 - Standalone AgentTalk Infographic Panel
**Spec**: `sdd/specs/agenttalk-standalone-infographic.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6739
**Assigned-to**: unassigned

## Context

`examples/agenttalk_standalone.html:25,63–66` uses the shipped IIFE and configurable API base. `agenttalk-widget.test.ts` defines mount(overrides: Partial<WidgetOptions>) and the existing create-and-panel-lifecycle suite.

## Scope

**Ladder**: R7 · reuses FEAT-1068 standalone example contract at `sdd/specs/agenttalk-standalone-sdk.spec.md:374` and local v7 reference. Does NOT Exist `StandaloneInfographicOptions` (query: `rg 'StandaloneInfographicOptions' packages/ai-parrot-server/ui/src examples`) · G5 · standalone example and wiki integration guide · est. ~100 LOC (module total).

Uses WidgetOptions.infographic and the mount fixture in agenttalk-widget.test.ts from TASK-6739; serializes edits to that test file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `examples/agenttalk_infographic_dashboard.html` | CREATE | Copyable standalone dashboard |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` | MODIFY | Execute the example callbacks in a deterministic flow |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Plain browser HTML loads `/sdk/agenttalk/v1/agenttalk.js` as in `examples/agenttalk_standalone.html`. Use window.ParrotAgentTalk.create, native DOM and an optional host-owned auth callback. Tests reuse vitest, create and the existing jsdom fixture. Load the example verbatim with `node:fs` `readFileSync`, as other UI tests do (Vite 6 denies `?raw` outside the UI root).

### Existing Signatures to Use

`examples/agenttalk_standalone.html:25,63–66` uses the shipped IIFE and configurable API base. `agenttalk-widget.test.ts` defines mount(overrides: Partial<WidgetOptions>) and the existing create-and-panel-lifecycle suite.

### Does NOT Exist

No dedicated dashboard bundle, new build entry, deployed demo agent or reference mockup checkout is required.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "examples/agenttalk_infographic_dashboard.html",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts#mount",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#WidgetOptions",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#create"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Build an ordinary page with selectable widgets and live filters. Configure API base and agent, default to the page origin, and allow a trusted host to supply a request/token callback.
2. Wire selection controls, selected-mode styling and descriptors to the real SDK. Use a single widget instance with both toolbar panels.
3. Load the committed example source in the widget test, run its trusted inline wiring against a deterministic request adapter, and exercise selection, filters, preview, Save and return to chat. Explicitly track the new example, since examples/**/*.html is ignored.
4. Smoke-test the built IIFE and page in a real browser with deterministic endpoints. Check keyboard/mobile, iframe chart interaction and host isolation; record results separately from optional live-agent verification.

### `examples/agenttalk_infographic_dashboard.html` (CREATE)

```html
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Dashboard infographic</title></head>
<body><main><h1>Dashboard</h1><label>Region <input id="region"></label>
<section><h2>Visits</h2><label hidden><input type="checkbox" id="visits">Select visits</label></section>
<!-- FILL IN: two more synthetic widgets and configurable API base/agent inputs. -->
</main><script src="/sdk/agenttalk/v1/agenttalk.js"></script><script>
function getWidgets() {
  return [{ id: "visits", title: "Visits", dataset: "visits", metrics: ["count"],
    selectionControl: document.getElementById("visits") }]; // FILL IN: remaining descriptors
}
function getContext() { return { text: "Region: " + document.getElementById("region").value }; }
function onSelectionModeChange(active) {
  for (const widget of getWidgets()) widget.selectionControl.closest("label").hidden = !active;
}
// FILL IN: read actual configuration and optional trusted host auth callback on connect.
// ParrotAgentTalk.create({ apiBase, agent, infographic: { getWidgets, getContext, onSelectionModeChange } });
</script></body></html>
```

**Why**: Copyable standalone dashboard belongs in this declared deliverable.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` (MODIFY)

Anchor `describe("create and panel lifecycle", () => {` at `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts:121`, occurrences: 1 (exact-line match).

```ts
// Read the tracked dashboard HTML with node:fs readFileSync (?raw is denied outside the UI root).
// Add a sibling suite using the actual example markup and inline host callbacks.
describe("standalone infographic dashboard", () => {
  it("uses the current region, selected widgets and owner download", async () => {
    // FILL IN: mount real factory with injected deterministic transport and execute trusted example wiring.
    // Assert selected IDs, filters, iframe attributes, saved Blob and resumed chat.
  });
});
```

**Why**: Execute the example callbacks in a deterministic flow must use the existing entry point to preserve callers.

### FILL IN checklist

- [ ] AC7: example works as an ordinary HTML page at the versioned SDK URL, supports same-origin cookies and optional host auth, and shows the selected widget and current filter changes in the generated request.
- [ ] AC1–6 integration: mocked catalog, JSON turn and owner download exercise real callbacks, retained chat and saved HTML bytes. Browser smoke covers behavior jsdom cannot verify.

## Acceptance Criteria

- [ ] AC7: example works as an ordinary HTML page at the versioned SDK URL, supports same-origin cookies and optional host auth, and shows the selected widget and current filter changes in the generated request.
- [ ] AC1–6 integration: mocked catalog, JSON turn and owner download exercise real callbacks, retained chat and saved HTML bytes. Browser smoke covers behavior jsdom cannot verify.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Run the example’s own callbacks in the deterministic dashboard test. Record browser smoke results for keyboard and narrow viewport, interactive chart, isolated host DOM and actual HTML download. Live-provider verification requires a configured deployment.

## Completion Note

- Task: TASK-6740
- Feature: agenttalk-standalone-infographic
- Implementation SHA: 633dd97206c1551b5139d527b20372c44c24afdd
- Closed at (UTC): 2026-12-22T03:52:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| browser_smoke | Headless Chromium with faked endpoints reported by the first coder attempt; live agent not tested |
| contract_corrections | ?raw import replaced by node:fs readFileSync; vitest -t filter removed from Validation Commands (issue:b8b642198c0c) |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 4 over two executions (recovery adopt) · Duration: n/a · Tokens: n/a |
