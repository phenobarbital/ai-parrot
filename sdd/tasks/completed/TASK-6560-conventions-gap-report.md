# TASK-6560: Report missing repository conventions at install time and in doctor

**Feature**: FEAT-1042 — repositories without their own rules stop receiving ai-parrot's conventions
**Spec**: `sdd/specs/flows-conventions-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0be45daf142f` (ledger, severity major) — "Downstream repos get ai-parrot's own codebase conventions"

---

## Context

No installer deploys `.agent/rules/codebase-conventions.md`, and `parrot sdd install` seeds
`sdd/CONVENTIONS.md` as an empty template. Nothing tells the user. This task implements spec
Module 2 (§2 "Gap report", "Install note", "Doctor"), following TASK-5118's
`worktree_test_isolation` / `_check_worktree_tests` pattern.

---

## Scope

**Ladder**: R7 · reuses the `worktree_test_isolation` pattern (installer.py:1677), `_check_worktree_tests` (doctor.py:455), `_assets_root` (installer.py:208), `DoctorCheck` (doctor.py:43) · est. 45 LOC

- Add `project_conventions_gaps(root)` to `installer.py`, right after `worktree_test_isolation`.
- Append the `note: project conventions — <gap>` action right after the TASK-5118 note.
- Add `_check_project_conventions(root)` to `doctor.py`, right after `_check_worktree_tests`, and
  call it right after `checks.append(_check_worktree_tests(root))`.
- Add the five M2 tests of spec §4.

**NOT in scope**: `conventions.py` (TASK-6559); generating the rule file; filling ai-parrot's own
`sdd/CONVENTIONS.md`; the wiki (TASK-6561).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `project_conventions_gaps()` and the install note |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `_check_project_conventions()` and its call |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | 4 tests: three gap cases and the install note |
| `packages/ai-parrot/tests/self_/test_doctor_sdd.py` | MODIFY | 1 test: the informational check |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# installer.py already has: `logger = logging.getLogger(__name__)` (:39), `Path`, and `_assets_root()` (:208)
from parrot.sdd.installer import install_sdd_integration  # tests — verified: test_installer.py:26 (import block :20-30)
from parrot.sdd.installer import project_conventions_gaps  # tests — NEW in this task; add it to that import block
from parrot.self_ import doctor  # tests — verified: test_doctor_sdd.py:21
from importlib import resources  # tests — to read the seed: resources.files("parrot.sdd") / "_assets" / "sdd" / "CONVENTIONS.md"
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/installer.py
def _assets_root() -> Traversable:  # line 208
def worktree_test_isolation(root: Path, test_command: str | None) -> str | None:  # lines 1677-1723; returns f"{cause}; {fix}"
# install_sdd_integration, lines 1921-1922:
#     isolation = worktree_test_isolation(root, config.test_command)  # TASK-5118
#     actions.append(f"note: worktree tests — {isolation}" if isolation else "")

# packages/ai-parrot/src/parrot/self_/doctor.py
class DoctorCheck(BaseModel):  # line 43 — name: str; ok: bool; detail: str = ""; fix: str = ""; informational: bool = False
def _check_worktree_tests(root: Path) -> DoctorCheck:  # line 455 — lazy import from parrot.sdd.installer; problem.partition("; ")
# _check_sdd: line 410 `checks.append(_check_worktree_tests(root))`

