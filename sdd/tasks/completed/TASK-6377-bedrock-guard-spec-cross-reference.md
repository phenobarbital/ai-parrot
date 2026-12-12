# TASK-6377: Record FEAT-1015 ownership in the tool-loop guard spec

**Feature**: FEAT-1015 — Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E
**Spec**: `sdd/specs/amazon-bedrock-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M5 / AC15 so the FEAT-1013 extension does not duplicate Converse/OpenAI round limits already assigned to FEAT-1015.

## Scope

**Ladder**: R6 · reuses `sdd/specs/google-tool-loop-guards.spec.md:83,805` · est. 0 LOC

Append exactly one sentence to the stated Non-Goal, one sentence to the resolved follow-up question, and one Revision History row. Preserve all other text, approval state, scope and frontmatter. This R6 task creates no files.

**Parallel**: true
**Parallelism notes**: Independent document-only writer of sdd/specs/google-tool-loop-guards.spec.md. References the approved FEAT-1015 scope; consumes no implementation symbol or generated file from another task.

**NOT in scope**: files outside the declared table; dependency changes; stream behavior changes;
new provider defaults outside this spec; implementing another task's deliverable.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/specs/google-tool-loop-guards.spec.md` | MODIFY | Two scope sentences and one revision row |

## Codebase Contract (Anti-Hallucination)

Verified against dev during task authoring on 2026-12-11; production edit anchors
match the approved spec. Re-read all target anchors after dependencies land.

### Verified Imports
None: this task edits one Markdown specification and imports no Python symbols.
### Existing Signatures to Use
- `sdd/specs/google-tool-loop-guards.spec.md:83`: Non-Goal starts
  `- **Tool disabling, forced final turn and a round limit in the OpenAI, Anthropic and Bedrock clients.**`.
- At :805: resolved follow-up starts `- [x] **Follow-up for the non-Google clients**`.
- At :834: `## Revision History`; last existing row is version 0.4 at :841.
- The spec's documentation policy (:13–17) targets existing
  `wiki/clients/tool-loop-guards.md` and `wiki/clients/abstract-client.md`.
  Run the scoped techwiki check to preserve that document contract.
### Does NOT Exist
- The FEAT-1015 cross-reference sentences or revision row.
- A need to reimplement guards, amend Google client behavior, or change any other document.
Freshness: guard implementation has landed on dev since FEAT-1015 was authored.
This task records ownership without asserting FEAT-1015 implementation has already shipped.


## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/specs/google-tool-loop-guards.spec.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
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

1. Append the Non-Goal sentence — separate this feature's loop limit from FEAT-1013 guard adoption.
2. Append the resolved-question sentence and revision row — keep the two planning locations consistent.
3. Inspect the three-line diff and run the affected spec's documentation check — preserve its existing documentation contract.

### `sdd/specs/google-tool-loop-guards.spec.md` (MODIFY)
All three anchors below have occurrences: 1 (fresh `grep -F -c --` checks).
At :83, append to the existing full line beginning
`- **Tool disabling, forced final turn and a round limit in the OpenAI, Anthropic and Bedrock clients.**`.
At :805, append to the existing full line beginning
`- [x] **Follow-up for the non-Google clients**`.
Under `## Revision History` (:834), append a row after the existing version 0.4 row.
```text
Non-Goal append:
FEAT-1015 owns the round limit and tools-disabled final turn for BedrockConverseBase and OpenAIBaseClient; this extension retains AnthropicClient halting and guard adoption.

Resolved-question append:
FEAT-1015 now owns the BedrockConverseBase and OpenAIBaseClient round limits and final turns, leaving AnthropicClient halting and guard adoption to this extension.

Revision row:
| 0.5 | 2026-12-11 | Codex | Cross-reference FEAT-1015 ownership of Converse/OpenAI round limits and final turns; retain Anthropic halting and guard adoption in the extension. |
```
**Why**: append-only scope notes preserve the prior design and approval history,
and do not claim the bounded loops are already implemented.

### FILL IN checklist
- [ ] Re-read both paragraphs and the last revision row at execution; adjust only the
  revision number/date if another revision lands first, preserving the three-change scope.
- [ ] Review the diff: exactly two appended sentences and one new table row.


## Acceptance Criteria

- [ ] Both named paragraphs explicitly assign Converse/OpenAI round limits and synthesis to FEAT-1015, leaving Anthropic halting and guard adoption to FEAT-1013's extension (AC15).
- [ ] Exactly two existing lines are extended and one revision row is added; no other text, frontmatter or status changes.
- [ ] The affected spec's existing documentation policy still passes its scoped check; manual diff review confirms the ownership wording.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/google-tool-loop-guards.spec.md --root .`

## Test Specification

No new tests for a reversible documentation-only edit. The registered parrot-techwiki runner validates this task's own spec document contract; inspect the exact diff for the cross-reference content (the techwiki check alone does not assert sentence wording).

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


- Task: TASK-6377
- Feature: amazon-bedrock-fixes
- Implementation SHA: d2abe87fb4696620502eb9de0e53584cf2f39004
- Closed at (UTC): 2026-12-12T01:02:37+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 81s · Tokens: 297321/1980 |
