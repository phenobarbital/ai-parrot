# TASK-6746: Verify Explain chat, retry and Verizon wiring

**Feature**: FEAT-1077 — Explain selected dashboard KPIs
**Spec**: `sdd/specs/agenttalk-widget-explain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6744
**Assigned-to**: unassigned

## Context

Exercises the signed-in startChat options from TASK-6744 and the chat integration they enable. Covers §4 end-to-end widget behavior with deterministic adapters.

## Scope

**Ladder**: M2: Chat turn integration · R6 · MountedWidget.runTurn and its existing request pipeline · G1, G3 · Optional panel configuration, turn display label and frozen query · ~55

**Ladder**: M3: Verizon integration · R2 · createWidgetSelection — verified: `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts:9` · G1, G2 · Pass existing callbacks at the host call site · ~4

Exercise both toolbar switch directions on one adapter, report rerender, keyboard order, focus restoration, reset, close and destroy. Assert one inline checkbox per widget and no leaked callbacks. Cover Explain-only and opt-out.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` | MODIFY | Verify Explain chat, retry and Verizon wiring |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Reuse existing vitest imports, local mount/answer/hanging/frame helpers and the Verizon fixture’s readFileSync and resolvePath imports.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts:42` · `function mount(overrides: Partial<WidgetOptions> = {}) {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts:19` · `function answer(text: string): Response {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts:29` · `function hanging(initial: string): Response {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts:14` · `function frame(event: string, payload: unknown): string {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts:58` · `function buttonByText(root: ShadowRoot, text: string): HTMLButtonElement {`

- `examples/auth_ui/verizon_visits_executive_narrative.html:983` · `function startChat(creds){`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:967` · `private async runTurn(question: string, retrying: boolean): Promise<void> {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:931` · `private retry(): void {`

### Does NOT Exist

The baseline has no attachExplainPanel implementation, WidgetOptions.explain or dedicated Explain endpoint. The planned transport is the existing string query.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts#mount",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts#answer",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts#hanging",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts#frame",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts#buttonByText",
    "sym:examples/auth_ui/verizon_visits_executive_narrative.html#startChat",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.runTurn",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#MountedWidget.retry"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Exercise both toolbar switch directions on one adapter, report rerender, keyboard order, focus restoration, reset, close and destroy. Assert one inline checkbox per widget and no leaked callbacks. Cover Explain-only and opt-out.
2. Intercept the actual widget POST with mount’s request adapter. Check decoded fields in dashboard order, full chart/table data, filter freshness, label and fixture SSE answer. Count calls by endpoint so opening Infographic may legitimately load catalogs. Follow up in the server session.
3. Simulate busy, Stop, 401, unsafe auth-required, 413 and a late stream after reset/destroy. Change filters after a failed Explain and compare original/retried query bytes and fresh IDs. A new Explain reads new filters; ordinary chat keeps its context behavior.
4. Exercise the real signed-in Verizon fixture for one KPI and a subset. Run pnpm build:agenttalk from packages/ai-parrot-server/ui to verify the distributed IIFE.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.test.ts` (MODIFY)

Anchor (1 occurrence, verified at line 417) · `describe("turns", () => {`

```ts
describe("Explain chat turns", () => {
  it("replays the original snapshot with a fresh message ID", async () => {
    // FILL IN: select, submit, fail, change filters, click Retry. Compare both POSTs,
    // the visible labels and the follow-up session against the deterministic SSE fixture.
  });
});
```

### FILL IN checklist

- [ ] Only explicit Explain submits one selected snapshot. No infographic-generation request occurs. Fixture answer renders beneath plain titles; ordinary follow-up shares the session.

## Acceptance Criteria

- [ ] Only explicit Explain submits one selected snapshot. No infographic-generation request occurs. Fixture answer renders beneath plain titles; ordinary follow-up shares the session.
- [ ] Retry, auth gating and size guidance are asserted through the mounted UI, and both panels survive repeated switches.
- [ ] Focused Vitest suite and standalone bundle build pass without credentials.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Focused Vitest suite and standalone bundle build pass without credentials. Run the command from packages/ai-parrot-server/ui.

## Agent Instructions

Use the feature worktree and verify dependencies in sdd/tasks/index/agenttalk-widget-explain.json. Recheck anchors before editing. Run validation, commit declared targets and finalize with task evidence.

## Completion Note


- Task: TASK-6746
- Feature: agenttalk-widget-explain
- Implementation SHA: c9b5073c283dbcb97524889a389392f2cdc95e9d
- Closed at (UTC): 2026-12-22T14:41:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| recovery | Attempts 1-2 held: vitest missing in attempt worktree (not a code defect); adopted a27f7273, discarded 3b88a483. |
| reuse | R2: mount/answer/hanging/frame and createWidgetSelection. Close: jsdom only, no real browser. |
| seat_summary | Seat: gpt-5.6-sol x2 then sonnet · Attempts: 3 · Duration: 842s + 119s · Tokens: n/a + 104411 total |
