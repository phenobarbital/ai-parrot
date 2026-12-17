---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling]
tags: [sdd-install, portable, foreign-repo, coder-gate, gitignore, sdd-assets]
docs:
  policy: required
  pages: [wiki/operations/install/global-runtime.md]
  api_modules: [parrot.mcp.portability]
---

# Feature Specification: SDD installs that work in repositories other than ai-parrot

**Feature ID**: FEAT-1043
**Date**: 2026-12-17
**Author**: Arturo Martinez (via /sdd-fix, actor agent:sdd-fix:a322509d)
**Status**: approved
**Target version**: next ai-parrot release after 3.0.1

---

## 1. Motivation & Business Requirements

> Source: ledger fix group `fixgroup:e5fe894693f7` (SDD lane). It was claimed whole by
> `/sdd-fix`, and two of its seven issues were closed during the run because `dev` had
> already fixed them:
> - `issue:ba62531877e3`, fixed by `bb28695d1a`;
> - `issue:e7e18355e74a`, fixed by `56864e2619`.
>
> Every task carries the `**Discovered-from**` line of the issue it resolves:
> - `issue:3d50af5f92cb` (major);
> - `issue:469d5269653a`;
> - `issue:51c03cd6aa6e`;
> - `issue:5a4ab52d2495`;
> - `issue:6e86e6f15c4a`.

### Problem Statement

Five independent defects make the SDD install fragile outside the ai-parrot monorepo:

1. **Baked paths by default** (`issue:3d50af5f92cb`). In a repo-only install there is no
   managed launcher, so `resolve_portable_mode()` and `guard_hook_command()` default to the
   baked form. Without `--portable`, `parrot sdd|claude|codex install` write the installer's
   absolute `<venv>/bin/parrot` into committed files:
   - `.claude/agents/sdd-worker.md` and `sdd-coder.md`, whose guard hook ends `|| exit 2`;
   - `.codex/rules/parrot-wiki.rules`.

   Those paths do not exist on any other machine, so after the commit every tool call of
   another developer's worker is blocked. The fallback note then recommends the global
   installer, the opposite of a repo-only setup.
2. **The coder gate fails open** (`issue:469d5269653a`). The hook line
   `parrot sdd hooks coder-gate --hook || true` swallows a missing binary, a broken venv or a
   bad `PYTHONPATH`, so the tool is allowed even when the launcher verified the engine
   reachable (`PARROT_SDD_CODER_PREFLIGHT=reachable`).
3. **Staging dirs are not ignored** (`issue:51c03cd6aa6e`). The assets say
   `sdd/state/.brief/`, `.intake/` and `.design_research/` are git-ignored. Only ai-parrot's own
   `.gitignore` ignores them; the installer's managed block does not, so a downstream primary
   checkout keeps them untracked. `sdd/state/.contributions/` (expert staging, `/sdd-spec`
   §3c) has the same problem.
4. **`python3` on PATH** (`issue:5a4ab52d2495`). Executed snippets in `/sdd-done` (the
   hook-context writer), `/sdd-start` (the `task.started` ledger event) and `/sdd-fix` (the
   actor token) call `python3`. The managed runtime only puts `parrot`, `wikitoolkit`,
   `bookstore` and `uv` on PATH, so a minimal or Node-only host fails.
5. **A command that does not exist** (`issue:6e86e6f15c4a`). The three `/sdd-brief` copies say
   "Fetch with `jiratoolkit`". There is no such executable, and the `nonexistent-cli` audit
   kind that would catch it is not in CI's `--fail-on`.

### Goals
- G1. With no explicit choice, no previous form and no launcher, an install whose interpreter
  lives inside the repository (its own `.venv`) writes the bare, portable form. The baked-form
  note points to `--portable` with the venv active.
- G2. The coder-gate hook fails closed when its command fails while
  `PARROT_SDD_CODER_PREFLIGHT=reachable`, and stays open otherwise.
- G3. The managed `.gitignore` block ignores the four SDD staging dirs.
- G4. No executed snippet in the shipped `/sdd-done`, `/sdd-start` or `/sdd-fix` needs
  `python3`. They call `parrot` subcommands or POSIX tools.
- G5. `/sdd-brief` names a Jira fetch that exists, and CI fails on any `nonexistent-cli`
  finding in the packaged assets.

### Non-Goals (explicitly out of scope)
- Migrating an install that is already baked: the sticky form still wins. `--portable`
  migrates it (`test_explicit_portable_migrates_a_baked_install`).
- `python3` mentions that already offer an alternative: `sdd-worker` (`cat
  /proc/sys/kernel/random/uuid`) and `sdd/templates/task.md` (`sha256sum` first).
- `issue:0c9abe206d31` (`/sdd-start`'s `task.started` imports parrot from the repo's `python3`)
  belongs to another fix group. M4 removes that snippet, so the issue should then be closed
  with evidence by its own lane, not here.
