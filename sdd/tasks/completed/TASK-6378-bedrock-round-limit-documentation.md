# TASK-6378: Documentation — bedrock-converse, openai-compatible, bedrock-mantle

**Feature**: FEAT-1015 — Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E
**Spec**: `sdd/specs/amazon-bedrock-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6374, TASK-6375
**Assigned-to**: unassigned

## Context

Implement exactly one documentation task for the approved spec's required docs policy (§10 / AC13), using sdd/templates/techwiki-page.md. Publish usage guidance after the defining symbols land.

## Scope

**Ladder**: R7 · reuses `wiki/clients/openai-compatible.md`, `wiki/clients/bedrock-mantle.md`; no `wiki/clients/bedrock-converse.md` · est. 0 LOC

Create the Converse page and update the two existing pages listed in the spec. Explain limits, markers, budgets, credentials, caching and streaming exclusions. Fix only the explicitly stale Mantle source path. No wiki index, generated API file or additional page is declared.

**Parallel**: true
**Parallelism notes**: Consumes the new max_iterations attribute/helpers/ask interface and metadata behavior from TASK-6374 (bedrock.py) and TASK-6375 (openai_base.py and nova/mantle.py). TASK-6373's auth change is inherited through TASK-6374. Writes only the three declared wiki pages, so it may run alongside the live-test task.

**NOT in scope**: files outside the declared table; dependency changes; stream behavior changes;
new provider defaults outside this spec; implementing another task's deliverable.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/clients/bedrock-converse.md` | CREATE | Converse/Nova auth, caching and round-limit usage |
| `wiki/clients/openai-compatible.md` | MODIFY | Shared per-client limit and accounting documentation |
| `wiki/clients/bedrock-mantle.md` | MODIFY | Mantle default, Nova availability and source path |

## Codebase Contract (Anti-Hallucination)

Verified against dev during task authoring on 2026-12-11; production edit anchors
match the approved spec. Re-read all target anchors after dependencies land.

### Verified Imports
The documentation examples may use these verified imports only:
```python
from parrot.clients.amazon.bedrock import BedrockConverseClient  # bedrock.py:2552
from parrot.clients.amazon.nova import NovaClient  # nova/__init__.py:9, client.py:34
from parrot.clients.amazon.nova.mantle import BedrockMantleClient  # mantle.py:36
from parrot.clients.openai_base import OpenAIBaseClient  # openai_base.py:74
```
### Existing Signatures to Use
- `BedrockConverseBase.ask` at `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:1250`, `resume` at :2090;
  new argument/default/helper behavior is provided by TASK-6374, not assumed present at task authoring.
- `OpenAIBaseClient.ask` at `packages/ai-parrot/src/parrot/clients/openai_base.py:809`, `resume` at :1120;
  TASK-6375 provides the new shared limit and Mantle class default.
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py:115–154`: constructor forwards kwargs; region resolves
  explicit → BEDROCK_AWS_REGION → AWS_NOVA_REGION → AWS_REGION_NAME → us-east-1.
- `sdd/templates/techwiki-page.md` requires title/summary, Purpose, Public API,
  Configuration & Parameters, Usage Examples, Gotchas and Related.
- `wiki/clients/openai-compatible.md:325`: unique final section `## Live Smoke Testing`.
- `wiki/clients/bedrock-mantle.md:132`: unique final section `## Out of Scope (v1)`;
  stale source-path bullet at :8 currently points into core's old nova directory.
### Does NOT Exist
- A Converse wiki page.
- A per-call max_iterations on resume, stream synthesis, or a default limit on all OpenAI-compatible clients.
- A verified Nova model on Mantle or live acceptance evidence from skipped worker tests.


## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/clients/bedrock-converse.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/clients/openai-compatible.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/clients/bedrock-mantle.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseClient",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/client.py#NovaClient",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py#BedrockMantleClient",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.ask",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.resume",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient.ask",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient.resume",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py#BedrockMantleClient.__init__"
  ]
}
```

## Implementation Notes

Use the approved spec's §2 and §7 as the behavior contract. Keep changes confined
to the declared files and preserve unrelated edits. Use the existing environment;
never modify the shared .venv, manifests or lockfile. New functions require types
and docstrings. Format modified Python with black (120 columns), then run ruff.
Log verification under artifacts/logs/. Blueprint FILL IN markers are planning
instructions only; no unfinished placeholders may remain in implementation files.

## Implementation Blueprint

### Steps (in order)

1. Create the Converse page from the repository template — document the public behavior and its known limits in one canonical place.
2. Append focused limit sections to existing pages and correct the Mantle source-path bullet — preserve unrelated content.
3. Check all examples against the dependency implementations and run the exact spec techwiki check — documentation must describe actual APIs.

### `wiki/clients/bedrock-converse.md` (CREATE)
```markdown
---
title: Bedrock Converse and Nova text clients
summary: Native Bedrock text calls, bearer authentication, caching and bounded tool rounds.
---

# Bedrock Converse and Nova text clients

## Purpose
Use BedrockConverseClient for the native Converse wire and NovaClient for Nova.

## Public API
- [BedrockConverseBase and BedrockConverseClient](ref:parrot.clients.amazon.bedrock)
- [NovaClient](ref:parrot.clients.amazon.nova.client)

## Configuration & Parameters
<!-- FILL IN: §10 credential/profile precedence and bearer SDK compatibility.
Document constructor max_iterations, ask override, resume default and invalid values.
Explain cachePoint, SDK/model capability skips, and removal of promptCaching. -->

