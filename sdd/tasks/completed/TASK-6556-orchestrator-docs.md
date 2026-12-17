# TASK-6556: Documentation — sdd-coder-orchestrator wiki page

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6549, TASK-6550, TASK-6553
**Assigned-to**: unassigned

---

## Context

Spec §10, `docs.policy: required`. Covers AC11 and the wiki half of AC17.

---

## Scope

**Ladder**: R6 · reuses the existing page · est. 0 LOC

- Update the scoring table, hard triggers, blast scope, routing rules, retry rule, result table and example plan.
- Document `parrot sdd task complexity` and the replay script.

**NOT in scope**: other wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Scoring, blast scope, report, escalation |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
None: this task edits prose only.

### Existing Signatures to Use
- `:248` `fidelity_violation` row; `:270-296` strong seats; `:298` `### Scoring system`; `:309` downstream row; `:315` downstream trigger; `:333` standard rotation; `:413` wiki blast.

### Does NOT Exist
- ~~downstream as a trigger~~ — after this feature it is evidence only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Base the text on the merged code, not on the spec, where they differ.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the sections above.
2. Run the techwiki check.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
<!-- occurrences: 1 — under "### Scoring system": drop the downstream row and trigger, then add -->
**What the blast signal measures (FEAT-1040).** Only symbols declared in files the task modifies are queried. Declared
symbols with none edited give `not_applicable`. The details record `referenced_symbols` and
`undeclared_modify_paths`. `downstream_tasks` is still collected, but the default policy (`v2`) does not score it.

### One-failure escalation (FEAT-1040)

A `standard` task always starts on a plain seat. After one plain seat fails, the next attempt runs on a strong seat.
```

### FILL IN checklist
- [ ] escalation section — the §2 outcome table, `escalated_from`, the warning, the no-strong-seat case and the native exception.
- [ ] "A strong seat never receives a standard task" and the **Retry labels** bullet — limit the first to planning and first attempts; replace the second.

---

## Acceptance Criteria

- [ ] AC11 — the page describes the new signals and the report command.
- [ ] AC17 (wiki) — the page describes the escalation rule, and no sentence states the old rule.
- [ ] `parrot sdd techwiki check --spec sdd/specs/sdd-complexity-blast-scope.spec.md --root .` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_techwiki_check.py -q`

---

## Test Specification

No new test. Also run `parrot sdd techwiki check --spec sdd/specs/sdd-complexity-blast-scope.spec.md --root .`.

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6556
- Feature: sdd-complexity-blast-scope
- Implementation SHA: da62d36003fac337dfa6bd6dfda833a9eeb8d95b
- Closed at (UTC): 2026-12-17T00:51:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 1 · Duration: 102.4s · Tokens: 1256174/6470 |
