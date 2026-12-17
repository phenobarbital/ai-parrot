---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling]
tags: [conventions, foreign-repo, sdd-coder, sdd-install, doctor]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
  api_modules: [parrot.flows.conventions]
---

# Feature Specification: repositories without their own rules stop receiving ai-parrot's conventions

**Feature ID**: FEAT-1042
**Date**: 2026-12-17
**Author**: Arturo Martinez (via /sdd-fix, actor agent:sdd-fix:a322509d)
**Status**: approved
**Target version**: next ai-parrot release after 3.0.1

---

## 1. Motivation & Business Requirements

> Source: ledger `issue:0be45daf142f` (major bug), fix group `fixgroup:d8141900d442`, SDD lane.
> Every task of this feature carries `**Discovered-from**: \`issue:0be45daf142f\``.

### Problem Statement

`load_project_conventions(cwd)` reads `<cwd>/.agent/rules/codebase-conventions.md`. When the
file is missing, it silently returns the copy shipped in the package
(`parrot/flows/_rules_data/codebase-conventions.md`), which is ai-parrot's own rule file:
- uv workspace and `packages/<dist>/src/`;
- "never `requirements.txt`";
- aiohttp only;
- the Svelte admin UI.

Its callers write that text into the `parrot:conventions` block of `AGENTS.md` / `GEMINI.md`
(`knowledge/wiki/coding_agents.py`, `codex/assets.py`, `google/assets.py`). They also inject it
into the prompt of every external `sdd-coder` seat (`dev_loop/dispatchers/codex.py`,
`google_coding.py`). In a rehearsal of a repo-only install in a downstream repository that
installs from `requirements/`, `AGENTS.md` came out saying "AI-Parrot codebase conventions";
every rule was wrong for that repository, and some contradicted it.

Nothing warns either. No installer deploys `.agent/rules/codebase-conventions.md`, and
`parrot sdd install` seeds `sdd/CONVENTIONS.md` as an empty template that the SDD commands read
before writing code. Neither the installer nor `parrot self doctor --sdd` points out either gap.

### Goals
- G1. A repository without `.agent/rules/<name>.md` gets a short neutral block for that rule,
  never ai-parrot's rules. The block points to `sdd/CONVENTIONS.md` and the repository's own
  agent instructions, and a warning is logged.
- G2. `parrot sdd install` prints a note, and `parrot self doctor --sdd` shows an informational
  check, when the repository lacks `.agent/rules/codebase-conventions.md` or still carries the
  unfilled `sdd/CONVENTIONS.md` seed. Both say how to fill them.
- G3. Nothing changes where the rule file exists, which includes ai-parrot itself. The package
  copy stays the answer when no working directory is given.

### Non-Goals (explicitly out of scope)
- Filling ai-parrot's own `sdd/CONVENTIONS.md`. It is still the seed today, so the new doctor
  check reports it as an informational note in this repository too.
- `issue:3e32351156d7`, the `design_research` prompt that names ai-parrot. It belongs to its own
  fix group.
- Changing what `checkpoint.py` hashes. It keeps binding the package copy; only its comment is
  corrected, because the comment describes the old fallback.
- Deferred: deriving the conventions automatically from `sdd/CONVENTIONS.md` or `CLAUDE.md`.
  Revisit if teams keep both files filled and want a single source.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:9c344d8acffd7d172483fec19c582e8621ebecb785dd6a64d33a9aeee6bd3b04 evaluation_digest=sha256:bbab7dba7c9cf3abd9dcb38e85562ed62156208d880e3c591f6d80b130dc1839 rules_version=1 status=pass -->

No eligible decisions govern subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools

## 2. Architectural Design

### Overview

**Loader (`parrot/flows/conventions.py`).** `load_project_conventions(cwd, *, names)` keeps its
signature and its lookup order:
1. `<cwd>/.agent/rules/<name>.md` when it exists.
2. When `cwd` is not `None` and the file is missing: the neutral text
   `_NEUTRAL_RULE.format(path=f"{RULES_DIRNAME}/{name}.md")`. One `WARNING` is logged through
   `logging.getLogger(__name__)` naming the missing path and `cwd`. The package copy is no
   longer read in this case.
