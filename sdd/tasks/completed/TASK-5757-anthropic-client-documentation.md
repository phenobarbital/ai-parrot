# TASK-5757: Documentation — wiki/clients/anthropic-client.md

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5751, TASK-5754, TASK-5755, TASK-5756
**Assigned-to**: unassigned

## Context

Implement spec §3 M8 and §10 docs.policy=required. Publish exactly one technical wiki page describing the completed client behavior and its limits.

## Scope

- Create the required page using sdd/templates/techwiki-page.md sections and YAML title/summary.
- Document direct/bedrock/aws backends, Fable 5.2, capability stripping/rewrites, refusal metadata/errors and opt-in refusal fallbacks.
- Include context_1m beta routing, 1M budgeting impact, and the unchanged non-streaming ceiling and default models.
- Use ref: API links to the Anthropic client/models modules and ResponseRefusedError; check examples against completed dependency tasks.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/clients/anthropic-client.md` | CREATE | Anthropic client technical wiki page |

## Codebase Contract (Anti-Hallucination)

Verified against `2d4165d9cc` on `dev`, 2026-11-30. Refresh locations/anchors after dependency tasks land;
preserve their changes. Existing references below are read-only unless listed in the target table.

### Verified Imports

```python
from parrot.clients.anthropic import AnthropicClient, ClaudeModel  # package __init__.py:1,3
from parrot.memory.compaction.budget import resolve_window  # budget.py:61
```
After TASK-5754: `from parrot.exceptions import ResponseRefusedError` (created in exceptions.py).

### Existing Signatures to Use

`packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:133` AnthropicClient constructor currently accepts backend/region_prefix; TASK-5755 adds the keyword-only refusal_fallbacks option. `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py:4` ClaudeModel gets FABLE_5_2 from TASK-5751. `packages/ai-parrot/src/parrot/exceptions.py` receives ResponseRefusedError from TASK-5754. `packages/ai-parrot/src/parrot/memory/compaction/budget.py` receives the nine 1M prefixes from TASK-5756.
`sdd/templates/techwiki-page.md` has frontmatter title/summary and Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas, Related sections. The required page is absent at planning time. API link targets must be reverified after dependencies land.

### Does NOT Exist

- wiki/clients/anthropic-client.md does not exist until this task.
- Server-side fallbacks for aws/bedrock/batches are not supported by this feature.
- No change to the default model or non-streaming 21,333-token ceiling is part of this feature.

### Exact Contract Symbols

- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel`
- `sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#resolve_window`

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/clients/anthropic-client.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel",
    "sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#resolve_window"
  ]
}
```

## Implementation Notes

**Parallelism**: TASK-5751 supplies ClaudeModel.FABLE_5_2; TASK-5754 supplies ResponseRefusedError and refusal tests; TASK-5755 supplies refusal_fallbacks and its tests; TASK-5756 supplies the documented MODEL_WINDOWS behavior. Earlier client.py guard/dispatch changes are transitively available.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Read the completed dependency implementations and verify the new signatures — documentation must describe actual shipped behavior.
2. Create the page from the repository template — its metadata and headings are consumed by the wiki tools.
3. Write separate plain-refusal and typed-error examples plus default/list fallback configuration — users need to understand when a call returns versus raises.
4. Run the mandatory techwiki command and focused API regressions — page validation and behavior validation cover different failure modes.

### `wiki/clients/anthropic-client.md` (CREATE)

Verified absent at planning time; create this file.

```markdown
---
title: Anthropic client
summary: Claude models, backend selection, request capabilities and refusal behavior.
---

# Anthropic client

## Purpose

Use AnthropicClient for Claude calls through the direct, Bedrock or AWS workspace backend.

## Public API

- [AnthropicClient](ref:parrot.clients.anthropic.client.AnthropicClient)
- [ClaudeModel](ref:parrot.clients.anthropic.models.ClaudeModel)
- [ResponseRefusedError](ref:parrot.exceptions.ResponseRefusedError)

## Configuration & Parameters

<!-- FILL IN: backend/model table and refusal_fallbacks None/default/list contract; AC-1. -->

## Usage Examples

<!-- FILL IN: complete async ask/stream/error examples using environment credentials; AC-2. -->

## Gotchas

<!-- FILL IN: direct-only/batch exclusion, beta routing, aliases, windows, ceiling; AC-3. -->

## Related

- [Client API](ref:parrot.clients.anthropic.client)
- [Model API](ref:parrot.clients.anthropic.models)
```

**Why**: Use the template structure and complete every marked prose/example section. New API symbols are supplied by dependencies, so no fabricated reference is published.

### FILL IN checklist

- [ ] Complete configuration matrix and examples from landed APIs (AC-1–2).
- [ ] Document every listed limit and validate links/page (AC-3–4).

## Acceptance Criteria

- [ ] **AC-1**: Page has valid title/summary and all template sections; explains all three backends, FABLE_5_2, sampling removal, disabled thinking and budget-to-adaptive behavior.
- [ ] **AC-2**: Examples demonstrate plain refusal metadata, ResponseRefusedError for structured ask/invoke, terminal streamed refusal, default/list opt-in fallbacks and serving-model metadata. Credentials come from environment.
- [ ] **AC-3**: Limits include direct-only fallback, no batches, beta endpoint, Sonnet 5.5 fallback-list restriction, from/from_ handling, unchanged content replay, context_1m legacy flag, 1M budget impact and 21,333 non-streaming ceiling. Explain the spec-stated Fable retention constraint and normal error propagation.
- [ ] **AC-4**: `parrot sdd techwiki check --spec sdd/specs/anthropic-upgrade.spec.md --root .` passes; all ref: links resolve and examples match the implemented API.
- [ ] **AC-5**: Exactly this required page is created; implementation source and wiki/_index.yaml are not modified.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_claude_model_guards.py::test_claude_model_exposes_fable_5_2 packages/ai-parrot/tests/unit/memory/compaction/test_budget.py::test_resolve_window -q`

## Required Documentation Check

Run `parrot sdd techwiki check --spec sdd/specs/anthropic-upgrade.spec.md --root .` and retain its successful output before completing this task.
This command is mandatory independently of the API smoke tests above. The current registered runners recognize pytest,
vitest, cargo and parrot-e2e, so the page check is an explicit acceptance gate rather than a registered test-runner command.
Do not treat passing API tests alone as documentation validation.

## Test Specification

The task-specific API smoke checks validate the documented model enum and context windows. Refusal and default-off behavior have dedicated suites in the cached feature contract. The mandatory page gate above validates the artifact itself. No additional application tests are authored by the documentation task.

## Agent Instructions

1. Use `$sdd-start TASK-5757` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5757
- Feature: anthropic-upgrade
- Implementation SHA: 0ca3fcf3a2f162286e41d563545e90337031e06d
- Closed at (UTC): 2026-12-01T00:36:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 274.6s · Tokens: n/a |