- Deferred: listing the tracked files that a baked install changed (`issue:3d50af5f92cb`
  "Expected", second bullet). With G1, the baked form only happens on an explicit
  `--no-portable` or outside the repository's venv, and listing the files needs per-emitter
  write tracking. M1 files a follow-up ledger issue for it.
- Deferred: the two side notes in `issue:469d5269653a` (the launcher's broad `except` turns a
  preflight bug into "unreachable"; an empty or unsafe `session_id` makes the gate deny
  everything). M2 files one follow-up ledger issue for each.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:023c493b3eb49dd91ba282d8ff9b4cb2d9bdb2f694e907daf32a1a740cfb8eac evaluation_digest=sha256:cb34cfd35b4b65c9cb3c0fd85744f3b5e1cb62058f9690f2f0b69c8bb97e91f3 rules_version=1 status=pass -->

No eligible decisions govern subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools

## 2. Architectural Design

### Overview

**M1 — project-venv rung.**
- `parrot.mcp.portability` gains `project_venv_active(root)`. It is true when
  `Path(sys.prefix).resolve()` lies inside `root.resolve()`, and it never raises (an `OSError`
  returns `False`).
- `resolve_portable_mode(explicit, *, current, root=None)` resolves in this order: explicit →
  sticky → launcher → **project-venv** (`root` given and active, reason `"project-venv"`, no
  note) → baked-fallback. `PortableReason` gains `"project-venv"`.
- The new rung comes after `launcher`, so existing truth tables keep their reasons.
- `BAKED_NOTE_TEMPLATE` becomes: `note: host config baked to absolute paths ({prefix}); to
  commit a machine-independent config, re-run with --portable (with this repository's venv
  active, or with the global launcher on PATH)`.
- `guard_hook_command`, `dangerous_hook_command` and `agy_hook_command` gain a keyword
  `root: Path | None = None`. With `portable=None` they return the bare form when the launcher
  is on PATH or `project_venv_active(root)`.
- Every caller with a repository root passes it:
  - `installer.py`: `_install_dangerous_guard` (:436), `_install_agy_permission_hook` (:884),
    `install_sdd_integration` (:1875) and `sdd_status` (:2342);
  - the six `resolve_portable_mode` calls in the codex, google and claude installers
    (`root=root`).

**M2 — coder gate fails closed only when the engine was verified reachable.**
- `CODER_GATE_HOOK_LINE` becomes
  `parrot sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2`,
  and `_CODER_GATE_SUFFIX` changes the same way.
- The gate itself always exits 0 and denies through JSON (`coder_fallback_gate.py:245`), so a
  non-zero exit can only be a failure to run. That failure blocks the tool (exit 2) when the
  preflight said `reachable`, and is allowed otherwise. That keeps brief decision 6 for hosts
  whose engine was not verified.
- `CODER_MARK_HOOK_LINE` stays `|| true`: PostToolUse recording must never block.
- The asset source `.claude/agents/sdd-worker.md:36` carries the new line in YAML single
  quotes (it contains no single quote), and `_assets/` is regenerated with
  `scripts/sdd/check_asset_sync.py --write`.

**M3 — staging dirs in the managed block.** `GITIGNORE_BLOCK` gains, after `/outputs/`, a
comment line and `sdd/state/.brief/`, `sdd/state/.intake/`, `sdd/state/.design_research/`,
`sdd/state/.contributions/`.

**M4 — `parrot` subcommands instead of inline `python3`.**
- New script `parrot/sdd/scripts/hook_context.py` (`parrot sdd closeout context <out.json>`):
  - reads the same environment variables as today's heredoc and writes the same JSON keys;
  - a missing required variable (`FEAT_ID`, `SPEC_PATH`, `BRANCH`, `BASE_BRANCH`,
    `WORKTREE_PATH`) prints `ERROR:` and exits 2.
- New script `parrot/sdd/scripts/task_started.py`
  (`parrot sdd task started <TASK-ID> <feature-slug>`):
  - is today's heredoc as a module: a best-effort `task.started` event in the shared ledger;
  - always exits 0, printing `⚠️ task.started ledger emission skipped: …` on failure.
- Both get a row in `parrot.sdd.cli.VERBS` (`closeout.context` and `task.started`) and a
  `Scenario` in `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`, which requires
  one for every documented helper.
- The asset sources are rewritten:
  - `/sdd-done` (claude, agent): the heredoc becomes
    `parrot sdd closeout context "$HOOKS_DIR/context.json"`, with the same environment
    prefix;
  - `/sdd-start` (claude, agent): `parrot sdd task started "<TASK-NNN>" "<feature-slug>" || true`;
  - `/sdd-fix` (claude, agent, codex skill): the actor token is
    `od -An -N4 -tx1 /dev/urandom | tr -d ' \n'`.
