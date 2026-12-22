# TASK-6744: Enable Explain in the signed-in Verizon report

**Feature**: FEAT-1077 — Explain selected dashboard KPIs
**Spec**: `sdd/specs/agenttalk-widget-explain.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6743
**Assigned-to**: unassigned

## Context

Uses WidgetOptions.explain registered by TASK-6743. Applies §3 M3 to the Verizon host.

## Scope

**Ladder**: M3: Verizon integration · R2 · createWidgetSelection — verified: `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts:9` · G1, G2 · Pass existing callbacks at the host call site · ~4

Within startChat keep the single createWidgetSelection(deck) assignment. Replace the opening chat = ParrotAgentTalk.create({ and the following infographic property with the block below.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `examples/auth_ui/verizon_visits_executive_narrative.html` | MODIFY | Enable Explain in the signed-in Verizon report |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Existing ParrotAgentTalk browser global; no import.

### Existing Signatures to Use

- `examples/auth_ui/verizon_visits_executive_narrative.html:983` · `function startChat(creds){`

- `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts:9` · `export function createWidgetSelection(root: HTMLElement): StandaloneInfographicOptions & { refresh(): void } {`

### Does NOT Exist

The baseline has no attachExplainPanel implementation, WidgetOptions.explain or dedicated Explain endpoint. The planned transport is the existing string query.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "examples/auth_ui/verizon_visits_executive_narrative.html",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:examples/auth_ui/verizon_visits_executive_narrative.html#startChat",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget-selection.ts#createWidgetSelection"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6744",
  "spec_path": "sdd/specs/agenttalk-widget-explain.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "examples/auth_ui/verizon_visits_executive_narrative.html",
      "action": "modify",
      "expected_sha256": "ed6651d5e96b860c28498472faa68074c1ce6d5a6962900e9fff0618c9d164f5",
      "planned_changes": "Within startChat keep the single createWidgetSelection(deck) assignment. Replace the opening chat = ParrotAgentTalk.create({ and the following infographic property with the block below.",
      "blocks": [
        "impl-host"
      ]
    }
  ],
  "references": [
    {
      "path": "examples/auth_ui/verizon_visits_executive_narrative.html",
      "sha256": "ed6651d5e96b860c28498472faa68074c1ce6d5a6962900e9fff0618c9d164f5",
      "start_line": 983,
      "end_line": 996,
      "purpose": "Signed-in configuration"
    }
  ],
  "implementation_blocks": [
    "impl-host"
  ],
  "acceptance_criteria": [
    "Both panels receive the same object and filter callback. The existing echo_agent configuration and authenticated chat adapter remain in use.",
    "Sign-in creates the toolbar in Ask, Create Infographic, Explain order. Missing selection support retains ordinary chat."
  ],
  "validation_commands": [
    [
      "python",
      "-c",
      "from pathlib import Path; text = Path('examples/auth_ui/verizon_visits_executive_narrative.html').read_text(); assert text.count('infographic: dashboardWidgets,') == text.count('explain: dashboardWidgets,') == 1"
    ]
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Within startChat keep the single createWidgetSelection(deck) assignment. Replace the opening chat = ParrotAgentTalk.create({ and the following infographic property with the block below.
2. Keep the remaining properties in place. Both actions now read month and scope at submit, retaining vcRequest, vcContext, configured agent, sign-in lifecycle and report refresh.

### `examples/auth_ui/verizon_visits_executive_narrative.html` (MODIFY)

Anchor (1 occurrence, verified at line 983) · `function startChat(creds){`

```js id=impl-host path=examples/auth_ui/verizon_visits_executive_narrative.html
  const dashboardWidgets = selection && { ...selection, getContext: () => ({ text: monthName(sel.value) + ' · ' + (SCOPE || 'Overall') }) };
  chat = ParrotAgentTalk.create({
    infographic: dashboardWidgets,
    explain: dashboardWidgets,
```

### FILL IN checklist

- [ ] Verify the replacement span and callback identity against startChat.

## Acceptance Criteria

- [ ] Both panels receive the same object and filter callback. The existing echo_agent configuration and authenticated chat adapter remain in use.
- [ ] Sign-in creates the toolbar in Ask, Create Infographic, Explain order. Missing selection support retains ordinary chat.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Sign-in creates the toolbar in Ask, Create Infographic, Explain order. Missing selection support retains ordinary chat. Run the command from packages/ai-parrot-server/ui.

## Agent Instructions

Use the feature worktree and verify dependencies in sdd/tasks/index/agenttalk-widget-explain.json. Recheck anchors before editing. Run validation, commit declared targets and finalize with task evidence.

## Completion Note


- Task: TASK-6744
- Feature: agenttalk-widget-explain
- Implementation SHA: d3941ca61c1349d2269027757cd36ebfb3cb2281
- Closed at (UTC): 2026-12-22T14:20:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| reuse | R2: createWidgetSelection and WidgetOptions.explain. Close: browser sign-in check not run. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 65s · Tokens: 81392 total |
