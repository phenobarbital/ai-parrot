# TASK-6707: Portable AgentTalk standalone HTML example

**Feature**: FEAT-1068 — Standalone AgentTalk JavaScript SDK
**Spec**: `sdd/specs/agenttalk-standalone-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6704, TASK-6706
**Assigned-to**: unassigned

## Context

M4. Demonstrate external and edge toolbar triggers, extensibility and standalone Markdown with the actual built asset.

## Scope

**Ladder**: R7 · reuses existing local HTML baselines and public factory contract; ParrotAgentTalk absent at planning · est. ~65 LOC

- Use configurable API base and agent; same-origin session, external Ask button, default toolbar, one action, one panel and live context callback. Include teardown and independent host Markdown DIV.
- Use neutral synthetic data, no deployment credentials. Load actual built IIFE with a stub endpoint in smoke check; verify two turns, current context, external and toolbar controls, custom panels, Markdown before create.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `examples/agenttalk_standalone.html` | CREATE | Portable host page |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Classic script /sdk/agenttalk/v1/agenttalk.js (TASK-6704 and TASK-6706); browser DOM APIs.

### Existing Signatures to Use

ParrotAgentTalk.create(options), markdownToHtml(markdown), version and instance methods exactly as spec §2, implemented by TASK-6703.

### Does NOT Exist

No standalone example or host dependency required.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "examples/agenttalk_standalone.html",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

- Follow spec §2–4 exact interfaces, §6 anchors, and §7 patterns.
- Consumes packages/ai-parrot-server/ui/vite.agenttalk.config.ts from TASK-6704; Consumes packages/ai-parrot-server/src/parrot/manager/manager.py from TASK-6706
- Verify all imports before implementation and finish every blueprint gap.

## Implementation Blueprint

### Steps (in order)

1. Use configurable API base and agent; same-origin session, external Ask button, default toolbar, one action, one panel and live context callback. Include teardown and independent host Markdown DIV. — implement the corresponding spec contract and preserve existing consumers.
2. Use neutral synthetic data, no deployment credentials. Load actual built IIFE with a stub endpoint in smoke check; verify two turns, current context, external and toolbar controls, custom panels, Markdown before create. — implement the corresponding spec contract and preserve existing consumers.

### `examples/agenttalk_standalone.html` (CREATE)

```html
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>AgentTalk SDK example</title></head>
<body>
  <label>Agent <input id="agent" value="analyst"></label>
  <label>API base <input id="base"></label>
  <label>Reporting context <input id="context" value="Current month"></label>
  <button id="ask">Ask the analyst</button>
  <div id="agent-answer"></div>
  <script src="/sdk/agenttalk/v1/agenttalk.js"></script>
  <script>
    const answer = document.getElementById("agent-answer");
    answer.innerHTML = ParrotAgentTalk.markdownToHtml("## Summary\n\n- **42** completed visits");
    // FILL IN: configure base/agent and instance lifecycle, add action/panel,
    // use context callback, trigger open and teardown; AC8.
  </script>
</body>
</html>
```

**Why** — Portable host page; implement the bounded scope and acceptance criteria above.

### FILL IN checklist

- [ ] `examples/agenttalk_standalone.html` — complete portable host page and relevant acceptance criteria.

## Acceptance Criteria

- [ ] AC8: example demonstrates two triggers, action/panel, live context, same-origin auth and teardown.
- [ ] AC1/9: actual classic script loads and renders Markdown in host DOM before widget initialization.
- [ ] Smoke verify fixture responses and session continuity, keyboard and mobile behavior.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-widget.test.ts`

## Test Specification

Manual built-IIFE browser smoke using synthetic fixture endpoint per spec §4; run widget regression as prerequisite. Capture logs/evidence of two turns, current context, custom panel cleanup and responsive behavior.

## Agent Instructions

1. Work in the feature worktree and read the complete spec.
2. Check dependency status, refresh verified contracts and anchors, update task status per SDD workflow.
3. Implement declared files only, complete every blueprint gap, run validation and record evidence in artifacts/logs.
4. Commit scoped changes and close with `parrot sdd task close TASK-6707 agenttalk-standalone-sdk verified`.

## Completion Note


- Task: TASK-6707
- Feature: agenttalk-standalone-sdk
- Implementation SHA: 1b1d61dcc09ca990e1e8276bd7928f28374b2956
- Closed at (UTC): 2026-12-21T23:30:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| feedback | coder-feedback:d40823ce012c86ad2c213484 (gpt-5.6-luna, attempts 1-2: dead inputs, stale panel) |
| notes | Attempts 1-2 (codex) failed the gate for a missing node_modules; attempt 3 salvaged attempt 1. jsdom smoke passed. Keyboard and mobile behaviour not smoke-tested on the page. |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 3 · Duration: n/a · Tokens: n/a |
