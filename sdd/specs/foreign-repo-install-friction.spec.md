---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-install, worktree, sandbox, commit-signing, navconfig, pytest]
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/credential-tests.md, wiki/sdd-tooling/dev_loop/claude-native-sandbox.md]
  api_modules: [parrot.sdd.scripts.worktree_env, parrot.sdd.pytest_requires_env]
---

# Feature Specification: Foreign-repo install friction (worktree env/ and commit signing)

**Feature ID**: FEAT-1073
**Date**: 2026-12-21
**Author**: Arturo Martinez (with Claude)
**Status**: draft
**Target version**: next ai-parrot minor (after 3.0.2)

---

## 1. Motivation & Business Requirements

### Problem Statement

The first repo-only install of parrot SDD in a foreign repository (navigator-dataintegrator-tasks, PR #4657) hit
four major ledger issues. Two belong to this feature:

- **issue:1102528122ba — worktree env/.** In a navconfig/flowtask repository each developer keeps a git-ignored
  `env/` (`env/.env`, `env/<ENV>/.env`) holding credentials. A worktree created by `parrot sdd worktree ensure`
  has no `env/`, so code that reads configuration at import time fails there. The user's policy:
  - **Workers never use credentials.** A worker and its coders write code and run tests that need no
    credentials. Their sandbox must not be able to read `env/` at all.
  - **Only `/sdd-done`, on the host, runs the tests that need them.**

  Today neither half holds. Workers run tests in the sandbox (task Validation Commands, the merge tier, the
  `test_command` fallback) and nothing keeps a credential test out of them. The main checkout's `env/` is
  readable from the sandbox: Bubblewrap `--ro-bind`s `/`, and the native backend hides `**/.env` only when the
  repository's own `.claude/settings.local.json` says so. And `/sdd-done` cannot run those tests in the
  worktree, because the worktree has no `env/`.
- **issue:debd8a961b52 — signing inside the sandbox.** FEAT-1059 defers signing in the worker's worktree and
  re-signs on the host before the push. That rewrites SHAs, so evidence recorded before the re-sign points to
  commits that are no longer on the branch, and a failed config restore after the ref move makes a retry
  re-sign (and rewrite) again. Signing must stay optional: in dataintegrator 5 of 10 committers sign.

The other two issues are not built here: issue:e6118efc7c50 (ruff) was closed by FEAT-1052 (doctor already
checks ruff; documentation only), and issue:d905ddd4cc1c (flowtask pins) is owned by the maintainer.

### Goals
- G1: No worker sandbox (native or Bubblewrap, in-process coder seats included) can read the main checkout's
  navconfig `env/`, by parrot's own settings, independent of each repository's `settings.local.json`.
- G2: Credential-dependent tests carry a `requires_env` marker; inside a worker sandbox they are deselected and
  reported, never silently run or passed.
- G3: `/sdd-done` runs the marked tests on the host against the feature worktree's code, through a transient
  link to the main `env/` that is removed afterwards; when the session cannot read `env/` it reports them
  "not run" and prints the exact command.
  Reconcile the worker’s deferred tests with the host results and report any known missing prerequisite separately.
- G4: For users who sign, every SHA `/sdd-done` writes after the re-sign is the signed one, the old→new map is
  kept and published for audit, and a retry after a partial failure never re-signs twice.
- G5: Signing stays optional: a user whose effective `commit.gpgsign` is not true sees no deferral, re-sign, map
  or signing message.
- G6: `parrot self doctor` reports the detected `env/`, whether the `requires_env` plugin loads, and (for users
  who sign) the deferred-signing flow.

### Non-Goals (explicitly out of scope)
- Signing inside the sandbox. Option B (forwarding gpg-agent's extra socket) and Option C (a host signing
  broker) were rejected in the brainstorm (`sdd/proposals/foreign-repo-install-friction.brainstorm.md`):
  both open a unix-socket path into the sandbox and relax the sanitizer's signing pins, and the PR branch is
  already signed on the host.
- Rewriting SHAs inside committed Completion Notes or the immutable sdd-coder evidence store. The store is
  content-addressed and append-only; worker-era SHAs stay historical and are translated through the published
  map (§2).
- The navigator-dataintegrator-tasks SETUP guides: updated through the handover package, not in this repository.
- Out of scope: issue:d905ddd4cc1c (flowtask / asyncdb pins), owned by the maintainer.
- Deferred: a `sdd/config.json` key for the env path or extra linked paths. Detection covers navconfig today; a
  key can come later, and would then need an answer for older parrot versions rejecting unknown keys
  (`SddConfig` has `extra="forbid"`).
- Deferred: `in-sandbox-signing-broker` (Option C). Justified only if a flow ever needs signed commits to leave
  the host without `/sdd-done`.
- Deferred: `gpg-agent-extra-socket` (Option B). Rejected as a general signing oracle; no requirement needs it.
- Deferred: ruff in an ai-parrot extra. Decided against; doctor and docs only.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:3fecb0b88842856f1476cb0fd33fc313ed2efe669972a83b4000cb468d04d9a8 evaluation_digest=sha256:a81351ad808a86cae3048b83ec5cc299bdb29706f88e9ec260f1eed175d639ab rules_version=1 status=pass -->

No eligible decisions govern subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools

## 2. Architectural Design

### Overview

**Commit signing: Option A (FEAT-1059), hardened.** Workers keep committing unsigned in a worktree whose
`config.worktree` defers signing; the host re-signs. Three changes:
1. **Re-sign first.** `/sdd-done` runs `parrot sdd worktree push-protection disable` right after it locates
   the worktree (new Step 3.5), before the lint pass, the test report, the task close commit and the review
   evidence refresh. Every commit and SHA `/sdd-done` produces after that point is on the signed history; host
   commits are signed natively because the deferral is gone. Step 8 keeps its call, now an idempotent no-op.
2. **Persist the map.** `resign_deferred_commits` writes the old→new map to the worktree's private Git
   directory *before* it moves HEAD. A retry that finds HEAD already at the recorded new head only restores
   the configuration and never signs again.
3. **Publish the map.** `/sdd-done` copies it to `${SDD_HOOKS_ARTIFACT_ROOT}/<FEAT-ID>/resign-map.json` and adds a
   `## Re-signed commits` table (old → new) to the PR body. Worker-era SHAs (Completion Notes, finalize
   journals, review artifacts) are translated through it. The review checkpoint is refreshed after the
   re-sign, as `/sdd-done` already does after any commit it makes.

The launch message already states the deferral to users who sign (`feature_launcher.py:1045-1048`) and is
unchanged. Users who do not sign: `defer_signing` returns `None` and writes nothing, `resign_deferred_commits` returns
`None` without the marker, no map is written, no table is added, doctor prints no signing notice.

**env/: hidden from workers, linked on the host only while `/sdd-done` tests.**
- **Detection** (`worktree_environment.navconfig_env_dir`, stdlib only): the primary checkout, resolved from
  any path through the common Git directory, has a navconfig `env/` when `<primary>/env` is a real directory
  (not a symlink) and is not a complete virtualenv (`pyvenv.cfg` plus `bin/python` or
  `Scripts/python.exe`). Anything else that is a real `env/` directory counts as navconfig's and is hidden:
  ambiguity fails closed.
- **Hiding**:
  - native: `native_sandbox_settings` adds `sandbox.filesystem.denyRead: [<primary>/env]` (Bash) and
    `permissions.deny: ["Read(//<primary>/env/**)"]` (Read/Grep/Glob tools, which the sandbox block does not
    cover);
  - Bubblewrap: `protected_argv` mounts `--tmpfs <primary>/env` after every other bind, so no later bind can
    re-expose it, and refuses (raises) when a writable bind lies inside it. It also sets
    `PARROT_SDD_ENV_UNAVAILABLE=1` in the child.
- **Marker plugin** (`parrot.sdd.pytest_requires_env`, registered as the `pytest11` entry point named
  `parrot.sdd.pytest_requires_env`): always registers the `requires_env` marker; deselects marked items when
  `PARROT_SDD_SANDBOX_BACKEND` or `PARROT_SDD_ENV_UNAVAILABLE` is set; prints one summary line; writes counts to
  the JSON file named by `PARROT_SDD_REQUIRES_ENV_REPORT` when that is set.
- **Fail closed when the plugin cannot load**: when detection finds `env/`, `launch_worker` appends
  `-p parrot.sdd.pytest_requires_env` to the worker's `PYTEST_ADDOPTS`. `-p` accumulates, so a task's own
  options cannot drop it; a test environment without ai-parrot then errors at pytest start instead of running
  marked tests.
- **Host link** (`parrot sdd worktree with-env <target> -- <command…>`, host only): the one command that owns the
  link lifecycle. `/sdd-done` Step 4.7 runs both test paths (`test_command` and the feature-tier re-run)
  through it. It refuses inside a worker sandbox (`in_sandbox()`). When this session cannot use `env/`
  (`SANDBOX_RUNTIME` set, i.e. a Claude Code sandboxed command), it runs the command with
  `PARROT_SDD_ENV_UNAVAILABLE=1`, so marked tests are deselected and reported "not run". It then prints the exact
  command for the operator, and never retries without the sandbox. `--cleanup` removes leftover parrot links
  without running anything (Step 11).

### Component Diagram
```
launch worker ──→ native_sandbox_settings ──→ denyRead + Read deny on <primary>/env
      │                 (navconfig_env_dir)
      ├──→ PYTEST_ADDOPTS += -p parrot.sdd.pytest_requires_env
      └──→ in-process seats ──→ protected_argv ──→ --tmpfs <primary>/env, PARROT_SDD_ENV_UNAVAILABLE=1

worker pytest ──→ pytest_requires_env ──→ deselect requires_env (reported)

/sdd-done (host)
  Step 3.5  push-protection disable ──→ resign_deferred_commits ──→ resign map (written before HEAD moves)
  Step 4.7  with-env <wt> -- <tests> ──→ linked_env (transient links) ──→ pytest (marked tests run)
                                     └─ session sandboxed → PARROT_SDD_ENV_UNAVAILABLE → "not run" + command
  Step 8    push-protection disable (no-op) → push
  Step 9.2  PR body ← tests report + "Re-signed commits" table
  Step 11   with-env --cleanup ──→ remove leftover parrot links → park leftovers → worktree remove
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `worktree_environment.protected_argv` | modifies | `--tmpfs` mask after all binds; overlap refusal; `--setenv PARROT_SDD_ENV_UNAVAILABLE 1` |
| `worktree_environment.repository_paths` | uses | primary checkout = common Git dir's parent |
| `native_claude_sandbox.native_sandbox_settings` | modifies | `denyRead` + `permissions.deny` when env/ detected |
| `native_claude_sandbox.launch_worker` | modifies | `PYTEST_ADDOPTS` gets `-p parrot.sdd.pytest_requires_env` when env/ detected |
| `worktree_sync.in_sandbox` / `resolve_target` / `SyncError` | uses | host-only guard and target resolution for `with-env` |
| `worktree_signing.resign_deferred_commits` | modifies | map persisted before `update-ref`; idempotent retry |
| `parrot.sdd.cli.VERBS["worktree"]` | extends | new `with-env` verb |
| `parrot.self_.doctor._check_sdd` | extends | three checks (env, plugin, signing) |
| `packages/ai-parrot/pyproject.toml` | extends | `[project.entry-points.pytest11]` |
| `/sdd-done` (`.claude/commands`, `.agent/workflows`, `.agents/skills` + packaged copies) | modifies | Step 3.5, Step 4.7 wrapper and report, PR table, Step 11 cleanup |
| task template, `sdd-coder` agent, `sdd/CONVENTIONS.md` (+ packaged copies) | modifies | `requires_env` authoring rule |

### Data Models
```python
# resign map file: <git dir of the worktree>/parrot-sdd-resign-map.json  (JSON, written by worktree_signing)
{
  "schema": 1,
  "runs": [
    {"old_head": "<40-hex>", "new_head": "<40-hex>", "rewritten": {"<old sha>": "<new sha>"}, "at": "<ISO-8601 UTC>"}
  ]
}

# requires_env report (JSON written by the plugin when PARROT_SDD_REQUIRES_ENV_REPORT names a file;
# one object per pytest session, appended as a JSON line)
{"marked": 3, "deselected": 3, "reason": "PARROT_SDD_ENV_UNAVAILABLE"}   # reason null when they ran
```

### New Public Interfaces
```python
# CLI
#   parrot sdd worktree with-env <target> -- <command...>   # host only; exit code = the command's
#   parrot sdd worktree with-env <target> --cleanup          # remove leftover parrot env links
# pytest
#   @pytest.mark.requires_env   # the test needs the navconfig env/ credentials; runs only in /sdd-done on the host
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: host-only env link | R7 | `in_sandbox` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:130`; `resolve_target` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:151`; `repository_paths` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:55`. Nothing links env/: Does NOT Exist any env/ handling in `ensure_worktree`, `native_artifacts` or `/sdd-done` (query: `grep -rn "navconfig\|pyvenv.cfg" packages/ai-parrot/src/parrot/sdd/scripts/`) | G1, G3, AC1, AC5, AC6, AC7 | 1 detection function, 1 module (context manager + CLI), 1 VERBS entry | ~140 |
| M2: sandbox env hiding | R6 | `native_sandbox_settings` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:610`; `protected_argv` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:439`; `launch_worker` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1472` | G1, G2, AC2, AC3, AC4 | three edits at existing sites | ~30 |
| M3: requires_env pytest plugin | R7 | pytest hook API (`pytest>=8.0` — `packages/ai-parrot/pyproject.toml:891`). Nothing registers the marker: Does NOT Exist a `requires_env` marker or any `pytest11` entry point (query: `grep -rn "pytest11\|requires_env" packages/ai-parrot/pyproject.toml packages/ai-parrot/src/parrot/sdd`) | G2, AC3, AC4 | 1 module (4 hooks) + 1 entry-point table | ~60 |
| M4: re-sign map and idempotent retry | R7 | `resign_deferred_commits` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py:115`; its `rewritten` dict — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py:159`. Nothing records the map: Does NOT Exist `RESIGN_MAP_FILE` or any resign map file (query: `grep -rn "resign_map\|resign-map" packages/ai-parrot/src/parrot/sdd/scripts/`) | G4, G5, AC8, AC9, AC10 | 1 constant, 2 private helpers, 2 edits in the re-sign | ~45 |
| M5: /sdd-done closeout steps | R6 | Step 8 `push-protection disable` call — verified: `.claude/commands/sdd-done.md:555`; Step 4.7 test paths — verified: `.claude/commands/sdd-done.md:282`; Step 11 parking — verified: `.claude/commands/sdd-done.md:903` | G3, G4, AC6, AC7, AC11 | text in three twins + asset regeneration | ~35 |
| M6: test-authoring guidance | R6 | Validation Commands rule — verified: `.claude/agents/sdd-coder.md:210`; `## Validation Commands` — verified: `sdd/templates/task.md:279`; `## Format, lint and test commands` — verified: `sdd/CONVENTIONS.md:23` | G2, AC12 | one paragraph per file + asset regeneration | ~15 |
| M7: doctor checks | R7 | `DoctorCheck` — verified: `packages/ai-parrot/src/parrot/self_/doctor.py:43`; `_check_sdd` — verified: `packages/ai-parrot/src/parrot/self_/doctor.py:392`. Nothing reports env/, the plugin or signing: Does NOT Exist `_check_navconfig_env` / `_check_requires_env_plugin` / `_check_commit_signing` (query: `grep -n "env/\|gpgsign\|requires_env" packages/ai-parrot/src/parrot/self_/doctor.py`) | G5, G6, AC13 | 3 check functions | ~60 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 4 · deferred 5 · est. new LOC 385

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here
  goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | — | link ownership, collision and cleanup rules need judgement in tests |
| M2 | yes | exact keys and argv below; mask after all binds; overlap refusal message | — |
| M3 | yes | hook names, env vars, summary line and report JSON fixed below | — |
| M4 | no | — | idempotent-retry ordering against the existing ref move |
| M5 | no | — | prose in three twins that must stay consistent |
| M6 | yes | one fixed paragraph (§7) in three files | — |
| M7 | yes | names, ok/informational rules fixed below | — |

### Module 1: Host-only env link
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` (detection, stdlib only) and
  `packages/ai-parrot/src/parrot/sdd/scripts/worktree_env.py` (new: link + CLI); `packages/ai-parrot/src/parrot/sdd/cli.py` (verb).
- **Responsibility**: decide whether the primary checkout has a navconfig `env/`; link it into a worktree for
  one host command and remove exactly what was linked.
- **Depends on**: existing `worktree_sync`, `worktree_environment`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py  (modifies; stdlib only — imported under python -S)
  ENV_UNAVAILABLE_ENV = "PARROT_SDD_ENV_UNAVAILABLE"

  def navconfig_env_dir(path: Path) -> Path | None:
      """Return the primary checkout's navconfig env/ directory, or None. Never raises.

      Resolves the primary checkout from any path inside it or inside one of its linked worktrees through
      repository_paths() (primary = common Git directory's parent). Returns <primary>/env when it is a real
      directory (not a symlink) and is not a complete virtualenv (pyvenv.cfg plus bin/python or
      Scripts/python.exe); a partial or ambiguous layout counts as navconfig's (fail closed). Outside a
      repository, or on any OSError, returns None.
      """

  # packages/ai-parrot/src/parrot/sdd/scripts/worktree_env.py  (new)
  def env_unavailable_reason() -> str | None:
      """Why this process must not read env/: "worker sandbox" when in_sandbox(), "session sandbox" when
      SANDBOX_RUNTIME is set, "env hidden" when PARROT_SDD_ENV_UNAVAILABLE is set; None on a plain host shell."""

  @contextlib.contextmanager
  def linked_env(worktree: Path, env_dir: Path) -> Iterator[list[Path]]:
      """Link env_dir into worktree for the block; yield the links created; remove only those on exit.

      Refuses (SyncError EXIT_TRANSPORT) when env_unavailable_reason() is not None. Uses lstat, never follows
      a link. First removes stale parrot links (a symlink whose target resolves inside env_dir). Worktree
      without env: creates one `env` symlink and adds `/env` to <common Git dir>/info/exclude once
      (deduplicated, kept). Worktree with a real env/ directory: one symlink per top-level entry of env_dir
      that the worktree lacks; an entry the worktree already has (tracked or foreign) is left alone and named
      in the returned report as shadowed. Exit (success, exception, KeyboardInterrupt): unlinks each recorded
      path only if it is still a symlink to the recorded target; never touches anything else.
      """

  def cleanup_links(worktree: Path, env_dir: Path) -> list[Path]:
      """Remove leftover parrot env links in worktree (symlinks resolving inside env_dir); return them."""

  def main(argv: Sequence[str] | None = None) -> int:
      """Serve `parrot sdd worktree with-env <target> (-- <command...> | --cleanup)`.

      Resolves target with resolve_target(). Refuses inside a worker sandbox (exit 5). No env/ detected: runs
      the command unchanged. env_unavailable_reason() set: runs the command with PARROT_SDD_ENV_UNAVAILABLE=1,
      then prints to stderr "requires_env: not run (<reason>); run on the host: parrot sdd worktree with-env
      <worktree> -- <command>". Otherwise runs it inside linked_env(). Always sets
      PARROT_SDD_REQUIRES_ENV_REPORT to a temp file, waits for the child's process group, and prints one final
      line "requires_env: <ran N | not run M (<reason>) | none>". Exit code: the command's; 2 usage/target; 5 sandbox.
      """
  ```

### Module 2: Sandbox env hiding
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py`.
- **Responsibility**: hide `<primary>/env` from both backends; force the marker plugin in worker pytest runs.
- **Depends on**: Module 1 (`navconfig_env_dir`, `ENV_UNAVAILABLE_ENV`); Module 3's module name (string).
- **Interface Skeleton**:
  ```python
  # native_claude_sandbox.native_sandbox_settings  (modifies native_claude_sandbox.py:657)
  #   when _we.navconfig_env_dir(primary) is not None:
  #     settings["sandbox"]["filesystem"]["denyRead"] = [str(_canonical(env_dir))]
  #     settings["permissions"] = {"deny": [f"Read(/{_canonical(env_dir)}/**)"]}   # "//abs" form: absolute path
  # native_claude_sandbox.launch_worker  (modifies native_claude_sandbox.py:1511)
  #   when env/ is detected: env["PYTEST_ADDOPTS"] = (existing + " " if any) + "-p parrot.sdd.pytest_requires_env"
  # worktree_environment.protected_argv  (modifies worktree_environment.py:511)
  #   when navconfig_env_dir(cwd) is not None, before "# Caches are disposable ...":
  #     raise RuntimeError when a writable bind path is inside env_dir (refuse; never run unprotected)
  #     command.extend(["--tmpfs", str(env_dir), "--setenv", ENV_UNAVAILABLE_ENV, "1"])
  ```

### Module 3: requires_env pytest plugin
- **Path**: `packages/ai-parrot/src/parrot/sdd/pytest_requires_env.py` (new); `packages/ai-parrot/pyproject.toml`.
- **Responsibility**: the `requires_env` marker, its deselection inside sandboxes, the summary line and report.
- **Depends on**: nothing in this feature (imports only stdlib and pytest; never imports other parrot modules).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/pytest_requires_env.py  (new)
  MARKER = "requires_env"
  SANDBOX_BACKEND_ENV = "PARROT_SDD_SANDBOX_BACKEND"   # == native_claude_sandbox.BACKEND_ENV (test asserts)
  ENV_UNAVAILABLE_ENV = "PARROT_SDD_ENV_UNAVAILABLE"   # == worktree_environment.ENV_UNAVAILABLE_ENV (test asserts)
  REPORT_ENV = "PARROT_SDD_REQUIRES_ENV_REPORT"

  def pytest_configure(config: pytest.Config) -> None:
      """Register the requires_env marker (so --strict-markers accepts it)."""

  def pytest_collection_modifyitems(session: pytest.Session, config: pytest.Config, items: list[pytest.Item]) -> None:
      """When SANDBOX_BACKEND_ENV or ENV_UNAVAILABLE_ENV is set, remove marked items and call
      config.hook.pytest_deselected(items=...); record marked/deselected counts on config.stash."""

  def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
      """Print "requires_env: N deselected (<env var>) — /sdd-done runs them on the host" or
      "requires_env: N selected"; nothing when no test is marked."""

  def pytest_unconfigure(config: pytest.Config) -> None:
      """Append {"marked", "deselected", "reason"} as one JSON line to REPORT_ENV's file when set; an OSError
      is ignored (the summary line already reported the counts)."""
  ```
  ```toml
  # packages/ai-parrot/pyproject.toml  (modifies, before [project.entry-points."parrot.migrations"] :972)
  [project.entry-points.pytest11]
  "parrot.sdd.pytest_requires_env" = "parrot.sdd.pytest_requires_env"
  ```

### Module 4: Re-sign map and idempotent retry
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py`.
- **Responsibility**: persist the old→new map before moving HEAD; make a retry after a partial failure
  restore the config without re-signing; let `/sdd-done` read the map.
- **Depends on**: nothing in this feature.
- **Interface Skeleton**:
  ```python
  RESIGN_MAP_FILE = "parrot-sdd-resign-map.json"   # in the worktree's own Git dir (git rev-parse --absolute-git-dir)

  def _resign_map_path(wt: Path) -> Path:
      """<absolute Git dir of wt>/RESIGN_MAP_FILE."""

  def _last_resign_run(wt: Path) -> dict[str, Any] | None:
      """The last recorded run ({old_head, new_head, rewritten, at}) or None when the file is missing or
      unreadable; never raises."""

  # resign_deferred_commits (modifies worktree_signing.py:115):
  #   - on entry, with the marker set: when the last recorded run's new_head equals HEAD, only restore the
  #     configuration (unset commit.gpgsign and the marker) and return "re-sign already applied; configuration
  #     restored" — never sign again;
  #   - after every commit is rebuilt and before `update-ref HEAD` (:225), append the run
  #     {old_head, new_head, rewritten, at} to _resign_map_path(wt) (temp file + os.replace); a write failure
  #     raises SyncError(EXIT_TARGET) before any ref or config changes.
  ```

### Module 5: /sdd-done closeout steps
- **Path**: `.claude/commands/sdd-done.md`, `.agent/workflows/sdd-done.md`, `.agents/skills/sdd-done/SKILL.md`;
  packaged copies regenerated with `python scripts/sdd/check_asset_sync.py --write`.
- **Responsibility**:
  - New Step 3.5 "Re-sign deferred commits": run `parrot sdd worktree push-protection disable "<worktree-path>"`
    once the worktree is located and before Step 4.5; stop and report on failure (nothing was pushed). When
    it reports re-signed commits: copy `$(git -C "$WT" rev-parse --absolute-git-dir)/parrot-sdd-resign-map.json` to `${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/<FEAT-ID>/resign-map.json`
    and refresh checkpoint/review evidence (the existing "refresh after any commit" rule).
  - Step 4.7: run the `test_command` path and the feature-tier re-run as
    `parrot sdd worktree with-env "$WT" -- <command>`; carry its `requires_env:` line into the report; a "not
    run" line is reported with the printed command and never as ✅.
  - Step 8: keep the `push-protection disable` call (now a no-op guard removal).
  - Step 9.2: when a map was copied, append `## Re-signed commits` (old → new, short SHAs, every run's
    `rewritten`, read with `jq`) to the PR body.
  - Step 11: run `parrot sdd worktree with-env "$WT" --cleanup` before parking leftovers.
- **Depends on**: Module 1 (CLI), Module 4 (map file).

### Module 6: Test-authoring guidance
- **Path**: `sdd/templates/task.md`, `.claude/agents/sdd-coder.md`, `sdd/CONVENTIONS.md`; packaged copies
  regenerated with `check_asset_sync.py --write`.
- **Responsibility**: tell task authors and coders to mark credential-dependent tests `requires_env`, and that
  workers never see `env/`.
- **Depends on**: Module 3 (marker name).

### Module 7: Doctor checks
- **Path**: `packages/ai-parrot/src/parrot/self_/doctor.py`.
- **Responsibility**: three checks appended to `_check_sdd`.
- **Depends on**: Module 1 (`navconfig_env_dir`), Module 3 (module name).
- **Interface Skeleton**:
  ```python
  def _check_navconfig_env(root: Path) -> DoctorCheck:
      """name "sdd: navconfig env/": informational; detail says whether env/ was found (hidden from workers,
      linked by /sdd-done for requires_env tests) or not. Never raises."""

  def _check_requires_env_plugin(root: Path) -> DoctorCheck:
      """name "sdd: requires_env plugin": runs `<repo test python> -c "import parrot.sdd.pytest_requires_env"`
      (the repo's .venv python when present, else sys.executable). Fails (not informational) only when env/
      is detected and the import fails, because worker pytest would then refuse to start; otherwise informational."""

  def _check_commit_signing(root: Path) -> DoctorCheck | None:
      """None (no line at all) unless the effective commit.gpgsign is true; then an informational line:
      worker commits stay unsigned until /sdd-done re-signs them on the host before the push."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_navconfig_env_dir_detects_real_dir` | M1 | real `env/` dir → path; from a linked worktree resolves the primary's |
| `test_navconfig_env_dir_skips_symlink_and_venv` | M1 | symlinked `env` → None; complete venv → None |
| `test_navconfig_env_dir_partial_venv_fails_closed` | M1 | `pyvenv.cfg` without `bin/python` → detected (hidden) |
| `test_linked_env_single_symlink_and_exclude` | M1 | worktree without env → one symlink, `/env` once in info/exclude, removed on exit |
| `test_linked_env_per_entry_links_tracked_env` | M1 | worktree with tracked env/ → links only missing entries; shadowed reported; tracked files untouched |
| `test_linked_env_cleanup_on_error_and_interrupt` | M1 | exception and KeyboardInterrupt inside the block → recorded links removed |
| `test_linked_env_removes_only_unchanged_links` | M1 | a recorded link replaced by a file is left alone |
| `test_linked_env_stale_and_dangling_links` | M1 | stale parrot link replaced; dangling foreign link left and reported |
| `test_with_env_refuses_in_worker_sandbox` | M1 | `PARROT_SDD_SANDBOX_BACKEND` set → exit 5, no link |
| `test_with_env_session_sandbox_reports_not_run` | M1 | `SANDBOX_RUNTIME` set → command runs with `PARROT_SDD_ENV_UNAVAILABLE=1`, stderr names the exact command, no link |
| `test_with_env_exit_code_and_cleanup` | M1 | command exit code propagated; `--cleanup` removes leftovers |
| `test_native_settings_deny_env` | M2 | env/ detected → `denyRead` and `Read(//…/env/**)`; absent → neither key |
| `test_launch_worker_pytest_addopts` | M2 | env/ detected → `-p parrot.sdd.pytest_requires_env` appended to existing `PYTEST_ADDOPTS` |
| `test_protected_argv_masks_env_after_binds` | M2 | `--tmpfs <env>` after every `--bind`, plus the setenv |
| `test_protected_argv_refuses_bind_inside_env` | M2 | a writable bind inside env/ → RuntimeError |
| `test_plugin_registers_marker_strict` | M3 | `--strict-markers` accepts `requires_env` (pytester) |
| `test_plugin_deselects_in_sandbox` | M3 | either env var set → marked items deselected, summary line printed, report JSON line written |
| `test_plugin_noop_on_host` | M3 | no env var → marked items run; summary says selected |
| `test_plugin_env_names_match` | M3 | constants equal `BACKEND_ENV` and `ENV_UNAVAILABLE_ENV` |
| `test_resign_writes_map_before_ref_move` | M4 | map written with old/new heads; map write failure → no ref/config change |
| `test_resign_retry_after_restore_failure` | M4 | HEAD already at recorded new head → config restored, no second signing |
| `test_resign_map_appends_runs` | M4 | a second re-sign appends a run; the file stays valid JSON |
| `test_resign_unsigned_user_untouched` | M4 | no marker → no map file, returns None |
| `test_doctor_navconfig_env_and_plugin` | M7 | detected/undetected, plugin importable/not, severity rules |
| `test_doctor_signing_only_for_signers` | M7 | `commit.gpgsign` false → no line; true → informational line |

> M2 is R6, but its rows stay: it is the sandbox boundary itself (§4c "Never cut": sandboxing), so each
> single change gets its own regression test.

### Integration Tests
| Test | Description |
|---|---|
| `test_bwrap_hides_env` | with bwrap available: a protected command cannot read `<primary>/env/.env` (fixture tree), skipped without bwrap |
| `test_with_env_runs_marked_tests_on_host` | pytester project with a marked test reading `env/.env` passes through `with-env`; link gone afterwards |
| `test_sdd_done_twins_reference_with_env` | the three `/sdd-done` twins carry Step 3.5, the `with-env` wrappers, `--cleanup` and the PR table |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_worktree_env.py
- packages/ai-parrot/tests/sdd/test_pytest_requires_env.py
- packages/ai-parrot/tests/sdd/test_worktree_signing.py
- packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py
- packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py
- packages/ai-parrot/tests/self_/test_doctor_sdd.py
- packages/ai-parrot/tests/sdd/test_sdd_cli.py
- tests/sdd_scripts/test_worktree_push_protection.py
markers: none

### Test Data / Fixtures
```python
@pytest.fixture
def primary_with_env(tmp_path):
    """A git repo with env/.env and env/dev/.env (fake values) plus one linked worktree."""
```

---

## 5. Acceptance Criteria

- [ ] AC1: `navconfig_env_dir` returns the primary's `env/` from the primary or any linked worktree; `None` for a
      symlink, a complete virtualenv or no `env/`; a partial virtualenv counts as navconfig's.
- [ ] AC2: With `env/` detected, worker settings carry `sandbox.filesystem.denyRead` and a
      `Read(//<primary>/env/**)` deny; without it, neither key changes.
- [ ] AC3: `protected_argv` masks `<primary>/env` with `--tmpfs` after every bind, sets
      `PARROT_SDD_ENV_UNAVAILABLE=1`, and refuses a writable bind inside it; a protected command cannot read it.
- [ ] AC4: Inside a worker (either env var set) `requires_env` tests are deselected and reported; the worker's
      `PYTEST_ADDOPTS` forces the plugin when `env/` is detected, so pytest refuses to start without it.
- [ ] AC5: `with-env` refuses in a worker sandbox (exit 5) and never retries without a sandbox.
- [ ] AC6: On a plain host shell `with-env` runs the command with the links in place and removes exactly them
      on success, failure and interruption; tracked files are never touched.
- [ ] AC7: In a sandboxed session `with-env` reports the marked tests "not run" with the exact command;
      `/sdd-done` never shows ✅ for them.
- [ ] AC8: For a signer, `/sdd-done` re-signs at Step 3.5; the lint commit, test report HEAD, task close commit
      and PR all use signed SHAs; the map is copied to the hook artifact root and tabulated in the PR body.
- [ ] AC9: A re-sign whose config restore failed is retried without signing again (HEAD unchanged by the retry).
- [ ] AC10: A user whose effective `commit.gpgsign` is not true sees no deferral, map, PR table or signing message.
- [ ] AC11: `/sdd-done` Step 11 removes leftover parrot env links before parking; no `env` link is ever parked or committed.
- [ ] AC12: The task template, `sdd-coder` and CONVENTIONS state the `requires_env` rule; packaged assets match
      (`python scripts/sdd/check_asset_sync.py --check`).
- [ ] AC13: `parrot self doctor --sdd` reports env/, plugin loadability and (signers only) deferred signing.
- [ ] AC14: Validation Contract tests pass; no breaking change to existing CLIs.
- [ ] AC15: No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).
- [ ] AC16: Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC17 (issue:1102528122ba): Given worker evidence listing sandbox-deferred tests, host closeout
      executes them against the feature worktree, running a targeted command for any missed by the normal
      test selection. Record the affected IDs, command, exit code when executed, and outcome. A confirmed
      missing prerequisite is an environment error with a rerun command. An assertion failure or an
      unexplained import/collection error remains a failure. A required test that never ran stays pending;
      a nonzero `test_command` still blocks merge. Document these outcomes in the environment guidance.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.sdd.scripts.worktree_sync import EXIT_TARGET, EXIT_TRANSPORT, SyncError, _git, in_sandbox, resolve_target  # worktree_sync.py:24, :51, :77, :130, :151