# tests
# test_installer.py:33 `empty_repo` fixture (git init + README); :1064 test_install_prints_worktree_tests_note (pattern)
# test_doctor_sdd.py:80 test_ready_repo_has_no_sdd_failures (doctor.failed() ignores informational checks)
```

### Does NOT Exist
- ~~Any existing check of `.agent/rules/` or of the `sdd/CONVENTIONS.md` seed~~ in installer or
  doctor (query `rg -n "CONVENTIONS.md|agent/rules"` over both files: no hits).
- ~~`DoctorCheck(level=...)`~~ or ~~`warning=`~~: informational checks use `informational=True`.
- ~~A seed path constant for CONVENTIONS.md~~: build it as `_assets_root() / "sdd" / "CONVENTIONS.md"` (manifest `sdd/CONVENTIONS.md`, `_assets/manifest.json:564`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/self_/doctor.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/self_/test_doctor_sdd.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#install_sdd_integration",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_assets_root",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#_check_sdd",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#DoctorCheck"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Read-only and never raises. On `OSError`, `logger.debug(...)` and return `None`, as
  `worktree_test_isolation` does.
- Compare the CONVENTIONS text after `.replace("\r\n", "\n").rstrip()` on both sides (AC4,
  CRLF included).
- The doctor check is always `informational=True`, so it never fails doctor (AC6).
- Baseline red on `dev` (`7c7123250a`), not caused by and not for this task:
  - `test_doctor_sdd.py::test_doctor_cli_pin_provenance`;
  - `test_installer.py::test_rewrite_preserves_asset_names`;
  - `test_installer.py::test_shared_skill_headers_name_both_host_contracts[codex|google]`.

---

## Implementation Blueprint

### Steps (in order)
1. Add `project_conventions_gaps` after `worktree_test_isolation`. *Why*: same family and
   shape, and doctor imports it lazily from the same module.
2. Append the install note after the TASK-5118 note. *Why*: AC5; notes stay grouped.
3. Add `_check_project_conventions` after `_check_worktree_tests`, and call it after line 410.
   *Why*: AC6.
4. Add the tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def worktree_test_isolation(root: Path, test_command: str | None) -> str | None:' installer.py)
# AFTER — insert after the end of worktree_test_isolation (its last line is installer.py:1721, before the next def at :1724),
# two blank lines around
def project_conventions_gaps(root: Path) -> str | None:
    """Why this repository's SDD agents work without repository conventions, else None.

    Causes: ``.agent/rules/codebase-conventions.md`` is missing; ``sdd/CONVENTIONS.md`` is missing or its
    text equals the seed shipped at ``_assets_root() / "sdd" / "CONVENTIONS.md"`` (line endings normalized
    to ``\\n``, trailing whitespace stripped). Read-only and never raises: an OSError returns None.

    Returns:
        ``"<cause>[ and <cause>]; <fix>"`` (split on ``"; "`` like ``worktree_test_isolation``), or None.
    """
    try:
        causes: list[str] = []
        if not (root / ".agent" / "rules" / "codebase-conventions.md").is_file():
            causes.append(".agent/rules/codebase-conventions.md is missing, so coding agents get a neutral block "
                          "instead of this repository's rules")
        # FILL IN: read root/"sdd"/"CONVENTIONS.md" (missing → cause "sdd/CONVENTIONS.md is missing") and the seed
        #   (_assets_root() / "sdd" / "CONVENTIONS.md").read_text(encoding="utf-8"); equal after
        #   .replace("\r\n", "\n").rstrip() → cause "sdd/CONVENTIONS.md is still the unfilled template" — bounded by AC4
    except OSError as exc:
        logger.debug("project conventions check skipped: %s", exc)
        return None
    if not causes:
        return None
    return (
        f"{' and '.join(causes)}; write .agent/rules/codebase-conventions.md (frontmatter `trigger: always_on`) "
        "with this repository's coding rules and fill sdd/CONVENTIONS.md, then re-run the host installers to "
        "refresh the conventions block in AGENTS.md/GEMINI.md"
    )

# occurrences: 1 (verified: grep -cF '    isolation = worktree_test_isolation(root, config.test_command)  # TASK-5118' installer.py)
# AFTER — insert below the NEXT line, `    actions.append(f"note: worktree tests — {isolation}" if isolation else "")` (installer.py:1922)
    gap = project_conventions_gaps(root)
    actions.append(f"note: project conventions — {gap}" if gap else "")
```
**Why this shape**: the `<cause>; <fix>` contract lets doctor reuse `partition("; ")`
unchanged. An empty string is how `install_sdd_integration` already says "no note" (see
:1920-1922).

### `packages/ai-parrot/src/parrot/self_/doctor.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    checks.append(_check_worktree_tests(root))' doctor.py)
# AFTER — insert below `    checks.append(_check_worktree_tests(root))` (verified: doctor.py:410)
    checks.append(_check_project_conventions(root))

# occurrences: 1 (verified: grep -cF 'def _check_worktree_tests(root: Path) -> DoctorCheck:' doctor.py)
# AFTER — insert after the end of _check_worktree_tests (doctor.py:455-476), two blank lines around
def _check_project_conventions(root: Path) -> DoctorCheck:
    """Informational: the repository lacks its own coder rules or still has the unfilled CONVENTIONS.md seed."""
    name = "sdd: project conventions"
    try:
        from parrot.sdd.installer import project_conventions_gaps  # FEAT-1042 — lazy, like _check_worktree_tests
    except ImportError:
        return DoctorCheck(name=name, ok=True, informational=True,
                           detail="parrot.sdd.installer unavailable in this build")
    problem = project_conventions_gaps(root)
    if problem is None:
        return DoctorCheck(name=name, ok=True, informational=True,
                           detail="repository rules and sdd/CONVENTIONS.md are in place")
    cause, _, fix = problem.partition("; ")
    return DoctorCheck(name=name, ok=False, informational=True, detail=cause, fix=fix)
