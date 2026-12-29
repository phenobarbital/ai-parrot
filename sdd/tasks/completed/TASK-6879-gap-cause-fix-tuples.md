# TASK-6879: the installer returns gap causes and fixes as tuples

**Feature**: FEAT-1094 — finalize_task and doctor fixes (fenced note heading, empty diff, sandbox-aware checks)
**Spec**: `sdd/specs/scripts-finalize-task-tech-debt-2.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6878
**Assigned-to**: unassigned
**Discovered-from**: `issue:2965e1285caa`

---

## Context

Spec §1 D, §2 M4. `worktree_test_isolation` and `project_conventions_gaps` return `"<cause>; <fix>"` and doctor splits the
string on the first `"; "`, so a cause containing that text would be cut in the wrong place.

---

## Scope

**Ladder**: R2 · reuses `worktree_test_isolation` (installer.py:1683) · est. 10 LOC

- Return `tuple[str, str] | None` from both functions.
- Unpack in doctor; format `"{cause}; {fix}"` where the installer prints.
- Adapt the existing tests and add one.

**NOT in scope**: changing any wording; a dataclass or model for the pair.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | two return types, two printed notes |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | unpack instead of partition |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | adapt assertions to the tuple |
| `packages/ai-parrot/tests/self_/test_doctor_sdd.py` | MODIFY | one test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `783e72f14f`. Locate every edit by its anchor text, not by its line number.

### Verified Imports
```python
from parrot.sdd.installer import project_conventions_gaps, worktree_test_isolation  # lazy, inside doctor's functions
```

### Existing Signatures to Use
```python
# installer.py
def worktree_test_isolation(root: Path, test_command: str | None) -> str | None  # :1683
def project_conventions_gaps(root: Path) -> str | None  # :1730
# installer.py:1964-1967 are the only users outside doctor
# doctor.py ; `cause, _, fix = problem.partition("; ")` occurs twice
def _check_worktree_tests(root: Path) -> DoctorCheck  # :457
def _check_project_conventions(root: Path) -> DoctorCheck  # :480
```

### Does NOT Exist
- ~~other callers of the two functions~~ — only `installer.py` and `doctor.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/installer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/self_/doctor.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_installer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/self_/test_doctor_sdd.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#worktree_test_isolation",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#project_conventions_gaps",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#install_sdd_integration",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#_check_worktree_tests",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#_check_project_conventions"
  ]
}
```

---

## Implementation Notes

- The printed notes must stay byte-identical; `test_install_prints_worktree_tests_note` and
  `test_install_prints_project_conventions_note` pass unmodified.
- Update both `Returns:` docstrings.

---

## Implementation Blueprint

### Steps (in order)
1. Change the two functions — *why*: the producer knows where the cause ends.
2. Update the two printed notes and doctor.
3. Adapt the tests that treat the result as a string.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)
```python
# worktree_test_isolation: `-> tuple[str, str] | None` ; REPLACES the final `return (f'{cause}; add ...' ...)`:
    return cause, (
        f'add `pythonpath = ["{layout}"]` under [tool.pytest.ini_options] in pyproject.toml '
        "(rootdir-relative, so each worktree tests its own code), or set sdd/config.json test_command to a "
        "command that sets PYTHONPATH"
    )
# project_conventions_gaps: `-> tuple[str, str] | None` ; REPLACES the final `return (f"{' and '.join(causes)}; write ..." ...)`:
    return " and ".join(causes), (
        "write .agent/rules/codebase-conventions.md (frontmatter `trigger: always_on`) "
        "with this repository's coding rules and fill sdd/CONVENTIONS.md, then re-run the host installers to "
        "refresh the conventions block in AGENTS.md/GEMINI.md"
    )
# occurrences: 1 each — REPLACE the two printed notes (:1965, :1967):
    actions.append(f"note: worktree tests — {'; '.join(isolation)}" if isolation else "")
    actions.append(f"note: project conventions — {'; '.join(gap)}" if gap else "")
```
**Why**: joining with `"; "` reproduces today's text exactly.

### `packages/ai-parrot/src/parrot/self_/doctor.py` (MODIFY)
```python
# occurrences: 2 — `cause, _, fix = problem.partition("; ")` in _check_worktree_tests and in _check_project_conventions,
# each directly above its `return DoctorCheck(name=name, ok=False, informational=True, detail=cause, fix=fix)`. REPLACE both:
    cause, fix = problem
```
**Why**: no string contract is left to break.

### FILL IN checklist
- [ ] `packages/ai-parrot/tests/sdd/test_installer.py` — assertions that use the result as text: join it with `"; "`; `gap.partition("; ")` becomes unpacking. Bounded by: same substrings asserted.
- [ ] the new test body.

---

## Acceptance Criteria

- [ ] AC1 Both functions return `(cause, fix)` or `None`; `doctor.py` has no `partition("; ")`.
- [ ] AC2 The installer's printed notes are unchanged.
- [ ] AC3 A cause containing `"; "` reaches doctor's `detail` whole.
- [ ] The Validation Commands pass and `ruff check` is clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py -q`
- `pytest packages/ai-parrot/tests/self_/test_doctor_sdd.py -q`

---

## Test Specification

- `test_gap_cause_may_contain_the_old_separator` in `test_doctor_sdd.py`: patch both functions on
  `parrot.sdd.installer` to return `("a; b", "c")`; both doctor checks have `detail == "a; b"` and `fix == "c"`.

---

## Agent Instructions

1. Work in the feature worktree; run tests with `PYTHONPATH=packages/ai-parrot/src`.
2. Verify the Codebase Contract, then implement from the Blueprint; change only the listed files.
3. Commit the code, then close the task as `docs/sdd/WORKFLOW.md` describes.
4. Fill in the note below.

---

## Completion Note

- Task: TASK-6879
- Feature: scripts-finalize-task-tech-debt-2
- Implementation SHA: ea18508d1d5de70ee016668b899d4f1b9af349ac
- Closed at (UTC): 2026-12-29T13:37:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 368.2s · Tokens: n/a |
