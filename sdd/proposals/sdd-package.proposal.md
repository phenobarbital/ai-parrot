---
id: FEAT-1090
title: Extract the SDD flow into the parrot-sdd package and close the core/SDD boundary
slug: sdd-package
type: feature
mode: enrichment
status: discussion
source:
  kind: file
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-27
  summary_oneline: Extract the whole SDD flow from ai-parrot core into packages/parrot-sdd, ready to move to its own repo
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, sdd-tooling, ci]
tags: [sdd-packaging, architecture-boundary, pep-420, entry-points, release]
research_state: sdd/state/FEAT-1090/
created: 2026-12-27
updated: 2026-12-27
---

# FEAT-1090 — Extract the SDD flow into the parrot-sdd package and close the core/SDD boundary

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `file: sdd/proposals/sdd-migration.proposal.md`, with `sdd-core-boundary.brainstorm.md` as guide
> **Audit**: [`sdd/state/FEAT-1090/`](../state/FEAT-1090/)

This proposal absorbs `sdd-core-boundary` (brainstorm on branch `ccr-98e71545-xfrq4n`, never merged to
`dev`; a copy is at `sdd/state/FEAT-1090/inputs/`). It supersedes `sdd/proposals/sdd-migration.proposal.md`,
the November evaluation it started from.

---

## 0. Origin

The full source, with the input documents, is at `sdd/state/FEAT-1090/source.md`.

