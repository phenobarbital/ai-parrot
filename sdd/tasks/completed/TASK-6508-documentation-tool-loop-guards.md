# TASK-6508: Documentation — wiki/clients/tool-loop-guards.md

**Feature**: FEAT-1036 — Adaptive Tool Execution Efficiency
**Spec**: `sdd/specs/adaptive-tool-execution-efficiency.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6502, TASK-6503, TASK-6504, TASK-6506
**Assigned-to**: unassigned

---

## Context

The spec sets `docs.policy: required` (spec §10). The existing page `wiki/clients/tool-loop-guards.md` describes
the FEAT-1013 guard. Extend it with the FEAT-1036 tool-efficiency layer, following `sdd/templates/techwiki-page.md`.

---

## Scope

- Update `wiki/clients/tool-loop-guards.md` with:
  - profiles and limits (fast 2, balanced 5, thorough 10; `max_tool_rounds` 1–50; effective ceiling = min of all limits);
  - supported clients (Google chat and stream enforce the limits; the others get guidance only);
  - trusted completion (`result_sufficient_for_answer` is a hint, and `tool_result_covers_request` is synchronous, local, round-level and fails closed);
  - reuse exclusions (writes, files, volatile tools, sensitive data, resolver or output guards present, oversized results);
  - the synthetic two-call example.
- Mention the API modules `parrot.bots.abstract`, `parrot.clients.tool_loop_guard` and `parrot.clients.google.client`.

**NOT in scope**: code changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/clients/tool-loop-guards.md` | MODIFY | Add the FEAT-1036 tool-efficiency section |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Documented symbols (created by the dependency tasks):
# parrot.clients.tool_loop_guard.ToolEfficiencyPolicy, ToolLoopGuard.should_synthesize   (TASK-6502)
# parrot.tools.abstract.AbstractTool.read_only/deterministic/result_sufficient_for_answer/evidence_scope (TASK-6503)
# parrot.bots.abstract.tool_efficiency_layer, AbstractBot.tool_result_covers_request     (TASK-6504)
# parrot.clients.google.client.GoogleGenAIClient._efficiency_stop                        (TASK-6506)
```

### Existing Signatures to Use
```text
wiki/clients/tool-loop-guards.md:2  title: "Tool Loop Guards: Duplicate Failure Blocking and Spiral Halts"
```

### Does NOT Exist
- ~~A separate wiki page for tool efficiency~~: the spec lists only this page.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/clients/tool-loop-guards.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the final code of the dependency tasks, so the page documents what was actually built.
2. Add a `## Tool efficiency (FEAT-1036)` section and update the frontmatter `summary` to mention it. Keep the existing title: the spec's anchor at line 2 must stay.
3. Run `parrot sdd techwiki check`.

### `wiki/clients/tool-loop-guards.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'title: "Tool Loop Guards: Duplicate Failure Blocking and Spiral Halts"' wiki/clients/tool-loop-guards.md) -->
<!-- APPEND a new section at the end of the page -->
## Tool efficiency (FEAT-1036)

<!-- FILL IN: profiles and limits; supported clients; trusted completion; reuse exclusions; two-call example —
     bounded by spec §10 and the code as merged -->
```

### FILL IN checklist
- [ ] all five topics from spec §10

---

## Acceptance Criteria

- [ ] AC6: the page passes `parrot sdd techwiki check`.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/adaptive-tool-execution-efficiency.spec.md --root .`

---

## Test Specification

None (documentation).

---

## Agent Instructions

1. Work in the feature worktree. Check that the dependencies are `done`.
2. Update the page and run the Validation Commands.
3. Commit; `parrot sdd task close TASK-6508 adaptive-tool-execution-efficiency verified`; Completion Note.

---

## Completion Note


- Task: TASK-6508
- Feature: adaptive-tool-execution-efficiency
- Implementation SHA: a57757b18beeafbd72f8bc045c45cd68b251251b
- Closed at (UTC): 2026-12-16T03:06:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 62.9s · Tokens: 465818 in / 1440 out |
