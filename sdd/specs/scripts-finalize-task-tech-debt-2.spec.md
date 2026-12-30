---
jira: NAV-11049
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, dev-loop]
tags: [sdd, dev-loop, finalize, doctor, sandbox, ledger-fix]
docs:
  policy: none
---

# Feature Specification: finalize_task and doctor fixes (fenced note heading, empty diff, sandbox-aware checks)

**Feature ID**: FEAT-1094
**Date**: 2026-12-29
**Author**: /sdd-fix (agent:sdd-fix:f4a9d864)
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:11deac127bdc` (primary), `issue:9ff3a224bdbe`, `issue:5c1d4a7c7342`, `issue:3603141d1c6e`, `issue:2965e1285caa`

> Ledger-driven fix. Drains the `/sdd-fix` group `fixgroup:4e82d957d6be` (lane `sdd`: `max_severity` is `major`). Parents
> FEAT-1042 and FEAT-1052 are completed. FEAT-1092 is reported open by the plan, but only because dev's index lags: on
> its branch every task is done and `completed_at` is stamped, so this is a new feature and not an addition to it.

---

## 1. Motivation & Business Requirements

### Problem Statement

**A. finalize destroys a task record (`issue:11deac127bdc`, major).** `_apply_completion_note` and `_strip_note_section`
(`finalize_task.py`) take the first line matching `^## Completion Note`. When the task's Implementation Blueprint quotes
that heading inside a fenced block, the note is written into the block and everything up to the next `## ` line is
deleted. This happened to TASK-6856 (FEAT-1092; restored by hand in `41c1c1fad8`). The issue also names TASK-6860; that
record was cut by a hand-written closing note, not by finalize (no finalize journal, and the cut is in the middle of a
line, which `^##` cannot match), so it is not evidence for this defect and nothing here addresses it.

**B. finalize accepts evidence that changed nothing (`issue:9ff3a224bdbe`).** The fidelity check passes on an empty
changed-file list, so a task that declares files can close on an empty commit.

**C. Doctor reports host failures that are sandbox properties (`issue:3603141d1c6e`).** Inside Claude Code's native
sandbox nested user namespaces are denied by design and `gh` cannot reach the keyring, so `parrot self doctor` prints
failures whose fixes tell the user to loosen AppArmor or to log in again.

**D. Fragile gap strings (`issue:2965e1285caa`).** The installer returns `"<cause>; <fix>"` and doctor splits it on the
first `"; "`; a cause containing `"; "` would be split in the wrong place.

**E. FEAT-1052 review nitpicks (`issue:5c1d4a7c7342`).** The `ImportError` branch of `_check_ruff` has no test, a test
comment points at a task file, and `finalize_task.py` holds two copies of the `merge-base --is-ancestor` call.

### Goals
- Goal 1: finalize writes the note only at a heading outside fenced blocks, and never deletes other text.
- Goal 2: finalize refuses a task that declares files when its commits changed none.
- Goal 3: one ancestry helper in `finalize_task.py`; error texts and error classes unchanged.
- Goal 4: inside Claude Code's sandbox doctor reports the nested-userns and failed `gh` checks as skipped, and the
  post-install welcome does not claim that nested Bubblewrap works.
- Goal 5: the installer returns `(cause, fix)`; printed output is unchanged.

### Non-Goals (explicitly out of scope)
- Refusing an `implementation_sha` that another task already used, or binding the review to the attempt's merge commit.
  The journals under `artifacts/logs/sdd-coder-usage/finalize_task` show 92 commits shared by two or more closed tasks of
  the same feature (856 journals), so that rule would refuse an established practice. FEAT-1052 left the binding to the
  engine. `issue:9ff3a224bdbe` offers the empty-diff refusal as its first alternative; that is what is built.
- Hand-written completion notes (TASK-6860).
- Repairing old task files whose fences are unbalanced.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:b36f8f660edd4a24fab5cdab3b585541bbaa220f1eb060fa6028bf49f85ccdcf evaluation_digest=sha256:e1784df8648ee7ee21194e7eba79f382ce101bea3f01dd4049aef75c15854841 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1.** A private `_note_section_span(text)` returns the offsets of the note section, using `_mask_fences`
(`check_spec_ladder.py`), which blanks fenced lines and keeps the line count. Both the heading and the section end
ignore fenced lines. `_strip_note_section` and `_apply_completion_note` use it. With no heading outside a fence the note
is appended at the end of the file, and it is not appended again when the text already contains it (resume). A prototype
over the 7,062 task records of FEAT-1092's branch lost no text and was idempotent on every file; TASK-6856 is the only
one where the old rule picks a different heading.

