---
jira: NAV-11087
type: feature
base_branch: dev
projects: [sdd-tooling, ai-parrot]
tags: [privacy, research, sdd-state, pre-commit, worktrees]
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/private-research.md]
  api_modules: [parrot.sdd.scripts.check_sdd_privacy]
---

# Feature Specification: Private SDD research

**Feature ID**: FEAT-1096
**Date**: 2026-12-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

SDD agents save raw research (ticket text, findings, transcripts, data dumps) under `sdd/state/<FEAT-ID>/`. This
repository is public, and that folder was committed: it published customer data and internal details next to the
real development documents.

PR #2505 stopped tracking the folder and PR #2507 repaired what depended on it. The flow itself did not change:

- `/sdd-proposal`, `/sdd-spec` and their twins still write to `sdd/state/` and run `git add` on it. The path is now
  ignored, so that `git add` fails.
- `sdd/state/` is local to one worktree. Research written in one checkout is invisible in the others and is lost
  when the worktree is removed.
- Active tasks, code comments and wiki pages cite files that a reader can no longer open.
- Nothing stops a customer name, an email or a credential from being committed in a spec, a proposal or a task.

### Goals

- G1: Raw research has one private home, `<primary checkout>/.parrot/research/`, shared by every worktree.
- G2: No SDD command, skill or template writes research to `sdd/state/` or commits it.
- G3: Specs and tasks can be implemented without opening any research file.
- G4: A commit or a pull request that would publish private material under `sdd/` is stopped.
- G5: No active task, source file or wiki page depends on a research file that is not in the repository.

### Non-Goals (explicitly out of scope)

- Rewriting the git history. Data that was already published stays there until a separate decision.
- Moving E2E run state: `sdd/state/e2e/` and `sdd/state/<FEAT-ID>/e2e/` are per-worktree run output bound to that
  tree's source identity, not research. They stay ignored where they are.
- Moving `sdd/state/jira-auto/` and `sdd/state/jira-auto-deferred/`: publication reads them from the pushed branch.
- Editing the citations in specs, proposals and tasks that are already closed. They are a historical record.
- Deferred: a private repository for research — justified when it is needed on a second machine or by a cloud agent.
- Deferred: a CLI verb that prints the research root — justified when a caller cannot use the one-line git idiom.
- Deferred: scanning files outside `sdd/` for customer names — justified when a leak appears there.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:c1e001c1253bcd830907252c495da4ac9e652e5a64d2309517cc7cfab5b9c953 evaluation_digest=sha256:25166b4de4697dc19b7fbc155ef8148f81588fad0bc1c981d117abda0cc257ca rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**One private root.** Research lives under `<primary checkout>/.parrot/research/`. `.parrot/` is already ignored, and
the ledger and the experience plane already use this layout: one directory in the primary checkout that every worktree
shares. The internal layout does not change, only the root:

| Content | Before | After |
|---|---|---|
| Feature research | `sdd/state/<FEAT-ID>/` | `.parrot/research/<FEAT-ID>/` |
| Staging without an id | `sdd/state/.intake/`, `.design_research/`, `.contributions/`, `.brief/` | same names under `.parrot/research/` |

Commands resolve the root with the idiom the repository already uses for the primary checkout:

```bash
RESEARCH="$(cd "$(git rev-parse --path-format=absolute --git-common-dir)/.." && pwd)/.parrot/research"
```

Python code uses `research_root()` (Module 1). Promotion from staging to `<FEAT-ID>/` becomes a plain move inside the
root. Nothing is staged or committed.

**Sandboxed workers.** The primary checkout is read-only for a sandboxed worker, except for a short list of
directories. `.parrot/research/` joins that list, created on demand like the experience plane.

**Self-sufficient documents.** A spec, proposal or task states the technical fact it needs, in its own words and with
no customer data. A research path may be named as local audit information, never as the only source of a fact.

**A guard with two layers.** `check_sdd_privacy` reads the added lines of a change:

