# TASK-6741: Documentation — wiki/server/agenttalk-standalone-infographic.md

**Feature**: FEAT-1070 - Standalone AgentTalk Infographic Panel
**Spec**: `sdd/specs/agenttalk-standalone-infographic.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6738, TASK-6739, TASK-6740
**Assigned-to**: unassigned

## Context

`sdd/templates/techwiki-page.md` defines frontmatter and section order. Use wiki-relative links for sibling pages and commit-pinned repository URLs for the tracked dashboard.

## Scope

**Ladder**: R7 · reuses FEAT-1068 standalone example contract at `sdd/specs/agenttalk-standalone-sdk.spec.md:374` and local v7 reference. Does NOT Exist `StandaloneInfographicOptions` (query: `rg 'StandaloneInfographicOptions' packages/ai-parrot-server/ui/src examples`) · G5 · standalone example and wiki integration guide · est. ~100 LOC (module total).

Documents the catalog and download functions from TASK-6738, WidgetOptions.infographic from TASK-6739, and getWidgets/getContext/onSelectionModeChange in examples/agenttalk_infographic_dashboard.html from TASK-6740.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/agenttalk-standalone-infographic.md` | CREATE | Techwiki integration and deployment guide |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Documentation only. Use `sdd/templates/techwiki-page.md` and the existing `wiki/server/agenttalk-standalone-sdk.md` guide. Use the actual public option and callbacks implemented by TASK-6739/6740.

### Existing Signatures to Use

`sdd/templates/techwiki-page.md` defines frontmatter and section order. Use wiki-relative links for sibling pages and commit-pinned repository URLs for the tracked dashboard.

### Does NOT Exist

No token storage API, separate infographic SDK asset or mandatory ParrotAuth dependency.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/server/agenttalk-standalone-infographic.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#WidgetOptions",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-widget.ts#create"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Create the page from the repository techwiki template. Document WidgetOptions.infographic with a working excerpt from the tracked dashboard so callback types and defaults match implementation.
2. Cover agent data/tool prerequisites, selection, session and actual template/theme results. Explain cancellation, retry, preview and local Save with deployment-specific recovery guidance.
3. Link the existing SDK guide and a commit-pinned example link after the example lands. Validate this spec's required page.

### `wiki/server/agenttalk-standalone-infographic.md` (CREATE)

```markdown
---
title: Standalone AgentTalk infographic panel
summary: Generate and save an infographic from selected dashboard widgets.
---
# Standalone AgentTalk infographic panel
## Purpose
## Public API
## Configuration & Parameters
## Usage Examples
## Gotchas
## Related
<!-- FILL IN: use the shipped factory, dashboard callbacks and template sections; cover AC7. -->
```

**Why**: Techwiki integration and deployment guide belongs in this declared deliverable.

### FILL IN checklist

- [ ] AC7: page covers public options, auth choices, dataset and toolkit prerequisites, active filters, generation timeout, template/theme preferences and Save semantics.
- [ ] Explain cross-origin CORS, host frame-src, explicit INFOGRAPHIC_FRAME_ANCESTORS, preview timeout/retry and credential handling. Document that cancel may leave a persisted artifact.

## Acceptance Criteria

- [ ] AC7: page covers public options, auth choices, dataset and toolkit prerequisites, active filters, generation timeout, template/theme preferences and Save semantics.
- [ ] Explain cross-origin CORS, host frame-src, explicit INFOGRAPHIC_FRAME_ANCESTORS, preview timeout/retry and credential handling. Document that cancel may leave a persisted artifact.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/agenttalk-standalone-infographic.spec.md --root .`

## Test Specification

Run the spec-scoped techwiki check and verify the example link and snippets against their committed sources.

## Completion Note

- Task: TASK-6741
- Feature: agenttalk-standalone-infographic
- Implementation SHA: dce554eeb08884b8457d670a77d99053e4cd998a
- Closed at (UTC): 2026-12-22T03:59:16+00:00
- Fix commits: dce554eeb08884b8457d670a77d99053e4cd998a

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| coder_feedback | coder-feedback:034b33c85611e84f2c20774a (fallback string documented as shown message; fixed) |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 222s · Tokens: 160960 |
