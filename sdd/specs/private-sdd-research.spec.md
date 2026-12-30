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

- G1: Keep resumable research in the primary checkout's `.parrot/research/`. Use the current checkout's
  `artifacts/private/` for disposable inputs that no other run needs.
- G2: No SDD command, skill or template writes research to `sdd/state/` or commits it.
- G3: Specs and tasks can be implemented without opening any research file.
- G4: Block commits containing private paths or sensitive SDD text locally. Detect them in every commit a push or
  pull request publishes, even when the final tree is clean.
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

<!-- decision-audit: input_digest=sha256:d3b5ede47e7316fa2e2a717ea28a8a6ded9756e72421d3dcd5ad30e4621832b3 evaluation_digest=sha256:5ad8ef774be3a78c15181b08e936da595dd26fd675612522c85b79f5e5f92c09 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Choose storage by lifetime.** The shared research root follows the ledger and experience layout. Disposable
material can stay in the checkout where it was collected. Git ignores both locations.

| Content | Before | After |
|---|---|---|
| Feature research | `sdd/state/<FEAT-ID>/` | `.parrot/research/<FEAT-ID>/` |
| Resumable staging | `sdd/state/.intake/`, `.design_research/`, `.brief/` | same names under the shared root |
| Expert runs without a feature ID | `sdd/state/.contributions/<doc-slug>/` | `.parrot/research/.contributions/<doc-slug>/<run-id>/` |
| One-off dumps, scratch transcripts and discarded drafts | no dedicated location | `<current checkout>/artifacts/private/<run-id>/` |

Use local scratch only when deleting the worktree could lose nothing needed for resumption, audit, promotion or
handoff. Never reference it in a tracked document, add it to logs or upload it as a CI artifact. Keep the minimum
required evidence in the shared root from the start. Never copy a scratch directory wholesale. The operator owns
scratch cleanup. The intake pruner has no authority there. Both locations are local files readable by the operator.
Git exclusion protects against accidental publication, and provides no encryption or access control.

Commands resolve the root with the idiom the repository already uses for the primary checkout:

```bash
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
```

Python code uses `research_root()` (Module 1). Move only the current run within the shared root. Never stage
research, scratch files or the operator's terms file. Keep the existing Jira intent workflow.

**Sandboxed workers.** The primary checkout is read-only for a sandboxed worker, except for a short list of
directories. Only the validated shared research directory joins that list. Scratch uses the already writable
current checkout. Keep the primary checkout's `artifacts/` permissions unchanged.

**Self-sufficient documents.** A spec, proposal or task states the technical fact it needs, in its own words and with
no customer data. A research path may be named as local audit information, never as the only source of a fact.

**A guard with two layers.** Always check paths independently of file contents, ignore rules and the availability
of a terms list. The private paths are the exact file `.parrot/private-terms.txt`, the trees `.parrot/research/`
and `artifacts/private/`, and `sdd/state/` except `jira-auto/` and `jira-auto-deferred/`. Match repository-relative
path components, including a file or symlink replacing a protected directory. Other artifacts remain unaffected.

| Check | Applies to | Pre-commit | CI |
|---|---|---|---|
| Private paths | staged destinations · each published commit's destinations · final tracked paths | yes | yes |
| Credentials from the operator's `env/` | `sdd/` | yes | no `env/`; GitHub push protection covers known token formats |
| Email addresses outside the allowed domains | `sdd/`, except generated `sdd/ledger/` and `sdd/experience/` | yes | yes |
| Private terms (customer names) | `sdd/` | yes, from `.parrot/private-terms.txt` | yes, from the `SDD_PRIVATE_TERMS` repository secret |

A private term counts in running text, not inside a path or an identifier (`sdd/specs/acme-report.spec.md`,
`acme_schema.table`): branch names, slugs and schemas would otherwise block normal work every day. In the generated
folders a private term is a warning, not a failure, because those files are exported automatically.

For content, scan added lines in the index or in each commit of `<base>..HEAD`. An addition followed by a removal
still publishes the addition. Unchanged text inherited from the base stays exempt. Findings identify the file,
line and kind, plus the commit in history mode. Never print matched text or file contents in diagnostics.