**M2.** `_is_ancestor(older, newer, repo_root, *, subject, against, suffix="")` runs the git call, returns the boolean
and raises `InvalidEvidenceError` for any exit code other than 0 or 1, with today's text:
`"<subject> could not be checked against <against> (<stderr or 'git error'>)<suffix>"`. `_require_in_history` and
`_require_review_lineage` use it. After the fidelity check, `finalize_task` raises `InvalidEvidenceError` when
`expected_files` is not empty and `changed_files` is. The message names the host path (`parrot sdd task close`). A task
that declares no files still closes.

**M3.** `_inside_claude_sandbox()` is `os.environ.get("SANDBOX_RUNTIME") == "1"`, the marker the SDD sandbox hook already
trusts. `check_bwrap_sandbox` still fails when `bwrap` is missing; when it is present and the process is sandboxed it
returns the skipped result instead of probing. `_check_gh` still runs `gh auth status`: success stays success, and only
a failure becomes skipped. A skipped check is `ok=True, informational=True`. `build_welcome_markdown` prints
"nested Bubblewrap works" only when no check was skipped, otherwise it prints the skipped detail.

**M4.** `worktree_test_isolation` and `project_conventions_gaps` return `tuple[str, str] | None`. Doctor unpacks; the
installer prints `"{cause}; {fix}"`, so its output is byte-identical.

### Integration Points
| Existing Component | Integration Type | Notes |
|---|---|---|
| `_mask_fences` | reuses | imported by `finalize_task.py` |
| `build_welcome_markdown` | modifies | consumer of `check_bwrap_sandbox` |
| `install_sdd_integration` | modifies | prints the two gap notes |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: fence-aware completion note | R2 | `_mask_fences` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:106` | Goal 1, AC1-3 | 1 private helper | ~25 |
| M2: ancestry helper and empty diff | R2 | `_run_git` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:129` | Goal 2-3, AC4-6 | 1 private helper, 1 check | ~25 |
| M3: sandbox-aware doctor | R2 | `DoctorCheck` — verified: `packages/ai-parrot/src/parrot/self_/doctor.py:43` | Goal 4, AC7-10 | 2 private helpers, 3 branches | ~25 |
| M4: gap tuples | R2 | `worktree_test_isolation` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:1683` | Goal 5, AC11 | return type of 2 functions | ~10 |

Totals: 4 modules — reuse 4 · stdlib/platform 0 · dependency 0 · single change 0 · new 0 · deferred 0 · est. new LOC ~85

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | helper name, return shape and fallback fixed in §2 | |
| M2 | yes | signature and message shape fixed in §2 | |
| M3 | yes | marker, check names and skipped text fixed in §2 | |
| M4 | yes | return type fixed in §2 | |

### Module 1: fence-aware completion note
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py`
- **Responsibility**: locate the real note section.
- **Depends on**: `_mask_fences`
- **Interface Skeleton**:
  ```python
  def _note_section_span(text: str) -> tuple[int, int, int] | None:
      """(heading start, heading line end, section end) of the first note heading outside a fence, or None."""
  ```

### Module 2: ancestry helper and empty diff
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py`
- **Responsibility**: one tri-state ancestry check; refuse a declared-files task whose commits changed nothing.
- **Depends on**: Module 1 (same file only)
- **Interface Skeleton**:
  ```python
  def _is_ancestor(older: str, newer: str, repo_root: Path, *, subject: str, against: str, suffix: str = "") -> bool:
      """Whether *older* is an ancestor of (or equal to) *newer*; InvalidEvidenceError when git cannot compare them."""
  ```

### Module 3: sandbox-aware doctor
- **Path**: `packages/ai-parrot/src/parrot/self_/doctor.py`, `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py`
- **Responsibility**: report sandbox properties as skipped, not as host failures.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  def _inside_claude_sandbox() -> bool:
      """Whether this process runs inside Claude Code's native sandbox (``SANDBOX_RUNTIME=1``)."""

  def _sandbox_skipped(name: str) -> DoctorCheck:
      """An informational pass for a check whose result would describe the sandbox and not the host."""
  ```

