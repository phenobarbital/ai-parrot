# TASK-6745: Verify KPI selection and listener teardown

**Feature**: FEAT-1077 — Explain selected dashboard KPIs
**Spec**: `sdd/specs/agenttalk-widget-explain.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6742
**Assigned-to**: unassigned

## Context

Tests the shared chooser and attachExplainPanel from TASK-6742 with a local panel fixture. Covers §4 chooser and payload cases.

## Scope

**Ladder**: M1: Explain panel and shared selection · R7 · Existing adapter and infographic controls; Does NOT Exist: Explain panel (query: `rg -n attachExplainPanel packages/ai-parrot-server/ui/src/lib/sdk`) · G1, G2 · Factor common chooser and bind Explain lifecycle and snapshot · ~130

Add a sibling suite to the infographic panel tests. Capture the registered container and disposer and drive the private boolean visibility event synchronously. Use a single-slot refresh spy and mutable descriptors to simulate report replacement.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts` | MODIFY | Verify KPI selection and listener teardown |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Existing vitest imports and local fixture/button helpers. Import attachExplainPanel from "./agenttalk-explain-panel" after TASK-6742.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts:38` · `function fixture(options: StandaloneInfographicOptions) {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts:82` · `function button(root: ShadowRoot, text: string): HTMLButtonElement {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts:67` · `export function attachInfographicPanel(`

### Does NOT Exist

The baseline has no attachExplainPanel implementation, WidgetOptions.explain or dedicated Explain endpoint. The planned transport is the existing string query.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts#fixture",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts#button",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.ts#attachInfographicPanel"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add a sibling suite to the infographic panel tests. Capture the registered container and disposer and drive the private boolean visibility event synchronously. Use a single-slot refresh spy and mutable descriptors to simulate report replacement.
2. Exercise empty, one, subset, all and deselect with and without host checkboxes. Change filters, values and dashboard order while selecting. Remove one checked ID without notifying first; assert zero submissions until explicit confirmation.
3. Verify a named error on a selected KPI with missing data. Compare serialized fields, full table/chart context, formatted text, zero and null. Count submit calls and assert stale controls cannot mutate choices after hide or dispose.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-panel.test.ts` (MODIFY)

Anchor (1 occurrence, verified at line 95) · `describe("infographic panel", () => {`

```ts
describe("Explain selection", () => {
  it("requires confirmation when a checked KPI disappears at submit", async () => {
    // FILL IN: select two, remove one, click, assert live status and zero calls.
    // Confirm and compare the complete surviving descriptor and fresh filters.
  });
});
```

### FILL IN checklist

- [ ] Panel and inline choices stay synchronized, including the indeterminate select-all state. No submit occurs on open, selection or validation failure.

## Acceptance Criteria

- [ ] Panel and inline choices stay synchronized, including the indeterminate select-all state. No submit occurs on open, selection or validation failure.
- [ ] Checks cover one active listener, fresh empty selection after reopen, deterministic disposal and unchanged Infographic selection/generation.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-infographic-panel.test.ts`

## Test Specification

Checks cover one active listener, fresh empty selection after reopen, deterministic disposal and unchanged Infographic selection/generation. Run the command from packages/ai-parrot-server/ui.

## Agent Instructions

Use the feature worktree and verify dependencies in sdd/tasks/index/agenttalk-widget-explain.json. Recheck anchors before editing. Run validation, commit declared targets and finalize with task evidence.

## Completion Note

Pending implementation.
