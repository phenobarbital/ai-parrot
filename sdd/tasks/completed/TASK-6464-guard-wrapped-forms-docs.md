# TASK-6464: Documentation — sdd-coder-orchestrator guard section

**Feature**: FEAT-1029 — Test-scope guard recognises a wrapped lone runner command
**Spec**: `sdd/specs/test-scope-guard-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6463
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 2 and §10. The "Guard (task tier only)" section does not say which command forms the guard
recognises, which is how the gap behind `issue:23a424623807` went unnoticed.

---

## Scope

**Ladder**: R6 · reuses the existing section (`sdd-coder-orchestrator.md:623`) · est. 0 LOC

- Add one paragraph and one short list to the existing section.

**NOT in scope**: any other section, any other page, the sentence about the codex hook (a separate ledger issue covers it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | Guard section: recognised and ignored command forms |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py
def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:  # behaviour set by TASK-6463
```

### Does NOT Exist
- ~~a configuration switch for the recognised forms~~ — they are constants in `guard.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md", "action": "MODIFY"}
  ],
  "contract_symbols": ["sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py#guard_bash"]
}
```

---

## Implementation Notes

- Read TASK-6463's merged code first: the page describes what it does, not what the spec hoped for.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the text at the end of the Guard section — *why*: readers meet the rule next to the guard's description.
2. Run the techwiki check — *why*: it validates the page's structure and links.

### `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (MODIFY)
```markdown
# occurrences: 1 (verified: grep -cF)
# AFTER — insert below the paragraph that ends with `returning the scoped command the seat should run in its place.`
# and above `### Core detection and escalation`

`guard_bash` decides on one runner command, bare or wrapped the way native coders write it. It peels, in this order:

- a leading `cd <worktree root> &&`;
- `source <path>/bin/activate &&`, which the rewritten command keeps;
- a trailing `2>&1` and a final `| tail …` or `| head …`, which the rewritten command drops.

Anything else that is compound is allowed untouched and left to the engine gate: a second command, `;`, `||`, another
pipe, a redirection to a file, or a `cd` to any other directory (FEAT-1029).
```
**Why**: it states the accepted forms as a closed list, so a future change to them has an obvious place to update.

### FILL IN checklist
- None.

---

## Acceptance Criteria

- [ ] AC7 of the spec holds and the text matches the merged `guard.py`.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/test-scope-guard-fixes.spec.md --root .`

---

## Test Specification

None: prose only.

---

## Agent Instructions

Follow `sdd/templates/task.md` § Agent Instructions.

---

## Completion Note


- Task: TASK-6464
- Feature: test-scope-guard-fixes
- Implementation SHA: 3e6dafd0ab1cbe499c9ab34402a4572f2558ed9d
- Closed at (UTC): 2026-12-14T23:45:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 53.5s · Tokens: 273881/1368 |
