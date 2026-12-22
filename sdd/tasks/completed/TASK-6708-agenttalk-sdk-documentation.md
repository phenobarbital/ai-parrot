# TASK-6708: Documentation — wiki/server/agenttalk-standalone-sdk.md

**Feature**: FEAT-1068 — Standalone AgentTalk JavaScript SDK
**Spec**: `sdd/specs/agenttalk-standalone-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6702, TASK-6703, TASK-6704, TASK-6705, TASK-6706, TASK-6707
**Assigned-to**: unassigned

## Context

Required TechWiki deliverable for standalone consumers and deployers. FEAT-1067 in the spec is the accepted research proposal; companion formal auth SDK is FEAT-1069.

## Scope

**Ladder**: Required documentation deliverable, spec frontmatter docs.policy and §10; covers M1–M4 contracts.

- Document installation and embedding, global API including independent safe Markdown renderer, options, toolbar actions/panels, lifecycle and context.
- Document same-origin auth, bearer callback and host request adapter including FEAT-1067 proposal / FEAT-1069 formal spec; never include secrets.
- Document CORS/CSP, nonce styling, SSE/legacy/JSON framing, error and retry semantics, wheel serving, safe content and host CSS for tables/code; link example.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/agenttalk-standalone-sdk.md` | CREATE | TechWiki integration guide |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Public browser global from TASK-6704; no imports required.

### Existing Signatures to Use

Spec §2 public interfaces; served URL from TASK-6705, manager wiring TASK-6706, portable example TASK-6707. Template sdd/templates/techwiki-page.md.

### Does NOT Exist

This TechWiki page is new; do not assume companion SDK has shipped.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/server/agenttalk-standalone-sdk.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

- Follow spec §2–4 exact interfaces, §6 anchors, and §7 patterns.
- Consumes packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts from TASK-6702; Consumes packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts from TASK-6703; Consumes packages/ai-parrot-server/ui/vite.agenttalk.config.ts from TASK-6704; Consumes packages/ai-parrot-server/src/parrot/server/ui/serving.py from TASK-6705; Consumes packages/ai-parrot-server/src/parrot/manager/manager.py from TASK-6706; Consumes examples/agenttalk_standalone.html from TASK-6707
- Verify all imports before implementation and finish every blueprint gap.

## Implementation Blueprint

### Steps (in order)

1. Document installation and embedding, global API including independent safe Markdown renderer, options, toolbar actions/panels, lifecycle and context. — implement the corresponding spec contract and preserve existing consumers.
2. Document same-origin auth, bearer callback and host request adapter including FEAT-1067 proposal / FEAT-1069 formal spec; never include secrets. — implement the corresponding spec contract and preserve existing consumers.
3. Document CORS/CSP, nonce styling, SSE/legacy/JSON framing, error and retry semantics, wheel serving, safe content and host CSS for tables/code; link example. — implement the corresponding spec contract and preserve existing consumers.

### `wiki/server/agenttalk-standalone-sdk.md` (CREATE)

```md
---
title: Standalone AgentTalk JavaScript SDK
summary: Embed the AgentTalk chat widget and render safe Markdown in a plain HTML host.
---
# Standalone AgentTalk JavaScript SDK
## Purpose
Embed a chat widget and render AgentTalk Markdown in a plain HTML host.
## Public API
<!-- FILL IN: verified global factory/renderer and complete instance API. -->
## Configuration & Parameters
<!-- FILL IN: options, credentials, context, CSP/CORS. -->
## Usage Examples
<!-- FILL IN: classic script, external trigger, toolbar/panel and host Markdown. -->
## Gotchas
<!-- FILL IN: lifecycle, errors, safe HTML, retry and release packaging. -->
## Related
<!-- FILL IN: example, auth SDK proposal/formal spec, server UI docs. -->
```

**Why** — TechWiki integration guide; implement the bounded scope and acceptance criteria above.

### FILL IN checklist

- [ ] `wiki/server/agenttalk-standalone-sdk.md` — complete techwiki integration guide and relevant acceptance criteria.

## Acceptance Criteria

- [ ] AC8–9: docs show all integration patterns and safe independent Markdown use.
- [ ] Required page passes techwiki check and matches implemented names and options.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/agenttalk-standalone-sdk.spec.md --root .`

## Test Specification

Validate required TechWiki headings, metadata, actual snippets and links with techwiki checker.

## Agent Instructions

1. Work in the feature worktree and read the complete spec.
2. Check dependency status, refresh verified contracts and anchors, update task status per SDD workflow.
3. Implement declared files only, complete every blueprint gap, run validation and record evidence in artifacts/logs.
4. Commit scoped changes and close with `parrot sdd task close TASK-6708 agenttalk-standalone-sdk verified`.

## Completion Note


- Task: TASK-6708
- Feature: agenttalk-standalone-sdk
- Implementation SHA: 983081b9d54861fe14119225142da77891e76379
- Closed at (UTC): 2026-12-21T23:36:17+00:00
- Fix commits: 983081b9d54861fe14119225142da77891e76379

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:a60d635f5747ca9f40433846 (CORS claim) |
| notes | Review fix corrected the CORS section and the example link; techwiki check ok after the fix. |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