3. When `cwd` is `None`: the package copy, as today. In-process callers with no working
   directory keep their behaviour.

The heading `## Project rule: <name>`, the frontmatter stripping and the separator are
unchanged, so the AGENTS.md/GEMINI.md blocks and the prompt layout keep their shape. The
neutral text is fixed:

> This repository has no `{path}`. Follow the team conventions in `sdd/CONVENTIONS.md` and the
> repository's own agent instructions (`CLAUDE.md`, `AGENTS.md`), and match the code around the
> lines you change.

The module stays a stdlib-only leaf: `logging` is stdlib.

**Gap report (`parrot/sdd/installer.py`).** A new read-only `project_conventions_gaps(root)`
returns one `<cause>; <fix>` string, or `None`. It follows TASK-5118's
`worktree_test_isolation()` shape, which `doctor._check_worktree_tests` splits on `"; "`. Causes:
- `.agent/rules/codebase-conventions.md` is missing;
- `sdd/CONVENTIONS.md` is missing, or its text equals the shipped seed
  `_assets_root() / "sdd" / "CONVENTIONS.md"`, compared after normalizing line endings to
  `\n` and stripping trailing whitespace.

Both causes are joined with `" and "` when both apply. The fix names both files: the rule file
with frontmatter `trigger: always_on`, and the filled `sdd/CONVENTIONS.md`. It tells the user
to re-run the host installers so the `AGENTS.md`/`GEMINI.md` conventions block is regenerated.
The function never raises: any `OSError` returns `None` and is logged at debug level.

**Install note.** `install_sdd_integration` appends `note: project conventions — <gap>` right
after the TASK-5118 worktree-tests note, and appends nothing when the gap is `None`.

**Doctor.** A new `_check_project_conventions(root)` is appended to the `--sdd` checks right
after `_check_worktree_tests(root)`. Its name is `sdd: project conventions`, and it is always
`informational=True`, so it never fails doctor. When there is a gap, `ok=False`, and
`detail`/`fix` come from the `"; "` partition. Otherwise `ok=True` with a one-line detail.

### Component Diagram
```
coding_agents / codex.assets / google.assets ──┐
codex / google_coding dispatchers ─────────────┼──→ load_project_conventions(cwd)
                                               │      ├─ <cwd>/.agent/rules/<name>.md   (unchanged)
                                               │      ├─ cwd given, file missing → _NEUTRAL_RULE + WARNING   (new)
                                               │      └─ cwd None → package copy       (unchanged)
install_sdd_integration ──→ project_conventions_gaps(root) ←── doctor._check_project_conventions(root)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.flows.conventions.load_project_conventions` | modifies | Missing-file branch only. |
| `parrot.sdd.installer.worktree_test_isolation` | pattern | `<cause>; <fix>` string, read-only, never raises. |
| `parrot.sdd.installer._assets_root` | uses | Location of the shipped `sdd/CONVENTIONS.md` seed. |
| `parrot.sdd.installer.install_sdd_integration` | modifies | One more note after the TASK-5118 note. |
| `parrot.self_.doctor._check_sdd` | modifies | One more informational check after `_check_worktree_tests`. |
| `parrot.flows.dev_loop.sdd_coder.checkpoint` | comment only | `_PACKAGE_CONVENTION_KEY` comment describes the new fallback. |

### Data Models

None. `DoctorCheck` (`self_/doctor.py:43`) is reused as-is.

### New Public Interfaces

`parrot.sdd.installer.project_conventions_gaps(root: Path) -> str | None`. Nothing else becomes
public: `_NEUTRAL_RULE` and `_check_project_conventions` are private.

### Worktree Strategy
- Isolation: one feature worktree. The `sdd-coder` engine gives each task its own sub-worktree.
- Module dependency graph: M1 and M2 share no file and import nothing from each other, so they
  can run concurrently. M3 (docs) describes both, so it depends on M1 and M2.