- `_assets/` is regenerated.

**M5 — Jira fetch and the audit gate.**
- The three `/sdd-brief` copies replace "Fetch with `jiratoolkit`" with the `/sdd-fromjira`
  method: the `jira_get_issue` MCP tool when present, else the Jira REST call with
  `JIRA_INSTANCE`/`JIRA_USERNAME`/`JIRA_API_TOKEN`.
- `.github/workflows/ci.yml:179` adds `nonexistent-cli` to `--fail-on`.
- `_assets/` is regenerated.

**M6 — docs.** `wiki/operations/install/global-runtime.md` § "Committable host config:
`--portable`" documents the project-venv default and the new note.

### Component Diagram
```
host installers (codex/google/claude) ─┐
installer.py hook commands ────────────┴─→ resolve_portable_mode / guard_hook_command (root) ─→ project_venv_active(root)
.claude/agents/sdd-worker.md ─→ CODER_GATE_HOOK_LINE (fail closed iff PARROT_SDD_CODER_PREFLIGHT=reachable)
install_sdd_integration ─→ GITIGNORE_BLOCK (+ 4 staging dirs)
/sdd-done → parrot sdd closeout context   /sdd-start → parrot sdd task started   /sdd-fix → od … /dev/urandom
/sdd-brief → jira_get_issue | Jira REST   CI audit → --fail-on …,nonexistent-cli
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.mcp.portability.resolve_portable_mode` | modifies | New keyword `root`, new rung. |
| `parrot.launcher.managed_launcher_on_path` | uses | Unchanged; the launcher rung stays first. |
| `parrot.sdd.installer.guard_hook_command` / `dangerous_hook_command` / `agy_hook_command` | modifies | New keyword `root`. |
| `parrot.sdd.installer.GITIGNORE_BLOCK` | modifies | Four staging paths. |
| `parrot.sdd.cli.VERBS` | modifies | Two rows. |
| `parrot.knowledge.wiki.ledger` (`LedgerEvent`, `LedgerLog`, `find_shared_root`) | uses | Moved from the `/sdd-start` heredoc into `task_started.py`. |
| `scripts/sdd/check_asset_sync.py` | uses | `--write` after editing asset sources; `--check` in validation. |

### Data Models

None new. The hook-context JSON keeps its keys: `feat_id`, `spec_path`, `branch`,
`base_branch`, `worktree`, `pr_url`, `merge_sha`, `test_report_md`, `e2e_gate`,
`abort_reason`, `dry_run`.

### New Public Interfaces

- `parrot.mcp.portability.project_venv_active(root: Path | None) -> bool`.
- A `root` keyword on `resolve_portable_mode` and on the three hook-command functions.
- The CLI verbs `parrot sdd closeout context` and `parrot sdd task started`.

### Worktree Strategy
- Isolation: one feature worktree; each task gets a sub-worktree.
- Module dependency graph:
  - M2 depends on M1 and M3 depends on M2, because all three modify
    `packages/ai-parrot/src/parrot/sdd/installer.py`. M2 also modifies
    `test_installer_coder_gate.py`, which M1 edits.
  - M4 and M5 share no file with each other or with M1–M3.
  - M6 depends on M1, the behaviour it documents.
- Shared files: `installer.py` (M1, M2, M3); `test_installer_coder_gate.py` (M1, M2).
- Exclusive resources: none. Each asset-editing task regenerates only its own `_assets/`
  copies; `manifest.json` does not change because no asset is added.
