# TASK-6703: Standalone widget, toolbar and safe Markdown API

**Feature**: FEAT-1068 — Standalone AgentTalk JavaScript SDK
**Spec**: `sdd/specs/agenttalk-standalone-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: TASK-6702
**Assigned-to**: unassigned

## Context

Implement M2 and AC2–5, AC7, AC9. Capture the reference visual details so worktree implementation is independent of the local HTML.

## Scope

**Ladder**: R7 · reuses Markdown utility at packages/ai-parrot-server/ui/src/lib/utils/markdown.ts:252; reference chat and edge toolbar; ParrotAgentTalk absent · est. ~465 LOC

- Implement exactly the public options/types and methods from spec §2; factory is side-effect-free until called, independently mounted instances, no network until send.
- Use generation fences, single active turn, 120s silence timeout reset on bytes, stop preserving partial answer, reset and destroy abort, close allows stream to finish; explicit manual retry with duplication notice.
- Build toolbar/host panel lifecycle with reserved agenttalk ID, duplicate guards, cleanup and active focus/aria semantics. Render all user/context text with textContent.
- Sanitize shared Markdown output again with strict HTML-only allowlist including GFM table wrapper, disallow images/SVG/style/events/id/name/unsafe URLs, handle null/empty, reject other types and return empty on unsafe failure. Export same synchronous function used for streaming panel.
- Capture v7 source: white edge toolbar centered vertically, right at viewport edge or left edge of 380px panel, thin neutral border except right, 10px left corners, shadow -2px 2px 8px rgba(16,24,40,.10), 4px padding, 2px gap, blue 34px buttons with 8px radius, tinted hover/selected and left tooltips; 200ms transition. Narrow touch targets 44px, reduced motion and print hiding. Sparkle icon path: m19 1l-1.26 2.75L15 5l2.74 1.26L19 9l1.25-2.74L23 5l-2.75-1.25M9 4L6.5 9.5L1 12l5.5 2.5L9 20l2.5-5.5L17 12l-5.5-2.5M19 15l-1.26 2.74L15 19l2.74 1.25L19 23l1.25-2.75L23 19l-2.75-1.26 (trusted constant icon only). Reference toggle sets active panel, hides/inerts siblings, updates aria-expanded, clicking selected collapses.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts` | CREATE | Widget public API and Markdown |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.css` | CREATE | Shadow DOM styles |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` | CREATE | DOM and renderer tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

import DOMPurify from "dompurify"; import { markdownToHtml as sharedMarkdownToHtml } from "$lib/utils/markdown"; import styles from "./agenttalk-widget.css?inline"; import { sendAgentTalkTurn } from "./agenttalk-transport"; Vitest describe, it, expect, vi. Vite aliases $lib and $app/environment verified packages/ai-parrot-server/ui/vite.config.ts:68–73.

### Existing Signatures to Use

packages/ai-parrot-server/ui/src/lib/utils/markdown.ts:252 markdownToHtml(markdown: string | null | undefined, options: MarkdownToHtmlOptions = {}): string; fallback :270 returns raw markdown; always sanitize result. packages/ai-parrot-server/ui/src/lib/components/agents/ChatBubble.svelte:541 uses shared renderer. TASK-6702 introduces sendAgentTalkTurn.

### Does NOT Exist

ParrotAgentTalk, AgentTalkWidget and standalone Markdown export are new.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.css",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/utils/markdown.ts#markdownToHtml"
  ]
}
```

## Implementation Notes

- Follow spec §2–4 exact interfaces, §6 anchors, and §7 patterns.
- Consumes packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts from TASK-6702
- Verify all imports before implementation and finish every blueprint gap.

## Implementation Blueprint

### Steps (in order)

1. Implement exactly the public options/types and methods from spec §2; factory is side-effect-free until called, independently mounted instances, no network until send. — implement the corresponding spec contract and preserve existing consumers.
2. Use generation fences, single active turn, 120s silence timeout reset on bytes, stop preserving partial answer, reset and destroy abort, close allows stream to finish; explicit manual retry with duplication notice. — implement the corresponding spec contract and preserve existing consumers.
3. Build toolbar/host panel lifecycle with reserved agenttalk ID, duplicate guards, cleanup and active focus/aria semantics. Render all user/context text with textContent. — implement the corresponding spec contract and preserve existing consumers.
4. Sanitize shared Markdown output again with strict HTML-only allowlist including GFM table wrapper, disallow images/SVG/style/events/id/name/unsafe URLs, handle null/empty, reject other types and return empty on unsafe failure. Export same synchronous function used for streaming panel. — implement the corresponding spec contract and preserve existing consumers.
5. Capture v7 source: white edge toolbar centered vertically, right at viewport edge or left edge of 380px panel, thin neutral border except right, 10px left corners, shadow -2px 2px 8px rgba(16,24,40,.10), 4px padding, 2px gap, blue 34px buttons with 8px radius, tinted hover/selected and left tooltips; 200ms transition. Narrow touch targets 44px, reduced motion and print hiding. Sparkle icon path: m19 1l-1.26 2.75L15 5l2.74 1.26L19 9l1.25-2.74L23 5l-2.75-1.25M9 4L6.5 9.5L1 12l5.5 2.5L9 20l2.5-5.5L17 12l-5.5-2.5M19 15l-1.26 2.74L15 19l2.74 1.25L19 23l1.25-2.75L23 19l-2.75-1.26 (trusted constant icon only). Reference toggle sets active panel, hides/inerts siblings, updates aria-expanded, clicking selected collapses. — implement the corresponding spec contract and preserve existing consumers.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts` (CREATE)

