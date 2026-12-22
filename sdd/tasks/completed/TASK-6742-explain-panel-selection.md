# TASK-6742: Share the KPI chooser and register Explain

**Feature**: FEAT-1077 — Explain selected dashboard KPIs
**Spec**: `sdd/specs/agenttalk-widget-explain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Uses the existing infographic chooser and report adapter. Implements §2 selection and §3 M1.

## Scope

**Ladder**: M1: Explain panel and shared selection · R7 · Existing adapter and infographic controls; Does NOT Exist: Explain panel (query: `rg -n attachExplainPanel packages/ai-parrot-server/ui/src/lib/sdk`) · G1, G2 · Factor common chooser and bind Explain lifecycle and snapshot · ~130

Extract the chooser state, validation, tri-state control, refresh and disposal into the selection module. Share this internally between both panels. Preserve Infographic’s selectNew defaults, host checked state, catalog handling and independent operation cleanup.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts` | MODIFY | Shared chooser |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts` | MODIFY | Migrate existing consumer |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-explain-panel.ts` | CREATE | Implement Explain panel |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

import type { AgentTalkWidget } from "./agenttalk-widget";
import type { StandaloneInfographicOptions } from "./agenttalk-infographic-panel";
import { describeWidget } from "./agenttalk-infographic-api";
import { element } from "./agenttalk-dom";

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts:9` · `export function createWidgetSelection(root: HTMLElement): StandaloneInfographicOptions & { refresh(): void } {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:67` · `export function attachInfographicPanel(`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:151` · `function setSelectionMode(active: boolean): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:159` · `function refreshCurrentWidgets(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:169` · `function detachHostControls(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:173` · `function readWidgets(): readonly InfographicWidget[] {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:195` · `function updateGenerate(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:162` · `refreshWidgets(false);`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:434` · `function deactivate(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:336` · `async function submit(): Promise<void> {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.ts:149` · `export function describeWidget(widget: unknown): InfographicWidget {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-dom.ts:4` · `export function element<K extends keyof HTMLElementTagNameMap>(`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:84` · `addPanel(panel: ToolbarPanel): () => void;`

### Does NOT Exist

The baseline has no attachExplainPanel implementation, WidgetOptions.explain or dedicated Explain endpoint. The planned transport is the existing string query.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-explain-panel.ts",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts#createWidgetSelection",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.setSelectionMode",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.refreshCurrentWidgets",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.detachHostControls",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.readWidgets",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.updateGenerate",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.refreshWidgets",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.deactivate",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel.submit",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.ts#describeWidget",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-dom.ts#element",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#AgentTalkWidget.addPanel"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extract the chooser state, validation, tri-state control, refresh and disposal into the selection module. Share this internally between both panels. Preserve Infographic’s selectNew defaults, host checked state, catalog handling and independent operation cleanup.
2. Register Explain with the exact three-argument function below. Listen directly on the rendered container for a private synchronous agenttalk-panel-visible CustomEvent<boolean> from the widget. False releases inline controls, listeners and refresh subscription before returning. True starts a fresh empty selection, including host checkboxes. Keep the helper out of the public bundle API.
3. On Explain selected, capture checked IDs before refresh. Synchronously re-read widgets and current filters, reconcile by ID and require another click if a selected ID disappeared. For missing/blank context, identify the selected KPI and allow correction. Preserve supplied context strings including zero/null cells. Scope the validation to selected data for KPI completeness.
4. Project each selected descriptor through describeWidget in report order. Prefix the exact §2 instruction plus report-language direction when supplied, then a newline and one JSON object with widgets and optional filters. Freeze this and a plain-text label containing selected titles before invoking submit. Render a live status and safe errors.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts` (MODIFY)

Anchor (1 occurrence, verified at line 9) · `export function createWidgetSelection(root: HTMLElement): StandaloneInfographicOptions & { refresh(): void } {`

```ts
// Keep createWidgetSelection(root) and its public return type. Move the reusable
// readWidgets/refreshWidgets/detachHostControls logic here with one owner per activation.
```

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts` (MODIFY)

Anchor (1 occurrence, verified at line 202) · `function refreshWidgets(selectNew = true): void {`

```ts
// Replace local checkbox/list state with the shared chooser. Preserve the existing
// refreshWidgets(selectNew) and generation behavior. Deactivate before unsubscribing the panel.
```

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-explain-panel.ts` (CREATE)

```ts
import type { AgentTalkWidget } from "./agenttalk-widget";
import type { StandaloneInfographicOptions } from "./agenttalk-infographic-panel";
import { describeWidget } from "./agenttalk-infographic-api";
import { element } from "./agenttalk-dom";

/** Register Explain and submit the selected snapshot and display label. */
export function attachExplainPanel(widget: AgentTalkWidget, options: Pick<StandaloneInfographicOptions, "getWidgets" | "getContext" | "onSelectionModeChange" | "onWidgetsChanged">,
  submit: (query: string, label: string) => Promise<void>): () => void {
  return widget.addPanel({ id: "explain", label: "Explain", render(container) {
    const form = element("form", "infographic-panel");
    const choices = element("fieldset", "infographic-widgets");
    choices.append(element("legend", undefined, "Select KPIs to explain"));
    const action = element("button", undefined, "Explain selected");
    action.type = "submit";
    action.disabled = true;
    const status = element("p", "infographic-status");
    status.setAttribute("role", "status");
    form.append(choices, action, status);
    container.append(form);

    // FILL IN: bind the shared chooser to choices and mirror its count to action.disabled.
    const visibility = (event: Event): void => {
      // FILL IN: activate with zero checked IDs or synchronously release on false.
      const active = (event as CustomEvent<boolean>).detail;
    };
    const onSubmit = async (event: Event): Promise<void> => {
      event.preventDefault();
      // FILL IN: reconcile captured IDs, read filters, and show safe errors before send.
      // Serialize selected.map(describeWidget); preserve context strings byte for byte.
      // Await submit with the frozen instruction + newline + JSON and title-only label.
    };
    container.addEventListener("agenttalk-panel-visible", visibility);
    form.addEventListener("submit", onSubmit);
    return () => {
      container.removeEventListener("agenttalk-panel-visible", visibility);
      form.removeEventListener("submit", onSubmit);
      // FILL IN: release the active chooser and any report subscription, once.
    };
  } });
}
```

### FILL IN checklist

- [ ] Opening or changing choices sends zero questions. Submit stays disabled with no choices. One, subset and all work with panel controls alone and with synchronized inline checkboxes.

## Acceptance Criteria

- [ ] Opening or changing choices sends zero questions. Submit stays disabled with no choices. One, subset and all work with panel controls alone and with synchronized inline checkboxes.
- [ ] Fresh filters, formatted values, all rows/cells/series and optional semantic fields survive unchanged. Unchecked data, DOM objects and credentials stay outside the query. A vanished choice requires explicit reconfirmation.
- [ ] Infographic generation and initial selection still work. Hide and dispose release every listener and inline control, including after a failed read.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-infographic-panel.test.ts`

## Test Specification

Infographic generation and initial selection still work. Hide and dispose release every listener and inline control, including after a failed read. Run the command from packages/ai-parrot-server/ui.

## Agent Instructions

Use the feature worktree and verify dependencies in sdd/tasks/index/agenttalk-widget-explain.json. Recheck anchors before editing. Run validation, commit declared targets and finalize with task evidence.

## Completion Note


- Task: TASK-6742
- Feature: agenttalk-widget-explain
- Implementation SHA: 7f9d2a76bf5c33599a3689cd6e0c9dcc25748641
- Closed at (UTC): 2026-12-22T14:10:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| reuse | R7 Explain panel, R6 chooser move; reused describeWidget, element, addPanel and the infographic chooser logic. Close: widget registration is TASK-6743; browser behaviour unverified. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 176s · Tokens: 127602 total |