> Separar todo el flujo SDD (Spec-Driven Development) en su propio repositorio (para este spec, en un
> sub-package dentro de "packages" que luego moveremos a su propio repo "parrot-sdd" para extraer una
> lógica destinada al trabajo de agentes con flujo SDD del codebase del core de ai-parrot […]

**Initial signals** (extracted, not interpreted):
- Verbs: "separar", "extraer", "mover" → feature-shaped.
- Named entities: `parrot.sdd`, `packages/parrot-sdd`, core, the future repository `parrot-sdd`.
- Acceptance criteria provided: yes, four (see below).

**Owner decisions taken before research** (2026-12-27, plus those carried from `sdd-core-boundary`):
- One feature on `dev`: boundary + package creation + moving code, assets and tests.
- `packages/parrot-sdd/`, distribution `parrot-sdd`; import name stays `parrot.sdd` (PEP 420).
- Done means all four: core works without the package; tests and assets moved; own release on PyPI;
  the SDD → core contract is declared.
- The `sdd/config.json` settings go to a new neutral core module; `parrot.sdd.config` re-exports it.
- One small protocol per area for the SDD services core calls, not a single provider.
- Every test that names `parrot.sdd` moves to the new package; core keeps tests against fakes.
- `parrot-sdd` has its own version from the start, with an `ai-parrot>=X` pin.
- `wikitoolkit` and `flows/dev_loop/sdd_coder` stay in core. No core file may name `parrot.sdd`.
  SDD owns the agent prompts. The package depends on `ai-parrot`; a lighter install is not a goal.

---

## 1. Synthesis Summary

The request is to move `packages/ai-parrot/src/parrot/sdd` into its own distribution and make core
independent of it. Research on `dev` `4ad7dfff76` confirms the plan of `sdd-core-boundary` and adds
three things it did not have. First, the coupling grew: 47 real references in 19 core files (41 imports
and 6 strings), and core's wiki ledger now imports private names of `parrot.sdd.jira_auto`, which
imports the ledger back. Second, three places find the other side by relative file path, which works
from wheels and breaks in this workspace's editable install once the directory moves. Third, entry-point
discovery measured slower than the whole hook it would dispatch, so the hook fast path needs a different
mechanism than the other seams. Foreign repositories are safe as long as the import name and the
`parrot sdd` command stay. The recommendation is one spec with ordered milestones, after the owner
answers five ownership questions (§5).

---

## 2. Codebase Findings

> Grounded in the findings at `sdd/state/FEAT-1090/findings/`. Paths without a prefix are relative to
> the repository root.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/conf.py` | `WORKTREE_BASE_PATH` | 1014-1019 | unguarded module-level import of parrot.sdd.config.worktree_root; import parrot.conf fails without SDD | F001 |
| 2 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | `module imports` | 33-35 | module-level imports of load_sdd_config, worktree_root and six jira_auto names, five of them private | F001, F021 |
| 3 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py` | `module import` | 23 | core flow-frontmatter parser that hard-imports four names from parrot.sdd.config | F001, F019 |
| 4 | `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/index.py` | `module import` | 15 | module-level import of procedure_sources helpers | F001 |
| 5 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | `_jira_auto_eligibility` | 131-145 | lazy use of load_sdd_config and jira_auto privates; returns None without SDD | F001 |
| 6 | `packages/ai-parrot/src/parrot/launcher.py` | `main_parrot` | 400-432 | console-script fast path that imports three SDD script mains by argv match; two branches are unguarded | F012, F046 |
| 7 | `packages/ai-parrot/src/parrot/cli/__init__.py` | `cli._lazy_commands` | 170-219 | static dict of lazy subcommands; "sdd": "parrot.sdd.cli" is one row; missing targets already show as unavailable | F013, F006 |
| 8 | `packages/ai-parrot/src/parrot/self_/doctor.py` | `_check_sdd_assets and sibling checks` | 296-665 | ten lazy SDD imports across eight helpers, all with fallbacks | F014 |
| 9 | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | `ensure_feature_worktree and helpers` | 642-1369 | eight unguarded SDD call sites (two python -m subprocesses, two private names) plus the sandbox module through a shim | F015 |
| 10 | `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py` | `load_subagent_definition` | 112-125 | reads agent prompts from files("parrot.sdd")/_assets with no fallback | F016 |
| 11 | `packages/ai-parrot/src/parrot/flows/dev_flow/_subagent_defs.py` | `load_subagent_definition` | 64-87 | reads sdd-ideation prompt from parrot.sdd package data | F017 |
| 12 | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | `_procedure_briefing_for` | 7120-7153 | five lazy SDD imports inside a catch-all; briefing silently dropped without SDD | F018 |
| 13 | `packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py` | `compatibility shim` | 1-33 | re-exports the SDD module and loads it by relative file path in __main__ and python -S modes | F020, F047, F007 |
| 14 | `packages/ai-parrot/src/parrot/flows/dev_loop/native_claude_sandbox.py` | `compatibility shim` | 1-33 | same shim shape; core dispatchers import it at module level | F020, F007 |
| 15 | `packages/ai-parrot/src/parrot/sdd/config.py` | `SddConfig` | n/a | settings model and worktree-root resolvers that core needs; imports TechwikiConfig at module level and remove_worktree lazily | F001, F045 |
| 16 | `packages/ai-parrot/src/parrot/sdd/jira_auto.py` | `dispatch` | 20-730 | imports core ledger.jira_export; core ledger imports it back | F021 |
| 17 | `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | `control-file list` | 341-372 | derives core file paths from its own location and from a literal monorepo path | F007, F047 |
| 18 | `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` | `_KERNEL_PARENT` | 22-28 | loads the core test_scope kernel by sys.path from parents[2]/flows/dev_loop | F047, F011 |
| 19 | `packages/ai-parrot/src/parrot/sdd/installer.py` | `_assets_root, load_manifest` | 211-228 | locates assets by files("parrot.sdd") and stamps receipts with the ai-parrot version | F042 |
| 20 | `packages/ai-parrot/src/parrot/sdd/cli.py` | `sdd group` | 11-73 | click group that parrot.cli looks up; imports parrot.launcher and the installer eagerly | F022 |
| 21 | `packages/ai-parrot/pyproject.toml` | `parrot.sdd package-data` | 1035-1057 | the 18 asset patterns that must move to the new distribution | F006 |
| 22 | `packages/ai-parrot/MANIFEST.in` | `sdist asset graft` | 3 | sdist graft of the SDD asset tree | F004 |
| 23 | `pyproject.toml` | `[tool.uv.sources]` | 241-254 | workspace members are globbed, but root dependencies and uv sources are hand lists | F023 |
| 24 | `scripts/release.py` | `PACKAGES` | 158-228 | hand-kept release table; each package carries its own version file | F026 |
| 25 | `.github/workflows/release.yml` | `smoke-sdd-foreign` | 83-114 | installs only the core wheel and runs parrot sdd --help plus a test under packages/ai-parrot/tests/sdd | F027, F008 |
| 26 | `.github/workflows/ci.yml` | `sdd-assets-wheel / sdd-installer-tests` | 160-326 | asset audit path, core-wheel asset check and installer tests pinned to the current location | F008, F004 |
| 27 | `scripts/sdd/check_asset_sync.py` | `ASSETS_DIR` | 27-31 | hard-codes packages/ai-parrot/src/parrot/sdd/_assets and the wheel prefix | F031, F004 |
| 28 | `ruff.toml` | `banned-api` | 123-136 | TID251 table; repo-wide, top-level names only so far, per-file path exemptions | F029 |
| 29 | `packages/ai-parrot/src/parrot/clients/factory.py` | `_discover` | 133-150 | existing entry-point discovery pattern in core | F030, F006 |
| 30 | `packages/ai-parrot/tests/sdd/conftest.py` | `_isolate_user_level_configs` | 22-53 | shared fixture of the 59 SDD test files; patches installer privates and a core module | F034, F003 |
| 31 | `sdd/specs/parrot-installer.spec.md` | `Non-Goals` | 148-153 | FEAT-633 text that forbids an SDD satellite; to be superseded | F033 |
| 32 | `packages/ai-parrot-embeddings/pyproject.toml` | `packaging tables` | 28-115 | PEP 420 satellite precedent: namespaces = true, version.py inside the owned subpackage | F025, F044 |

### 2.2 Constraints Discovered

- Core cannot be imported without SDD today: six unconditional module-level imports in conf.py, ledger/integration.py, ledger/sdd_meta.py and procedure/index.py.
  *Implication*: the settings move and the ledger untangling come first; nothing else can be verified with SDD absent until they land.
  *Evidence*: F001

- Core ledger and SDD jira_auto import each other, and core uses five private jira_auto names.
  *Implication*: a re-export is not enough; the module needs one owner, and the cycle is four days old so its design is still fresh.
  *Evidence*: F021, F001, F039

- Three sites find the other side by relative file path and assume one on-disk parrot/ directory.
  *Implication*: they work from wheels but break in the workspace's editable install after the move; each needs a location lookup that does not depend on directory adjacency, including in python -S mode.
  *Evidence*: F047, F020, F007, F011

- Core dispatchers and sdd_coder/background.py import the two dev_loop shims at module level, and the shims import parrot.sdd.scripts.
  *Implication*: the dev-loop cannot import without SDD unless the sandbox runtime modules live in core or the dispatchers stop importing them eagerly.
  *Evidence*: F007, F015, F020

- Hook lines installed in foreign repositories carry only the import name parrot.sdd (prose) and the parrot sdd console command (395 occurrences); none names a distribution.
  *Implication*: keeping the import name and the command keeps every deployed repository working; no asset rewrite is needed.
  *Evidence*: F005, F010

- Entry-point discovery measured 80-104 ms per process in the shared virtualenv against 0.04 s for the whole hook import.
  *Implication*: the three hook fast paths should not use entry-point discovery; the subcommand table and doctor can.
  *Evidence*: F046, F012

- Release, CI and the asset checker name the core wheel and the current source path in literal strings, and a docs test asserts some of them.
  *Implication*: each is a deliberate edit: a new build job, a deploy needs entry, a retargeted smoke job that installs two wheels, updated constants and updated test expectations.
  *Evidence*: F027, F008, F031, F004, F026

- The installer stamps receipts with the ai-parrot version and the user docs say the SDD flow ships with the base runtime.
  *Implication*: receipts and staleness checks must switch to the parrot-sdd version, and the managed runtime must decide whether it installs parrot-sdd.
  *Evidence*: F042

- parrot/sdd changed in 263 commits in 45 days, and FEAT-1031 has 8 pending tasks that name files in the tree.
  *Implication*: the move has to be one rename-only commit in a short window, as FEAT-201 did, with open work landed or rebased first.
  *Evidence*: F035, F040, F036

- FEAT-633 lists an SDD satellite as a Non-Goal and as a Does-NOT-Exist entry.
  *Implication*: the new spec must supersede both lines explicitly, or contract checks on later tasks will read them as binding.
  *Evidence*: F033

- Every third-party import SDD uses is also used by core, except griffe, which is already an optional extra.
  *Implication*: the new pyproject needs ai-parrot plus the techwiki extra; core's dependency list does not shrink.
  *Evidence*: F011

### 2.3 Recent History (Relevant)

| What | When | Detail | Evidence |
|------|------|--------|----------|
| Churn in `parrot/sdd` | 2026-11-12 → 2026-12-26 | 263 commits (43 merges), +12,973 / −1,952 lines, 24 files added; 84 commits in the week of Dec 15–21 | F035 |
| Core seam files | last 30 days | 23 non-merge commits: `feature_launcher.py` 11, `doctor.py` 6, ledger `integration.py` 5, `launcher.py` 1 | F036 |
| Core → SDD references | 2026-11-02 → 2026-12-23 | all date from the last eight weeks; the `jira_auto` imports entered on 2026-12-23 (FEAT-1081, PR #2483) | F039 |
| Open work on the same files | now | FEAT-1031 `ledger-issue-closure-reliability`: 10 pending tasks, 8 name files under `parrot/sdd`, `tests/sdd` or `feature_launcher.py` | F040 |
| Unmerged remote branches | as of last fetch | only `origin/fix/feat-633-portable-gates` (last commit 2026-10-30) touches the paths; it looks like the pre-squash source of FEAT-633 | F040 |
| Satellite split precedent | 2026-05-28 | FEAT-201 done in one day as 9 tasks: scaffold, rename-only move commits, packaging, wheel and namespace tests, docs | F037, F044 |
| Release workflows | last 60 days | two commits, none since 2026-11-02; `smoke-sdd-foreign` came in with FEAT-633 | F041 |

---

## 3. Probable Scope

### What's New

- **packages/parrot-sdd/ distribution (dist parrot-sdd, src/parrot/sdd/, no src/parrot/__init__.py, own version.py, package-data for _assets and techwiki templates, dependency ai-parrot>=X).** *If not built*: the owner's request itself: SDD cannot get its own release or leave the monorepo. *Evidence*: F025, F044, F006, F024
- **Neutral core settings module that owns the sdd/config.json model, find_repo_root and the worktree-root resolvers; parrot.sdd.config re-exports it.** *If not built*: parrot.conf and the wiki ledger keep importing parrot.sdd at module level, so core does not import without the package. *Evidence*: F001, F019
- **Core-owned protocols, one per area (agent prompts, worktrees, coder preflight and push protection, procedures), that SDD registers through entry points; one error type with an install hint when absent.** *If not built*: feature_launcher, the two _subagent_defs loaders, the engine briefing and procedure operations keep naming parrot.sdd. *Evidence*: F015, F016, F017, F018, F030
- **Entry-point group for parrot subcommands and one for doctor checks.** *If not built*: cli/__init__.py and doctor.py keep their SDD rows and ten lazy imports, breaking the no-reference rule. *Evidence*: F013, F014, F006
- **Location lookup that replaces the three relative-path derivations (shims, select_tests kernel, sandbox control-file list).** *If not built*: the worker sandbox, the test selector and python -S launches break in this repository's editable install the moment the directory moves. *Evidence*: F047, F020, F007
- **Boundary guard: lint rule against parrot.sdd in core, a literal-string test, and a test that imports core entry modules with parrot.sdd blocked.** *If not built*: the boundary reopens; core gained new SDD imports as recently as 2026-12-23. *Evidence*: F029, F039
- **Release and CI registration for parrot-sdd: Package row, build job, deploy needs entry, smoke job that installs the core and SDD wheels, asset-wheel check against the SDD wheel.** *If not built*: no PyPI release of parrot-sdd, and the existing smoke job fails because parrot sdd is no longer in the core wheel. *Evidence*: F026, F027, F008, F028
- **Declared SDD -> core contract: the list of core modules SDD may import (60 today) with a test that fails on a new one.** *If not built*: the owner's fourth closing condition is unmet and the later repository move has no stable surface to pin. *Evidence*: F002, F045

### What Changes

- **`packages/ai-parrot/src/parrot/conf.py, knowledge/wiki/ledger/{integration,sdd_meta,service,jira_export}.py, knowledge/wiki/cli.py`** — import settings from the core module; jira_auto coupling resolved per U1. *Evidence*: F001, F019, F021
- **`packages/ai-parrot/src/parrot/launcher.py`** — hook fast path stops naming parrot.sdd per U3; all three branches behave defined when SDD is absent. *Evidence*: F012, F046
- **`packages/ai-parrot/src/parrot/cli/__init__.py, self_/doctor.py`** — sdd row and SDD checks come from entry points. *Evidence*: F013, F014
- **`packages/ai-parrot/src/parrot/flows/dev_loop/{feature_launcher,_subagent_defs}.py, flows/dev_flow/_subagent_defs.py, flows/dev_loop/sdd_coder/engine.py, knowledge/wiki/procedure/{index,operations}.py, knowledge/lint/packs/procedure.py`** — call the per-area protocols; private-name uses become protocol methods. *Evidence*: F015, F016, F017, F018, F001
- **`packages/ai-parrot/src/parrot/flows/dev_loop/{worktree_environment,native_claude_sandbox}.py and their module-level importers`** — per U5: become the real modules in core, or go behind a protocol. *Evidence*: F020, F007
- **`packages/ai-parrot/pyproject.toml, packages/ai-parrot/MANIFEST.in, pyproject.toml, ruff.toml`** — package-data and graft leave core; new sdd extra; uv source row; src entry; ban entry. *Evidence*: F006, F004, F023, F029
- **`scripts/release.py, .github/workflows/{release,ci}.yml, scripts/sdd/check_asset_sync.py, packages/ai-parrot/tests/docs/test_release_matrix.py`** — register the distribution and retarget literal paths and wheel globs. *Evidence*: F026, F027, F008, F031
- **`packages/ai-parrot/src/parrot/sdd/installer.py, sdd/stale.py`** — receipt version and source-checkout marker follow the new distribution. *Evidence*: F042, F004
- **`93 test files that name parrot.sdd (59 under packages/ai-parrot/tests/sdd, 23 elsewhere under packages/ai-parrot/tests, 11 at the repository root)`** — move to packages/parrot-sdd/tests; core keeps tests against fakes. *Evidence*: F003, F034
- **`sdd/specs/parrot-installer.spec.md`** — Non-Goal and Does-NOT-Exist lines marked superseded by FEAT-1090. *Evidence*: F033

### What's Untouched (Non-Goals)

- wikitoolkit (parrot.knowledge.wiki) stays in core
- flows/dev_loop/sdd_coder stays in core
- the import name parrot.sdd and every parrot sdd command spelling
- packaged asset content deployed to foreign repositories
- flows/dev_loop/protected_paths.py
- Deferred: Moving SDD to its own repository with its own CI — the package has shipped one release from the monorepo and the contract test has been stable
- Deferred: Moving flows/dev_loop/sdd_coder out of core — the owner reverses the decision to keep it in core
- Deferred: Migrating formdesigner, manuals, jiratoolkit and e2e rows to the new subcommand entry-point group — one of those packages needs to leave the monorepo too
- Deferred: Narrowing the SDD -> core contract below today's 60 modules — the repository move makes each cross-repo import a versioning cost

### Patterns to Follow

- FEAT-201 order: scaffold the empty distribution, then one rename-only move commit, then packaging, wheel-layout tests, namespace-resolution tests, docs  *Evidence*: F037, F044
- Wheel-layout test that forbids parrot/__init__.py in the satellite wheel and checks shipped package data  *Evidence*: F044
- Lazy, idempotent entry-point discovery that stores the loader, as parrot.clients does  *Evidence*: F030
- version.py inside the owned subpackage, registered in scripts/release.py  *Evidence*: F025, F026

### Integration Risks

- **Editable-install breakage of path-based lookups, invisible to wheel-based CI smoke jobs**: replace the three derivations before the move and add a test that runs them from the workspace layout.  *Evidence*: F047, F020
- **Conflicts with open work in a tree that changes daily**: land or rebase FEAT-1031 first; do the move as one rename-only commit; announce a short freeze.  *Evidence*: F035, F040
- **Hook latency or a hook that fails open**: no entry-point discovery on the fast path; guard and dangerous-actions hooks fail closed with a clear message when SDD is absent.  *Evidence*: F046, F012
- **launcher.py and the hook modules are sandbox control files**: those tasks run on the host, and the control-file list is updated in the same change as the move.  *Evidence*: F007, F043
- **One feature carries boundary, move, release and contract**: one spec with ordered milestones (settings and ledger, seams, guard, move, release, contract), each closing with core importable.  *Evidence*: F001, F037

### Suggested milestone order

Each milestone ends with core importable and the full SDD flow working.

1. **Settings and ledger.** Core settings module; `jira_auto` ownership (U1); the six module-level imports go.
2. **Seams.** Per-area protocols, subcommand and doctor entry points, hook fast path (U3), sandbox modules (U5), path lookups.
3. **Guard.** Lint rule, literal-string test, import-without-SDD test, with an empty allowlist.
4. **Move.** Scaffold `packages/parrot-sdd`, then one rename-only commit for code, assets and tests (U4), packaging and wheel-layout tests.
5. **Release and CI.** Release table, build job, smoke with two wheels, asset checks, receipts, runtime (U2), docs, FEAT-633 amendment.
6. **Contract.** The declared list of core modules SDD imports, with its test.

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | 63 lines in 19 core files name parrot.sdd: 41 import statements (6 unconditional module-level), 6 string references, 3 TOML-key hits and 13 comments. | F001 | high | AST pass cross-checked against ripgrep; matches the parent session's own count. |
| C2 | import parrot.conf fails without parrot.sdd. | F001 | high | Unguarded module-level import read directly; not executed with SDD removed. |
| C3 | Keeping the import name and the parrot sdd command keeps deployed foreign repositories working. | F005, F010 | high | Zero -m invocations and no distribution name in packaged assets. |
| C4 | The three path-based lookups break in an editable workspace install after the move. | F047, F020, F007 | medium | Follows from the code as read; not reproduced by actually moving the directory. |
| C5 | The dev-loop cannot be imported without SDD unless the two sandbox modules are owned by core or imported lazily. | F007, F015, F020 | medium | Module-level imports of the shims were found by grep; the full import graph of the dispatchers was not traced. |
| C6 | Entry-point discovery is too slow for the hook fast path. | F046 | medium | Measured on one machine with 963 distributions; a small virtualenv would pay less. |
| C7 | jira_auto can be given a single owner without a protocol because the names core uses are stdlib-only helpers. | F021 | medium | Three of the five privates were read; dispatch and the intent helpers were located but not read in full. |
| C8 | SDD imports 60 distinct core modules, 34 of them at module level. | F002, F045 | high | AST pass; the graph gives a lower bound of 33 that is consistent. |
| C9 | 93 test files name parrot.sdd; 34 are outside packages/ai-parrot/tests/sdd. | F003 | high | Files-only search with full lists; which of them can be rewritten against fakes was not assessed. |
| C10 | Registering a distribution for release takes a Package row, a build job and a deploy needs entry, and versions are already independent per package. | F026, F027 | high | Read directly. |
| C11 | The core dependency list does not shrink when SDD leaves. | F011 | medium | Import roots compared by AST; transitive needs not checked. |
| C12 | FEAT-1031 is the only open feature with tasks on these files, and no unmerged remote branch newer than 2026-10-30 touches them. | F040 | medium | Textual match on task files and remote refs as of the last fetch; local worktrees and unpushed commits were not inspected. |
| C13 | Moving whole subpackages with package data and a console entry has a precedent in this repository. | F044, F037 | medium | From wiki migration notes and commit shapes; the FEAT-203 files were not read. |
| C14 | The root-level scripts/sdd files are shims over parrot.sdd.scripts. | F045, F047, F009 | low | One file read and 26 graph edges; the other 18 entries were not classified. |

Distribution: **6** high, **7** medium, **1** low.

Not verified by running anything: no directory was moved, core was not imported with `parrot.sdd`
blocked, and the entry-point timing was taken on one machine. Finding citations were checked only for
"path exists and the line range is inside the file" (one wrong path, noted in F043); the
`sdd-contract-probe` pass was not run.

---

## 5. Open Questions

### Resolved (before research)

- [x] **Scope relative to `sdd-core-boundary`** — *Resolved*: one feature, boundary + package.
- [x] **Distribution and directory name** — *Resolved*: `packages/parrot-sdd`, dist `parrot-sdd`, import `parrot.sdd`.
- [x] **Closing conditions** — *Resolved*: core works without the package; tests and assets moved; own PyPI release; SDD → core contract declared.
- [x] **Home of the `sdd/config.json` settings** — *Resolved*: a new neutral module in core.
- [x] **Provider shape** — *Resolved*: one protocol per area.
- [x] **Tests outside `tests/sdd` that name `parrot.sdd`** — *Resolved*: they move to the package.
- [x] **Versioning** — *Resolved*: own version from the start, `ai-parrot>=X` pin.

### Unresolved (asked on 2026-12-27, not answered; needed before `/sdd-spec`)

- [ ] **U1 — Who owns jira_auto after the split: core (next to ledger/jira_export, which it already imports) or parrot-sdd behind a protocol?** — *Owner*: Jesus Lara
  *Blocks claims*: C7
  *Plausible answers*: a) core: move it under knowledge/wiki/ledger; SDD keeps a re-export · b) parrot-sdd: core ledger calls it through a Jira-sync protocol

- [ ] **U2 — Does the managed runtime (parrot install / parrot self update, today ai-parrot plus ai-parrot-tools) install parrot-sdd by default?** — *Owner*: Jesus Lara
  *Blocks claims*: C3
  *Plausible answers*: a) yes: parrot-sdd joins the base runtime, so parrot sdd works out of the box · b) no: opt-in through ai-parrot[sdd] or a component · c) yes in this repository's workspace, opt-in elsewhere

- [ ] **U3 — The hook fast path cannot use entry points without a measurable slowdown. Accept a static table of three dotted paths in core launcher.py as the single named exception to the no-reference rule?** — *Owner*: Jesus Lara
  *Blocks claims*: C6
  *Plausible answers*: a) yes: static table with a named exemption in the guard test · b) no: move the three hook entry modules into core · c) no: entry points anyway, accept the cost

- [ ] **U4 — Do the repository-root trees that belong to the flow (scripts/sdd, tests/sdd, tests/sdd_scripts and the .claude/.agent/.agents sources the packaged assets are copied from) move into packages/parrot-sdd in this feature?** — *Owner*: Jesus Lara
  *Blocks claims*: C14, C9
  *Plausible answers*: a) all of them now, so the package is self-contained · b) tests and scripts now; asset sources stay at the root until the repository move · c) nothing at the root moves in this feature

- [ ] **U5 — Where do the sandbox runtime modules worktree_environment and native_claude_sandbox live, given that core dispatchers import them at module level?** — *Owner*: Jesus Lara
  *Blocks claims*: C5, C4
  *Plausible answers*: a) core flows/dev_loop: the shims become the real modules and SDD imports them from core · b) parrot-sdd: core dispatchers reach them lazily through a sandbox protocol

Smaller points the spec can settle without the owner: the name of the core settings module;
`TechwikiConfig` (pydantic-only) moving to core with the settings model; whether the two dev_loop shims
are deleted once U5 is answered.

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1090`**, after U1–U5 are answered — *Rationale*: The architectural options were already weighed in sdd-core-boundary and the owner has fixed the main decisions; what remains are five ownership questions, after which the scope is concrete enough to specify in ordered milestones.

### Alternatives

- **`/sdd-brainstorm sdd-package`** — if the answers to U1, U3 or U5 open a design fork worth comparing options for.
- **Two specs instead of one** — boundary first (milestones 1–3), package second (4–6). The owner chose one
  feature; the milestone order above keeps that choice while letting milestone 3 be a safe stopping point.
- **Manual review** — of F047 and F046, the two findings the earlier brainstorm did not have.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1090/state.json` |
| Source (raw) | `sdd/state/FEAT-1090/source.md` |
| Input brainstorm (copy) | `sdd/state/FEAT-1090/inputs/sdd-core-boundary.brainstorm.md` |
| Research plan | `sdd/state/FEAT-1090/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1090/findings/F001-*.md` … `F047-*.md` |
| Lane originals | `sdd/state/FEAT-1090/findings/.audit/` (59 files) |
| Synthesis (JSON) | `sdd/state/FEAT-1090/synthesis.json` |

**Budget consumed** (profile `loose`):
- Files read: 60 / 100
- Grep calls: 41 / 60
- Git calls: 20 / 20
- Wall time: 501 s / 900 s
- Truncated: **no**

Research ran as four parallel agents (codebase split in two, git, wiki): 59 lane findings merged into 45,
plus two findings by the parent session (F046 timing, F047 path coupling).

**Mode determination**: `auto` → `enrichment` (additive request: extract, move, create).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Base commit | `dev` `4ad7dfff76` |
| Operator | Jesus Lara, with Claude |