```ts
import DOMPurify from "dompurify";
import { markdownToHtml as sharedMarkdownToHtml } from "$lib/utils/markdown";
import styles from "./agenttalk-widget.css?inline";
import { sendAgentTalkTurn } from "./agenttalk-transport";
type Context = { text: string };
type AgentTalkRequest = (url: string, init: RequestInit) => Promise<Response>;
type ToolbarAction = { id: string; label: string; icon?: string | (() => Element); onClick: (widget: AgentTalkWidget) => void };
type ToolbarPanel = { id: string; label: string; icon?: string | (() => Element); render: (container: HTMLElement) => void | (() => void) };
type WidgetOptions = {
  agent: string; apiBase: string; title?: string; placeholder?: string;
  welcome?: string; suggestions?: string[]; getContext?: () => Context | null;
  getAccessToken?: () => Promise<string | null>; request?: AgentTalkRequest;
  timeoutMs?: number; toolbar?: boolean; accentColor?: string; panelWidth?: number;
  zIndex?: number; onOpenChange?: (open: boolean) => void;
};
interface AgentTalkWidget {
  open(): void; close(): void; toggle(): void; send(question: string): Promise<void>;
  newConversation(): void; stop(): void; destroy(): void;
  addAction(action: ToolbarAction): () => void; addPanel(panel: ToolbarPanel): () => void;
  openPanel(id: string): void;
}
/** Convert Markdown to sanitized HTML without mounting a widget. */
export function markdownToHtml(markdown: string | null | undefined): string {
  // FILL IN: type checks, strict sanitizer, safe empty fallback; AC9.
}
/** Mount isolated closed widget; validate config; register optional toolbar. */
export function create(options: WidgetOptions): AgentTalkWidget {
  // FILL IN: Shadow DOM, lifecycle, actions and transport; AC2–7.
}
/** The version exported by the standalone IIFE global. */
export const version: string = "1.0.0";
```

**Why** — Widget public API and Markdown; implement the bounded scope and acceptance criteria above.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.css` (CREATE)

```css
:host { font-family: system-ui, sans-serif; }
.edge-toolbar {
  position: absolute; right: 100%; top: 50%; transform: translateY(-50%);
  display: flex; flex-direction: column; gap: 2px; padding: 4px;
  background: white; border: 1px solid #d5d9df; border-right: 0;
  border-radius: 10px 0 0 10px; box-shadow: -2px 2px 8px rgba(16,24,40,.10);
}
.edge-btn { width: 34px; height: 34px; border-radius: 8px; }
 /* FILL IN: panel anchoring, accent, status, focus, tooltips, narrow layout,
    reduced motion, print and safe Markdown table styles; AC2/7. */
```

**Why** — Shadow DOM styles; implement the bounded scope and acceptance criteria above.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` (CREATE)

```ts
// @vitest-environment jsdom
import { describe, it, expect, vi } from "vitest";
import { create, markdownToHtml } from "./agenttalk-widget";
describe("standalone AgentTalk", () => {
  // FILL IN: isolated instances, fake transport, DOM interaction,
  // Markdown safe output and fallback, accessibility and lifecycle.
});
```

**Why** — DOM and renderer tests; implement the bounded scope and acceptance criteria above.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts` — complete widget public api and markdown and relevant acceptance criteria.
- [ ] `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.css` — complete shadow dom styles and relevant acceptance criteria.
- [ ] `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` — complete dom and renderer tests and relevant acceptance criteria.

## Acceptance Criteria

- [ ] AC2–3: visual reference, external controls and extensible toolbar share one panel/session.
- [ ] AC4–5: incremental render, context, timeout, stop/reset/retry/destroy and auth status are actionable.
- [ ] AC7: keyboard, touch, reduced motion, focus and independent instances; no untrusted interactive content.
- [ ] AC9: standalone synchronous safe renderer works before create(), on every fallback, and shares panel implementation.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Use jsdom and deterministic streams. Exercise open/close/toggle, add/remove panel and cleanup, external focus, roving keyboard controls, session generation races, timeout and heartbeat, abort, independent instances, type checks, sanitizer failures and malicious HTML/URL/id/name, GFM tables including normalization.

## Agent Instructions

1. Work in the feature worktree and read the complete spec.
2. Check dependency status, refresh verified contracts and anchors, update task status per SDD workflow.
3. Implement declared files only, complete every blueprint gap, run validation and record evidence in artifacts/logs.
4. Commit scoped changes and close with `parrot sdd task close TASK-6703 agenttalk-standalone-sdk verified`.

## Completion Note


- Task: TASK-6703
- Feature: agenttalk-standalone-sdk
- Implementation SHA: f21b782f037af166a0a0dc5a30d210a1f7a9ad74
- Closed at (UTC): 2026-12-21T22:56:07+00:00
- Fix commits: f21b782f037af166a0a0dc5a30d210a1f7a9ad74

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:e04e8a7455f923d3d2681f07 (destroy() isolates host cleanup errors; 20/20 pass) |
| notes | send() resolves on a failed turn (status shown, Retry offered); spec does not require rejection. |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