from parrot.sdd.scripts.native_claude_sandbox import BACKEND_ENV  # native_claude_sandbox.py:41
from parrot.sdd.scripts import worktree_environment as _we        # native_claude_sandbox.py:28 (package form)
from parrot.self_.doctor import DoctorCheck                       # doctor.py:43
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py — stdlib only (runs under python -S)
def repository_paths(cwd: Path) -> tuple[Path, Path | None]: ...            # :55 (root, common git dir)
def coder_evidence_dirs(root: Path, git_dir: Path | None) -> tuple[Path, ...]: ...  # :253
def protected_argv(cwd: Path, argv: Sequence[str], *, derive_pythonpath: bool = False) -> list[str]: ...  # :439
#   :476-478 "--ro-bind", "/", "/" ; :483-484 "--tmpfs", "/tmp" ; :511 "# Caches are disposable ..." ; :512-519 --setenv

# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py
BACKEND_ENV = "PARROT_SDD_SANDBOX_BACKEND"                                   # :41
def _canonical(path: Path) -> Path: ...                                      # :179
def _native_roots(cwd: Path) -> tuple[Path, Path, Path]: ...                 # :250 (worktree, common git, primary)
def native_sandbox_settings(cwd: Path, *, allowed_domains: Sequence[str] = (), include_sandbox: bool = True) -> dict[str, Any]: ...  # :610
#   :656 "network": {"allowAllUnixSockets": False, ...}; :657 "filesystem": {"allowWrite": ..., "denyWrite": ...}  — no read deny, no permissions key
def launch_backend(mode: str) -> str: ...                                    # :703
def launch_worker(...): ...                                                  # :1472; :1511 env[BACKEND_ENV] = launch_backend(mode)

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py (imports pydantic — never import it from worktree_environment)
EXIT_OK, EXIT_TARGET, EXIT_DIRTY, EXIT_LIVE, EXIT_TRANSPORT, EXIT_CONFLICT = 0, 2, 3, 4, 5, 6   # :24
class SyncError(Exception): ...                                              # :51 (.exit_code)
def _git(wt: Path, *args: str, timeout: int | None = None) -> subprocess.CompletedProcess[str]: ...  # :77
def in_sandbox() -> bool: ...                                                # :130 bool(os.environ.get(BACKEND_ENV))
def resolve_target(target: str) -> Path: ...                                 # :151 one registered non-primary linked worktree

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py
SIGNING_DEFERRED_KEY = "parrot-sdd.signingDeferred"                          # :17
def _require_host(action: str) -> None: ...                                  # :22
def _unset(wt: Path, key: str) -> None: ...                                  # :64 raises SyncError(EXIT_TARGET) on failure
def defer_signing(wt: Path) -> str | None: ...                               # :82 None and no write unless commit.gpgsign is true
def resign_deferred_commits(wt: Path) -> str | None: ...                     # :115; rewritten dict :159; update-ref :225; restore :229-231; return :233

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py
def disable(wt: Path) -> str: ...                                            # :139; :157 signed = resign_deferred_commits(wt)

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py
async def validate_review_checkpoint(checkpoint, *, worktree: Path) -> None: ...  # :668; :701 HEAD must equal implementation_head (unchanged by this feature)

