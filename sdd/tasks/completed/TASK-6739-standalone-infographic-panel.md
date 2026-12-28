# TASK-6739: Opt-in toolbar panel, accessible preview and Save

**Feature**: FEAT-1070 - Standalone AgentTalk Infographic Panel
**Spec**: `sdd/specs/agenttalk-standalone-infographic.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-6738
**Assigned-to**: unassigned

## Context

`MountedWidget.addPanel` renders eagerly; `activate` and `close` call `syncSurface`. `newConversation` and `destroy` increment generation. `runTurn` adopts `serverSessionId` only for a current generation. `InfographicCanvas.svelte` provides the existing isolated iframe pattern.

## Scope

**Ladder**: R7 · reuses FEAT-1068 `addPanel`/`openPanel` at `sdd/specs/agenttalk-standalone-sdk.spec.md:159`, iframe isolation at `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/InfographicCanvas.svelte:368`. Does NOT Exist `attachInfographicPanel` (query: `rg 'attachInfographicPanel' packages/ai-parrot-server/ui/src`) · G1–G4 · panel, selection, dialog, lifecycle, parent integration and styles · est. ~330 LOC (module total).

Consumes loadInfographicCatalogs, generateStandaloneInfographic and downloadInfographicHtml from TASK-6738.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts` | CREATE | Selection, form, preview and download lifecycle |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic.css` | CREATE | Scoped panel and dialog styles |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts` | MODIFY | Widget options and lifecycle wiring |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts` | CREATE | Panel lifecycle and preview tests |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` | MODIFY | Factory, chat interlock and session integration tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Reuse `AgentTalkWidget` and `WidgetOptions` from `./agenttalk-widget` as type-only dependencies in the panel. Import the three API functions and their descriptor/config/result types from TASK-6738. Import `./agenttalk-infographic.css?inline` using the existing nonce-aware Shadow DOM style injection. Use vitest and the existing jsdom mount helper in the widget suite.

### Existing Signatures to Use

`MountedWidget.addPanel` renders eagerly; `activate` and `close` call `syncSurface`. `newConversation` and `destroy` increment generation. `runTurn` adopts `serverSessionId` only for a current generation. `InfographicCanvas.svelte` provides the existing isolated iframe pattern.

### Does NOT Exist

ToolbarPanel.render executes at registration. Its disposer runs on removal/destroy. Neither is an open/close callback. No public active-session API or shared busy setter exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic.css",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts",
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
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#ResolvedConfig",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#resolveConfig",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.constructor",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.send",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.newConversation",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.destroy",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.syncSurface",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.updateControls",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.runTurn",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.addPanel",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.close",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.activate"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Wire the option through WidgetOptions, resolved config and MountedWidget. Register infographic once when enabled. Propagate actual visibility transitions from syncSurface and notify reset/destroy synchronously, because panel.render also runs for hidden panels.
2. Keep input values per instance across switches. Refresh descriptors at open and submit, reconcile by stable ID, bind only trusted checkboxes, read the current host context and detach listeners on close. Fetch catalogs lazily and independently.
3. Acquire an instance-wide busy slot before asynchronous work; cover composer, retry and programmatic send. Use abort and an operation identity plus parent generation to ignore late completions and prevent stale session adoption. Release only the owning operation.
4. Render signed URL in native dialog with keyboard focus restoration. Preserve Save after preview failures and dialog after download failures. Revoke object URLs, cancel timers and abort body reads on close/switch/reset/destroy.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts` (CREATE)

```ts
import type { AgentTalkWidget, Context } from "./agenttalk-widget";
import type { AuthenticatedRequest } from "./agenttalk-transport";
import { loadInfographicCatalogs, generateStandaloneInfographic, downloadInfographicHtml, type InfographicWidget } from "./agenttalk-infographic-api";

export interface StandaloneInfographicOptions {
  getWidgets: () => readonly InfographicWidget[];
  getContext?: () => Context | null;
  onSelectionModeChange?: (active: boolean) => void;
  timeoutMs?: number;
}
export interface InfographicPanelIntegration {
  agent: string;
  request: AuthenticatedRequest;
  root: ShadowRoot;
  getContext: () => Context | null;
  getSession: () => string;
  acquire: () => boolean;
  release: () => void;
  adoptSession: (sessionId: string) => void;
  subscribe: (onVisible: (visible: boolean) => void, onReset: () => void) => () => void;
}
/** Register the optional panel and return an idempotent disposer. */
export function attachInfographicPanel(widget: AgentTalkWidget, options: StandaloneInfographicOptions,
  integration: InfographicPanelIntegration): () => void {
  // FILL IN: wire registration, visibility/reset notifications, current selection and request fencing.
  // Keep the dialog in integration.root; dispose dialog before tearing down the panel.
}
```

**Why**: Selection, form, preview and download lifecycle belongs in this declared deliverable.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic.css` (CREATE)