### Module 4: gap tuples
- **Path**: `packages/ai-parrot/src/parrot/sdd/installer.py`, `packages/ai-parrot/src/parrot/self_/doctor.py`
- **Responsibility**: structured `(cause, fix)` instead of a string that is split.
- **Depends on**: Module 3 (same file `doctor.py` only)
- **Interface Skeleton**:
  ```python
  def worktree_test_isolation(root: Path, test_command: str | None) -> tuple[str, str] | None: ...  # verified: installer.py:1683
  def project_conventions_gaps(root: Path) -> tuple[str, str] | None: ...  # verified: installer.py:1730
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_fenced_note_heading_is_not_the_note_section` | 1 | Fenced heading before the real one: finalize keeps the whole blueprint and writes the note at the real heading. Fails on dev. |
| `test_apply_completion_note_is_idempotent` | 1 | With a real heading, with none, and with only a masked one: applying twice equals applying once, and no original line is lost. |
| `test_twin_comparison_sees_text_after_a_fenced_heading` | 1 | Twins that differ after a fenced heading are divergent. Fails on dev. |
| `test_empty_diff_is_refused_when_files_are_declared` | 2 | `implementation_sha` is an empty commit: refused before any mutation. Fails on dev. |
| `test_doctor_inside_claude_sandbox_skips_host_checks` | 3 | Sandboxed: nested userns and failed `gh` are informational passes, no probe runs, `gh` success stays success, missing `bwrap` still fails. |
| `test_ruff_check_without_sdd_coder_is_informational` | 3 | `ImportError` branch of `_check_ruff`. |
| `test_render_welcome_skipped_check` | 3 | A skipped check never renders "nested Bubblewrap works". |
| `test_gap_cause_may_contain_the_old_separator` | 4 | A cause with `"; "` reaches doctor's `detail` whole. Fails on dev. |

### Integration Tests
| Test | Description |
|---|---|
| `test_finalize_task.py` (existing) | Every lineage, scope and replay scenario stays green with unchanged messages. |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_optimization_workflow_contracts.py
- packages/ai-parrot/tests/self_/test_doctor_sdd.py
- packages/ai-parrot/tests/self_/test_doctor_bwrap_public.py
- packages/ai-parrot/tests/knowledge/wiki/test_welcome.py
- packages/ai-parrot/tests/sdd/test_installer.py
markers: none

### Validation Notes
> Run from the feature worktree with `PYTHONPATH=packages/ai-parrot/src`. Baseline on dev: `test_finalize_task.py`,
> `test_doctor_sdd.py`, `test_doctor_bwrap_public.py` and `test_installer.py` pass together (169 tests).

---

## 5. Acceptance Criteria

- [ ] AC1 A note heading inside a fenced block is never treated as the note section; the text around it is kept.
- [ ] AC2 Applying the same note twice changes nothing the second time, also when no heading exists outside a fence.
- [ ] AC3 Twin comparison ignores only the real note section.
- [ ] AC4 A task that declares files and whose `implementation_sha` and `fix_commits` changed none is refused with
      `InvalidEvidenceError` before any mutation; a task that declares no files is not.
- [ ] AC5 `finalize_task.py` contains `"--is-ancestor"` in code once; existing lineage tests pass unmodified.
- [ ] AC6 The comment naming "Implementation Notes" is gone from `test_finalize_task.py`.
- [ ] AC7 With `SANDBOX_RUNTIME=1` and `bwrap` present, `check_bwrap_sandbox` runs no probe and reports
      `sdd: bwrap nested userns` as an informational pass whose detail starts with `skipped:`.
- [ ] AC8 With `SANDBOX_RUNTIME=1`, a failed `gh auth status` is an informational pass; without it, today's failure.
- [ ] AC9 The welcome does not print "nested Bubblewrap works" when a check was skipped.
- [ ] AC10 The `ImportError` branch of `_check_ruff` is tested.
- [ ] AC11 Both installer functions return `(cause, fix)` or `None`; no `partition("; ")` remains in `doctor.py`; the
      installer's printed notes are unchanged.
- [ ] AC12 The tests in §4 exist, every Validation Contract file passes, and `ruff check` is clean on the changed files.

---

## 6. Codebase Contract

Verified against `origin/dev` @ `783e72f14f`.

### Verified Imports
```python
from parrot.sdd.scripts.check_spec_ladder import _mask_fences  # check_spec_ladder.py:106
from parrot.flows.dev_loop.sdd_coder.fidelity import check_fidelity, parse_task_files  # finalize_task.py:49
from parrot.self_.doctor import DoctorCheck, check_bwrap_sandbox  # welcome.py:8
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:106
def _mask_fences(spec_md: str) -> str  # splitlines(), fenced lines become "", "\n".join; same line count
# packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:129
def _run_git(args, *, cwd: Path, env=None, check: bool = True) -> subprocess.CompletedProcess[str]
def _require_in_history(label: str, sha: str, expected_head: str, repo_root: Path) -> None  # :178
def _require_review_lineage(review_head, implementation_sha, expected_head, repo_root, ref_path) -> None  # :201
def _strip_note_section(text: str) -> str  # :315
def _collect_changed_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> list[str]  # :349
def _apply_completion_note(task_md: str, note: str) -> str  # :393
# packages/ai-parrot/src/parrot/self_/doctor.py:43
class DoctorCheck(BaseModel)  # name, ok, detail="", fix="", informational=False
def check_bwrap_sandbox() -> list[DoctorCheck]  # :320
def _check_worktree_tests(root: Path) -> DoctorCheck  # :457
def _check_project_conventions(root: Path) -> DoctorCheck  # :480
def _check_gh() -> DoctorCheck  # :553
def _check_ruff() -> DoctorCheck  # :567
# packages/ai-parrot/src/parrot/sdd/installer.py:1683
def worktree_test_isolation(root: Path, test_command: str | None) -> str | None
def project_conventions_gaps(root: Path) -> str | None  # :1730
# packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py
def build_welcome_markdown(actions: list[str], bwrap_checks: list[DoctorCheck], sandbox_mode: str | None) -> str
```