- Shared files: none.
- Exclusive resources: none.
- Cross-feature dependencies: none.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: neutral fallback in the loader | R7 | `load_project_conventions` lookup loop — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:54`; `logging` (stdlib). Nothing yields a repo-neutral rule: see Does NOT Exist (query `rg -n "neutral\|_NEUTRAL" packages/ai-parrot/src/parrot/flows/conventions.py`) | G1, G3; AC1, AC2, AC3 | 1 private constant, 1 branch, 1 log call | ~12 |
| M2: gap report, install note, doctor check | R7 | Pattern `worktree_test_isolation` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:1677`; `_check_worktree_tests` — verified: `packages/ai-parrot/src/parrot/self_/doctor.py:455`; `_assets_root` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:208`; `DoctorCheck` — verified: `packages/ai-parrot/src/parrot/self_/doctor.py:43`. No existing check looks at `.agent/rules/` or the seed: see Does NOT Exist (query `rg -n "CONVENTIONS.md\|agent/rules" packages/ai-parrot/src/parrot/sdd/installer.py packages/ai-parrot/src/parrot/self_/doctor.py`) | G2; AC4, AC5, AC6 | 1 function, 1 doctor check, 2 call sites | ~45 |
| M3: orchestrator page | R6 | `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:461` (the FEAT-553 conventions section) | AC7 | 2–3 sentences | ~4 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 2 · deferred 1 · est. new LOC ~61

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Neutral text, branch order, log level, unchanged heading/separator — §2 | — |
| M2 | yes | Function name and return shape, causes, comparison rule, note text, check name — §2 | — |
| M3 | yes | Sentences describing §2 Loader and Doctor, in the FEAT-553 section | — |

### Module 1: Neutral fallback in the loader
- **Path**: `packages/ai-parrot/src/parrot/flows/conventions.py`; comment in
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py`; tests in
  `packages/ai-parrot/tests/flows/test_conventions.py`
- **Responsibility**: when `cwd` is given and the rule file is missing, return the neutral block
  and log a warning, never the package copy.
- **Depends on**: nothing new.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/conventions.py  (modifies conventions.py:10, :21, :54-81)
  import logging

  _logger = logging.getLogger(__name__)
  _NEUTRAL_RULE: str = (
      "This repository has no `{path}`. Follow the team conventions in `sdd/CONVENTIONS.md` and the "
      "repository's own agent instructions (`CLAUDE.md`, `AGENTS.md`), and match the code around the "
      "lines you change."
  )

  def load_project_conventions(  # verified: conventions.py:54 — signature unchanged
      cwd: str | os.PathLike[str] | None = None,
      *,
      names: Sequence[str] = CODER_RULE_NAMES,
  ) -> str:
      """Return the coder rule set as ONE Markdown block for prompt injection.

      Lookup order per name: ``<cwd>/.agent/rules/<name>.md`` when it exists. When ``cwd`` is given
      and the file is missing, the neutral ``_NEUTRAL_RULE`` text (never the package copy, which holds
      ai-parrot's own conventions) and one WARNING log. With ``cwd=None``, the package copy.
      Frontmatter is stripped; each rule becomes ``## Project rule: <name>\\n\\n<body>``; blocks
      are joined by ``\\n\\n---\\n\\n``.

      Raises:
          ValueError: ``name`` not in ``CODER_RULE_NAMES``.
          FileNotFoundError: the package copy is missing (packaging error; only reachable with ``cwd=None``).
      """
  ```

### Module 2: Gap report, install note and doctor check
- **Path**: `packages/ai-parrot/src/parrot/sdd/installer.py`,
  `packages/ai-parrot/src/parrot/self_/doctor.py`; tests in
  `packages/ai-parrot/tests/sdd/test_installer.py` and
  `packages/ai-parrot/tests/self_/test_doctor_sdd.py`
- **Responsibility**: report a missing rule file and an unfilled `sdd/CONVENTIONS.md` at install
  time and in doctor.
- **Depends on**: nothing new.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/installer.py  (new function after worktree_test_isolation, installer.py:1677-1723;
  #                                                    note after installer.py:1921-1922)
  def project_conventions_gaps(root: Path) -> str | None:
      """Why this repository's SDD agents work without repository conventions, else None.

      Causes: ``.agent/rules/codebase-conventions.md`` is missing; ``sdd/CONVENTIONS.md`` is missing or its
      text equals the seed shipped at ``_assets_root() / "sdd" / "CONVENTIONS.md"`` (line endings normalized
      to ``\\n``, trailing whitespace stripped). Read-only and never raises: an OSError returns None.

      Returns:
          ``"<cause>[ and <cause>]; <fix>"`` (split on ``"; "`` like ``worktree_test_isolation``), or None.
      """

  # packages/ai-parrot/src/parrot/self_/doctor.py  (new function after _check_worktree_tests, doctor.py:455;
  #                                                 call after doctor.py:410)
  def _check_project_conventions(root: Path) -> DoctorCheck:
      """Informational: the repository lacks its own coder rules or still has the unfilled CONVENTIONS.md seed."""
  ```