The pre-commit hook is the layer that prevents a leak. CI runs after the push, so it can only detect one.

### Component Diagram
```
/sdd-proposal · /sdd-spec · /sdd-brief · experts consult
        ├── disposable copies ──▶ <current checkout>/artifacts/private/<run-id>/
        │ resumable evidence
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
| `experts.contributions`, `experts_cli`, `prune_intake`, `installer` | modified | run directories, safe cleanup and Git exclusions |
| `check_secret_leaks` | reused | `load_secrets`, commit traversal and patch parsing |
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
| M1: Shared research root | R7 | `experience_dirs` pattern — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:292`. Does NOT Exist `research_root` (query: `git grep -n research_root -- packages scripts`) | G1, AC1, AC2 | 1 constant, 2 functions, path validation, 3 call sites | ~60 |
| M2: Python writers | R6 | `contribution_dir` — verified: `packages/ai-parrot/src/parrot/experts/contributions.py:37`, `tempfile.mkdtemp` | G1, G2, AC3, AC4, AC18 | isolate runs and validate pruning | ~40 |
| M3: Commands, skills and templates | R6 | existing command text and the primary-checkout idiom | G2, G3, AC5, AC6 | text only | ~0 |
| M4: Privacy guard | R7 | `load_secrets` and `published_lines` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82` and `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:130`. Does NOT Exist `check_sdd_privacy` (query: `git grep -n check_sdd_privacy -- packages scripts .github`) | G4, AC7, AC8, AC9, AC10, AC12, AC16, AC18 | 1 module, 1 CLI verb, shared traversal and parser | ~190 |
| M5: Pre-commit hook | R7 | `install` / `uninstall` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:96`. Does NOT Exist `render_privacy_block` (query: `git grep -n render_privacy_block -- packages/ai-parrot/src/parrot/sdd`) | G4, AC11, AC16, AC18 | 1 block, marker parameter | ~45 |
| M6: CI step | R6 | `lint-and-registry` job | G4, AC12 | one step | ~10 |
| M7: Existing references | R6 | existing `--cases` option and inline evidence | G5, AC13, AC14 | documentation and required CLI input | ~5 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 3 · deferred 3 · est. new LOC 350

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | exact path checks on each writable grant | — |
| M2 | yes | exclusive run directories and exact intake boundary | — |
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

      Reject symlinks and redirection before creating or binding. Return an empty tuple on unsafe paths,
      the primary checkout, missing Git metadata or any resolution or creation error.
      """
      # experience_dirs verified: worktree_environment.py:292
  ```
  Call sites: `protected_argv` (`worktree_environment.py:507`), `native_sandbox_settings`
  (`native_claude_sandbox.py:627`) and `_prefix_writable_roots` (`native_claude_sandbox.py:1136`).
  Derive the expected path from the canonical primary checkout plus the literal components `.parrot/research`.
  Check each component before creating it and recheck the result before granting access. Reject symlinks,
  including dangling links, non-directories and canonical mismatches. A failed check grants nothing, even
  when the target is another directory inside the primary checkout. All three callers consume the same validated
  result. Never fall back to a broader writable parent or grant access to the primary scratch directory.

### Module 2: Python writers
- **Path**: `packages/ai-parrot/src/parrot/experts/contributions.py`, `packages/ai-parrot/src/parrot/sdd/experts_cli.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py`, `packages/ai-parrot/src/parrot/sdd/installer.py`,
  `.gitignore`
- **Responsibility**: write and prune under the new root.
- **Depends on**: Module 1 (`research_root`, `RESEARCH_DIR`)
- **Interface Skeleton**:
  ```python
  # modifies experts/contributions.py:37 — signature unchanged
  def contribution_dir(repo_root: Path, *, feature_id: str | None, doc_slug: str) -> Path:
      """Return the parent of the runs for a feature or a document slug under the shared research root."""

  # verified: sdd/experts_cli.py:185 — signature unchanged
  async def consult(
      *, repo_root: Path, doc: Path, feature_id: str | None, registry: Any, scopes: dict[str, ScopeGrid]
  ) -> list[Path]:
      """Write one isolated run and return only its files. Return an empty list when no scope matches."""

  # modifies sdd/scripts/prune_intake.py:25
  # Resolve the omitted --root at runtime. Remove the checkout-relative DEFAULT_ROOT.
  def _check_root(root: Path, repo_root: Path | None = None) -> Path:
      """Require the primary checkout's exact intake directory. Raise ValueError on unsafe paths."""
  ```
  - Allocate one fresh directory per consultation with `tempfile.mkdtemp` under the validated parent returned
    by `contribution_dir`. Use `<FEAT-ID>/contributions/<run-id>/<expert>.json` with a feature ID and
    `.contributions/<doc-slug>/<run-id>/<expert>.json` otherwise. Keep the existing feature ID check, require safe
    single path components and refuse redirected parents. Limit writes and stale marking to this run. Preserve
    other runs and their triage. The CLI already prints the returned paths. An advisory failure returns no usable
    paths for promotion. Never infer a run from directory timestamps.
  - For pruning, require valid Git metadata and derive the only eligible directory as
    `research_root(repo_root) / ".intake"`, including from subdirectories and linked worktrees. Validate
    `--root` and the default against that exact path using M1's component checks before testing existence or
    claiming the shared daily stamp. Refuse nested lookalikes, worktree-local copies and redirected components
    with exit 2 and no side effects. An absent valid directory is a clean no-op. Revalidate before deletion and
    retain the direct-child, age, symlink, dry-run and daily safeguards.
  - `GITIGNORE_BLOCK` (`installer.py:61`) replaces its four staging lines with `/artifacts/private/`, `sdd/state/*`,
    `!sdd/state/jira-auto/` and `!sdd/state/jira-auto-deferred/`. The block already ignores `.parrot/`. The root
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
  - Set roots using §2 in each shell block that needs them. Keep resumable state and evidence under `$RESEARCH`.
    Put disposable material only in an exclusively created `$SCRATCH/<run-id>/`. Before writing, reject symlinks
    in the selected path, require Git to ignore the destination and refuse tracked targets. Run Git checks with
    `git -C` in the checkout that owns the destination, using paths relative to that checkout. If these checks fail,
    stop that write and report the unsafe path. Never fall back to `sdd/state/` or a general log directory.
  - The `git add` of research paths and the "expected staged files" text for them are removed. The Jira intent stays.
  - Triage only the files returned by this invocation of `experts consult`. When a feature ID becomes available,
    move only that run from `.contributions/<doc-slug>/<run-id>/` to `<FEAT-ID>/contributions/<run-id>/`.
    Skip promotion for empty results or an already feature-scoped run. Never move or clean a parent or sibling.
    For all promotions use a no-replace move within the shared root. On collision or failure preserve the original
    run, warn and leave the existing destination untouched.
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
- **Responsibility**: the four checks of §2, for the pre-commit hook and CI. Run the path checks even if
  `SDD_PRIVATE_TERMS` is empty or neither local configuration file exists.
- **Depends on**: Module 1 (`RESEARCH_DIR`)
- **Interface Skeleton**:
  ```python
  # verified: check_secret_leaks.py:130 — extract shared traversal and parsing from published_lines
  def published_patches(worktree: Path, base: str) -> Iterator[tuple[str, str]]:
      """Yield each commit ID and its patch in base..HEAD. Raise on incomplete history or Git failure."""

  def added_lines(patch: str) -> Iterator[tuple[str, int, str]]:
      """Yield ``(path, line number, text)`` for every added line of a unified or combined patch."""

  # check_sdd_privacy.py (new)
  TERMS_FILE = Path(".parrot") / "private-terms.txt"
  TERMS_ENV = "SDD_PRIVATE_TERMS"

  @dataclass(frozen=True)
  class PrivacyFinding:
      """Carry path, line (0 for paths), kind, blocking and optional commit ID. Never hold matched text."""

  def load_terms(primary: Path) -> list[str]:
      """Read private terms from ``SDD_PRIVATE_TERMS`` or, when unset, ``<primary>/.parrot/private-terms.txt``.

      One term per line; blank lines and ``#`` comments are skipped. A term shorter than 3 characters raises
      ``ValueError`` naming its line number, never its text.
      """

  def forbidden_paths(paths: Iterable[str]) -> list[PrivacyFinding]:
      """Reject every private path in §2, including the terms file, without reading its contents."""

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
  - `--staged` reads the index via `git diff --cached`, including initial commits. Scan staged destinations before
    loading local terms. A staged terms file blocks immediately without parsing it. Never read staged content
    from the working tree. Deletions can remove a forbidden file.
  - `--base <ref>` walks `git rev-list <ref>..HEAD` through `published_patches`. Inspect each commit's changed
    destinations and added lines, then check every path in the final HEAD tree. Include root commits, side
    branches and merge resolutions. Use combined patches for merges so inherited lines stay exempt. Keep
    `published_lines` compatible, including commit messages and the existing secret check's output.
  - In both modes, get destinations independently of patch hunks from NUL-delimited Git output. Include binary
    and empty files, copies, type changes and rename targets. A pure rename adds no text but still checks the
    destination. Enable rename detection and disable color, external diffs and text conversion. A missing base,
    incomplete history, failed Git command or unreadable patch returns 2, never a clean result.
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
  - Start Python for any staged destination under `sdd/` or matching a private path in §2, including a commit
    containing only `.parrot/private-terms.txt` or `artifacts/private/`. Use Git pathspecs from the checkout root.
    Skip only on a successful empty check. A Git error stops the commit.
  - If a relevant commit cannot be inspected because the interpreter is missing, block it and print the
    `parrot sdd hooks install` recovery command. Unrelated commits still skip Python.
  - Other blocks in the same hook file stay byte-identical.

### Module 6: CI step
- **Path**: `.github/workflows/ci.yml`
- **Responsibility**: run the guard in `lint-and-registry`, which runs on every pull request and every push to `dev`
  and `main`.
- **Depends on**: Module 4
- **Contract**: keep the full checkout history (`fetch-depth: 0`). Pass `origin/${{ github.base_ref }}` for a pull
  request and `${{ github.event.before }}` for a push to `--base`. Fail the job on exit 1 or 2.
  `SDD_PRIVATE_TERMS` comes from the repository secret and is passed as `env`, never on the command line. Pull requests
  from forks have no secrets. An empty secret skips only term matching with a notice. CI never loads terms from
  the checkout. Path and email checks remain active.

### Module 7: Existing references
- **Path**: `packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py`, `scripts/spikes/tool_call_delegate_spike.py`;
  active tasks of FEAT-670 (TASK-4375, 4376, 4397), FEAT-704 (TASK-4701) and FEAT-815 (TASK-5222, 5223, 5228)
  with the two specs that name the same files; the source files, tests, examples and wiki pages that
  `git grep -n 'sdd/state/' -- packages scripts examples tests wiki` lists, including non-feature references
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
  - Require `--cases PATH` in `scripts/spikes/tool_call_delegate_spike.py`. Omitting it gives argparse exit 2
    before file access. Document JSONL objects with `id`, `instruction`, `tools` (tool names and parameter schemas)
    and `expected` (null for abstention or an object with `name` and `arguments`). Include a synthetic example
    that works without private data. Only output defaults may point to a private root, chosen by lifetime.
  - Update `wiki/sdd-tooling/sdd/expert-consult.md` for run isolation and the promotion rule. Restate the
    shell-prefix qualification result in `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`.
  - Kept as they are: E2E run paths, and test inputs that only need a string of that shape.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_research_root_is_shared_by_worktrees` | M1 | primary checkout and linked worktree resolve to the same path |
| `test_research_dirs_contract` | M1 | empty for the primary, created for a worktree, empty when `mkdir` fails |
| `test_native_settings_allow_research_root` | M1 | the native `allowWrite` list has the root and not the primary checkout |
| `test_redirected_research_is_never_writable` | M1 | redirect either component to a sibling, outside directory or dangling link. No creation, Bubblewrap bind, native grant or extra prefix entry |
| `test_added_lines_numbers_and_combined_patch` | M4 | line numbers, several hunks, merge patches, text that looks like a header |
| `test_forbidden_paths` | M4 | block every §2 private path including the exact terms file. Allow both Jira folders, `sdd/tasks/e2e/`, ordinary artifacts and similar prefixes |
| `test_history_failures_block` | M4 | missing base, shallow range and Git errors exit 2 without exposing input |
| `test_email_domains` | M4 | allowed and blocked domains, SSH form, package versions such as `pkg@1.0.0.js`, generated folders |
| `test_terms_whole_word_any_case` | M4 | matches the word in any case and at the end of a sentence; not a part of another word, a path, a slug or a schema name |
| `test_term_in_generated_folder_warns` | M4 | prints a warning and exits 0; a credential in the same folder still blocks |
| `test_finding_never_prints_the_match` | M4 | output for a term, an email and a credential contains none of them |
| `test_rename_is_not_an_addition` | M4 | moving a file with an old match passes; adding a line with a match blocks |
| `test_short_term_is_an_error` | M4 | exit 2, with the line number and without the term |
| `test_missing_terms_prints_notice` | M4 | exit 0 and one notice |
| `test_privacy_block_coexists_with_other_blocks` | M5 | install twice, then uninstall: other blocks stay byte-identical |
| `test_missing_interpreter_blocks_protected_paths` | M5 | a staged terms file fails with reinstall instructions while an unrelated change still passes |

### Integration Tests

| Test | Description |
|---|---|
| `test_commit_with_private_term_is_blocked` | temporary repository with the hook installed: `git commit` fails in the primary checkout and in a linked worktree |
| `test_private_path_only_commit_is_blocked` | force-stage just the synthetic terms file, then just a scratch file. Check both worktrees, hook, staged mode and CI without a secret. No matched content in either output stream |
| `test_private_history_survives_removal` | add then remove private text and each forbidden path in separate commits. Require exit 1 for each isolated case despite an empty net diff. Cover a merge resolution, a renamed empty file and a binary destination |
| `test_consult_runs_do_not_interfere` | run the same slug and expert concurrently in linked checkouts with different digests, with and without a feature ID. Promote one run. Verify sibling bytes, triage and stale flags survive, including on destination collision |
| `test_prune_from_linked_checkout` | invoke the daily CLI from a linked subdirectory. Delete only stale direct children of the primary intake directory and share its stamp |
| `test_prune_requires_exact_primary_intake` | invoke the CLI with nested, redirected and linked-local roots. Require exit 2 before touching the stamp. Preserve unrelated children and scratch |
| `test_scratch_is_local_and_ignored` | exercise repo and installer ignore rules. Scratch stays local, no primary artifact permission is added and shared resume works without scratch |
| `test_spike_requires_explicit_cases` | run the spike without private state. Missing `--cases` exits 2. A temporary synthetic JSONL file with no backend enabled exits 0 |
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

Use temporary repositories, synthetic names and fake credentials only. Never read a developer's real terms,
credentials or research in tests. Put the spike and document checks in `test_state_tracking.py`.

---

## 5. Acceptance Criteria

- [ ] **AC1** `research_root()` returns the same `.parrot/research` directory from the primary checkout and from a linked worktree.
- [ ] **AC2** Both sandboxes grant writes only to the validated shared research directory beyond existing permissions. Redirected components grant no access and cause no creation at the target.
- [ ] **AC3** Concurrent expert consultations from linked worktrees use distinct run directories under the primary research root. Writing, triaging or promoting one run leaves every other run untouched, even for the same document and expert.
- [ ] **AC4** From either checkout, daily pruning deletes only stale direct children of the primary `.parrot/research/.intake`. Unsafe or alternate roots fail before deletion or claiming the shared stamp.
- [ ] **AC5** No SDD command, skill or template writes research under `sdd/state/` or stages private files. Jira intents remain staged and promotion preserves both runs on collision.
- [ ] **AC6** The spec, proposal and task templates state the self-sufficiency rule, and the packaged assets are in sync.
- [ ] **AC7** Both modes reject every private path in §2, including force-added files, binary files and rename destinations. The two Jira directories remain eligible for content checks.
- [ ] **AC8** The guard blocks added SDD lines containing a loaded credential, disallowed email or private term in running text according to the scope and generated-folder exceptions in §2.
- [ ] **AC9** Findings identify path, line, kind and originating commit when applicable. Neither output stream includes matched content.
- [ ] **AC10** Unchanged base text and pure renames between allowed paths pass. A removal in a subsequent commit cannot hide a new violation.
- [ ] **AC11** In both checkouts the installed hook rejects blocking findings and Git inspection failures, including commits containing only a private path. Warnings alone pass.
- [ ] **AC12** CI checks each commit in the pull request or push range for `dev` and `main` plus the final tracked paths. It fails on incomplete history and reads terms only from the repository secret.
- [ ] **AC13** No file in `sdd/tasks/active/` cites `sdd/state/FEAT-`.
- [ ] **AC14** No source file, script, example or wiki page requires unpublished research. The spike accepts documented synthetic input via required `--cases` in a clean checkout.
- [ ] **AC15** `wiki/sdd-tooling/sdd/private-research.md` explains both storage lifetimes, cleanup, the guard, terms configuration and leak response.
- [ ] **AC16** Both guard modes and the hook reject `.parrot/private-terms.txt` even when it is the only changed file and no terms are configured. The real list stays out of Git, tests and logs.
- [ ] **AC17** Changes are limited to §3 interfaces and module files, §6 edit sites, existing §4 tests and fixtures needed for these contracts, and §7 dependencies.
- [ ] **AC18** Disposable material under `artifacts/private/<run-id>/` stays ignored and local to the current checkout. No shared workflow, resume, tracked document or CI upload depends on it. Other artifact paths retain their existing policy.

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
- ~~`check_sdd_privacy`, `load_terms`, `published_patches`, `added_lines`~~ — created by Module 4
- `.parrot/private-terms.txt` is operator-managed. Never generate, package or commit it.
- ~~`render_privacy_block`~~ — created by Module 5
- ~~an active `.githooks/pre-commit`~~ — the file is tracked, but `core.hooksPath` is unset; the live hooks are in the
  common git directory
- ~~a customer list or an email check in `parrot.sdd.audit`~~ — it scans packaged assets for Jira hosts and ticket keys

### Edit Sites (Blueprint Anchors)

Verified against: adab4527eb

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `EXPERIENCE_PLANE_DIR = Path(".parrot") / "experience"` | `worktree_environment.py:147` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `def load_extra_write_paths(primary: Path) -> tuple[Path, ...]:` | `worktree_environment.py:324` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `    for experience_dir in experience_dirs(root, git_dir):` | `worktree_environment.py:507` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | `allow_paths.extend(_we.experience_dirs(root, git_dir))` | `native_claude_sandbox.py:627` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | `_canonical(primary / ".parrot" / "experience"),` | `native_claude_sandbox.py:1136` | 1 |
| `packages/ai-parrot/src/parrot/experts/contributions.py` | MODIFY | `state = Path(repo_root) / "sdd" / "state"` | `contributions.py:48` | 1 |
| `packages/ai-parrot/src/parrot/sdd/experts_cli.py` | MODIFY | `out_dir = contribution_dir(repo_root, feature_id=feature_id, doc_slug=_slug(doc.name))` | `experts_cli.py:204` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py` | MODIFY | `DEFAULT_ROOT: Path = Path("sdd/state/.intake")` | `prune_intake.py:25` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py` | MODIFY | `if resolved.parts[-3:] != ("sdd", "state", ".intake"):` | `prune_intake.py:54` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/prune_intake.py` | MODIFY | `if args.daily:` | `prune_intake.py:153` | 1 |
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
| `.claude/commands/sdd-spec.md` | MODIFY | `CONTRIB_STAGING="sdd/state/.contributions"` | `sdd-spec.md:799` | 1 |
| `sdd/templates/proposal.md` | MODIFY | `research_state: sdd/state/FEAT-XXX/` | `proposal.md:22` | 1 |
| `.gitignore` | MODIFY | `sdd/state/.design_research/` | `.gitignore:449` | 1 |
| `packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py` | MODIFY | ``and license are retained in ``sdd/state/FEAT-571/spikes/s1-fsrs-parity/reference``.`` | `fsrs.py:6` | 1 |
| `scripts/spikes/tool_call_delegate_spike.py` | MODIFY | `parser.add_argument("--cases", type=Path, default=Path("sdd/state/FEAT-590/spike/cases.jsonl"))` | `tool_call_delegate_spike.py:434` | 1 |
| `packages/ai-parrot/tests/sdd/test_experts_consult.py` | MODIFY | `async def test_consult_writes_and_marks_stale(tmp_path: Path) -> None:` | `test_experts_consult.py:66` | 1 |
| `packages/ai-parrot/tests/sdd/test_consult_step_twins.py` | MODIFY | `def test_contribution_path_reference(rel_path: str) -> None:` | `test_consult_step_twins.py:65` | 1 |
| `tests/sdd_scripts/test_prune_intake.py` | MODIFY | `def test_gitignore_ignores_intake_staging() -> None:` | `test_prune_intake.py:144` | 1 |
| `packages/ai-parrot/tests/sdd/test_state_tracking.py` | MODIFY | `def test_research_state_is_ignored(rel: str) -> None:` | `test_state_tracking.py:23` | 1 |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | `def test_gitignore_block_ignores_sdd_staging(empty_repo: Path, rel: str) -> None:` | `test_installer.py:820` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | `def test_experience_dirs_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:` | `test_worktree_environment.py:657` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py` | MODIFY | `def test_protected_argv_binds_experience(` | `test_native_claude_sandbox.py:87` | 1 |
| `packages/ai-parrot/tests/sdd/test_check_secret_leaks.py` | MODIFY | `def test_leak_removed_by_a_later_commit_still_blocks(repo: Path) -> None:` | `test_check_secret_leaks.py:77` | 1 |
| `tests/sdd_scripts/test_install_hooks.py` | MODIFY | `def test_install_preserves_other_blocks(hooks: Path, block: str) -> None:` | `test_install_hooks.py:73` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `SCENARIOS: dict[str, Scenario] = {` | `test_wheel_only_foreign_repo.py:448` | 1 |

Use `git grep -n 'sdd/state'` to locate existing references within the Modules 3 and 7 scope. Also apply the
template and sandbox rules to the named documents that lack an old path. Change the §4 test fixtures that
assert the old location, including the command twins and prune tests. Use synthetic data for schema compatibility
instead of reading a checkout's ignored files (`tests/sdd_scripts/test_intake_templates.py:197`).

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
- **Commits built with git plumbing skip the hook.** CI checks the paths and SDD additions of each published commit,
  even after a revert. Remove leaked material from every affected commit before publishing.
- **Scratch is disposable.** The repository already ignores `artifacts/` (`.gitignore:286`) and also tracks files
  under it. Reserve only `artifacts/private/`. The installer must leave other repositories' artifact policies intact.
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

<!-- decision-audit: input_digest=sha256:d3b5ede47e7316fa2e2a717ea28a8a6ded9756e72421d3dcd5ad30e4621832b3 evaluation_digest=sha256:5ad8ef774be3a78c15181b08e936da595dd26fd675612522c85b79f5e5f92c09 rules_version=1 status=pass -->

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
  "evaluation_digest": "sha256:5ad8ef774be3a78c15181b08e936da595dd26fd675612522c85b79f5e5f92c09",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d3b5ede47e7316fa2e2a717ea28a8a6ded9756e72421d3dcd5ad30e4621832b3",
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
  - `wiki/sdd-tooling/sdd/private-research.md` — explain shared research, local scratch and cleanup, run isolation,
    self-sufficient documents, history checks, private terms and leak response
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
| 0.3 | 2026-12-30 | Codex | Protect the terms file and local scratch, check published history, isolate expert runs, constrain grants and pruning, require explicit spike input and authorize fixture updates. |
