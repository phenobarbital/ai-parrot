# TASK-6561: Documentation — wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md (neutral conventions block)

**Feature**: FEAT-1042 — repositories without their own rules stop receiving ai-parrot's conventions
**Spec**: `sdd/specs/flows-conventions-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6559, TASK-6560
**Assigned-to**: unassigned
**Discovered-from**: `issue:0be45daf142f` (ledger, severity major) — "Downstream repos get ai-parrot's own codebase conventions"

---

## Context

The spec's `docs.policy` is `required`. The page's section "Conventions & lint backstop
(FEAT-553)" says every seat receives the repository's `.agent/rules/codebase-conventions.md`.
It does not say what happens when that file is missing. This task documents spec Module 3
(AC7).

---

## Scope

**Ladder**: R6 · reuses the section at `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:461` · est. 4 LOC

- In that section, add 2–3 sentences stating:
  - a repository without `.agent/rules/codebase-conventions.md` gets a neutral block pointing
    to `sdd/CONVENTIONS.md` and its own `CLAUDE.md`/`AGENTS.md`, never ai-parrot's rules;
  - a warning is logged;
  - `parrot sdd install` prints a `note: project conventions` and
    `parrot self doctor --sdd` shows the informational `sdd: project conventions` check,
    including for an unfilled `sdd/CONVENTIONS.md`.

**NOT in scope**: any other section or page; code (TASK-6559, TASK-6560).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | 2–3 sentences in the FEAT-553 section |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
# wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:461-466
## Conventions & lint backstop (FEAT-553)

Every MCP seat receives the repo's coder rules (`.agent/rules/codebase-conventions.md`
— one consolidated file covering Python, Cython, Rust and the Svelte admin UI — via
`parrot.flows.conventions.load_project_conventions`) inline in its prompt, right after
the `sdd-coder` body. The native seat reads the same file from `.claude/rules/`. ...
```

### Does NOT Exist
- ~~An installer step that writes `.agent/rules/codebase-conventions.md`~~: the feature only
  reports the gap. Do not document it as generated.
- ~~A new wiki page~~: update this section only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Describe what TASK-6559 and TASK-6560 shipped: read their final code and quote the exact
  note prefix and check name.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged `conventions.py`, `installer.py` (`project_conventions_gaps`) and `doctor.py`
   (`_check_project_conventions`). *Why*: the page must match the shipped behaviour.
2. Add the sentences after the paragraph that ends "...right after the `sdd-coder` body. The
   native seat reads the same file from `.claude/rules/`." *Why*: AC7.
3. Run the Validation Commands and the techwiki check from Test Specification.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF '## Conventions & lint backstop (FEAT-553)' sdd-coder-orchestrator.md) -->
<!-- AFTER — inside the section that starts at sdd-coder-orchestrator.md:461, after its first paragraph's
     ".claude/rules/." sentence; FILL IN: 2–3 sentences on the neutral block, the WARNING, the install note
     `note: project conventions` and the informational doctor check `sdd: project conventions` — bounded by AC7 -->
```
**Why**: the section is the page's single place for conventions; a new subsection would split
it.

### FILL IN checklist
- [ ] The 2–3 sentences; bounded by AC7 and the shipped code

---

## Acceptance Criteria

- [ ] Spec AC7 holds.
- [ ] `parrot sdd techwiki check --spec sdd/specs/flows-conventions-fixes.spec.md --root .` reports the page present.
- [ ] No other line of the page changes.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/test_conventions.py -q`

---

## Test Specification

Run the documentation check separately from pytest:
`parrot sdd techwiki check --spec sdd/specs/flows-conventions-fixes.spec.md --root .`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug flows-conventions-fixes --feature-id FEAT-1042`).
2. Confirm TASK-6559 and TASK-6560 are `done` in `sdd/tasks/index/flows-conventions-fixes.json`.
3. Set `in-progress`, commit only the index; edit only the page; commit only that file.
4. Close with `parrot sdd task close TASK-6561 flows-conventions-fixes verified`, fill the Completion Note, commit the SDD state.

---

## Completion Note


- Task: TASK-6561
- Feature: flows-conventions-fixes
- Implementation SHA: cc9cc6c64e43ac94c9f335da3a1a368c67fe087e
- Closed at (UTC): 2026-12-17T14:48:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 87.6s · Tokens: 570014 in / 3038 out |
