# TASK-6859: /sdd-done reads the document the brief index names

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 5. The Brief Lane assumes `<slug>.brief.md`; a plan-lane run has `<slug>.plan.md`, and the index header already names the right file in `spec`.

**Host-applied file.** `.claude/commands/sdd-done.md` is protected (`packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:12`), so it is
not in the table below: a host session edits and commits it on the feature branch first, with the blueprint block
marked for that path. The other files must match it, so the simplest route is to do the whole task from that same
host session (`/sdd-start TASK-6859`). Verification of the host edit: this task's Validation Commands.

---

## Scope

**Ladder**: R6 · reuses Brief Lane step 2 (`.claude/commands/sdd-done.md:125`) · est. 2 LOC

- Change step 2 of `### 2b. Brief Lane` in the Claude command and its agy twin.
- Regenerate the two packaged copies.
- Add the test.

**NOT in scope**: any other step of `/sdd-done`; the Codex skill, which names no brief file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agent/workflows/sdd-done.md` | MODIFY | same text |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | packaged copy |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | packaged copy |
| `tests/sdd_scripts/test_sdd_done_brief_contract.py` | MODIFY | one test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# none beyond the ones the test module already has (re, Path, pytest)
```

### Existing Signatures to Use

```python
# tests/sdd_scripts/test_sdd_done_brief_contract.py
_DOC = _ROOT / ".claude/commands/sdd-done.md"      # line 11
_AGY = _ROOT / ".agent/workflows/sdd-done.md"      # line 13
def test_agy_twin_is_claude_derivative() -> None   # line 90: the twin must equal the derived Claude text
```

### Does NOT Exist

- a `sdd/briefs/<slug>.plan.md` mention in `.agents/skills/sdd-done/SKILL.md`: not needed

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_sdd_done_brief_contract.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

The code below was applied to a baseline of `dev` at 78b7cd9769 and its tests passed there. Apply it as written unless an anchor has moved.

### Steps (in order)

1. Apply the same replacement to both command files. *Why*: the twin test rebuilds the agy file from the Claude one.
2. Run `python scripts/sdd/check_asset_sync.py --write`, then `--check`, and commit the `_assets/` copies this task lists. *Why*: `test_repo_assets_in_sync` compares the real tree, so a stale copy turns this task red.
3. Append the test.

### `.claude/commands/sdd-done.md` (host-applied)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Replace this line and the start of the next one, up to ``Set `BASE_BRANCH` ``, keeping the rest: `2. Read `base_branch` and `ledger_issue` from `sdd/briefs/<slug>.brief.md`` (verified: `sdd-done.md:125`).

```markdown
2. Read `base_branch` and `ledger_issue` from the frontmatter of the document the index header names in `spec`
   (`sdd/briefs/<slug>.brief.md`, or `<slug>.plan.md` for a `/sdd-brief --plan` run). Set `BASE_BRANCH`
```
**Why**: the index is the single source for the document name.

### `.agent/workflows/sdd-done.md` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Same replacement at `2. Read `base_branch` and `ledger_issue` from `sdd/briefs/<slug>.brief.md`` (verified: `sdd-done.md:124`).

```markdown
2. Read `base_branch` and `ledger_issue` from the frontmatter of the document the index header names in `spec`
   (`sdd/briefs/<slug>.brief.md`, or `<slug>.plan.md` for a `/sdd-brief --plan` run). Set `BASE_BRANCH`
```
**Why**: twin.

### `tests/sdd_scripts/test_sdd_done_brief_contract.py` (MODIFY)

Append at the end of the file (no anchor).

```python
@pytest.mark.parametrize("path", [_DOC, _AGY], ids=["claude", "agy"])
def test_brief_lane_reads_the_document_the_index_names(path: Path) -> None:
    """FEAT-1092 AC10: a plan-lane run has ``<slug>.plan.md``, so the lane follows the index ``spec``."""
    doc = path.read_text(encoding="utf-8")
    lane = doc[doc.index("### 2b.") : doc.index("### 3. Locate the Worktree")]
    assert "the document the index header names in `spec`" in lane
    assert "<slug>.plan.md" in lane
```
**Why**: AC10, for both hosts.

### FILL IN checklist

- none: every block is complete

---

## Acceptance Criteria

- [ ] AC10: step 2 reads the document named by the index `spec`, in both command files.
- [ ] AC11: `check_asset_sync.py --check` passes.
- [ ] `ruff check` is clean on the changed Python files.
- [ ] No public symbol, file or dependency beyond the ones this task lists and the host-applied `.claude/commands/sdd-done.md`.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_done_brief_contract.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

The tests are the ones in the blueprint. Inside the worktree run them with
`PYTHONPATH=$PWD/packages/ai-parrot/src:$PWD`; without it the shared environment imports the main checkout.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug sdd-brief-plan-lane --feature-id FEAT-1092`.
2. Check that every `Depends-on` task is `done` in `sdd/tasks/index/sdd-brief-plan-lane.json`.
3. Re-run `grep -cF` for every anchor before editing; a count other than 1 means it moved: locate it again.
4. Stage only the files this task lists (a host session also stages `.claude/commands/sdd-done.md`), commit, then close with `scripts/sdd/close_task.sh TASK-6859 sdd-brief-plan-lane verified` from the worktree.
5. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: Claude (host session, /sdd-start TASK-6859)
**Date**: 2026-12-29
**Notes**: Applied the blueprint to both /sdd-done files (.claude one host-applied), regenerated the two packaged
copies, added the parametrized test. Commit 3ec0421845. Validation: the two Validation Commands, 77 passed;
check_asset_sync.py --check passed; ruff clean; parrot sdd lint check 0 residual. `black --check` would reformat
the test module, but it already would at the previous HEAD, and only pre-existing lines differ, so it was left.

**Deviations from spec**: none