- Cross-feature dependencies: none.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: project-venv rung | R7 | `resolve_portable_mode` — verified: `packages/ai-parrot/src/parrot/mcp/portability.py:29`; `managed_launcher_on_path` — verified: `packages/ai-parrot/src/parrot/launcher.py:113`; `guard_hook_command` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:352`. realpath-containment pattern of `launcher.is_managed` — verified: `packages/ai-parrot/src/parrot/launcher.py:32`. Nothing tests whether `sys.prefix` lies inside a given repository: `doctor.project_runtime` (`self_/doctor.py:217`) detects a repo-only install but checks no repository containment and lives in the heavy doctor module; `launcher.resolve_venv` (`launcher.py:295`) picks the launcher's venv, not this interpreter's. Does NOT Exist `project_venv_active` (query `rg -n "sys.prefix" packages/ai-parrot/src/parrot/mcp/portability.py packages/ai-parrot/src/parrot/launcher.py packages/ai-parrot/src/parrot/self_/doctor.py`) | G1; AC1–AC3 | 1 function, 1 rung, 4 `root` keywords, 10 call-site arguments, note text | ~25 |
| M2: coder gate fails closed | R6 | `CODER_GATE_HOOK_LINE` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:385`; asset line `.claude/agents/sdd-worker.md:36` | G2; AC4 | 2 constants, 1 asset line | ~3 |
| M3: staging dirs ignored | R6 | `GITIGNORE_BLOCK` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:50-60` | G3; AC5 | 2 string lines | ~3 |
| M4: python3-free snippets | R7 | Heredoc bodies at `.claude/commands/sdd-done.md:207` and `.claude/commands/sdd-start.md:131`; `LedgerEvent` (`ledger/events.py:117`), `LedgerLog.append` (`ledger/log.py:28`), `find_shared_root` (`knowledge/wiki/project.py:1602`); CLI dispatch `VERBS` (`sdd/cli.py:327`, `:382`). No `parrot` verb writes the hook context or the task.started event: Does NOT Exist `parrot sdd closeout context`, `parrot sdd task started` (query `parrot sdd closeout --help; parrot sdd task --help`) | G4; AC6, AC7 | 2 small scripts, 2 CLI rows, 7 snippet edits, 2 test scenarios | ~70 |
| M5: Jira fetch + audit gate | R6 | `/sdd-fromjira` fetch (`.claude/commands/sdd-fromjira.md:38-60`); audit kind `nonexistent-cli` (`packages/ai-parrot/src/parrot/sdd/audit.py:34`, `:148`); CI step `.github/workflows/ci.yml:179` | G5; AC8 | 3 text edits, 1 flag | ~6 |
| M6: install page | R6 | `wiki/operations/install/global-runtime.md:212` | AC9 | a paragraph | ~6 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 2 · deferred 2 · est. new LOC ~113

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Rung order, reason name, function name, note text, call sites — §2 | — |
| M2 | yes | Exact hook line — §2 | — |
| M3 | yes | Exact paths — §2 | — |
| M4 | yes | Verb names, JSON keys, exit codes, snippet replacements — §2 | — |
| M5 | yes | Replacement text source and the CI flag — §2 | — |
| M6 | yes | Section and content — §2 | — |

### Module 1: project-venv rung
- **Path**: `packages/ai-parrot/src/parrot/mcp/portability.py`, `packages/ai-parrot/src/parrot/sdd/installer.py`, the three host installers; tests in `packages/ai-parrot/tests/knowledge/wiki/test_portable_mode_parity.py`, `packages/ai-parrot/tests/sdd/test_installer_coder_gate.py`
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/mcp/portability.py  (modifies :11, :23-26, :29-37)
  PortableReason = Literal["explicit", "sticky", "launcher", "project-venv", "baked-fallback"]

  def project_venv_active(root: Path | None) -> bool:
      """Whether the running interpreter's venv (``sys.prefix``) lives inside ``root`` — a repo-only install.

      ``False`` for ``root=None``; never raises (an OSError while resolving paths returns False).
      """

  def resolve_portable_mode(explicit: bool | None, *, current: bool | None, root: Path | None = None) -> PortableDecision:  # verified: portability.py:29
      """Resolve explicit, sticky, launcher, project-venv and baked-fallback choices in that order."""

  # packages/ai-parrot/src/parrot/sdd/installer.py  (modifies :352, :376, :697 and calls at :378, :436, :699, :884, :1875, :2342)
  def guard_hook_command(*, portable: bool | None, root: Path | None = None) -> tuple[str, Literal["bare", "baked"]]:
      """``bare`` when ``portable`` is true, or unspecified and (the managed launcher is on PATH or
      ``project_venv_active(root)``); otherwise ``baked``. An explicit false always selects baked."""
  def dangerous_hook_command(*, portable: bool | None, root: Path | None = None) -> tuple[str, Literal["bare", "baked"]]:
  def agy_hook_command(*, portable: bool | None, root: Path | None = None) -> tuple[str, Literal["bare", "baked"]]:
  ```

### Module 2: coder gate fails closed
- **Path**: `packages/ai-parrot/src/parrot/sdd/installer.py:385-386`, `.claude/agents/sdd-worker.md:36` (+ regenerated `_assets/claude/agents/sdd-worker.md`); tests in `packages/ai-parrot/tests/sdd/test_installer_coder_gate.py`
- **Interface Skeleton**:
  ```python
  CODER_GATE_HOOK_LINE = 'parrot sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2'
  _CODER_GATE_SUFFIX = ' sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2'
  ```

### Module 3: staging dirs ignored
- **Path**: `packages/ai-parrot/src/parrot/sdd/installer.py:58` (inside `GITIGNORE_BLOCK`); test in `packages/ai-parrot/tests/sdd/test_installer.py`
- **Interface Skeleton**: two string lines appended after `"/outputs/\n"`:
  `"# SDD staging (promoted into sdd/state/<FEAT-ID>/ or pruned)\n"` and
  `"sdd/state/.brief/\nsdd/state/.intake/\nsdd/state/.design_research/\nsdd/state/.contributions/\n"`.

