# TASK-6747: Documentation — wiki/server/agenttalk-standalone-sdk.md

**Feature**: FEAT-1077 — Explain selected dashboard KPIs
**Spec**: `sdd/specs/agenttalk-widget-explain.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6744
**Assigned-to**: unassigned

## Context

Documents the dashboardWidgets configuration in TASK-6744 and the SDK option and panel it consumes. Delivers §10 of the approved spec.

## Scope

Follow sdd/templates/techwiki-page.md. Update the existing options table and Context guidance. Supply a runnable opt-in example defining the report element, API base, agent and live getContext callback. Use one selection adapter for both actions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/agenttalk-standalone-sdk.md` | MODIFY | Documentation — wiki/server/agenttalk-standalone-sdk.md |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

The example uses the standalone ParrotAgentTalk browser global.

### Existing Signatures to Use

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts:53` · `export type WidgetOptions = {`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts:9` · `export function createWidgetSelection(root: HTMLElement): StandaloneInfographicOptions & { refresh(): void } {`

- `examples/auth_ui/verizon_visits_executive_narrative.html:983` · `function startChat(creds){`

### Does NOT Exist

The baseline has no attachExplainPanel implementation, WidgetOptions.explain or dedicated Explain endpoint. The planned transport is the existing string query.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/server/agenttalk-standalone-sdk.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#WidgetOptions",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts#createWidgetSelection",
    "sym:examples/auth_ui/verizon_visits_executive_narrative.html#startChat"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Follow sdd/templates/techwiki-page.md. Update the existing options table and Context guidance. Supply a runnable opt-in example defining the report element, API base, agent and live getContext callback. Use one selection adapter for both actions.
2. Describe snapshot timing, absent values, stale choices, selected-data disclosure, same-session follow-ups and recovery on oversize. Distinguish ordinary Retry context from frozen Explain Retry.
3. Use the Store visits example, preserve period and scope and acknowledge that the card does not define IFL. Explain how hosts supply that definition and how the configured agent uses report language.

### `wiki/server/agenttalk-standalone-sdk.md` (MODIFY)

Anchor (1 occurrence, verified at line 146) · `### Context`

~~~~markdown
### Explain selected KPIs

```js
const selection = ParrotAgentTalk.createWidgetSelection(report);
const dashboardWidgets = { ...selection, getContext };
const widget = ParrotAgentTalk.create({ apiBase, agent, infographic: dashboardWidgets, explain: dashboardWidgets });
```
~~~~

### FILL IN checklist

- [ ] Guide documents Explain-only and shared configuration, complete selected data, fresh submits and frozen retries.

## Acceptance Criteria

- [ ] Guide documents Explain-only and shared configuration, complete selected data, fresh submits and frozen retries.
- [ ] The grounded example and runnable configuration match the signed-in host. The spec-scoped techwiki check passes.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/agenttalk-widget-explain.spec.md --root .`

## Test Specification

The grounded example and runnable configuration match the signed-in host. The spec-scoped techwiki check passes. Run from the repository root.

## Agent Instructions

Use the feature worktree and verify dependencies in sdd/tasks/index/agenttalk-widget-explain.json. Recheck anchors before editing. Run validation, commit declared targets and finalize with task evidence.

## Completion Note


- Task: TASK-6747
- Feature: agenttalk-widget-explain
- Implementation SHA: 78aad3bc7ee28c50c91f6f7bae4c8333bb698c7e
- Closed at (UTC): 2026-12-22T14:25:59+00:00
- Fix commits: 78aad3bc7ee28c50c91f6f7bae4c8333bb698c7e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fix | Corrected missing-data behaviour and member count (feedback coder-feedback:e7ea625bfe466eba60be2e52). |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 169s · Tokens: 119883 total |