```
**Why**: this mirrors `_check_worktree_tests` line for line, so its behaviour on a broken
build is the same.

### `packages/ai-parrot/tests/sdd/test_installer.py` (MODIFY)
```python
# Add `project_conventions_gaps,` to the `from parrot.sdd.installer import (...)` block (test_installer.py:20-30, alphabetical).
# occurrences: 1 (verified: grep -cF 'def test_install_prints_worktree_tests_note(empty_repo: Path) -> None:' test_installer.py)
# AFTER — insert after test_install_prints_worktree_tests_note (test_installer.py:1064-1068)
def _seed_text() -> str:
    from importlib import resources

    return (resources.files("parrot.sdd") / "_assets" / "sdd" / "CONVENTIONS.md").read_text(encoding="utf-8")


def test_project_conventions_gaps_missing_rule(empty_repo: Path) -> None:
    """No .agent/rules file, filled CONVENTIONS.md: the cause names the rule file."""
    # FILL IN: write a filled sdd/CONVENTIONS.md; gap = project_conventions_gaps(empty_repo); assert the rule
    #   file is in the cause part and both file names are in the fix part — bounded by AC4


def test_project_conventions_gaps_seed_conventions(empty_repo: Path) -> None:
    """Rule present, CONVENTIONS.md equal to the seed (LF and CRLF): the cause names sdd/CONVENTIONS.md."""
    # FILL IN: bounded by AC4


def test_project_conventions_gaps_none_when_filled(empty_repo: Path) -> None:
    """Both present and the CONVENTIONS.md differs from the seed: None."""
    # FILL IN: bounded by AC4


def test_install_prints_project_conventions_note(empty_repo: Path) -> None:
    """install_sdd_integration on a fresh repository notes the missing conventions."""
    actions = install_sdd_integration(empty_repo, hosts=("codex",))
    assert any(a.startswith("note: project conventions — ") for a in actions)
```

### `packages/ai-parrot/tests/self_/test_doctor_sdd.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_ready_repo_has_no_sdd_failures(ready_repo: Path) -> None:' test_doctor_sdd.py)
# AFTER — insert after test_ready_repo_has_no_sdd_failures (test_doctor_sdd.py:80-82)
def test_project_conventions_check_is_informational(tmp_path: Path) -> None:
    """A gap is ok=False but informational; a filled repository is ok=True."""
    # FILL IN: empty tmp_path → check = doctor._check_project_conventions(tmp_path): not ok, informational, detail
    #   and fix non-empty; then write .agent/rules/codebase-conventions.md and a non-seed sdd/CONVENTIONS.md
    #   → ok and informational — bounded by AC6
```

### FILL IN checklist
- [ ] `installer.py::project_conventions_gaps`: the CONVENTIONS.md branch; bounded by AC4
- [ ] `test_installer.py`: the three gap-test bodies; bounded by AC4
- [ ] `test_doctor_sdd.py`: the informational test body; bounded by AC6

---

## Acceptance Criteria

- [ ] Spec AC4, AC5 and AC6 hold.
- [ ] The Validation Commands pass, except the baseline reds listed under Key Constraints.
- [ ] `ruff check` is clean on the four files.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py -q`
- `pytest packages/ai-parrot/tests/self_/test_doctor_sdd.py -q`

---

## Test Specification

See spec §4 Unit Tests, M2 rows, and the blueprint above.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug flows-conventions-fixes --feature-id FEAT-1042`).
2. Re-run each blueprint `grep -c`; on a count of 0, stop and report drift.
3. Set `in-progress` in `sdd/tasks/index/flows-conventions-fixes.json`; commit only that file.
4. Implement, complete every FILL IN, run the Validation Commands and `ruff check`.
5. Commit only this task's four files; close with `parrot sdd task close TASK-6560 flows-conventions-fixes verified`.

---

## Completion Note


- Task: TASK-6560
- Feature: flows-conventions-fixes
- Implementation SHA: fdae00fd051a405c77ae2d2f9d402932724cd8c5
- Closed at (UTC): 2026-12-17T14:45:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: ~1.5m · Tokens: n/a |