### Module 4: python3-free snippets
- **Path**: new `packages/ai-parrot/src/parrot/sdd/scripts/hook_context.py` and `task_started.py`; `packages/ai-parrot/src/parrot/sdd/cli.py`; `.claude/commands/sdd-done.md`, `.agent/workflows/sdd-done.md`, `.claude/commands/sdd-start.md`, `.agent/workflows/sdd-start.md`, `.claude/commands/sdd-fix.md`, `.agent/workflows/sdd-fix.md`, `.agents/skills/sdd-fix/SKILL.md` (+ regenerated `_assets/`); tests: new `tests/sdd_scripts/test_python_free_snippets.py`, scenarios in `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/hook_context.py  (new)
  def build_context(env: Mapping[str, str]) -> dict[str, Any]:
      """Return the /sdd-done hook context: the keys of §2 Data Models, from the heredoc's env variables.

      Raises:
          KeyError: a required variable (FEAT_ID, SPEC_PATH, BRANCH, BASE_BRANCH, WORKTREE_PATH) is missing.
      """
  def main(argv: Sequence[str] | None = None) -> int:
      """``parrot sdd closeout context <out.json>``: write ``build_context(os.environ)``; 0, or 2 with ``ERROR:`` on a missing variable."""

  # packages/ai-parrot/src/parrot/sdd/scripts/task_started.py  (new)
  def main(argv: Sequence[str] | None = None) -> int:
      """``parrot sdd task started <TASK-ID> <feature-slug>``: best-effort task.started ledger event; always 0."""

  # packages/ai-parrot/src/parrot/sdd/cli.py  (modifies the "task" table :327-335 and the "closeout" table :382-385)
  #   "started": ("task_started", (), "Record a best-effort task.started ledger event."),
  #   "context": ("hook_context", (), "Write the /sdd-done closeout hook context JSON."),
  ```

### Module 5: Jira fetch and audit gate
- **Path**: `.claude/commands/sdd-brief.md:44`, `.agent/workflows/sdd-brief.md:48`, `.agents/skills/sdd-brief/SKILL.md:33` (+ regenerated `_assets/`), `.github/workflows/ci.yml:179`
- **Interface Skeleton**: none (text). The table cell becomes ``Fetch with the `jira_get_issue` MCP tool when available, else the Jira REST call of `/sdd-fromjira` (`JIRA_INSTANCE`, `JIRA_USERNAME`, `JIRA_API_TOKEN`)``; the codex skill line says the same in prose.

### Module 6: install page
- **Path**: `wiki/operations/install/global-runtime.md` § "Committable host config: `--portable`"
- **Interface Skeleton**: none (documentation).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_project_venv_active` | M1 | `sys.prefix` inside `root` → True; outside → False; `root=None` → False. |
| `test_resolve_portable_mode_project_venv_rung` | M1 | explicit/current `None`, launcher off, project venv on → `(True, "project-venv", None)`; launcher on → reason stays `"launcher"`; venv off → baked-fallback with the new note text. |
| `test_guard_hook_command_bare_in_project_venv` | M1 | `portable=None`, launcher off, `root` containing `sys.prefix` → bare; explicit `False` → baked. |
| `test_coder_gate_line_fails_closed_only_when_reachable` | M2 | Run the bare line through `sh -c` with `parrot` replaced by `false`: with `PARROT_SDD_CODER_PREFLIGHT=reachable` the exit code is 2; without it, 0; and when the command succeeds, 0. |
| `test_gitignore_block_ignores_sdd_staging` | M3 | `install_sdd_integration` writes the four `sdd/state/.…/` paths, and `git check-ignore` ignores a file in each. |
| `test_hook_context_matches_heredoc_keys` | M4 | `build_context` returns the 11 keys and types; a missing `FEAT_ID` → `main` returns 2. |
| `test_task_started_is_best_effort` | M4 | Appends one `task.started` event in a tmp shared root; an unwritable root → exit 0 and a ⚠️ line. |
| `test_shipped_snippets_need_no_python3` | M4 | No `python3` in the shipped `sdd-done`, `sdd-start` or `sdd-fix` (all host twins under `_assets/`). |

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot/tests/knowledge/wiki/test_portable_mode_parity.py` | The existing truth table and launcher tests still pass (the new rung comes after the launcher). |
| `tests/sdd_scripts/test_check_asset_sync.py` | Asset sources and `_assets/` stay byte-identical after the edits. |

Baseline red on `dev` at `3da6f24f3a`, before this feature; do not fix it here:
- `test_installer.py::test_rewrite_preserves_asset_names`;
- `test_installer.py::test_shared_skill_headers_name_both_host_contracts[codex|google]`.

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/test_portable_mode_parity.py
- packages/ai-parrot/tests/sdd/test_installer_coder_gate.py
- packages/ai-parrot/tests/sdd/test_installer.py
- tests/sdd_scripts/test_check_asset_sync.py
- tests/sdd_scripts/test_python_free_snippets.py
markers: none