# packages/ai-parrot/src/parrot/self_/doctor.py
class DoctorCheck(BaseModel): name: str; ok: bool; detail: str = ""; fix: str = ""; informational: bool = False  # :43
def _check_sdd(root: Path) -> list[DoctorCheck]: ...                         # :392; last line :413 checks.extend(_check_deny_rules(root))

# packages/ai-parrot/src/parrot/sdd/cli.py
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]                # :299; "worktree" → "push-protection" :316
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `navconfig_env_dir` | `repository_paths` | call; primary = git_dir.parent | `worktree_environment.py:55` |
| `worktree_env.main` | `resolve_target`, `in_sandbox` | call | `worktree_sync.py:151`, `:130` |
| `with-env` verb | `VERBS["worktree"]` | dict entry `("worktree_env", (), …)` | `cli.py:316` |
| denyRead / permissions | `native_sandbox_settings` | settings keys | `native_claude_sandbox.py:657` |
| PYTEST_ADDOPTS | `launch_worker` env | env assignment | `native_claude_sandbox.py:1511` |
| env mask | `protected_argv` | argv | `worktree_environment.py:511` |
| resign map | `resign_deferred_commits` | file before `update-ref` | `worktree_signing.py:225` |
| doctor checks | `_check_sdd` | append | `doctor.py:413` |