### Module 3: Orchestrator page
- **Path**: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
- **Responsibility**: in "Conventions & lint backstop (FEAT-553)", state what a repository
  without `.agent/rules/codebase-conventions.md` receives, and that install and doctor report
  the gap.
- **Depends on**: M1 and M2, the behaviour it documents.
- **Interface Skeleton**: none (documentation only).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_conventions_without_repo_rule_use_neutral_block` | M1 | `tmp_path` without rules: the output has the `## Project rule: codebase-conventions` heading and the neutral text, and contains neither "AI-Parrot" nor "uv workspace". Replaces `test_conventions_fall_back_to_package_copy`. |
| `test_conventions_without_cwd_use_package_copy` | M1 | `load_project_conventions(None)` still returns the package copy ("AI-Parrot codebase conventions" present). |
| `test_conventions_missing_rule_logs_warning` | M1 | `caplog`: one WARNING naming `.agent/rules/codebase-conventions.md` when the rule is missing; none when it exists. |
| `test_project_conventions_gaps_missing_rule` | M2 | No `.agent/rules/…`, filled `sdd/CONVENTIONS.md`: the cause names the rule file, and the fix names both files. |
| `test_project_conventions_gaps_seed_conventions` | M2 | Rule present, `sdd/CONVENTIONS.md` equal to the seed (also with CRLF line endings): the cause names `sdd/CONVENTIONS.md`. |
| `test_project_conventions_gaps_none_when_filled` | M2 | Both present and the CONVENTIONS file differs from the seed: `None`. |
| `test_install_prints_project_conventions_note` | M2 | `install_sdd_integration` on an empty repo emits `note: project conventions — …`. |
| `test_project_conventions_check_is_informational` | M2 | `doctor._check_project_conventions`: gap → `ok=False, informational=True` with detail/fix; filled → `ok=True`. |

The existing `test_install_writes_conventions_block` (`test_coding_agents.py`, which writes a
rule file) and `test_rules_parity.py` stay unchanged and must still pass.