### Test Data / Fixtures
```python
# M1: monkeypatch portability.sys.prefix / installer.sys.prefix to a dir inside tmp_path (root) or outside it.
# M2: subprocess.run(["sh", "-c", line.replace("parrot sdd hooks coder-gate --hook", "false")], env=...).
```

---

## 5. Acceptance Criteria

- [ ] AC1: `resolve_portable_mode(None, current=None, root=R)` returns `(True, "project-venv",
      None)` when the launcher is off and `sys.prefix` is inside `R`. Every existing truth-table
      row is unchanged.
- [ ] AC2: With `portable=None`, the three hook-command functions return the bare form in a
      project venv. Every caller listed in §2 M1 passes `root`.
- [ ] AC3: The baked note recommends `--portable` with the repository's venv active (or the
      launcher), and no longer the global installer alone.
- [ ] AC4: The coder-gate line exits 2 on a command failure only when
      `PARROT_SDD_CODER_PREFLIGHT=reachable`, and 0 otherwise. The coder-mark line is
      unchanged. The `sdd-worker.md` source and `_assets/` copy carry the new line.
- [ ] AC5: The managed `.gitignore` block ignores `sdd/state/.brief/`, `.intake/`,
      `.design_research/` and `.contributions/`.
- [ ] AC6: `parrot sdd closeout context` writes the same JSON keys as today's heredoc, and
      `parrot sdd task started` records the event best-effort with exit 0. Both have a
      `Scenario` in `test_wheel_only_foreign_repo.py`.
- [ ] AC7: The shipped `/sdd-done`, `/sdd-start` and `/sdd-fix` (every host twin) contain no
      `python3`.
- [ ] AC8: The three `/sdd-brief` copies no longer name `jiratoolkit`, and
      `python -m parrot.sdd.audit <assets> --fail-on …,nonexistent-cli` passes. CI's
      `--fail-on` includes `nonexistent-cli`.
- [ ] AC9: `wiki/operations/install/global-runtime.md` documents the project-venv default.
- [ ] AC10: Follow-up ledger issues are filed for the two deferred items in §1 Non-Goals: the
      baked-file listing, and the two side notes of `issue:469d5269653a`.
- [ ] AC11: The Validation Contract passes, except the baseline reds in §4.
      `scripts/sdd/check_asset_sync.py --check` passes, and `ruff check` is clean on the
      changed Python files.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
      External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.mcp.portability import PortableDecision, resolve_portable_mode  # verified: packages/ai-parrot/src/parrot/mcp/portability.py:15, :29
from parrot.launcher import managed_launcher_on_path  # verified: packages/ai-parrot/src/parrot/launcher.py:113 (imported by portability.py:9)
from parrot.knowledge.wiki.ledger.events import LedgerEvent  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:117
from parrot.knowledge.wiki.ledger.log import LedgerLog  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py:13 (append at :28)
from parrot.knowledge.wiki.project import find_shared_root  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/project.py:1602
from parrot.sdd.installer import GITIGNORE_BLOCK, guard_hook_command, install_sdd_integration  # verified: packages/ai-parrot/src/parrot/sdd/installer.py:50, :352, :1803
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/mcp/portability.py
PortableReason = Literal["explicit", "sticky", "launcher", "baked-fallback"]  # line 11
class PortableDecision: portable: bool; reason: PortableReason; note: str | None  # line 15 (frozen dataclass)
BAKED_NOTE_TEMPLATE: str = (...)  # lines 23-26
def resolve_portable_mode(explicit: bool | None, *, current: bool | None) -> PortableDecision:  # line 29; baked return at :37

# packages/ai-parrot/src/parrot/sdd/installer.py
GITIGNORE_BLOCK = (...)  # lines 50-60; "/outputs/\n" line at :58
def guard_hook_command(*, portable: bool | None) -> tuple[str, Literal["bare", "baked"]]:  # line 352; launcher check at :361
def dangerous_hook_command(*, portable: bool | None) -> ...:  # line 376; calls guard at :378
CODER_GATE_HOOK_LINE = "parrot sdd hooks coder-gate --hook || true"  # line 385
_CODER_GATE_SUFFIX = " sdd hooks coder-gate --hook || true"  # line 386
def coder_gate_hook_commands(guard: str) -> tuple[str, str]:  # line 391
def _install_dangerous_guard(root: Path, receipt, *, portable: bool | None) -> list[str]:  # line 421; call at :436
def agy_hook_command(*, portable: bool | None) -> ...:  # line 697; calls guard at :699
def _install_agy_permission_hook(root: Path, receipt, *, portable: bool | None):  # line 874; call at :884
def install_sdd_integration(...):  # line 1803; guard call at :1875
def sdd_status(root: Path) -> dict[str, Any]:  # line 2325; guard call at :2342

