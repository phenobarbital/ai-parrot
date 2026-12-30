# TASK-6861: Documentation — wiki/sdd-tooling/sdd/plan-lane.md

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6859, TASK-6860
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 7, §10 and the workflow row of Module 6.

---

## Scope

**Ladder**: R7 · reuses the shape of `wiki/sdd-tooling/sdd/delegated-fix-lane.md:1` · est. 60 LOC

- Create the wiki page.
- Name `--plan` in the Commands table of `docs/sdd/WORKFLOW.md`.
- Add the content test.

**NOT in scope**: `sdd/WORKFLOW.md` and the other wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/plan-lane.md` | CREATE | the page |
| `docs/sdd/WORKFLOW.md` | MODIFY | Commands table row |
| `tests/sdd_scripts/test_sdd_brief_command_contract.py` | MODIFY | content test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# none beyond the ones the test module already has (Path)
```

### Existing Signatures to Use

```python
# tests/sdd_scripts/test_sdd_brief_command_contract.py
_DOC = <repo>/.claude/commands/sdd-brief.md   # line 7; _DOC.parents[2] is the repo root
```

### Does NOT Exist

- an entry for the page in `wiki/_index.yaml`: it lists sections, not pages (`sdd-tooling` exists)
- a hyphenated word in the `title:` value: write "Plan lane"

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/plan-lane.md",
      "action": "CREATE"
    },
    {
      "path": "docs/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_sdd_brief_command_contract.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

The code below was applied to a baseline of `dev` at 78b7cd9769 (the wiki page and its test excepted) and its tests passed there. Apply it as written unless an anchor has moved.

### Steps (in order)

1. Read step 7b of `.claude/commands/sdd-brief.md` as merged. *Why*: the page documents the shipped text, not the spec.
2. Write the page, following `sdd/templates/techwiki-page.md`.
3. Edit the table row and append the test.
4. Run `parrot sdd techwiki check --spec sdd/specs/sdd-brief-plan-lane.spec.md --root .` from the worktree.

### `wiki/sdd-tooling/sdd/plan-lane.md` (CREATE)

```markdown
---
title: Plan lane
summary: How /sdd-brief --plan turns a small fix into one human-approved plan, implemented here or by a worker.
---

# Plan lane (FEAT-1092)

## Purpose

FILL IN: when to use it (one-task fix or mini-feature, roughly 15-60 minutes) and when to use the regular brief,
`--split` or a spec instead. Bounded by spec §1 and §8 Q2.

## How it works

FILL IN: stage, approval with its four answers, one plan plus a one-task index, then the two executions and why the
worker gets a separate task file. Bounded by step 7b of the command.

## Public API

- [`BriefMeta`](ref:parrot.sdd.scripts.brief_meta) — frontmatter of a brief or a plan; `lane` selects the document.

## Configuration & Parameters

FILL IN: table of `--plan` with `--split`, `--no-interview`, `--inline` and `--research light`. Bounded by the
flag-interplay table of spec §2.

## Usage Examples

FILL IN: one invocation, then `/sdd-done <KEY>`.

## Gotchas

FILL IN: no size or severity limits; the step checkboxes are ticked only by inline execution; a departure is written
into the plan in the same commit. Bounded by spec §7.

## Related

- [Delegated fix lane](delegated-fix-lane.md) — the worker hand-off this lane reuses
```
**Why this shape**: the headings are those of `sdd/templates/techwiki-page.md`; the prose is authored.

### `docs/sdd/WORKFLOW.md` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). In the row that starts with `| `/sdd-brief <source>` |` (verified: `WORKFLOW.md:161`).

```text
replace  then launch its worker (`--inline` opts out) |
with     then launch its worker (`--inline` opts out); `--plan`: one human-approved plan, implemented by this session or a worker |
```
**Why**: the always-loaded page must name the flag.

### `tests/sdd_scripts/test_sdd_brief_command_contract.py` (MODIFY)

Append at the end of the file (no anchor).

```python
def test_plan_lane_is_documented() -> None:
    """AC12: the wiki page covers the gate and both executions; the workflow table names the flag."""
    root = _DOC.parents[2]
    page = (root / "wiki/sdd-tooling/sdd/plan-lane.md").read_text(encoding="utf-8")
    for token in ("--plan", "Implement here", "Launch worker", "Revise", "Cancel", "/sdd-done", "--no-interview"):
        assert token in page, token
    assert "FILL IN" not in page
    row = next(
        line for line in (root / "docs/sdd/WORKFLOW.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| `/sdd-brief <source>` |")
    )
    assert "--plan" in row
```
**Why**: AC12.

### FILL IN checklist

- [ ] `plan-lane.md` Purpose, How it works, Configuration, Usage Examples, Gotchas: authored prose; bounded by the spec sections each marker names

---

## Acceptance Criteria

- [ ] AC12: the page exists and `parrot sdd techwiki check` passes.
- [ ] The Commands table row names `--plan`.
- [ ] `ruff check` is clean on the changed Python files.
- [ ] No public symbol, file or dependency beyond the ones this task lists.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_brief_command_contract.py -q`

---

## Test Specification

The tests are the ones in the blueprint. Inside the worktree run them with
`PYTHONPATH=$PWD/packages/ai-parrot/src:$PWD`; without it the shared environment imports the main checkout.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug sdd-brief-plan-lane --feature-id FEAT-1092`.
2. Check that every `Depends-on` task is `done` in `sdd/tasks/index/sdd-brief-plan-lane.json`.
3. Re-run `grep -cF` for every anchor before editing; a count other than 1 means it moved: locate it again.
4. Stage only the files this task lists, commit, then close with `scripts/sdd/close_task.sh TASK-6861 sdd-brief-plan-lane verified` from the worktree.
5. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note


- Task: TASK-6861
- Feature: sdd-brief-plan-lane
- Implementation SHA: 951e8bce0cd2e8540e9d0d30267455a8ee5864f4
- Closed at (UTC): 2026-12-29T12:48:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 124.5s · Tokens: n/a |