### Configuration References
- Claude Code settings keys (verified in the installed 2.1.353 binary's settings schema strings:
  "Paths denied for reading", "Paths to re-allow reading within denied regions"):
  `sandbox.filesystem.denyRead`; permission rule `Read(//abs/path/**)` (`//` = absolute filesystem path).
- `SANDBOX_RUNTIME`: set by Claude Code inside sandboxed Bash commands (observed in this session's environment).
- pytest 9.2.0: `-m` is `action="store"` (`_pytest/mark/__init__.py:110`), so a later `-m` replaces an
  earlier one; `-p` accumulates.

### Does NOT Exist (Anti-Hallucination)
- ~~a `requires_env` pytest marker or any `pytest11` entry point in ai-parrot~~ — none. (`requires_env` exists
  only as an unrelated toolkit-template field in `parrot/mcp/toolkit_seed.py`.)
- ~~a read-deny or `permissions` key in `native_sandbox_settings`~~ — the sandbox block sets only
  `allowWrite`/`denyWrite`, and there is no `permissions` key.
- ~~any env/ handling in `ensure_worktree`, `native_artifacts` or `/sdd-done`~~ — none.
- ~~`RESIGN_MAP_FILE` or any resign map file~~ — the map is a local variable today.
- ~~`_check_navconfig_env`, `_check_requires_env_plugin`, `_check_commit_signing` in doctor.py~~ — none
  (the ruff check `_check_ruff` at `doctor.py:567` already exists, FEAT-1052).
- ~~`SddConfig.worktree` / `link_paths`~~ — no such field, and none is planned.
- ~~`network.allowUnixSockets` in parrot's sandbox settings~~ — parrot sets only `allowAllUnixSockets: False`.
- ~~a stand-alone `parrot sdd worktree resign` verb~~ — re-signing runs only inside `push-protection disable`.
- ~~`parrot --version`~~ — tracked separately as issue:70dc17f6809c.

### Edit Sites (Blueprint Anchors)

Verified against: `33cd487a83`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `def protected_argv(cwd: Path, argv: Sequence[str], *, derive_pythonpath: bool = False) -> list[str]:` (add `navconfig_env_dir` + constant above it) | `worktree_environment.py:439` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `    # Caches are disposable and must not write into the shared host cache.` | `worktree_environment.py:511` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_env.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `        "push-protection": (` | `cli.py:316` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | `"filesystem": {"allowWrite": allow_write, "denyWrite": _denied_write_paths(root, git_dir)},` | `native_claude_sandbox.py:657` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | `    env[BACKEND_ENV] = launch_backend(mode)` | `native_claude_sandbox.py:1511` | 1 |
| `packages/ai-parrot/src/parrot/sdd/pytest_requires_env.py` | CREATE | — | — | — |
| `packages/ai-parrot/pyproject.toml` | MODIFY | `[project.entry-points."parrot.migrations"]` | `pyproject.toml:972` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` | MODIFY | `    proc = _git(wt, "update-ref", "HEAD", rewritten[old], old)` | `worktree_signing.py:225` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` | MODIFY | `    if not _effective_true(wt, SIGNING_DEFERRED_KEY):` (first line of `resign_deferred_commits` body, retry check after it) | `worktree_signing.py:136` | 1 |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `    checks.extend(_check_deny_rules(root))` | `doctor.py:413` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `When \`test_command\` in \`sdd/config.json\` is set` | `sdd-done.md:282` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `parrot sdd worktree push-protection disable "<worktree-path>" \|\| echo "⚠️  push-protection disable failed; push may be refused"` | `sdd-done.md:555` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `git -C "$WT" ls-files --others --exclude-standard -z` | `sdd-done.md:903` | 1 |
| `.agent/workflows/sdd-done.md` | MODIFY | same three anchors | `:281`, `:554`, `:902` | 1 each |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | `When \`test_command\` in \`sdd/config.json\` is set` / `` - `git -C <worktree> push origin <branch>` `` / `untracked leftovers (e.g. logs or scratch files a tool left behind) are parked under` | `SKILL.md:164`, `:221`, `:273` | 1 each |
| `.claude/agents/sdd-coder.md` | MODIFY | `` `## Validation Commands` with Bash: inside an attempt the harness turns a test command into a JSON `` | `sdd-coder.md:210` | 1 |
| `sdd/templates/task.md` | MODIFY | `## Validation Commands` | `task.md:279` | 1 |
| `sdd/CONVENTIONS.md` | MODIFY | `## Format, lint and test commands` | `CONVENTIONS.md:23` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/**` | MODIFY | regenerated by `python scripts/sdd/check_asset_sync.py --write` — never hand-edited | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Host-only operations refuse inside a sandbox exactly like `worktree_signing._require_host` (SyncError, exit 5).
- `worktree_environment.py` stays stdlib-only (the tmux child and the hook run it under `python -S`); the plugin
  imports only stdlib and pytest.
- Files written next to Git state use temp file + `os.replace`.
- Asset twins: edit the repo sources, then `python scripts/sdd/check_asset_sync.py --write`; `--check` must pass.
- The authoring paragraph (M6), verbatim in all three files: "A test that needs the navconfig `env/`
  credentials is marked `@pytest.mark.requires_env`. Workers never see `env/` and deselect marked tests;
  `/sdd-done` runs them on the host. Never list a marked test as a task's only Validation Command."

### Known Risks / Gotchas
- The `/sdd-done` session itself cannot read `env/` when its Claude Code sandbox is active (ai-parrot's
  `settings.local.json` denies `**/.env`). `with-env` then reports the marked tests "not run" and prints the
  exact command for the operator to run in a terminal or approve as one command outside the session sandbox;
  it never retries without the sandbox on its own (Q6).
- Interrupted `/sdd-done` between link and cleanup: Step 11's `--cleanup` and the next `linked_env` remove
  parrot links; `/env` in `info/exclude` keeps a leftover `env` symlink out of `git add` (a `.gitignore` rule
  `env/` does not match a symlink — verified). A worker reusing such a worktree still cannot read through
  the link: it resolves into the hidden directory.
- Plugin not loaded (ai-parrot absent from the test environment, `PYTEST_DISABLE_PLUGIN_AUTOLOAD`): with env/
  detected, the forced `-p` makes pytest refuse to start in the worker, which is loud; doctor warns ahead.
- Loading the plugin imports `parrot/__init__.py`, which sets `USER_AGENT` and `GRPC_ENABLE_FORK_SUPPORT` in
  `os.environ` for every pytest session where ai-parrot is installed.
- The `pytest11` entry point exists only after ai-parrot is reinstalled; until then the shared editable venv
  of this repository does not autoload it (tests load it explicitly with `-p`). Never `uv sync` in a worktree.
- The `pyproject.toml` edit is an exclusive task (dependency manifest).
- Re-sign at Step 3.5 needs the operator's gpg-agent unlocked at the start of `/sdd-done`, not at the push.
- Re-sign refusal (locked agent, `encoding`/`mergetag` header) keeps failing closed with no ref or config
  change (FEAT-1059); `/sdd-done` stops at Step 3.5 with nothing pushed.
- Secrets added to `env/` while a worker runs stay hidden: the whole directory is masked, not a file list.
- Tests that need `env/` but are not marked fail in the worker, as they would without this feature;
  repositories that already skip without `env/` keep working.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `pytest` | `>=8.0` (already declared, `pyproject.toml:891`) | plugin hook API; no new dependency |

---

## Consequences

<!-- decision-audit: input_digest=sha256:3fecb0b88842856f1476cb0fd33fc313ed2efe669972a83b4000cb468d04d9a8 evaluation_digest=sha256:a81351ad808a86cae3048b83ec5cc299bdb29706f88e9ec260f1eed175d639ab rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/foreign-repo-install-friction.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: commit-signing, navconfig, pytest, sandbox, sdd-install, worktree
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
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "commit-signing",
      "navconfig",
      "pytest",
      "sandbox",
      "sdd-install",
      "worktree"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/foreign-repo-install-friction.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a81351ad808a86cae3048b83ec5cc299bdb29706f88e9ec260f1eed175d639ab",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:3fecb0b88842856f1476cb0fd33fc313ed2efe669972a83b4000cb468d04d9a8",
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

- [x] Q6: When the session running `/sdd-done` cannot read `env/`, how do the `requires_env` tests run? —
  *Resolved in brainstorm*: the step reports them as "not run" (never ✅) and prints the exact command for the
  operator to run, either in a terminal or as one command they approve outside the session sandbox. It never
  retries without the sandbox on its own.
- [x] Q1: When does the env/ link exist? — *Resolved in brainstorm*: only while `/sdd-done` runs the tests on
  the host (created, used, removed); the worker never sees it.
- [x] Q1b: Config key or detection? — *Resolved in brainstorm*: detection for now; a config key is deferred.
- [x] Q2: What is hidden from the worker sandbox? — *Resolved in brainstorm*: the whole `env/`, not a file pattern.
- [x] Q3: How does a worker avoid credential-dependent tests? — *Resolved in brainstorm*: a pytest marker
  (`requires_env`) that workers deselect and `/sdd-done` runs.
- [x] Q4: SHA rewrite? — *Resolved in brainstorm*: keep FEAT-1059's deferred signing and recompute the evidence
  SHAs. (Spec: re-sign first so every later SHA is computed on the signed history; worker-era SHAs translated
  through the persisted, published map — §2.)
- [x] Q5: Hide the main checkout's `env/` from bwrap? — *Resolved in brainstorm*: yes, folded into Q2 (both backends).
- [x] Is signing mandatory? — *Resolved in brainstorm*: no, optional; not everyone configures Git to sign.
  Already true in FEAT-1059 (keyed off the user's own `commit.gpgsign`); this feature keeps it that way.
- [x] Old Q3 (`extra="forbid"` and a new config key): moot, no key is added.
- [x] Remove flowtask from ai-parrot? — *Resolved in brainstorm*: cancelled; the maintainer handles
  issue:d905ddd4cc1c himself.
- [x] Where does ruff come from in a foreign repo? — *Resolved in brainstorm*: doctor and documentation only; no
  new dependency.
- [x] env/ approach? — *Resolved in brainstorm*: make `env/` available to credential tests on the host only.
- [x] Commit-signing options? — *Resolved in brainstorm*: compare the three (A/B/C); A chosen.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: completed · Transcript: `sdd/state/FEAT-1073/design_research/`

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Make re-signing precede closeout evidence, or make closeout rewrite-aware (architecture) | CONFIRM | `/sdd-done` creates the lint commit, test report and close commit before Step 8; re-signing first puts all of them on the signed history. Rewriting committed notes or the content-addressed store is not done (Non-Goals); the map translates worker-era SHAs | §2 Overview, M5 |
| S2 | Make deferred re-sign recovery idempotent after config-restore failure (risk) | CONFIRM | verified: `update-ref` (:225) runs before `_unset` (:229-231), which can raise; a retry would sign again | M4 |
| S3 | Resolve env detection from the primary checkout; fail closed on ambiguity (architecture) | CONFIRM | doctor may run from a worktree; detection resolves the primary through `repository_paths`, and only a complete virtualenv is exempt | §2, M1, M7 |
| S4 | Prevent later Bubblewrap binds from punching through the env mask (risk) | CONFIRM | mount order is significant (`protected_argv` binds after `--ro-bind /`); mask goes after all binds and a writable bind inside env/ is refused | M2, AC3 |
| S5 | Treat transient env links as owned resources with collision refusal (api) | CONFIRM (partly) | lstat/no-follow, recorded identity and "remove only unchanged links" adopted. Refusing collisions rejected: ai-parrot tracks a file in env/, so every run would refuse; shadowed entries are reported instead. Restoring `info/exclude` rejected: it is shared by all worktrees, so removal races another run; one deduplicated `/env` line is harmless | M1 |
| S6 | Represent requires_env counts in the structured test report (api) | CONFIRM (reduced) | parsing a summary sentence is fragile; the plugin writes a JSON line to a file `with-env` names and summarizes. `RunReport`/test_scope are left unchanged (`test_command` runs bypass them) | M1, M3 |
| S7 | Fail closed when the requires_env plugin is unavailable (risk) | CONFIRM | `-p parrot.sdd.pytest_requires_env` in the worker's `PYTEST_ADDOPTS` makes pytest refuse to start without it; `-p` accumulates, unlike `-m` | §2, M2 |
| S8 | Centralize host test execution in one cleanup-owning command (architecture) | CONFIRM | `with-env` owns link, cleanup, process-group wait and the summary line; both test paths and all twins call it | M1, M5 |
| S9 | Add end-to-end safety tests for the combined lifecycle (testing) | CONFIRM | matrix folded into §4 (bwrap masking with real bwrap, pytester for the plugin and `with-env`); native read denial stays a settings-shape test (a live Claude session is out of CI) | §4 |

Summary: **9** confirmed · **0** rejected · **0** escalated (S5, S6 partly adopted, reasons above).

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/credential-tests.md` — create: the `requires_env` marker, what workers see, `with-env`, the
    "not run" report and how to run marked tests by hand.
  - `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` — update: env/ hiding in both backends; "Commit signing in
    worker worktrees" now re-signs at `/sdd-done` Step 3.5, the map and the PR table.
- **API modules**:
  - `parrot.sdd.scripts.worktree_env`
  - `parrot.sdd.pytest_requires_env`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph** (edges with evidence):
  - M2 → M1: imports `navconfig_env_dir` and `ENV_UNAVAILABLE_ENV` from `worktree_environment.py`.
  - M5 → M1: calls the `with-env` verb. M5 → M4: reads and copies the `RESIGN_MAP_FILE` the re-sign writes.
  - M6 → M3: names the `requires_env` marker.
  - M7 → M1 (`navconfig_env_dir`), M7 → M3 (module name).
  - M1, M3, M4 have no edges between them and run concurrently.
- **Shared files**: `worktree_environment.py` (M1 detection, M2 mask) → serialize M1 then M2.
  `packages/ai-parrot/src/parrot/sdd/_assets/` + `manifest.json` (M5 and M6 both regenerate) → serialize M5 and M6.
- **Exclusive resources**: the `pyproject.toml` entry point (M3) → `parallel: false`.
- **Cross-feature dependencies**: none in flight on `worktree_signing.py` (FEAT-1059 merged). Check open specs
  touching `native_claude_sandbox.py`, `worktree_environment.py` or `/sdd-done` before tasking.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-21 | Arturo Martinez (with Claude) | Initial draft from the accepted brainstorm and design research |