# host installers — `decision = resolve_portable_mode(portable, current=_current_portable_mode(root…))`
# codex/installer.py:300, :601 · google/installer.py:311, :565 · claude_code/installer.py:864, :1411

# packages/ai-parrot/src/parrot/sdd/cli.py — VERBS tables: "task" :327-335 ("close" row :328), "closeout" :382-385 ("run" row :383)
# packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py:245 main(): "always exit 0" (denies via JSON permissionDecision)
# packages/ai-parrot/src/parrot/sdd/audit.py:34 kind "nonexistent-cli"; :148 NONEXISTENT_CLIS = ("jiratoolkit",)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| project-venv rung | `resolve_portable_mode` | new branch before :37 | `portability.py:35-37` |
| `root=` | 6 host installer calls | keyword argument | codex :300/:601, google :311/:565, claude_code :864/:1411 |
| `root=` | 4 installer.py calls | keyword argument | `installer.py:436, :884, :1875, :2342` |
| `closeout context` / `task started` | `VERBS` | dispatch rows | `cli.py:383`, `:328` |

### Does NOT Exist (Anti-Hallucination)
- ~~`project_venv_active`~~ or a predicate for "`sys.prefix` inside this repository" (query `rg -n "sys.prefix"` over `mcp/portability.py`, `launcher.py`, `self_/doctor.py`): the hits are the baked note, `launcher.is_managed` (containment in the MANAGED venv, `launcher.py:32`) and `doctor.project_runtime` (repo-only detection without a root, `self_/doctor.py:217`). M1 adds the predicate, reusing `is_managed`'s `os.path.realpath` containment pattern; do not import `parrot.self_.doctor` into `portability.py`.
- ~~`parrot sdd run`~~: no such command. Helpers are `parrot sdd <noun> <verb>` rows in `VERBS`.
- ~~`parrot sdd closeout context`~~, ~~`parrot sdd task started`~~: added by M4.
- ~~A `jiratoolkit` executable~~: `parrot jiratoolkit` has only auth/status/logout/sync-kb.
- ~~`parrot.sdd.scripts.sdd_meta.read_declared_base_branch`~~: not relevant here; do not import.

### Edit Sites (Blueprint Anchors)

Verified against: `3da6f24f3a`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/portability.py` | MODIFY | `PortableReason = Literal["explicit", "sticky", "launcher", "baked-fallback"]` | `portability.py:11` | 1 |
| `packages/ai-parrot/src/parrot/mcp/portability.py` | MODIFY | `    "note: host config baked to absolute paths ({prefix}); install the global launcher "` | `portability.py:24` | 1 |
| `packages/ai-parrot/src/parrot/mcp/portability.py` | MODIFY | `def resolve_portable_mode(explicit: bool \| None, *, current: bool \| None) -> PortableDecision:` | `portability.py:29` | 1 |
| `packages/ai-parrot/src/parrot/mcp/portability.py` | MODIFY | `    return PortableDecision(False, "baked-fallback", BAKED_NOTE_TEMPLATE.format(prefix=sys.prefix))` | `portability.py:37` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def guard_hook_command(*, portable: bool \| None) -> tuple[str, Literal["bare", "baked"]]:` | `installer.py:352` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    if portable is None and managed_launcher_on_path():` | `installer.py:361` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def dangerous_hook_command(*, portable: bool \| None) -> tuple[str, Literal["bare", "baked"]]:` | `installer.py:376` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    guard, form = guard_hook_command(portable=portable)` | `installer.py:378`, `:699` | 2: use the enclosing `def` (dangerous at :376, agy at :697) |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    command, form = dangerous_hook_command(portable=portable)` | `installer.py:436` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def agy_hook_command(*, portable: bool \| None) -> tuple[str, Literal["bare", "baked"]]:` | `installer.py:697` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    command, form = agy_hook_command(portable=portable)` | `installer.py:884` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    hook, form = guard_hook_command(portable=portable)` | `installer.py:1875` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `guard_hook_command(portable=None)[0]` | `installer.py:2342` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `CODER_GATE_HOOK_LINE = "parrot sdd hooks coder-gate --hook \|\| true"` | `installer.py:385` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `_CODER_GATE_SUFFIX = " sdd hooks coder-gate --hook \|\| true"` | `installer.py:386` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `"# parrot runtime output (OUTPUT_DIR at the project root: generated charts, files)\n/outputs/\n"` | `installer.py:58` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py` | MODIFY | `    decision = resolve_portable_mode(portable, current=_current_portable_mode(root))` | `:300`, `:601` | 2: change both |
| `packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py` | MODIFY | `    decision = resolve_portable_mode(portable, current=_current_portable_mode(root, mcp_` | `:311`, `:565` | 1 each (different 2nd argument) |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py` | MODIFY | `    decision = resolve_portable_mode(portable, current=_current_portable_mode(root))` | `:864`, `:1411` | 2: change both |
| `.claude/agents/sdd-worker.md` | MODIFY | `          command: 'parrot sdd hooks coder-gate --hook \|\| true'` | `sdd-worker.md:36` | 1 |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `        "close": ("close_task", (), "Close a task: move it to completed/ and stamp the per-spec index."),` | `cli.py:328` | 1 |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `        "run": ("run_closeout_hooks", (), "Dispatch /sdd-done closeout hooks."),` | `cli.py:383` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/hook_context.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/scripts/task_started.py` | CREATE | — | — | — |
| `.claude/commands/sdd-done.md` / `.agent/workflows/sdd-done.md` | MODIFY | `HOOK_ABORT_REASON="$1" DRY_RUN="${DRY_RUN:-}" python3 - "$HOOKS_DIR/context.json" <<'PY'` | `:207` / `:206` | 1 each |
| `.claude/commands/sdd-start.md` / `.agent/workflows/sdd-start.md` | MODIFY | `python3 - "<TASK-NNN>" "<feature-slug>" <<'PYEOF' \|\| true` | `:131` / `:128` | 1 each |
| `.claude/commands/sdd-fix.md` / `.agent/workflows/sdd-fix.md` / `.agents/skills/sdd-fix/SKILL.md` | MODIFY | `python3 -c "import secrets; print(secrets.token_hex(4))"` | `:65` / `:69` / `:76` | 1 each |
| `.claude/commands/sdd-brief.md` / `.agent/workflows/sdd-brief.md` / `.agents/skills/sdd-brief/SKILL.md` | MODIFY | `jiratoolkit` | `:44` / `:48` / `:33` | 1 each |
| `.github/workflows/ci.yml` | MODIFY | `          --fail-on org-data,claude-md-ref,branch-literal,bare-python,worktree-artifact` | `ci.yml:179` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `SCENARIOS: dict[str, Scenario] = {` | `:436` | 1 |
| `tests/sdd_scripts/test_python_free_snippets.py` | CREATE | — | — | — |
| `wiki/operations/install/global-runtime.md` | MODIFY | ``## Committable host config: `--portable` `` | `global-runtime.md:212` | 1 |

