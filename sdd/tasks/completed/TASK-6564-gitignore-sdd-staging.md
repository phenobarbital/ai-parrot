# TASK-6564: Managed .gitignore block ignores the SDD staging dirs

**Feature**: FEAT-1043 — SDD installs that work in repositories other than ai-parrot
**Spec**: `sdd/specs/sdd-installer-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6563
**Assigned-to**: unassigned
**Discovered-from**: `issue:51c03cd6aa6e` (ledger, severity minor) — "SDD staging dirs sdd/state/.brief, .intake, .design_research are described as git-ignored but are not in a foreign repo"

---

## Context

The assets say the SDD staging dirs are git-ignored, but only ai-parrot's own `.gitignore`
lists them; the managed block that `parrot sdd install` writes does not. This task implements
spec Module 3.

---

## Scope

**Ladder**: R6 · reuses `GITIGNORE_BLOCK` (installer.py:50-60) · est. 3 LOC

- Append the comment and the four paths of the spec §3 M3 skeleton to `GITIGNORE_BLOCK`, after
  `/outputs/`.
- Add `test_gitignore_block_ignores_sdd_staging` next to the existing gitignore-block tests.

**NOT in scope**: `sdd/state/e2e/` (a separate issue); ai-parrot's own `.gitignore`; any asset text.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Two string lines in `GITIGNORE_BLOCK` |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | One test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.sdd.installer import GITIGNORE_BEGIN, install_sdd_integration  # tests — verified: test_installer.py:20-30
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/installer.py:50-60
GITIGNORE_BLOCK = (
    f"{GITIGNORE_BEGIN}\n"
    ...
    "# parrot runtime output (OUTPUT_DIR at the project root: generated charts, files)\n/outputs/\n"   # :58
    f"{GITIGNORE_END}"
)
# tests: test_installer.py:781 test_gitignore_block_ignores_worktrees_and_parrot_state(empty_repo, monkeypatch) — pattern
#        test_installer.py:803 test_gitignore_block_ignores_runtime_and_credential_files (parametrized rel)
```

### Does NOT Exist
- ~~A staging path in `GITIGNORE_BLOCK` today~~: `grep -n "sdd/state" installer.py` finds none
  inside the block.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_installer.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the lines to the block. *Why*: AC5.
2. Add the test, modelled on :803; run the Validation Commands.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"# parrot runtime output (OUTPUT_DIR at the project root: generated charts, files)\n/outputs/\n"' installer.py)
# AFTER — insert below that line (installer.py:58), before `f"{GITIGNORE_END}"`:
    "# SDD staging (promoted into sdd/state/<FEAT-ID>/ or pruned)\n"
    "sdd/state/.brief/\nsdd/state/.intake/\nsdd/state/.design_research/\nsdd/state/.contributions/\n"
```

### `packages/ai-parrot/tests/sdd/test_installer.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_gitignore_block_ignores_runtime_and_credential_files(' test_installer.py)
# AFTER — insert after the body of test_gitignore_block_ignores_runtime_and_credential_files (def at test_installer.py:803,
# body ends ~:807) and BEFORE the multi-line `@pytest.mark.parametrize(` at :810 that decorates
# test_gitignore_block_keeps_project_files_tracked (:823). Never insert between that decorator and its def.
@pytest.mark.parametrize("rel", ["sdd/state/.brief/x.md", "sdd/state/.intake/x.json",
                                 "sdd/state/.design_research/x.md", "sdd/state/.contributions/x.json"])
def test_gitignore_block_ignores_sdd_staging(empty_repo: Path, rel: str) -> None:
    """The managed block ignores every SDD staging dir."""
    # FILL IN: install_sdd_integration(empty_repo, hosts=("codex",)); create rel; assert
    #   `git check-ignore -q rel` exits 0 — follow test_gitignore_block_ignores_runtime_and_credential_files (:803) — bounded by AC5
```

### FILL IN checklist
- [ ] the test body; bounded by AC5

---

## Acceptance Criteria

- [ ] Spec AC5 holds; the existing gitignore tests still pass.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py -q`

(Baseline red on dev: `test_rewrite_preserves_asset_names`,
`test_shared_skill_headers_name_both_host_contracts[codex|google]`. Not for this task.)

---

## Test Specification

See spec §4 Unit Tests, M3 row.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6563 is `done` (shared `installer.py`).
2. Re-run each `grep -c`; implement; run the Validation Commands.
3. Commit only this task's two files; close with `parrot sdd task close TASK-6564 sdd-installer-fixes verified`.

---

## Completion Note


- Task: TASK-6564
- Feature: sdd-installer-fixes
- Implementation SHA: d20153706dd77c84ba4e7f9489c393e54731f2d0
- Closed at (UTC): 2026-12-17T16:36:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Four sdd/state staging dirs added to the managed .gitignore block. Merge-tier validation exit 0, only 3 baseline reds. Existing installs pick it up on re-running parrot sdd install. |
| seat_summary | Seat: opus · Backend: native · Model: opus · Attempts: 1 · Duration: n/a · Tokens: n/a |