## Usage Examples
<!-- FILL IN: complete async example with explicit instance limit and ask override,
environment-backed credentials, finally-close, and marker inspection. No print or key literal. -->

## Gotchas
An N-round limit allows an ordinary request N+1, then synthesis only if tools remain.
Only a returned round-limit synthesis sets metadata["max_iterations_reached"].
Budget finalization takes precedence; ignored terminal tools mark an active report incomplete.
Streaming retains its existing 25-round cap without this limit or synthesis.
The reused adapter converts binary attachments to strings; text-only tests do not validate multimodal synthesis.
<!-- FILL IN: explain non-mutating Converse tool-history rewrite and budget failure propagation. -->

## Related
- [OpenAI-compatible clients](openai-compatible.md)
- [Bedrock Mantle](bedrock-mantle.md)
- [Token budgets](token-budgets.md)
```
**Why**: the template gives discoverable API references and a bounded behavior
description without promising stream or binary-attachment support.

### `wiki/clients/openai-compatible.md` (MODIFY)
Anchor `## Live Smoke Testing` at :325; occurrences: 1 (verified with
`grep -F -c`). Append after the complete existing section, at EOF:
```markdown
## Tool-round limits

OpenAIBaseClient.max_iterations defaults to None. A provider subclass or an instance
may opt into a positive limit; BedrockMantleClient defaults to 15.
<!-- FILL IN: complete constructor/subclass and ask examples, resolved-None semantics,
invalid values, resume using the instance default, and OpenAIClient/MetaClient
ask-override exclusions from spec §1. -->

A model that still requests tools on ordinary request N+1 receives a separate
tools-disabled synthesis request N+2. The request keeps tools and sets tool_choice="none".
Discarded response content never enters history; its billed usage remains included.
<!-- FILL IN: original call_id, N+2 reservation/rounds, phase work, shared accounting,
budget-forced precedence and incomplete report when terminal tools remain. -->
Streaming has no max_iterations argument and retains its existing safety cap.
```
**Why**: defaults are per provider; do not imply all OpenAI-compatible clients
become bounded or all overridden ask methods gain the new argument.

### `wiki/clients/bedrock-mantle.md` (MODIFY)
Anchor `## Out of Scope (v1)` at :132; occurrences: 1 (verified with
`grep -F -c`). Append after the complete section. Also replace the old
`packages/ai-parrot/src/parrot/clients/nova/mantle.py` path at :8 with the
declared Amazon satellite path.
```markdown
## Tool-round limits

BedrockMantleClient defaults to 15 tool rounds for ask() and resume().
<!-- FILL IN: instance/per-call configuration and link to shared synthesis, marker,
budget precedence, accounting and incomplete-answer behavior. -->
ask_stream() retains its existing 25-round safety cap and has no round-limit synthesis.
The model list verified for FEAT-1015 contains no Nova models; use Converse for Nova.
```
**Why**: document the behavior change explicitly for callers whose runs need more
than 15 rounds, without changing Mantle's provider/model configuration.

### FILL IN checklist
- [ ] Complete examples and all §10 topic bullets against implemented symbols.
- [ ] Correct the single stale source-path bullet.
- [ ] Explain marker absence for budget-forced or normal N+1 answers and no new budget report without a scope.
- [ ] Run techwiki and review the three-page diff; leave no drafting comments.


## Acceptance Criteria

- [ ] All three §10 pages exist and the exact spec techwiki check passes (AC13).
- [ ] Converse covers credential resolution, API-key/botocore compatibility, cachePoint-only behavior, default/override limits, synthesis, metadata and budget precedence.
- [ ] OpenAI page states base None versus Mantle 15, subclass/instance opt-in, which ask methods support per-call overrides, request/accounting semantics and stream exclusion.
- [ ] Mantle page explains its limit, no verified Nova models, and corrected Amazon satellite source path.
- [ ] Docs explain terminal incomplete answers, unchanged stream cap and binary-attachment conversion limitation without claiming live tests have run; no unrelated pages or generated files change.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/amazon-bedrock-fixes.spec.md --root .`

## Test Specification

No implementation tests are added. Use the registered parrot-techwiki check for this spec, validate examples against TASK-6374/TASK-6375, and manually review §10 coverage. Do not copy the feature-wide pytest list into this documentation task.

## Agent Instructions

1. Implement in the feature worktree provisioned by
   `parrot sdd worktree ensure --slug amazon-bedrock-fixes --feature-id FEAT-1015`.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/amazon-bedrock-fixes.json`.
3. Reverify the Codebase Contract and anchors before editing. Refresh any stale
   delegation packet first; do not invent signatures or broaden file ownership.
4. Update this task's index status to in-progress with its start timestamp.
5. Apply the blueprint and complete its checklist; preserve the non-goals.
6. Run the task validation commands and applicable lint/format checks, saving logs.
7. Commit only declared implementation files.
8. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD. Let it write the Completion Note and move the
   task; do not manually move the task or claim unrun checks passed.
9. Inspect and commit only this task's SDD completion state.

## Completion Note


- Task: TASK-6378
- Feature: amazon-bedrock-fixes
- Implementation SHA: 31ae5c30ecf1d8bbff998fdd314cb3406dd02db9
- Closed at (UTC): 2026-12-12T01:30:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 849s · Tokens: 119833 |