The `_assets/` copies of every edited asset source are regenerated with
`scripts/sdd/check_asset_sync.py --write`; they are not hand-edited.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Asset sources (`.claude/`, `.agent/`, `.agents/`) are the source of truth: edit them, then run
  `scripts/sdd/check_asset_sync.py --write` (ci.yml:172-173).
- New helper scripts follow `parrot/sdd/scripts/*.py`: `main(argv) -> int` and stdlib
  `argparse`; they are dispatched through `VERBS`.
- Keep `parrot.mcp.portability` free of heavy imports (it uses only `parrot.launcher`).

### Known Risks / Gotchas
- **Bare hooks need the venv active.** In a project venv, the bare hook (`parrot …`) resolves
  only when the session starts with the venv active, or through `parrot sdd launch worker`.
  This is the documented repo-only convention. Baked paths broke every other machine; bare
  paths only need the local venv activated.
- **Sticky baked installs stay baked** until `--portable` (Non-Goals).
- **The YAML quoting** of the new coder-gate line uses single quotes around a line that
  contains double quotes; the line itself must not contain a single quote.
- **`test_wheel_only_foreign_repo.py`** builds a wheel and is marked `integration`. The new
  scenarios must make it pass, but it is not in the Validation Contract (too heavy for every
  tier).

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | None. |

---

## Consequences

<!-- decision-audit: input_digest=sha256:023c493b3eb49dd91ba282d8ff9b4cb2d9bdb2f694e907daf32a1a740cfb8eac evaluation_digest=sha256:cb34cfd35b4b65c9cb3c0fd85744f3b5e1cb62058f9690f2f0b69c8bb97e91f3 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/sdd-installer-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: coder-gate, foreign-repo, gitignore, portable, sdd-assets, sdd-install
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
      "coder-gate",
      "foreign-repo",
      "gitignore",
      "portable",
      "sdd-assets",
      "sdd-install"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/sdd-installer-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:cb34cfd35b4b65c9cb3c0fd85744f3b5e1cb62058f9690f2f0b69c8bb97e91f3",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:023c493b3eb49dd91ba282d8ff9b4cb2d9bdb2f694e907daf32a1a740cfb8eac",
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

- [ ] Should a baked install also list the tracked files it changed (`issue:3d50af5f92cb`
      "Expected", bullet 2)? This feature defers it and files a follow-up (AC10). —
      *Owner: Arturo Martinez*

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document: the source is a ledger fix
> group routed by /sdd-fix) · Transcript: —

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/operations/install/global-runtime.md` — update: the project-venv default and the
    baked note in "Committable host config: `--portable`".
- **API modules**:
  - `parrot.mcp.portability`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-17 | Arturo Martinez (via /sdd-fix) | Initial spec from fixgroup:e5fe894693f7 |
