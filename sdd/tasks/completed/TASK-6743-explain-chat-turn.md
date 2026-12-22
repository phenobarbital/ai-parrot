# TASK-6743: Route frozen Explain snapshots through chat

**Feature**: FEAT-1077 — Explain selected dashboard KPIs
**Spec**: `sdd/specs/agenttalk-widget-explain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6742
**Assigned-to**: unassigned

## Context

Consumes attachExplainPanel and its visibility event from TASK-6742. Implements §2 conversational semantics and §3 M2.

## Scope

**Ladder**: M2: Chat turn integration · R6 · MountedWidget.runTurn and its existing request pipeline · G1, G3 · Optional panel configuration, turn display label and frozen query · ~55

Add the optional property to WidgetOptions and normalized configuration. Validate the four callbacks as for Infographic. Register after Infographic, with panel-level getContext falling back to widget getContext, and store the disposer.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts` | MODIFY | Route frozen Explain snapshots through chat |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Existing StandaloneInfographicOptions and sendAgentTalkTurn imports. Import attachExplainPanel from "./agenttalk-explain-panel" after TASK-6742.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:53` · `export type WidgetOptions = {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:180` · `type ResolvedConfig = {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:260` · `function resolveConfig(options: WidgetOptions): ResolvedConfig {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:424` · `constructor(config: ResolvedConfig) {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:771` · `private syncSurface(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:583` · `newConversation(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:606` · `destroy(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:574` · `async send(question: string): Promise<void> {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:931` · `private retry(): void {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:937` · `private buildQuery(question: string): string {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:967` · `private async runTurn(question: string, retrying: boolean): Promise<void> {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts:667` · `export async function sendAgentTalkTurn(`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts:88` · `export class AgentTalkError extends Error {`

### Does NOT Exist

The baseline has no attachExplainPanel implementation, WidgetOptions.explain or dedicated Explain endpoint. The planned transport is the existing string query.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#WidgetOptions",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#ResolvedConfig",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#resolveConfig",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.constructor",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.syncSurface",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.newConversation",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.destroy",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.send",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.retry",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.buildQuery",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.runTurn",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts#sendAgentTalkTurn",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts#AgentTalkError"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add the optional property to WidgetOptions and normalized configuration. Validate the four callbacks as for Infographic. Register after Infographic, with panel-level getContext falling back to widget getContext, and store the disposer.
2. During syncSurface synchronously deactivate the outgoing owner before activating the next owner in either direction. Send the private agenttalk-panel-visible event with boolean detail directly to the Explain container. Release selection on close/reset/destroy and preserve focus restoration.
3. Guard against busy or destroyed before switching to chat. Pass the safe title label and prepared query to runTurn. Use buildQuery only for ordinary chat, including ordinary Retry. Keep label and prepared query paired for explicit Retry. Preserve fresh message IDs, session selection, Stop, timeouts, streaming and sanitized Markdown.
4. Keep auth-required retrySafe gating. For Explain HTTP 413 use AgentTalkError.status to display “Select fewer widgets and try again.” Never automatically resend. Clear retained snapshots and fence stale responses on reset, replacement and destroy.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts` (MODIFY)

Anchor (1 occurrence, verified at line 71) · `infographic?: StandaloneInfographicOptions;`

```ts
explain?: Pick<StandaloneInfographicOptions, "getWidgets" | "getContext" | "onSelectionModeChange" | "onWidgetsChanged">;
// In the constructor after the Infographic registration:
if (config.explain !== undefined) {
  const options = { ...config.explain, getContext: config.explain.getContext ?? config.getContext };
  this.teardown.push(attachExplainPanel(this, options, async (query, label) => {
    this.assertLive();
    if (this.turn !== null || this.infographicBusy) throw new Error("AgentTalk: a turn is already in progress.");
    this.open();
    await this.runTurn(label, false, query);
  }));
}
// In runTurn(question: string, retrying: boolean, preparedQuery?: string):
const query = preparedQuery ?? this.buildQuery(question);
// FILL IN: carry preparedQuery with retryQuestion through precisely the same lifetime.
// Send query through the existing transport. Keep the display argument as question.
```

### FILL IN checklist

- [ ] With both options the keyboard order is Ask, Create Infographic, Explain. Each option works alone. Existing send(question: string): Promise<void> callers retain context behavior.

## Acceptance Criteria

- [ ] With both options the keyboard order is Ask, Create Infographic, Explain. Each option works alone. Existing send(question: string): Promise<void> callers retain context behavior.
- [ ] Explain sends one selected snapshot with filters exactly once. Titles appear in the user bubble; answer and follow-up share the chat session.
- [ ] Explicit Retry reuses the original query with a new message ID. Busy, Stop, authentication, oversize and reset/destroy preserve the standard recovery and stale-turn guarantees.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Explicit Retry reuses the original query with a new message ID. Busy, Stop, authentication, oversize and reset/destroy preserve the standard recovery and stale-turn guarantees. Run the command from packages/ai-parrot-server/ui.

## Agent Instructions

Use the feature worktree and verify dependencies in sdd/tasks/index/agenttalk-widget-explain.json. Recheck anchors before editing. Run validation, commit declared targets and finalize with task evidence.

## Completion Note


- Task: TASK-6743
- Feature: agenttalk-widget-explain
- Implementation SHA: c61980f5fc4aea10f89631f5bac81bb540d079a3
- Closed at (UTC): 2026-12-22T14:18:19+00:00
- Fix commits: c61980f5fc4aea10f89631f5bac81bb540d079a3

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fix | newConversation only switches away from the Explain panel (feedback coder-feedback:e8a74ebb10c5931916c03dc8). |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 298s · Tokens: n/a |