| Check | Applies to | Pre-commit | CI |
|---|---|---|---|
| Forbidden path: `sdd/state/` except the two Jira folders, and `.parrot/research/` | staged files · all tracked files | yes | yes |
| Credentials from the operator's `env/` | `sdd/` | yes | no `env/`; GitHub push protection covers known token formats |
| Email addresses outside the allowed domains | `sdd/`, except generated `sdd/ledger/` and `sdd/experience/` | yes | yes |
| Private terms (customer names) | `sdd/` | yes, from `.parrot/private-terms.txt` | yes, from the `SDD_PRIVATE_TERMS` repository secret |

A private term counts in running text, not inside a path or an identifier (`sdd/specs/acme-report.spec.md`,
`acme_schema.table`): branch names, slugs and schemas would otherwise block normal work every day. In the generated
folders a private term is a warning, not a failure, because those files are exported automatically.

Only added lines count, so the text that is already in the repository does not block anyone. A finding names the file,
the line and the kind. It never prints the matched text, because CI logs are public.

The pre-commit hook is the layer that prevents a leak. CI runs after the push, so it can only detect one.

### Component Diagram
```
/sdd-proposal · /sdd-spec · /sdd-brief · experts consult
        │ write
        ▼
<primary>/.parrot/research/  ◀── writable bind for sandboxed workers
        │ facts, restated without customer data
        ▼
sdd/specs · sdd/proposals · sdd/tasks ──▶ check_sdd_privacy ──▶ commit / pull request
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `worktree_environment` | extended | root constant, resolver and sandbox bind |
| `native_claude_sandbox` | extended | same directory in the native `allowWrite` list |
| `experts.contributions`, `prune_intake`, `installer` | modified | new root |
| `check_secret_leaks` | reused | `load_secrets` and the patch parser |
| `install_hooks` | extended | installs the pre-commit block |
| `.github/workflows/ci.yml` | modified | one step in `lint-and-registry` |

### New Public Interfaces

- `parrot sdd closeout check-privacy [--staged | --base <ref>]`
- `parrot sdd hooks install` also installs the privacy pre-commit block; `--uninstall` removes it.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Shared research root | R7 | `experience_dirs` pattern — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:292`. Nothing resolves a research directory: Does NOT Exist `research_root` (query: `git grep -nE "research_root\|research_dirs" -- packages scripts`) | G1, AC1, AC2 | 1 constant, 2 functions, 3 call sites | ~45 |
| M2: Python writers | R6 | `contribution_dir` — verified: `packages/ai-parrot/src/parrot/experts/contributions.py:37` | G1, G2, AC3, AC4 | new root at existing sites | ~20 |
| M3: Commands, skills and templates | R6 | existing command text and the primary-checkout idiom | G2, G3, AC5, AC6 | text only | ~0 |
| M4: Privacy guard | R7 | `load_secrets` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82`. Nothing checks emails, terms or paths: Does NOT Exist `check_sdd_privacy` (query: `git grep -nE "private_terms\|check_sdd_privacy" -- packages scripts .github`) | G4, AC7, AC8, AC9, AC10 | 1 module, 1 CLI verb, 1 extracted parser | ~150 |
| M5: Pre-commit hook | R7 | `install` / `uninstall` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:96`. No installer writes a blocking hook: Does NOT Exist `render_privacy_block` (query: `git grep -n "render_.*block" -- packages/ai-parrot/src/parrot/sdd`) | G4, AC11 | 1 block, marker parameter | ~45 |
| M6: CI step | R6 | `lint-and-registry` job | G4, AC12 | one step | ~10 |
| M7: Existing references | R6 | the facts themselves, from the local research copy | G5, AC13, AC14 | text only | ~5 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 3 · deferred 3 · est. new LOC 275

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | mirrors `experience_dirs` and its three call sites | — |
| M2 | yes | same layout, new root | — |
| M3 | no | — | deciding which facts a document must restate needs judgement |
| M4 | yes | checks, scopes, exit codes and output fixed in §2 and below | — |
| M5 | yes | shell behaviour fixed below | — |
| M6 | yes | one step, base ref fixed below | — |
| M7 | no | — | each citation needs its fact restated or removed |