Baseline red on `dev` at `7c7123250a`, before this feature; do not fix it here:
- `test_doctor_sdd.py::test_doctor_cli_pin_provenance` (a `TypeError` in the test's lambda);
- `test_installer.py::test_rewrite_preserves_asset_names`;
- `test_installer.py::test_shared_skill_headers_name_both_host_contracts[codex|google]`.

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot/tests/test_coding_agents.py` | The installers write the conventions block (rule file present) and keep it idempotent. |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/test_conventions.py
- packages/ai-parrot/tests/test_coding_agents.py
- packages/ai-parrot/tests/flows/dev_loop/test_rules_parity.py
- packages/ai-parrot/tests/sdd/test_installer.py
- packages/ai-parrot/tests/self_/test_doctor_sdd.py
markers: none

### Test Data / Fixtures
```python
# M2: a repo with .git/, optional .agent/rules/codebase-conventions.md, and sdd/CONVENTIONS.md written either
# from the seed (resources.files("parrot.sdd") / "_assets" / "sdd" / "CONVENTIONS.md") or with team content.
```

---

## 5. Acceptance Criteria

- [ ] AC1: With `cwd` given and `.agent/rules/<name>.md` missing, `load_project_conventions`
      returns the `## Project rule: <name>` heading followed by the neutral text, and never
      the package copy.
- [ ] AC2: With the rule file present, the output is byte-identical to today's. With
      `cwd=None` it is still the package copy.
- [ ] AC3: The missing-rule branch logs exactly one WARNING per missing rule, and
      `parrot.flows.conventions` still imports nothing from `parrot.flows.dev_loop`
      (`test_conventions_module_is_import_light`).
- [ ] AC4: `project_conventions_gaps(root)` returns the `<cause>; <fix>` string for a missing
      rule file, for a missing or seed-identical `sdd/CONVENTIONS.md` (CRLF included), and
      for both; it returns `None` when both are present and filled; it never raises.
- [ ] AC5: `parrot sdd install` prints `note: project conventions — <gap>` when there is a gap,
      and nothing otherwise.
- [ ] AC6: `parrot self doctor --sdd` lists `sdd: project conventions` as informational. It
      never turns doctor into a failure.
- [ ] AC7: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` documents the neutral block
      and the install/doctor report.
- [ ] AC8: The Validation Contract tests pass, except the baseline reds listed in §4. `ruff
      check` is clean on every changed Python file.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
      External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
import logging  # stdlib — conventions.py stays stdlib-only
from parrot.flows.conventions import CODER_RULE_NAMES, RULES_DIRNAME, load_project_conventions  # verified: packages/ai-parrot/src/parrot/flows/conventions.py:16, :17, :54
from parrot.sdd.installer import worktree_test_isolation   # verified: packages/ai-parrot/src/parrot/sdd/installer.py:1677 (pattern)
from parrot.sdd.installer import install_sdd_integration   # tests — used by test_installer.py:1066
from parrot.self_ import doctor                            # tests — test_doctor_sdd.py uses doctor._check_sdd (:81)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/conventions.py
CODER_RULE_NAMES: tuple[str, ...] = ("codebase-conventions",)  # line 16
RULES_DIRNAME: str = ".agent/rules"  # line 17
_SEPARATOR: str = "\n\n---\n\n"  # line 21
def _strip_frontmatter(text: str) -> str:  # line 24
def _package_rule(name: str) -> str:  # line 49
def load_project_conventions(cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES) -> str:  # line 54; package fallback at line 79

# packages/ai-parrot/src/parrot/sdd/installer.py
def _assets_root() -> Traversable:  # line 208 — resources.files("parrot.sdd") / "_assets"
def worktree_test_isolation(root: Path, test_command: str | None) -> str | None:  # lines 1677-1723
    # call site: line 1921 `isolation = worktree_test_isolation(...)`, line 1922 `actions.append(f"note: worktree tests — {isolation}" if isolation else "")`

# packages/ai-parrot/src/parrot/self_/doctor.py
class DoctorCheck(BaseModel):  # line 43 — name, ok, detail="", fix="", informational=False
def _check_worktree_tests(root: Path) -> DoctorCheck:  # line 455 — pattern: lazy import of the installer helper, partition("; ")
    # call site: line 410 `checks.append(_check_worktree_tests(root))`
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| neutral branch | `load_project_conventions` loop | `if text is None` branch | `conventions.py:78-79` |
| `project_conventions_gaps` | `_assets_root() / "sdd" / "CONVENTIONS.md"` | read_text | `installer.py:208`, manifest `sdd/CONVENTIONS.md` seed (`_assets/manifest.json:564`) |
| install note | `install_sdd_integration` actions | append after TASK-5118 note | `installer.py:1921-1922` |
| `_check_project_conventions` | `_check_sdd` list | append after `_check_worktree_tests` | `doctor.py:410` |

### Does NOT Exist (Anti-Hallucination)
- ~~A neutral or repo-agnostic rule text in `parrot.flows.conventions`~~ (query
  `rg -n "neutral|_NEUTRAL" packages/ai-parrot/src/parrot/flows/conventions.py`): none.
- ~~Any installer or doctor check of `.agent/rules/` or of the `sdd/CONVENTIONS.md` seed~~ (query
  `rg -n "CONVENTIONS.md|agent/rules" packages/ai-parrot/src/parrot/sdd/installer.py packages/ai-parrot/src/parrot/self_/doctor.py`):
  none.
- ~~An installer step that deploys `.agent/rules/codebase-conventions.md`~~: none. This feature
  only reports the gap; it does not generate the file.
- ~~`load_project_conventions(..., fallback=...)`~~: there is no such parameter, and this feature
  adds none.

### Edit Sites (Blueprint Anchors)

Verified against: `7c7123250a`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/conventions.py` | MODIFY | `import os` | `conventions.py:10` | 1 |
| `packages/ai-parrot/src/parrot/flows/conventions.py` | MODIFY | `_SEPARATOR: str = "\n\n---\n\n"` | `conventions.py:21` | 1 |
| `packages/ai-parrot/src/parrot/flows/conventions.py` | MODIFY | `            text = _package_rule(name)` | `conventions.py:79` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py` | MODIFY | ``#: package (`parrot/flows/_rules_data/`): the fallback`` | `checkpoint.py:105` | 1 |
| `packages/ai-parrot/tests/flows/test_conventions.py` | MODIFY | `def test_conventions_fall_back_to_package_copy(tmp_path):` | `test_conventions.py:31` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def worktree_test_isolation(root: Path, test_command: str \| None) -> str \| None:` (insert the new function after it ends, before line 1724) | `installer.py:1677` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    isolation = worktree_test_isolation(root, config.test_command)  # TASK-5118` | `installer.py:1921` | 1 |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `    checks.append(_check_worktree_tests(root))` | `doctor.py:410` | 1 |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `def _check_worktree_tests(root: Path) -> DoctorCheck:` | `doctor.py:455` | 1 |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | `def test_install_prints_worktree_tests_note(empty_repo: Path) -> None:` | `test_installer.py:1064` | 1 |
| `packages/ai-parrot/tests/self_/test_doctor_sdd.py` | MODIFY | `def test_ready_repo_has_no_sdd_failures(ready_repo: Path) -> None:` | `test_doctor_sdd.py:80` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `## Conventions & lint backstop (FEAT-553)` | `sdd-coder-orchestrator.md:461` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- `worktree_test_isolation` / `_check_worktree_tests` (TASK-5118): a read-only helper returning
  `<cause>; <fix>`, a lazy import in doctor, `informational=True`.
- `conventions.py` stays a stdlib-only leaf. `test_conventions_module_is_import_light` guards it.
- Google-style docstrings and type hints (`codebase-conventions.md`).

### Known Risks / Gotchas
- **ai-parrot itself.** Its `sdd/CONVENTIONS.md` is still the seed, so the doctor check shows
  an informational gap here. That is intended and truthful (Non-Goals).
- **Prompt drift for existing downstream installs.** After upgrading, `AGENTS.md` in a repository
  without rules changes from ai-parrot's text to the neutral block on the next host install.
  That is the fix, not a regression.
- **Checkpoint binding.** `checkpoint.py` still hashes the package copy. Downstream, that copy is
  no longer in force, so a parrot upgrade can still report convention drift. Accepted; only the
  comment is corrected.
- **Log volume.** The WARNING fires on each call for a repository without rules; dispatchers
  call once per attempt. Accepted: the missing file is the misconfiguration to fix.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | None. |

---

## Consequences

<!-- decision-audit: input_digest=sha256:9c344d8acffd7d172483fec19c582e8621ebecb785dd6a64d33a9aeee6bd3b04 evaluation_digest=sha256:bbab7dba7c9cf3abd9dcb38e85562ed62156208d880e3c591f6d80b130dc1839 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/flows-conventions-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: conventions, doctor, foreign-repo, sdd-coder, sdd-install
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
      "conventions",
      "doctor",
      "foreign-repo",
      "sdd-coder",
      "sdd-install"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/flows-conventions-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:bbab7dba7c9cf3abd9dcb38e85562ed62156208d880e3c591f6d80b130dc1839",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:9c344d8acffd7d172483fec19c582e8621ebecb785dd6a64d33a9aeee6bd3b04",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

No open questions. The behaviour follows `issue:0be45daf142f` "Expected", choosing its "neutral
block + warning" option over omitting the block, so the AGENTS.md/GEMINI.md layout stays the
same.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document: the source is a ledger issue
> routed by /sdd-fix) · Transcript: —

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: the FEAT-553 conventions
    section describes the neutral block and the install/doctor gap report.
- **API modules**:
  - `parrot.flows.conventions`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-17 | Arturo Martinez (via /sdd-fix) | Initial spec from issue:0be45daf142f |