```css
.infographic-panel { display: grid; gap: .75rem; }
.infographic-preview { max-inline-size: min(96vw, 72rem); max-block-size: 94dvh; }
.infographic-preview iframe { width: 100%; border: 0; }
/* FILL IN: scrollable preview, narrow viewports, keyboard focus and compact controls using parent styles. */
```

**Why**: Scoped panel and dialog styles belongs in this declared deliverable.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts` (MODIFY)

Anchor `export type WidgetOptions = {` at `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:44`, occurrences: 1 (exact-line match).

```ts
// Extend WidgetOptions and ResolvedConfig, pass through resolveConfig:
  infographic?: StandaloneInfographicOptions;
// Import attachInfographicPanel and its option type from ./agenttalk-infographic-panel,
// authenticatedRequest from ./agenttalk-transport and infographic CSS via ?inline.
// FILL IN: attach after built-in chat registration using per-instance lifecycle closures.
// Deliver visibility changes synchronously, including close and panel switches.
// Fence release and session adoption by current request identity and generation.
// Preserve host-provided panel cleanup semantics and chat transcript.
```

**Why**: Widget options and lifecycle wiring must use the existing entry point to preserve callers.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts` (CREATE)

```ts
// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { attachInfographicPanel } from "./agenttalk-infographic-panel";

describe("infographic panel", () => {
  it("refreshes the selection and filters on submit", async () => { /* FILL IN: checkbox and host lifecycle */ });
  it("ignores late responses after cancel, reset and destroy", async () => { /* FILL IN: deferred adapter */ });
  it("previews the signed URL and retries a failed Save", async () => { /* FILL IN: focus, sandbox and Blob cleanup */ });
});
```

**Why**: Panel lifecycle and preview tests belongs in this declared deliverable.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` (MODIFY)

Anchor `describe("create and panel lifecycle", () => {` at `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts:121`, occurrences: 1 (exact-line match).

```ts
  it("registers the infographic panel only when enabled", () => { /* FILL IN: mount, duplicate ID and switch */ });
  it("serializes chat and infographic turns across reset", async () => { /* FILL IN: late session and transcript */ });
```

**Why**: Factory, chat interlock and session integration tests must use the existing entry point to preserve callers.

### FILL IN checklist

- [ ] AC1–2: disabled by default, opt-in reservation and existing duplicate handling, safe labels, selection sync, dynamic filters, latest validated widgets and persistent form state.
- [ ] AC4–5: responsive native modal, iframe sandbox=allow-scripts and no-referrer, explicit preview retry, Save downloads canonical bytes to a sanitized filename; all resources released.
- [ ] AC6: concurrent chat and duplicate generation blocked across entry points, default 300000 ms, cancel/timeout/late completion fenced, chat transcript retained. Test new conversation, switch, close and destroy.

## Acceptance Criteria

- [ ] AC1–2: disabled by default, opt-in reservation and existing duplicate handling, safe labels, selection sync, dynamic filters, latest validated widgets and persistent form state.
- [ ] AC4–5: responsive native modal, iframe sandbox=allow-scripts and no-referrer, explicit preview retry, Save downloads canonical bytes to a sanitized filename; all resources released.
- [ ] AC6: concurrent chat and duplicate generation blocked across entry points, default 300000 ms, cancel/timeout/late completion fenced, chat transcript retained. Test new conversation, switch, close and destroy.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-infographic-panel.test.ts src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Use a Shadow DOM fixture, mutable host descriptors and filter, deferred responses and fake timers. Cover mounting without network, keyboard navigation, duplicate submission, chat mutual exclusion, session reset and preview/save cleanup.

## Completion Note

- Task: TASK-6739
- Feature: agenttalk-standalone-infographic
- Implementation SHA: 8cd7f2a9d1d346d1948b1e0b0864df67805a65a4
- Closed at (UTC): 2026-12-22T03:32:41+00:00
- Fix commits: 8cd7f2a9d1d346d1948b1e0b0864df67805a65a4

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| coder_feedback | coder-feedback:3a7630874adbcd5312a01a99 (Escape bubbled to the parent panel; fixed, verified) |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 659s · Tokens: n/a |