### Does NOT Exist (Anti-Hallucination)
- ~~a Python helper that detects Claude Code's sandbox~~: `worktree_environment.py:813` tests `SANDBOX_RUNTIME` in generated shell only.
- ~~a public fence helper~~: `_mask_fences` is private and is imported as is; do not copy or rename it.
- ~~other callers of `worktree_test_isolation` / `project_conventions_gaps`~~: only `installer.py:1964,1966` and `doctor.py`.

### Edit Sites (Blueprint Anchors)

Verified against: `783e72f14f`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `def _strip_note_section(text: str) -> str:` | `finalize_task.py:315` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `def _apply_completion_note(task_md: str, note: str) -> str:` | `finalize_task.py:393` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `def _require_in_history(label: str, sha: str, expected_head: str, repo_root: Path) -> None:` | `finalize_task.py:178` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `closed_at = journal.get("closed_at") if journal and journal.get("operation_key") == operation_key else None` | `finalize_task.py:705` | 1 |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `checks.append(DoctorCheck(name="sdd: bwrap", ok=True, detail=f"bwrap found at {bwrap}"))` | `doctor.py:338` | 1 |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `ok = auth.returncode == 0` | `doctor.py:562` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py` | MODIFY | `lines.extend(["✅ nested Bubblewrap works", ""])` | `welcome.py:59` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def worktree_test_isolation(root: Path, test_command: str | None) -> str | None:` | `installer.py:1683` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def project_conventions_gaps(root: Path) -> str | None:` | `installer.py:1730` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Validation errors in finalize are `InvalidEvidenceError`, raised before the journal is written.
- Doctor checks never raise.

### Known Risks / Gotchas
- Coders run inside Claude Code's sandbox, where `SANDBOX_RUNTIME=1` is set. `test_doctor_sdd.py` needs an autouse
  fixture that removes it, or the existing bwrap and `gh` tests change meaning with the environment.
- An unbalanced fence hides everything after it, the real heading included. The note is then appended: nothing is lost.
- Nineteen old records are in that state; they are closed and are not touched.
- Task files of this feature must not quote the note heading at the start of a line inside a fence: the worker that
  closes them runs the unfixed finalize until the feature merges.
- `scripts/sdd/finalize_task.py` is a shim over the package module; do not edit it.

### External Dependencies
| Package | Version | Reason |
|---|---|---|

---

## Worktree Strategy
- Isolation: one feature worktree; the sdd-coder engine gives each task its own sub-worktree.
- Module dependency graph: M2 after M1 (both modify `finalize_task.py` and its test file); M4 after M3 (both modify
  `doctor.py` and `test_doctor_sdd.py`). The two pairs share nothing and run concurrently.
- Exclusive resources: none.
- Cross-feature dependencies: none. FEAT-1092 and FEAT-1093 change none of these files.

## Decisions

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:b36f8f660edd4a24fab5cdab3b585541bbaa220f1eb060fa6028bf49f85ccdcf evaluation_digest=sha256:e1784df8648ee7ee21194e7eba79f382ce101bea3f01dd4049aef75c15854841 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/scripts-finalize-task-tech-debt-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: doctor, finalize, ledger-fix, sandbox
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "doctor",
      "finalize",
      "ledger-fix",
      "sandbox"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/scripts-finalize-task-tech-debt-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:e1784df8648ee7ee21194e7eba79f382ce101bea3f01dd4049aef75c15854841",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:b36f8f660edd4a24fab5cdab3b585541bbaa220f1eb060fa6028bf49f85ccdcf",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- None blocking. Judgment calls made without an owner round: the empty-diff refusal applies only to tasks that declare
  files; the sandbox is detected by `SANDBOX_RUNTIME` alone.

---

## 9. Design Research Cross-Check

Status: skipped: /sdd-fix authoring, no exploration document. Evidence: journal census and note prototype in §1 and §2.

---

## 10. Documentation

`docs.policy: none`. Internal tooling behaviour.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-29 | /sdd-fix (agent:sdd-fix:f4a9d864) | Initial spec from `fixgroup:4e82d957d6be` |