### Module 1: Shared research root
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
- **Responsibility**: define the root, resolve it from any checkout, and make it writable for sandboxed workers.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # modifies worktree_environment.py:147 — stdlib only, this module runs under `python -S`
  RESEARCH_DIR = Path(".parrot") / "research"

  def research_root(cwd: Path) -> Path:
      """Return ``<primary checkout>/.parrot/research`` for any path in a repository; never creates it.

      Outside a repository, or with a pruned administration directory, the checkout root (or ``cwd``) is the base.
      """

  def research_dirs(root: Path, git_dir: Path | None) -> tuple[Path, ...]:
      """Return the research root to bind writable for a linked worktree, creating it when missing.

      Empty for the primary checkout, missing Git metadata or a creation error, like ``experience_dirs``.
      """
      # experience_dirs verified: worktree_environment.py:292
  ```
  Call sites: `protected_argv` (`worktree_environment.py:507`), `native_sandbox_settings`
  (`native_claude_sandbox.py:627`) and `_prefix_writable_roots` (`native_claude_sandbox.py:1136`).

### Module 2: Python writers
- **Path**: `packages/ai-parrot/src/parrot/experts/contributions.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py`, `packages/ai-parrot/src/parrot/sdd/installer.py`,
  `.gitignore`
- **Responsibility**: write and prune under the new root.
- **Depends on**: Module 1 (`research_root`, `RESEARCH_DIR`)
- **Interface Skeleton**:
  ```python
  # modifies experts/contributions.py:37 — signature unchanged
  def contribution_dir(repo_root: Path, *, feature_id: str | None, doc_slug: str) -> Path:
      """Return ``<research root>/<FEAT>/contributions`` or ``<research root>/.contributions/<doc-slug>``."""

  # modifies sdd/scripts/prune_intake.py:25
  DEFAULT_ROOT: Path = Path(".parrot/research/.intake")
  # prune_intake._check_root (:54) accepts only a root ending in .parrot/research/.intake inside the repository
  ```
  `GITIGNORE_BLOCK` (`installer.py:61`) replaces its four staging lines with `sdd/state/*`,
  `!sdd/state/jira-auto/` and `!sdd/state/jira-auto-deferred/`: `.parrot/` is already in that block. The root
  `.gitignore` drops the lines that `sdd/state/*` makes redundant (`.design_research`, `.intake`, `.brief`, `e2e` and
  the two `FEAT-*` lines).

### Module 3: Commands, skills and templates
- **Path**: `.claude/commands/sdd-proposal.md`, `.claude/commands/sdd-spec.md`, `sdd/templates/proposal.md`; the rest of
  `/sdd-proposal`, `/sdd-spec` and `/sdd-brief` in `.claude/commands/`, `.agent/workflows/` and
  `.agents/skills/`; `sdd/templates/{proposal.md,spec.md,task.md,intake.procedure.md,intake.schema.json,state.schema.json}`;
  `sdd/WORKFLOW.md`, `docs/sdd/WORKFLOW.md`, `docs/sdd/CODEX.md`; `.claude/rules/worktree-management.md` and its twin;
  `CLAUDE.md` when it names the folder; the packaged copies under `parrot/sdd/_assets/`
- **Responsibility**: write to the new root, stop staging research, and state the self-sufficiency rule.
- **Depends on**: Module 1 (the root's location) and Module 2 (where `experts consult` writes)
- **Contract** (no Python symbols):
  - Every research path becomes `$RESEARCH/...`, with `RESEARCH` set by the §2 idiom in each block that uses it.
  - The `git add` of research paths and the "expected staged files" text for them are removed. The Jira intent stays.
  - Promotion keeps its "never overwrite an existing folder" behaviour.
  - `/sdd-proposal --resume` reads `$RESEARCH/<FEAT-ID>/state.json`.
  - The proposal template drops its links to findings files and requires each finding's evidence inline.
  - The spec, proposal and task templates carry the rule: *restate the fact, leave out customer names, emails and data
    rows; a research path is audit information, never the only source*.
  - The sandbox text in the worktree rule lists `.parrot/research/` as writable.
  - `_assets/` is regenerated with `scripts/sdd/check_asset_sync.py --write`, never edited by hand.

### Module 4: Privacy guard
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/check_sdd_privacy.py` (new),
  `packages/ai-parrot/tests/sdd/test_check_sdd_privacy.py` (new), `wiki/sdd-tooling/sdd/private-research.md` (new),
  `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py`, `packages/ai-parrot/src/parrot/sdd/cli.py`
- **Responsibility**: the four checks of §2, for the pre-commit hook and CI.
- **Depends on**: Module 1 (`RESEARCH_DIR`)
- **Interface Skeleton**:
  ```python
  # modifies check_secret_leaks.py:130 — parser extracted from published_lines, whose output does not change
  def added_lines(patch: str) -> Iterator[tuple[str, int, str]]:
      """Yield ``(path, line number, text)`` for every added line of a unified or combined patch."""

  # check_sdd_privacy.py (new)
  TERMS_FILE = Path(".parrot") / "private-terms.txt"
  TERMS_ENV = "SDD_PRIVATE_TERMS"

  @dataclass(frozen=True)
  class PrivacyFinding:
      """One finding: ``path``, ``line`` (0 for a path finding), ``kind`` and ``blocking``. Never holds the matched text."""

  def load_terms(primary: Path) -> list[str]:
      """Read private terms from ``SDD_PRIVATE_TERMS`` or, when unset, ``<primary>/.parrot/private-terms.txt``.

      One term per line; blank lines and ``#`` comments are skipped. A term shorter than 3 characters raises
      ``ValueError`` naming its line number, never its text.
      """

  def forbidden_paths(paths: Iterable[str]) -> list[PrivacyFinding]:
      """Return paths under ``sdd/state/`` (except the two Jira folders) or ``.parrot/research/``."""

  def scan_lines(
      lines: Iterable[tuple[str, int, str]], *, terms: Sequence[str], secrets: Collection[str]
  ) -> list[PrivacyFinding]:
      """Check added ``sdd/`` lines for credentials, emails and private terms.

      A term matches whole words in any case. It does not match when a neighbouring character makes it part of a
      path or an identifier: a word character, ``-``, ``/``, or a dot that joins two words.
      """

  def main(argv: Sequence[str] | None = None) -> int:
      """CLI: ``--staged`` or ``--base <ref>``. Exit 0 clean, 1 findings, 2 the check could not run."""
  ```
- **Rules**:
  - `--staged` reads `git diff --cached`; `--base` reads `git diff <ref>...HEAD` and all tracked paths. Both use
    rename detection, so moving a file does not count its lines as added.
  - Allowed email domains: the reserved ones (`example.com`, `example.net`, `example.org` and their subdomains,
    `.example`, `.test`, `.invalid`, `.localhost`), `users.noreply.github.com`, `noreply@anthropic.com` and the SSH
    form `git@<host>`.
  - A private term under `sdd/ledger/` or `sdd/experience/` gives a finding with `blocking=False`: it is printed as a
    warning and does not change the exit code.
  - A missing terms list or `env/` prints one notice that names the skipped check and does not fail.
  - The CLI verb is `closeout check-privacy`, next to `check-secrets`.

### Module 5: Pre-commit hook
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py`
- **Responsibility**: install and remove a blocking pre-commit block.
- **Depends on**: Module 4 (the command it runs)
- **Interface Skeleton**:
  ```python
  # modifies install_hooks.py:75 — _strip_block, install and uninstall take the markers; defaults keep today's behaviour
  PRIVACY_MARKER_BEGIN: str = "# >>> sdd-privacy >>>"
  PRIVACY_MARKER_END: str = "# <<< sdd-privacy <<<"

  def render_privacy_block(python: str) -> str:
      """Return the pre-commit block: run ``check_sdd_privacy --staged`` and stop the commit on a non-zero exit."""
  ```
  - The block runs in the committing worktree, not in the primary checkout.
  - It starts Python only when a staged path is under `sdd/` or `.parrot/research/`, so other commits pay nothing.
  - When the interpreter no longer exists it prints a warning and lets the commit through.
  - Other blocks in the same hook file stay byte-identical.

### Module 6: CI step
- **Path**: `.github/workflows/ci.yml`
- **Responsibility**: run the guard in `lint-and-registry`, which runs on every pull request and every push to `dev`
  and `main`.
- **Depends on**: Module 4
- **Contract**: base is `origin/${{ github.base_ref }}` for a pull request and `${{ github.event.before }}` for a push.
  `SDD_PRIVATE_TERMS` comes from the repository secret and is passed as `env`, never on the command line. Pull requests
  from forks have no secrets, so there the terms check prints its notice.

### Module 7: Existing references
- **Path**: `packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py`, `scripts/spikes/tool_call_delegate_spike.py`;
  active tasks of FEAT-670 (TASK-4375, 4376, 4397), FEAT-704 (TASK-4701) and FEAT-815 (TASK-5222, 5223, 5228)
  with the two specs that name the same files; the source files, tests, examples and wiki pages that
  `git grep -n 'sdd/state/FEAT-' -- packages scripts examples tests wiki` lists
- **Responsibility**: remove every dependency on an unpublished file.
- **Depends on**: none
- **Contract**:
  - FEAT-670: the spike note goes to `.parrot/research/FEAT-670/`. The observed error class, which TASK-4376 and
    TASK-4397 need, is recorded in TASK-4375's Completion Note.
  - FEAT-815: the template with placeholder cases goes to `examples/contracts_pilot/case_matrix_template.yaml`. The
    filled dispositions and the signoff hold a customer's questions, so they default to `.parrot/research/FEAT-815/`.
  - FEAT-704: TASK-4701 is an owner-requested manual follow-up (`manual_followups` in the index) and stays active. Its
    three research deliverables move to `.parrot/research/FEAT-742/`; the proposal itself stays in `sdd/proposals/`.
  - `memory/dynamics/fsrs.py` points to the reference and licence that are already tracked in
    `packages/ai-parrot/tests/memory/dynamics/spikes/s1_fsrs/reference/`.
  - Other comments, docstrings and wiki pages keep the fact and drop the path. If the fact is not in the text yet, it is
    restated. No new permalink to an old commit of `sdd/state/` is added.
  - Scripts whose default path was under `sdd/state/` use `.parrot/research/`.
  - Kept as they are: E2E run paths, and test inputs that only need a string of that shape.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_research_root_is_shared_by_worktrees` | M1 | primary checkout and linked worktree resolve to the same path |
| `test_research_dirs_contract` | M1 | empty for the primary, created for a worktree, empty when `mkdir` fails |
| `test_native_settings_allow_research_root` | M1 | the native `allowWrite` list has the root and not the primary checkout |
| `test_added_lines_numbers_and_combined_patch` | M4 | line numbers, several hunks, merge patches, text that looks like a header |
| `test_forbidden_paths` | M4 | blocks `sdd/state/FEAT-1/x` and `.parrot/research/x`; allows both Jira folders and `sdd/tasks/e2e/` |
| `test_email_domains` | M4 | allowed and blocked domains, SSH form, package versions such as `pkg@1.0.0.js`, generated folders |
| `test_terms_whole_word_any_case` | M4 | matches the word in any case and at the end of a sentence; not a part of another word, a path, a slug or a schema name |
| `test_term_in_generated_folder_warns` | M4 | prints a warning and exits 0; a credential in the same folder still blocks |
| `test_finding_never_prints_the_match` | M4 | output for a term, an email and a credential contains none of them |
| `test_rename_is_not_an_addition` | M4 | moving a file with an old match passes; adding a line with a match blocks |
| `test_short_term_is_an_error` | M4 | exit 2, with the line number and without the term |
| `test_missing_terms_prints_notice` | M4 | exit 0 and one notice |
| `test_privacy_block_coexists_with_other_blocks` | M5 | install twice, then uninstall: other blocks stay byte-identical |

### Integration Tests

| Test | Description |
|---|---|
| `test_commit_with_private_term_is_blocked` | temporary repository with the hook installed: `git commit` fails in the primary checkout and in a linked worktree |
| `test_flow_documents_do_not_write_state` | commands, skills and templates name `sdd/state/` only for the Jira folders and E2E run output |
| `test_active_tasks_do_not_cite_state` | no file in `sdd/tasks/active/` cites `sdd/state/FEAT-` |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_check_sdd_privacy.py
- packages/ai-parrot/tests/sdd/test_check_secret_leaks.py
- packages/ai-parrot/tests/sdd/test_state_tracking.py
- packages/ai-parrot/tests/sdd/test_experts_consult.py
- packages/ai-parrot/tests/sdd/test_consult_step_twins.py
- packages/ai-parrot/tests/sdd/test_installer.py
- packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
- packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py
- packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py
- tests/sdd_scripts/test_prune_intake.py
- tests/sdd_scripts/test_install_hooks.py
- tests/sdd_scripts/test_intake_templates.py
- tests/sdd_scripts/test_proposal_parallel.py
- tests/sdd_scripts/test_design_research_templates.py
- tests/sdd_scripts/test_check_asset_sync.py
markers: none

### Test Data / Fixtures

Synthetic names only (for example `Acme Robotics`). A real customer name must not appear in a test.

---

## 5. Acceptance Criteria

- [ ] **AC1** `research_root()` returns the same `.parrot/research` directory from the primary checkout and from a linked worktree.
- [ ] **AC2** A sandboxed worker can write under `.parrot/research/`, and the rest of the primary checkout keeps its current protection.
- [ ] **AC3** `parrot sdd experts consult` run from a linked worktree writes its files under the primary checkout's `.parrot/research/`.
- [ ] **AC4** The daily prune deletes stale runs only under `.parrot/research/.intake` and refuses any other root.
- [ ] **AC5** No SDD command, skill or template writes or stages research under `sdd/state/`; the Jira intent is still staged.
- [ ] **AC6** The spec, proposal and task templates state the self-sufficiency rule, and the packaged assets are in sync.
- [ ] **AC7** The guard blocks an added file under `sdd/state/` outside the two Jira folders, and one under `.parrot/research/`.
- [ ] **AC8** The guard blocks an added `sdd/` line that holds a credential from `env/`, an email outside the allowed domains or a private term in running text.
- [ ] **AC9** The guard output names the file, line and kind of each finding and never the matched text.
- [ ] **AC10** Text already in the repository and renamed files do not block a change.
- [ ] **AC11** With the hook installed, a commit with a finding fails in the primary checkout and in a linked worktree.
- [ ] **AC12** CI runs the guard on pull requests and on pushes to `dev` and `main`, and reads the terms only from the repository secret.
- [ ] **AC13** No file in `sdd/tasks/active/` cites `sdd/state/FEAT-`.
- [ ] **AC14** No source file, script, example or wiki page depends on an unpublished research file.
- [ ] **AC15** `wiki/sdd-tooling/sdd/private-research.md` explains the layout, the guard, the terms list and what to do after a leak.
- [ ] **AC16** The customer list is not in the repository, in a test or in a log.
- [ ] **AC17** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.sdd.scripts.worktree_environment import repository_paths  # verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:55
from parrot.sdd.scripts.check_secret_leaks import load_secrets  # verified: packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py  (stdlib only)
def repository_paths(cwd: Path) -> tuple[Path, Path | None]: ...              # line 55 — (checkout root, common git dir)
def experience_dirs(root: Path, git_dir: Path | None) -> tuple[Path, ...]: ...  # line 292

# packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py
def load_secrets(env_dir: Path) -> tuple[dict[str, set[str]], int]: ...       # line 82
def published_lines(worktree: Path, base: str) -> Iterator[tuple[str, str]]: ...  # line 130

# packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py
def _strip_block(text: str) -> str: ...                                       # line 75
def install(hooks: Path, block: str, events: tuple[str, ...] = HOOK_EVENTS) -> list[Path]: ...  # line 96
def uninstall(hooks: Path, events: tuple[str, ...] = HOOK_EVENTS) -> list[Path]: ...

# packages/ai-parrot/src/parrot/experts/contributions.py
def contribution_dir(repo_root: Path, *, feature_id: str | None, doc_slug: str) -> Path: ...  # line 37
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `research_dirs` | `protected_argv` | writable bind | `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:507` |
| `research_dirs` | `native_sandbox_settings` | `allow_paths` | `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:627` |
| `check_sdd_privacy` | `VERBS["closeout"]` | CLI registry | `packages/ai-parrot/src/parrot/sdd/cli.py:392` |
| `check_sdd_privacy` | `SCENARIOS` | every `parrot sdd` helper needs an entry | `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:448` |

### Does NOT Exist (Anti-Hallucination)
- ~~`research_root`, `research_dirs`, `RESEARCH_DIR`~~ — created by Module 1
- ~~`check_sdd_privacy`, `load_terms`, `.parrot/private-terms.txt`~~ — created by this feature
- ~~`render_privacy_block`~~ — created by Module 5
- ~~an active `.githooks/pre-commit`~~ — the file is tracked, but `core.hooksPath` is unset; the live hooks are in the
  common git directory
- ~~a customer list or an email check in `parrot.sdd.audit`~~ — it scans packaged assets for Jira hosts and ticket keys

### Edit Sites (Blueprint Anchors)

Verified against: 353462ca82

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `EXPERIENCE_PLANE_DIR = Path(".parrot") / "experience"` | `worktree_environment.py:147` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `def load_extra_write_paths(primary: Path) -> tuple[Path, ...]:` | `worktree_environment.py:324` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `    for experience_dir in experience_dirs(root, git_dir):` | `worktree_environment.py:507` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | `allow_paths.extend(_we.experience_dirs(root, git_dir))` | `native_claude_sandbox.py:627` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | `_canonical(primary / ".parrot" / "experience"),` | `native_claude_sandbox.py:1136` | 1 |
| `packages/ai-parrot/src/parrot/experts/contributions.py` | MODIFY | `state = Path(repo_root) / "sdd" / "state"` | `contributions.py:48` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py` | MODIFY | `DEFAULT_ROOT: Path = Path("sdd/state/.intake")` | `prune_intake.py:25` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py` | MODIFY | `if resolved.parts[-3:] != ("sdd", "state", ".intake"):` | `prune_intake.py:54` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `"sdd/state/.brief/\nsdd/state/.intake/\nsdd/state/.design_research/\nsdd/state/.contributions/\n"` | `installer.py:61` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py` | MODIFY | `def published_lines(worktree: Path, base: str) -> Iterator[tuple[str, str]]:` | `check_secret_leaks.py:130` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_sdd_privacy.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_check_sdd_privacy.py` | CREATE | — | — | — |
| `wiki/sdd-tooling/sdd/private-research.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `"check-secrets": ("check_secret_leaks", (), "Block a push that would publish a value from env/."),` | `cli.py:392` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py` | MODIFY | `def _strip_block(text: str) -> str:` | `install_hooks.py:75` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py` | MODIFY | `        block = render_block(sys.executable, primary_checkout(repo_root))` | `install_hooks.py:170` | 1 |
| `.github/workflows/ci.yml` | MODIFY | `      - name: Check packaged SDD assets are in sync (FEAT-633)` | `ci.yml:166` | 1 |
| `.claude/commands/sdd-proposal.md` | MODIFY | `STATE_DIR="sdd/state/${FEAT_ID}"` | `sdd-proposal.md:88` | 1 |
| `.claude/commands/sdd-spec.md` | MODIFY | `DR="sdd/state/.design_research/<feature-name>-${RUN_ID}"` | `sdd-spec.md:265` | 1 |
| `sdd/templates/proposal.md` | MODIFY | `research_state: sdd/state/FEAT-XXX/` | `proposal.md:22` | 1 |
| `.gitignore` | MODIFY | `sdd/state/.design_research/` | `.gitignore:449` | 1 |
| `packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py` | MODIFY | ``and license are retained in ``sdd/state/FEAT-571/spikes/s1-fsrs-parity/reference``.`` | `fsrs.py:6` | 1 |
| `scripts/spikes/tool_call_delegate_spike.py` | MODIFY | `default=Path("sdd/state/FEAT-590/spike/cases.jsonl")` | `tool_call_delegate_spike.py:434` | 1 |

The text files of Modules 3 and 7 have many occurrences each. Their work list is the output of
`git grep -n 'sdd/state'` over the paths named in the module, taken when the task starts.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- `worktree_environment.py` imports only the standard library: the tmux launcher runs it under `python -S`.
- A sandbox directory helper never raises. It wraps every shell call, so one exception would block a whole session.
- Edit the source files of commands and skills, then regenerate `_assets/`. Only one task may do that at a time.

### Known Risks / Gotchas
- **The hook is per clone.** A contributor who did not run `parrot sdd hooks install` has only the CI layer.
- **CI is late by design.** When it fails, the branch is already public. The wiki page says so and lists the steps:
  rotate the credential, remove the text, and decide about the history.
- **Commits built with git plumbing skip the hook.** Id reservations, Jira receipts and ledger delivery do this. Their
  paths are checked in CI.
- **Generated folders carry author emails.** `sdd/ledger/` and `sdd/experience/` record who acted, so the email check
  skips them; otherwise the first automatic export would break CI. For the same reason a private term there only warns.
  Credentials still block.
- **Names in slugs stay visible.** The guard accepts a customer name inside a path, a branch or a schema name. New
  features should choose neutral slugs.
- **Existing features named after a customer.** Their documents mention the name in running text, so new lines there are
  blocked until they are reworded.
- **Changing §5 of FEAT-670 changes its criteria digest.** If its index stores one, the reviewed remap in
  `/sdd-task` applies.
- **Agent files are protected in sandboxed sessions.** `.claude/agents/` and git hooks are changed from the host.
- **The wiki index loses research pages.** `.parrot/` is not indexed, so `wikitoolkit query` stops returning them.
- **Other repositories that install the SDD kit** get the new layout on their next install. Their old `sdd/state/`
  files are not moved or deleted.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: private-sdd-research
entries:
  - id: research-stays-private
    statement: Raw SDD research is written under the primary checkout's .parrot/research directory and is never committed.
    relation: requires
    about: [sdd-tooling]
    targets: ["file:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py", "file:packages/ai-parrot/src/parrot/experts/contributions.py"]
    contradicts: []
    supersedes: []
    rationale: The repository is public, and agents cannot be relied on to classify what is confidential.
    rejected_alternatives: ["Agents decide per file what is confidential", "Tracked research with redaction", "A private repository now"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:c1e001c1253bcd830907252c495da4ac9e652e5a64d2309517cc7cfab5b9c953 evaluation_digest=sha256:25166b4de4697dc19b7fbc155ef8148f81588fad0bc1c981d117abda0cc257ca rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: pre-commit, privacy, research, sdd-state, worktrees
- Targets resolved: 2/2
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
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "pre-commit",
      "privacy",
      "research",
      "sdd-state",
      "worktrees"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:25166b4de4697dc19b7fbc155ef8148f81588fad0bc1c981d117abda0cc257ca",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:c1e001c1253bcd830907252c495da4ac9e652e5a64d2309517cc7cfab5b9c953",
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
    "structural_revision": "sha256:b6b3b27281d5773c203474e5fa47850c11c8a6ef40240eb30a1be5e5bde11016",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Must research be shared between machines? — *Resolved by the user*: no; a private repository is created if it is ever needed.
- [x] Where do E2E plans live? — *Resolved in PR #2507*: `sdd/tasks/e2e/<feature-slug>.md`.
- [x] Which customer names go into the private terms list? — *Resolved by the user*: the list was agreed and is kept in the operator's `.parrot/private-terms.txt`; it is not repeated here. The `SDD_PRIVATE_TERMS` repository secret gets the same list when Module 6 lands.
- [x] Should the ledger and experience exports stop publishing author emails? — *Resolved by the user*: no, that is acceptable; the email check skips those folders.
- [x] FEAT-704 is closed, but TASK-4701 is still active: move its paths, or close the task? — *Resolved by review*: it is a deliberate follow-up for FEAT-742, so it stays active and Module 7 moves its paths.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the spec was written from the user's direct request)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/private-research.md` — create: layout, self-sufficiency rule, guard, terms list, response to a leak
- **API modules** (informational):
  - `parrot.sdd.scripts.check_sdd_privacy`

---

## Worktree Strategy

- **Isolation**: one feature worktree, `feat-FEAT-1096-private-sdd-research`.
- **Module dependency graph**: M2 → M1 (`research_root`), M3 → M1 and M2 (paths the text describes), M4 → M1
  (`RESEARCH_DIR`), M5 → M4 and M6 → M4 (the command they run). M7 has no dependency.
- **Shared files**: `packages/ai-parrot/tests/sdd/test_state_tracking.py` (M2, M3, M7).
- **Exclusive resources**: regeneration of `parrot/sdd/_assets/` (M3).
- **Cross-feature dependencies**: none. PR #2506 and PR #2507 are merged.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | Jesus Lara | Initial draft |
| 0.2 | 2026-12-30 | Jesus Lara | Open questions resolved; private terms count only in running text and only warn in generated folders; approved |
