---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd, launcher, worker, tmux, commit-signing, ledger-fix]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/claude-native-sandbox.md]
  api_modules: [parrot.flows.dev_loop.feature_launcher, parrot.sdd.scripts.worktree_signing, parrot.sdd.scripts.worktree_push_protection]
---

# Feature Specification: dev-loop feature launcher fixes 2 (commit signing, worker-slot count, `--env` transport)

**Feature ID**: FEAT-1059
**Date**: 2026-12-20
**Author**: /sdd-fix (agent:sdd-fix:9a9723f1), delegated spec authoring
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:debd8a961b52` (primary), `issue:4a3a57172fee`, `issue:db95496da0a5`, `issue:0f4cefcec41d`

> Ledger-driven fix. Drains `/sdd-fix` group `fixgroup:ac679573a279` (lane `sdd`, `max_severity` major). The parent
> specs FEAT-929 (`env-vars-sdd-worker-launch`) and FEAT-965 (delegated fix lane) are closed, so this is a new spec.
> Every issue was re-checked against `origin/dev` at `e53ddcdccc`: none is fixed.

---

## 1. Motivation & Business Requirements

### Problem Statement

Four open ledger issues, all in `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`:

1. **`issue:debd8a961b52` (major).** A user whose Git config sets `commit.gpgsign=true` cannot run a worker. The
   worker runs in the sandbox, which hides `~/.gnupg` and the agent socket, but the linked worktree inherits
   `commit.gpgsign=true`. The first commit (the `sdd: start FEAT-…` index stamp) fails with
   `gpg: skipped "<key>": No secret key` / `fatal: failed to write commit object`. Seen on 2026-12-17 for FEAT-1041,
   FEAT-1042 and FEAT-1043. Nothing in the launcher preflight or the docs mentions it. The workaround was
   `git -C <wt> config --worktree commit.gpgsign false` before the worker and
   `git rebase --exec 'git commit --amend --no-edit -S' …` before `/sdd-done`.
2. **`issue:4a3a57172fee` (minor).** `live_worker_sessions` (`feature_launcher.py:725`) counts a tmux session only
   when its start directory is inside the primary checkout (`:757`). `sdd/config.py:221` accepts an absolute
   `WORKTREE_BASE_PATH` outside the checkout. Every worker there is skipped, so `parrot sdd launch workers --json`
   reports every slot free and `/sdd-fix` can exceed `fix_max_workers`. `_existing_session` (`:710`) uses the same
   test for legacy session names.
3. **`issue:db95496da0a5` (minor).** In the tmux path of `_launch`, forwarded names are popped from `env` (`:1089`)
   before `PARROT_SDD_NOTIFY_DESKTOP` is built from `env` (`:1104`). So `--env DISPLAY=…` (or HOME, PATH,
   WAYLAND_DISPLAY, DBUS_SESSION_BUS_ADDRESS, XDG_RUNTIME_DIR) removes that key from the desktop-notification
   metadata, and completion notifications lose the display. The chained `set-environment -r NAME` (`:1129`) on PATH
   or HOME also leaves later windows of the worker session without PATH or HOME.
4. **`issue:0f4cefcec41d` (low).** Review notes on the env handoff: `read_env_handoff` (`:168`) does not check the
   parent directory (owner, mode 0700). `_handoff_parent` (`:134`) reads `XDG_RUNTIME_DIR` from `os.environ`, which
   may carry navconfig `.env` values, instead of the operator snapshot. `switch-client`/`attach-session -E`
   (`:850-857`) are used with no documented minimum tmux version. A bare `--env VALUE` typo is echoed as an invalid
   name. The `except BaseException` cleanup of the tmux path (`:1139`) can delete the handoff while a slow child is
   still starting (it fails closed).

### Goals
- **G1**: a worker launched for a user with `commit.gpgsign=true` can commit, and the branch `/sdd-done` pushes is
  signed again by the host. The signing key never enters the sandbox.
- **G2**: `parrot sdd launch workers` counts every live worker of this repository, wherever its worktree lives.
- **G3**: the desktop-notification metadata keeps the operator's display values when the same names are forwarded
  with `--env`, and later windows of the worker session keep PATH and HOME.
- **G4**: the env handoff is checked at its parent directory, placed from the operator snapshot, never echoes a
  mistyped secret, documents its tmux minimum, and is not deleted while a live child may still read it.

### Non-Goals (explicitly out of scope)
- Exposing `~/.gnupg`, `SSH_AUTH_SOCK` or a gpg-agent socket to the sandbox (the issue forbids it).
- Rewriting commits that are already on `origin` (that needs a force push).
- Deferred: a `parrot self doctor` check that reports `commit.gpgsign=true` — build it when a signing user misses the launch message.
- Deferred: a standalone `parrot sdd worktree signing` CLI verb — build it when re-signing is needed outside `push-protection disable` (every new `parrot sdd` helper also needs a release-smoke scenario).
- Deferred: naming the re-sign in `/sdd-done` Step 8 (`.claude/commands/sdd-done.md` and its twins) — those files are read-only to every worker seat, and the re-sign already runs inside the `push-protection disable` call Step 8 makes; edit them from a host session if the step text proves confusing.
- Deferred: a `tmux -V` preflight that refuses an old tmux — build it if a user reports a tmux older than 2.1.
- Deferred: reading `TMPDIR`/`TEMP`/`TMP` for the handoff directory from the operator snapshot — `_handoff_parent` keeps `tempfile.gettempdir()`; revisit if a navconfig `.env` is found to set them.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:4f538badaf5a4a9412c9d1303d480add7626f7f130dc6d9736027e6b43be9505 evaluation_digest=sha256:13129cfe8cea1186def2a3dafbc8ee28e0961396d9dd4ac33235b7c7d7859175 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Five changes, grouped by issue.

**Commit signing (G1, `issue:debd8a961b52`).** A new host-only module, `parrot/sdd/scripts/worktree_signing.py`:

- `defer_signing(wt)`: when the worktree's effective `commit.gpgsign` is true, it enables
  `extensions.worktreeConfig` (the way `worktree_push_protection.enable` does at `worktree_push_protection.py:125-127`),
  then writes `commit.gpgsign=false` and the marker `parrot-sdd.signingDeferred=true` into that worktree's
  `config.worktree` only. It then checks that the effective value is false. Coder sub-worktrees created from the
  worktree inherit its `config.worktree`, the same way they inherit the push guard. The worker cannot undo the
  deferral, because the native sandbox denies writes to its own `config.worktree` (`native_claude_sandbox.py:392`).
- `resign_deferred_commits(wt)`: when the marker is present, it rebuilds every commit of `HEAD` that no
  `refs/remotes/origin/*` ref reaches. Each one is recreated with `git commit-tree -S`: same tree, parents mapped to
  their rewritten versions, original author name, email and date, original message. The committer is the host
  identity, as `git commit --amend -S` would set it, so the signature matches the committer. Then one
  `git update-ref HEAD <new> <old>` moves `HEAD`, and the override and the marker are removed. Trees are reused
  as they are, so merge commits are recreated without re-merging, and the work tree and index are not touched.
  A signing failure raises before any ref or config value changes.
- `worktree_push_protection.disable()` calls `resign_deferred_commits` before it removes the push guard.
  `/sdd-done` Step 8 already runs `parrot sdd worktree push-protection disable` right before its push
  (`.claude/commands/sdd-done.md:555`) and stops when that command refuses. So the push carries signed commits with
  no change to the command text. If re-signing fails, the guard stays, the push is refused and the operator sees
  why: fail closed.
- `feature_launcher._launch` calls a new `_defer_commit_signing(worktree)` right after `_enable_push_protection`
  (`feature_launcher.py:1066`), for both hosts and for tmux and foreground launches. A refused push guard is only
  reported, but a failed deferral is fatal (`LaunchError(2)`): a worker that cannot commit must not start.

**Worker-slot count (G2, `issue:4a3a57172fee`).** `live_worker_sessions` and `_existing_session` count a session when
its start directory is inside the primary checkout **or inside one of the repository's registered worktrees**. The
worktree list comes once per call from the existing `_worktree_paths(primary)` (`feature_launcher.py:464`,
`git worktree list --porcelain`), through a new private helper `_repository_roots(primary)`. The issue suggests
comparing against the configured worktree root instead. That would also count another repository's workers when
several repositories share one exported absolute `WORKTREE_BASE_PATH`; registered worktrees cannot be shared.

**Desktop metadata and session environment (G3, `issue:db95496da0a5`).** In the tmux path of `_launch`,
`PARROT_SDD_NOTIFY_DESKTOP` is built from the operator snapshot *before* the forwarded names are popped, so it
carries the operator's values of its six keys. Forwarded values still never enter it, and the FEAT-929 decision
`worker-env-values-never-on-tmux-command-line`, which is about forwarded values, still holds. For a forwarded
`PATH` or `HOME` that the operator snapshot defines, the chained command becomes
`set-environment -t =<session>: NAME <operator value>` instead of `set-environment … -r NAME`. Every other forwarded
name keeps `-r`.

**Handoff hardening (G4, `issue:0f4cefcec41d`).**
- `read_env_handoff` checks the parent directory before it reads. The parent must be a real directory (not a
  symlink), owned by the current user, with no group or other permission bits, and its name must start with
  `parrot-sdd-env-`. Where `os.open in os.supports_dir_fd`, the file is opened and unlinked relative to the checked
  directory descriptor. Any failure gives the existing value-free `_handoff_unreadable()` error.
- `_handoff_parent` takes the operator snapshot and reads `XDG_RUNTIME_DIR` from it. `write_env_handoff(extra_env,
  base_env=None)` passes it through; `None` keeps today's `os.environ` behaviour for existing callers. `_launch`
  passes the snapshot it builds at `:1009`, taken before any key is removed.
- `parse_env_assignments`: an argument without `=` that is not a valid variable name is reported by its 1-based
  position only (`--env argument 2: invalid variable name (not shown; use NAME=VALUE or NAME)`), never by its
  text. A malformed name in `NAME=VALUE` keeps today's name-only message.
- The docstring of `_attach_session` records the tmux minimum. `attach-session -E` needs tmux 2.1 or later (tmux
  `CHANGES`, section "CHANGES FROM 2.0 TO 2.1": "'update-environment' understands '-E' when attach-session is used
  on an already attached client"). `CHANGES` records no version for `switch-client -E`; it works on tmux 3.4, the
  version the launcher runs with today.
- Cleanup: once `tmux new-session` has returned success, the child owns the handoff. The `except BaseException`
  path removes it only when the session was not created, no longer exists, or has a dead pane
  (`_dead_worker_status(name) is not None`). An interrupt while a live child is still starting leaves the file to
  the child, which reads it and deletes it.

**Docs.** The wiki page that documents worker launch and `--env` is updated to match.

### Component Diagram
```
launch worker ──► _launch ──► _enable_push_protection            (unchanged, non-fatal)
                     ├─────► _defer_commit_signing ──► worktree_signing.defer_signing ──► <wt>/config.worktree
                     └─────► tmux path: desktop metadata from snapshot · PATH/HOME restore · handoff cleanup rule

/sdd-done Step 8 ──► push-protection disable ──► worktree_signing.resign_deferred_commits ──► update-ref HEAD
                                             └─► unset remote.origin.pushurl              (unchanged)

launch workers ──► live_worker_sessions ──► _repository_roots(primary) = primary + _worktree_paths(primary)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `feature_launcher._launch` | modifies | calls `_defer_commit_signing`; tmux-path env and cleanup fixes |
| `worktree_push_protection.disable` | modifies | re-signs deferred commits before removing the guard |
| `worktree_sync._git` / `SyncError` / `in_sandbox` / `EXIT_*` | uses | Git runner, error type and host check of the new module |
| `feature_launcher._worktree_paths` | uses | registered worktrees for session membership |
| `launch_cli.workers` (`launch_cli.py:142`) | unchanged caller | receives the corrected count |

### Data Models
None. Like `worktree_push_protection`, the new functions return operator-facing strings and raise `SyncError`.

### New Public Interfaces
`parrot.sdd.scripts.worktree_signing.defer_signing`, `resign_deferred_commits` and `SIGNING_DEFERRED_KEY` (Module 1).
`feature_launcher.write_env_handoff` gains an optional `base_env` keyword (Module 6).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: worktree signing | R7 | `worktree_sync._git` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:77`; `SyncError` — `worktree_sync.py:51`; `in_sandbox` — `worktree_sync.py:130`. Nothing defers or restores signing: Does NOT Exist `parrot.sdd.scripts.worktree_signing` (query: `grep -rni gpgsign packages/ai-parrot/src/parrot/sdd packages/ai-parrot/src/parrot/flows` → no match) | G1, AC1, AC3 | 1 module, 2 public functions, 1 constant | ~130 |
| M2: re-sign in push-protection disable | R6 | `disable` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py:138` | G1, AC4 | one call + message join | ~6 |
| M3: launcher signing deferral | R6 | `_enable_push_protection` pattern — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:934`; call site `feature_launcher.py:1066` | G1, AC2 | one private helper + one call | ~20 |
| M4: worker-session membership | R2 | `_worktree_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:464` | G2, AC5, AC6 | one private helper, two call sites | ~12 |
| M5: tmux env transport fixes | R7 | `_dead_worker_status` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:772`; `tmux_session_exists` — `feature_launcher.py:715`. Does NOT Exist: a session-env restore for forwarded names (query: `grep -n set-environment packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` → only the `-r` form at `:1129`) | G3, G4, AC7, AC8, AC9 | reorder, restore branch, cleanup rule | ~25 |
| M6: handoff hardening | R7 | `_handoff_unreadable` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:163`; `_discard_env_handoff` — `feature_launcher.py:225`. Does NOT Exist: a parent-directory check in `read_env_handoff` (query: `grep -n dir_fd packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` → no match) | G4, AC10, AC11, AC12, AC13 | parent check, snapshot parameter, positional message, docstring | ~35 |
| M7: documentation | R6 | `### Worker environment variables (--env)` — verified: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md:136` | G1–G4, AC15 | page edits | 0 |

Totals: 7 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 3 · new 3 · deferred 5 · est. new LOC 228

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes
  back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: worktree signing | yes | signatures, marker key, commit range, `commit-tree -S` rebuild, exit codes fixed in the skeleton | — |
| M2: re-sign in disable | yes | call order and failure semantics fixed | — |
| M3: launcher signing deferral | yes | helper contract, call position, fatal exit 2 fixed | — |
| M4: worker-session membership | yes | helper contract and both call sites fixed | — |
| M5: tmux env transport fixes | yes | reorder, restore names (PATH, HOME), cleanup condition fixed | — |
| M6: handoff hardening | yes | parent-check rules, `base_env` keyword, message text fixed | — |
| M7: documentation | yes | page and the five facts to document fixed | — |

### Module 1: worktree signing
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` (new), `packages/ai-parrot/tests/sdd/test_worktree_signing.py` (new)
- **Responsibility**: defer commit signing in one linked worktree before a sandboxed worker starts, and re-sign
  the worker's unpushed commits on the host before the branch is pushed.
- **Depends on**: `parrot.sdd.scripts.worktree_sync` (existing).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py  (new)
  """Defer and restore commit signing for one SDD linked worktree (host only).

  A sandboxed worker cannot reach the operator's signing key (~/.gnupg and agent sockets stay hidden), but a
  linked worktree inherits commit.gpgsign=true. The worker launcher defers signing in that worktree's
  config.worktree; push-protection disable re-signs the unpushed commits on the host before the push.
  """
  from parrot.sdd.scripts.worktree_sync import EXIT_TARGET, EXIT_TRANSPORT, SyncError, _git, in_sandbox  # verified: worktree_sync.py:24,51,77,130

  SIGNING_DEFERRED_KEY = "parrot-sdd.signingDeferred"

  def defer_signing(wt: Path) -> str | None:
      """Defer commit signing in wt when its effective commit.gpgsign is true.

      Reads "git -C wt config --type=bool commit.gpgsign" first: anything but true (including a Git error, e.g.
      wt is not a repository) returns None and writes nothing. When the marker is already set, returns
      "commit signing already deferred". Otherwise sets extensions.worktreeConfig=true if it is not effectively
      true, writes commit.gpgsign=false and SIGNING_DEFERRED_KEY=true with "git config --worktree", and verifies
      the effective commit.gpgsign is now false.

      Returns:
          None when signing is not required, else an operator-facing summary.

      Raises:
          SyncError: EXIT_TRANSPORT inside a sandbox (in_sandbox()); EXIT_TARGET when wt is the primary checkout
              (--git-dir equals --git-common-dir), a git config write fails, or the effective value is still true
              afterwards. Never writes commit.gpgsign outside config.worktree.
      """

  def resign_deferred_commits(wt: Path) -> str | None:
      """Re-sign the unpushed commits of wt and restore its signing configuration.

      Without SIGNING_DEFERRED_KEY in wt's config, returns None and writes nothing. Otherwise takes
      "git rev-list --topo-order --reverse --parents HEAD --not --remotes=origin"; for each commit, in that order,
      reads the raw object ("git cat-file commit") and creates its replacement with
      "git commit-tree -S <tree> -p <mapped parent>..." (message on stdin, GIT_AUTHOR_NAME / GIT_AUTHOR_EMAIL /
      GIT_AUTHOR_DATE from the original author header, committer from the host configuration). A parent that was
      not rewritten keeps its SHA. After the last commit, moves HEAD with "git update-ref HEAD <new> <old>", then
      unsets commit.gpgsign and SIGNING_DEFERRED_KEY in config.worktree. With no unpushed commit, only the
      configuration is restored.

      Returns:
          None when signing was never deferred, else a summary such as "re-signed 3 commit(s)".

      Raises:
          SyncError: EXIT_TRANSPORT inside a sandbox; EXIT_TARGET when a commit-tree -S fails (no key, locked
              agent), a commit carries an encoding or mergetag header, or update-ref refuses because HEAD moved.
              On any refusal no ref and no config value has changed.
      """
  ```

### Module 2: re-sign in push-protection disable
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py` (modifies `:19`, `:138`)
- **Responsibility**: re-sign deferred commits before the host removes the push guard.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py  (modifies :19 imports, :138 disable)
  from parrot.sdd.scripts.worktree_signing import resign_deferred_commits

  def disable(wt: Path) -> str:  # verified: worktree_push_protection.py:138
      """Remove the worktree-local push URL so the host can push this worktree's branch again.

      After the host and common-push-URL checks, and before the push URL is removed, calls
      resign_deferred_commits(wt). Its SyncError propagates unchanged, so push protection stays enabled and the
      push is refused. When it returns a summary, the returned message is "<summary>; <push protection message>";
      without a marker the behaviour and messages are exactly as before.
      """
  ```

### Module 3: launcher signing deferral
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (modifies `:934`, `:1066`)
- **Responsibility**: defer signing on the host before the worker starts; refuse to start a worker that could not
  commit.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py  (new helper after :934 _enable_push_protection)
  def _defer_commit_signing(worktree: Path) -> str | None:
      """Defer commit signing in the worker worktree (worktree_signing.defer_signing), host only.

      Imports parrot.sdd.scripts.worktree_signing inside the function, like _enable_push_protection (:939-940),
      because the tmux child runs this file under python -S.

      Returns:
          None when signing is not required; otherwise the line "launch-worker: commit.gpgsign=true: signing
          deferred in this worktree (the sandbox cannot reach your key); 'parrot sdd worktree push-protection
          disable' re-signs the worker's commits before /sdd-done pushes" (or the already-deferred summary
          prefixed "launch-worker: ").

      Raises:
          LaunchError: exit 2 with the SyncError / OSError text when signing is required but could not be deferred.
      """

  # _launch, right after the print of _enable_push_protection(worktree) (:1066):
  #     signing = _defer_commit_signing(worktree); print it on stderr when it is not None
  ```

### Module 4: worker-session membership
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (modifies `:464`, `:710`, `:757`)
- **Responsibility**: decide whether a tmux session belongs to this repository from the primary checkout and the
  registered worktrees.
- **Depends on**: existing `_worktree_paths`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py  (new helper after :464 _worktree_paths)
  def _repository_roots(primary: Path) -> tuple[Path, ...]:
      """Resolved primary checkout plus every registered worktree of its repository.

      Calls _worktree_paths(primary) (:464) once; a path that cannot be resolved is skipped. When Git fails,
      _worktree_paths returns [] and the result is (primary.resolve(),), which is today's behaviour.
      """

  # live_worker_sessions (:725): compute the roots once; a session counts when
  #     any(session_path.resolve().is_relative_to(root) for root in roots)   (replaces :757)
  # _existing_session (:698): the legacy session is reused under the same rule   (replaces :710)
  ```

### Module 5: tmux env transport fixes
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (modifies `:1089`–`:1142`)
- **Responsibility**: operator values in the desktop metadata, PATH/HOME kept in later session windows, handoff
  cleanup only when the child cannot read it.
- **Depends on**: none (same file as M3, M4 and M6).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
  _SESSION_RESTORED_NAMES: tuple[str, ...] = ("PATH", "HOME")
  """Forwarded names whose operator value is set in the new session instead of being removed (later windows)."""

  # _launch tmux path:
  # 1. Build the PARROT_SDD_NOTIFY_DESKTOP mapping from env BEFORE the loop at :1089 pops the forwarded names,
  #    i.e. from the operator snapshot; the forwarded values (extra_env) never enter it.
  # 2. At :1126-1129, for a forwarded name in _SESSION_RESTORED_NAMES that the snapshot defines, chain
  #    (";", "set-environment", "-t", f"={name}:", <NAME>, <snapshot value>); every other forwarded name keeps
  #    (";", "set-environment", "-t", f"={name}:", "-r", <NAME>).
  # 3. Record whether _require(_run(command, ...)) at :1134 succeeded. In the except BaseException block at :1139,
  #    discard the handoff only when new-session did not succeed, or not tmux_session_exists(name), or
  #    _dead_worker_status(name) is not None.
  ```

### Module 6: handoff hardening
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (modifies `:96`, `:106`, `:134`,
  `:144`, `:168`, `:846`, `:1009`, `:1093`)
- **Responsibility**: parent-directory check, snapshot-based placement, no echo of a malformed bare argument, tmux
  minimum documented.
- **Depends on**: none (same file as M3, M4 and M5).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
  def _check_env_name(name: str, *, position: int | None = None) -> None:  # verified: :96
      """Raise LaunchError(2) for a malformed or reserved name.

      With position (a bare argument that has no "="), a malformed argument is reported as
      "--env argument <position>: invalid variable name (not shown; use NAME=VALUE or NAME)" and its text never
      appears in the message. Reserved names are still named (they are valid names).
      """

  def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]:  # verified: :106
      """Unchanged contract; passes the 1-based position of each bare argument to _check_env_name."""

  def _handoff_parent(extra_env: Mapping[str, str], base_env: Mapping[str, str]) -> str:  # verified: :134
      """Pick the handoff directory; XDG_RUNTIME_DIR is read from base_env, never from os.environ."""

  def write_env_handoff(extra_env: Mapping[str, str], base_env: Mapping[str, str] | None = None) -> Path:  # verified: :144
      """Unchanged contract; base_env (None means os.environ) is the snapshot _handoff_parent reads."""

  def read_env_handoff(path: Path) -> dict[str, str]:  # verified: :168
      """Also refuses (_handoff_unreadable(), exit 2, nothing applied) when the parent of path is not a real
      directory, is a symlink, is not owned by the current user, has any 0o077 mode bit, or its name lacks the
      "parrot-sdd-env-" prefix. Where os.open in os.supports_dir_fd, the file is opened and unlinked relative to
      the checked directory descriptor."""

  def _attach_session(name: str) -> int:  # verified: :846
      """Docstring gains: attach-session -E needs tmux >= 2.1 (CHANGES "2.0 TO 2.1"); CHANGES records no version
      for switch-client -E, which is verified on tmux 3.4."""

  # _launch: keep the snapshot built at :1009 (before any key is removed) and pass it as
  #     write_env_handoff(extra_env, base_env=<snapshot>)   (:1093)
  ```

### Module 7: documentation
- **Path**: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` (modifies `:69`, `:136`–`:180`)
- **Responsibility**: document what changes for operators.
- **Depends on**: Modules 1–6 (describes their behaviour).
- **Content**: (1) a "Commit signing" paragraph: with `commit.gpgsign=true` the launcher defers signing in the
  worktree's `config.worktree`, the key never enters the sandbox, `push-protection disable` (run by `/sdd-done`)
  re-signs the unpushed commits and refuses, leaving the guard in place, when it cannot sign; commits already on
  origin are not rewritten. (2) The notification paragraph at `:69-71`: the operator's values are captured even
  when the same name is forwarded; forwarded values never are. (3) The transport paragraph at `:175-178`:
  forwarded PATH/HOME keep the operator's value in the session; the parent directory of the handoff is checked; a
  live child keeps its handoff when the launcher is interrupted. (4) The tmux minimum (2.1 for
  `attach-session -E`). (5) Invalid bare `--env` arguments are reported by position, not text.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_defer_signing_noop_without_gpgsign` | M1 | effective `commit.gpgsign` unset/false → `None`, `config.worktree` unchanged |
| `test_defer_signing_writes_only_worktree_config` | M1 | primary and sibling worktree still read `true`; the feature worktree reads `false`; marker set; idempotent second call |
| `test_defer_signing_refuses_primary_and_sandbox` | M1 | primary checkout → `SyncError(2)`; `BACKEND_ENV` set → `SyncError(5)` |
| `test_resign_rewrites_only_unpushed_commits` | M1 | ssh-format signing key; pushed commits keep their SHA; every rewritten commit has a `gpgsig` header, same tree, author and message; a merge commit keeps two parents; work tree clean; override and marker removed |
| `test_resign_noop_without_marker` | M1 | no marker → `None`, HEAD unchanged |
| `test_resign_failure_rewrites_nothing` | M1 | unusable signing key → `SyncError(2)`; HEAD, override and marker unchanged |
| `test_disable_resigns_before_removing_guard` | M2 | deferred worktree: `disable` returns the joined message, commits signed, push URL removed |
| `test_disable_keeps_guard_when_resign_fails` | M2 | signing failure → `SyncError`; `remote.origin.pushurl=no_push` still effective |
| `test_launch_defers_commit_signing_before_worker` | M3 | event order upstream → summary → protect → signing → worker; the line is printed |
| `test_launch_refuses_worker_when_signing_cannot_be_deferred` | M3 | `defer_signing` raises → `LaunchError` exit 2; no worker started |
| `test_live_worker_sessions_counts_registered_worktrees` | M4 | session in a registered worktree outside the primary counts; foreign and dead sessions do not |
| `test_existing_session_reuses_legacy_session_in_registered_worktree` | M4 | legacy `sdd-FEAT-768` rooted in a registered outside worktree is reused |
| `test_tmux_desktop_metadata_keeps_operator_values` | M5 | forwarded `DISPLAY=:9`, operator `:7` → metadata has `:7`; no argv item contains `:9` |
| `test_tmux_session_restores_operator_path_and_home` | M5 | forwarded PATH/HOME → `set-environment NAME <operator value>`, no `-r PATH`/`-r HOME`; others keep `-r` |
| `test_detach_interrupt_keeps_handoff_for_live_child` | M5 | `KeyboardInterrupt` during `_await_worker_start` with a live pane → handoff still on disk |
| `test_detach_dead_pane_discards_handoff` | M5 | dead pane → handoff removed |
| `test_read_env_handoff_refuses_unsafe_parent` | M6 | symlinked, group-accessible or unprefixed parent → exit 2, nothing applied |
| `test_handoff_parent_reads_runtime_dir_from_snapshot` | M6 | snapshot `XDG_RUNTIME_DIR` wins over a different `os.environ` value |
| `test_parse_env_assignments_bare_invalid_argument_not_echoed` | M6 | `["ok=1", "sk-secret-123"]` → exit 2, message names `argument 2`, never the text |
| `test_worker_environment_techwiki` (extended) | M7 | `parrot sdd techwiki check` passes for this spec too |

> Ladder L9 note: the rows for M2, M3, M4 and M7 are deliberate. Those modules change behaviour at existing sites
> (a refusal path, a fatal launch branch, a membership rule, a documentation check), and each row pins a regression
> one of the four issues reports.
>
> Existing tests change where they encode the old behaviour: the `live_worker_sessions` fake runner must answer
> `git worktree list --porcelain`, and `test_tmux_launch_hands_off_env_without_argv_or_client_env` asserts the
> operator's `DISPLAY` in the metadata instead of its absence.

### Integration Tests

| Test | Description |
|---|---|
| `test_resign_rewrites_only_unpushed_commits` | real temporary repository, bare origin, linked worktree and ssh-format signing key end to end |
| `test_disable_resigns_before_removing_guard` | push protection enabled by `enable`, signing deferred, then `disable`, then a real `git push` to the bare origin |

### Validation Contract

> FEAT-699. Explicit pytest operands that gate this feature in every tier.

tests:
- packages/ai-parrot/tests/sdd/test_worktree_signing.py
- tests/sdd_scripts/test_worktree_push_protection.py
- packages/ai-parrot/tests/sdd/test_sdd_launch.py
- packages/ai-parrot/tests/sdd/test_sdd_launch_env.py
markers: none

### Validation Notes

> From a worktree, prefix every run with `PYTHONPATH=packages/ai-parrot/src`: the shared venv is editable-installed
> against the main checkout.

### Test Data / Fixtures
```python
# Real temporary Git: bare origin + primary clone + linked worktree, as in
# tests/sdd_scripts/test_worktree_push_protection.py::repo (lines 24-44). Isolate from the operator's config with
# monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig")) and GIT_CONFIG_NOSYSTEM=1, then sign with:
#   ssh-keygen -q -t ed25519 -N "" -f <tmp>/signing_key
#   git config gpg.format ssh; git config user.signingkey <tmp>/signing_key; git config commit.gpgsign true
# Skip (pytest.skip) when ssh-keygen is missing or git < 2.34.
```

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

- [ ] **AC1**: with `commit.gpgsign=true` effective in a linked worktree, `defer_signing` leaves the effective value
      `false` in that worktree only. The primary checkout and a sibling worktree still read `true`, and the common
      `.git/config` gains nothing but `extensions.worktreeConfig=true`.
- [ ] **AC2**: `parrot sdd launch worker` prints the deferral line before the worker starts when signing is required,
      prints nothing about signing otherwise, and exits 2 without starting a worker when signing is required but
      cannot be deferred.
- [ ] **AC3**: `resign_deferred_commits` re-signs exactly the commits of `HEAD` that no `refs/remotes/origin/*` ref
      reaches. Each rewritten commit has a `gpgsig` header and keeps its tree, author and message; merge commits
      keep their parent count; pushed commits keep their SHA; the work tree stays clean; the override and the marker
      are gone afterwards.
- [ ] **AC4**: `worktree_push_protection.disable` re-signs before it removes `remote.origin.pushurl`. When signing
      fails it raises `SyncError` (exit 2) and HEAD, the override and the push guard are unchanged. Without the
      marker, `disable` behaves exactly as before.
- [ ] **AC5**: `live_worker_sessions` counts a live `sdd-` session whose start directory is a registered worktree
      outside the primary checkout, and still skips other repositories' sessions and dead panes.
- [ ] **AC6**: `_existing_session` reuses a live legacy `sdd-<FEAT-ID>` session rooted in such a worktree.
- [ ] **AC7**: with `--env DISPLAY=:9` and operator `DISPLAY=:7`, `PARROT_SDD_NOTIFY_DESKTOP` contains
      `"DISPLAY": ":7"` and no `new-session` argument contains `:9`.
- [ ] **AC8**: for a forwarded PATH or HOME that the operator snapshot defines, the `new-session` command chains
      `set-environment -t =<session>: PATH <operator value>` (same for HOME) and no `-r PATH`/`-r HOME`; other
      forwarded names keep `-r`.
- [ ] **AC9**: an exception raised after `tmux new-session` succeeded leaves the handoff in place while the session's
      pane is alive, and removes it when the pane is dead or the session is gone. A failure before or at
      `new-session` still removes it.
- [ ] **AC10**: `read_env_handoff` refuses (exit 2, value-free message, nothing applied) a handoff whose parent is a
      symlink, is not owned by the user, has any group or other permission bit, or lacks the `parrot-sdd-env-`
      prefix.
- [ ] **AC11**: `write_env_handoff(..., base_env=...)` places the handoff under the snapshot's `XDG_RUNTIME_DIR`
      even when `os.environ` holds a different value; with `base_env=None` the behaviour is unchanged.
- [ ] **AC12**: `parse_env_assignments(["ok=1", "sk-secret-123"], {})` raises exit 2 with a message that names
      `argument 2` and does not contain `sk-secret-123`.
- [ ] **AC13**: the docstring of `_attach_session` names tmux 2.1 as the minimum for `attach-session -E` and cites
      the CHANGES entry.
- [ ] **AC14**: every test in the Validation Contract passes, and `ruff check` is clean on every changed file.
- [ ] **AC15**: the wiki page documents the five facts listed in Module 7, and
      `parrot sdd techwiki check --spec sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md --root .` passes.
- [ ] **AC16**: no public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verified against `origin/dev` at `e53ddcdccc`.

### Verified Imports
```python
from parrot.sdd.scripts.worktree_sync import EXIT_OK, EXIT_TARGET, EXIT_TRANSPORT, SyncError, _git, in_sandbox  # verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:24,51,77,130
from parrot.sdd.scripts.worktree_sync import BACKEND_ENV  # imported there at worktree_sync.py:17; tests use worktree_sync.BACKEND_ENV
from parrot.sdd.scripts import worktree_push_protection  # verified: feature_launcher.py:940 (lazy, host only)
from parrot.flows.dev_loop import feature_launcher as launcher  # verified: packages/ai-parrot/tests/sdd/test_sdd_launch.py:16
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py
EXIT_OK, EXIT_TARGET, EXIT_DIRTY, EXIT_LIVE, EXIT_TRANSPORT, EXIT_CONFLICT = 0, 2, 3, 4, 5, 6  # line 24
class SyncError(Exception):  # line 51
    def __init__(self, exit_code: int, message: str) -> None: ...  # line 54
def _git(wt: Path, *args: str, timeout: int | None = None) -> subprocess.CompletedProcess[str]: ...  # line 77 (text=True, capture_output=True)
def in_sandbox() -> bool: ...  # line 130 (bool(os.environ.get(BACKEND_ENV)))

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py
NO_PUSH = "no_push"; _PUSHURL = "remote.origin.pushurl"
def _require_host(action: str) -> None: ...  # line 44
def _common_config(wt: Path) -> Path: ...  # line 59 (raises SyncError for the primary checkout)
def _worktree_config_enabled(wt: Path) -> bool: ...  # line 73
def enable(wt: Path) -> str: ...  # line 100 (steps at 125-127 set extensions.worktreeConfig, then the --worktree push URL)
def disable(wt: Path) -> str: ...  # line 138
def main(argv: Sequence[str] | None = None) -> int: ...  # line 164

# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
class LaunchError(Exception):  # line 59; __init__(self, exit_code: int, message: str)
def _check_env_name(name: str) -> None: ...  # line 96
def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]: ...  # line 106
def _handoff_parent(extra_env: Mapping[str, str]) -> str: ...  # line 134
def write_env_handoff(extra_env: Mapping[str, str]) -> Path: ...  # line 144
def _handoff_unreadable() -> LaunchError: ...  # line 163
def read_env_handoff(path: Path) -> dict[str, str]: ...  # line 168
def _discard_env_handoff(path: Path) -> None: ...  # line 225
def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]: ...  # line 249
def _worktree_paths(primary: Path) -> list[Path]: ...  # line 464 (git worktree list --porcelain; [] on failure)
def _session_path(name: str) -> Path | None: ...  # line 688
def _existing_session(primary: Path, ref: FeatureRef) -> str: ...  # line 698
def tmux_session_exists(name: str) -> bool: ...  # line 715
def live_worker_sessions(primary: Path) -> list[str]: ...  # line 725
def _dead_worker_status(name: str) -> str | None: ...  # line 772
def _await_worker_start(name: str) -> None: ...  # line 816
def _attach_session(name: str) -> int: ...  # line 846
def _enable_push_protection(worktree: Path) -> str: ...  # line 934 (lazy import at 939-940; SyncError becomes "push protection skipped")
def launch(key: str, *, tmux: bool, detach: bool, sandbox: str | None, allowed_domains: Sequence[str], no_upstream: bool, claude_args: Sequence[str], base_env: Mapping[str, str] | None = None, gh_token: bool = True, host: Literal["claude", "google"] = "claude", extra_env: Mapping[str, str] | None = None) -> int: ...  # line 948
def _launch(...same keywords...) -> int: ...  # line 981; snapshot env built at 1009; tmux path 1085-1143
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `worktree_signing.defer_signing` | `worktree_sync._git` | function call | `worktree_sync.py:77` |
| `worktree_signing.resign_deferred_commits` | `worktree_push_protection.disable` | called first in `disable` | `worktree_push_protection.py:138` |
| `feature_launcher._defer_commit_signing` | `_launch` | call after `_enable_push_protection` | `feature_launcher.py:1066` |
| `feature_launcher._repository_roots` | `_worktree_paths` | function call | `feature_launcher.py:464` |
| `/sdd-done` Step 8 | `push-protection disable` | existing CLI call, unchanged | `.claude/commands/sdd-done.md:555` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.sdd.scripts.worktree_signing`~~ — created by Module 1; nothing in `parrot/sdd` or `parrot/flows` mentions `gpgsign` today.
- ~~`parrot sdd worktree signing`~~ — no CLI verb is added (Non-Goals).
- ~~`feature_launcher._defer_commit_signing`~~, ~~`feature_launcher._repository_roots`~~, ~~`feature_launcher._SESSION_RESTORED_NAMES`~~ — created by Modules 3, 4 and 5.
- ~~`worktree_environment.worktree_root`~~ — only the private `_worktree_root` exists (`worktree_environment.py:203`); this spec does not use it (the file is a sandbox control file).
- ~~a parent-directory check in `read_env_handoff`~~ — `grep -n dir_fd feature_launcher.py` finds nothing.
- ~~`git rebase --exec 'git commit --amend -S'`~~ — not used: it linearises merges and re-applies patches; `commit-tree -S` reuses trees.
- ~~a `--sign` flag on `push-protection disable`~~ — re-signing is automatic when the marker exists.

### Edit Sites (Blueprint Anchors)

Verified against: `e53ddcdccc`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_worktree_signing.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py` | MODIFY | `from parrot.sdd.scripts.worktree_sync import (` | `worktree_push_protection.py:19` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py` | MODIFY | `def disable(wt: Path) -> str:` | `worktree_push_protection.py:138` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def _check_env_name(name: str) -> None:` | `feature_launcher.py:96` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]:` | `feature_launcher.py:106` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def _handoff_parent(extra_env: Mapping[str, str]) -> str:` | `feature_launcher.py:134` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def write_env_handoff(extra_env: Mapping[str, str]) -> Path:` | `feature_launcher.py:144` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def read_env_handoff(path: Path) -> dict[str, str]:` | `feature_launcher.py:168` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def _worktree_paths(primary: Path) -> list[Path]:` | `feature_launcher.py:464` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `if path is not None and path.resolve().is_relative_to(primary.resolve()):` | `feature_launcher.py:710` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `in_primary = session_path.resolve().is_relative_to(primary)` | `feature_launcher.py:757` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def _attach_session(name: str) -> int:` | `feature_launcher.py:846` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def _enable_push_protection(worktree: Path) -> str:` | `feature_launcher.py:934` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `env = dict(os.environ if base_env is None else base_env)` followed by `for key_to_clear in tuple(env):` | `feature_launcher.py:1009` | 3 (unique with the second line) |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `print(_enable_push_protection(worktree), file=sys.stderr)` | `feature_launcher.py:1066` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `for forwarded in extra_env:  # never transmit a forwarded name through the tmux client or -e pairs` | `feature_launcher.py:1089` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `handoff = write_env_handoff(extra_env) if extra_env else None` | `feature_launcher.py:1093` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `env["PARROT_SDD_NOTIFY_DESKTOP"] = json.dumps({name: env[name] for name in desktop_keys if name in env})` | `feature_launcher.py:1104` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `command.extend((";", "set-environment", "-t", f"={name}:", "-r", forwarded))` | `feature_launcher.py:1129` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `_require(_run(command, cwd=worktree, env=env))` | `feature_launcher.py:1134` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `except BaseException:` followed by `if handoff is not None:` | `feature_launcher.py:1139` | 2 (unique with the second line) |
| `packages/ai-parrot/tests/sdd/test_sdd_launch.py` | MODIFY | `def _restore_sandbox_mode(monkeypatch: pytest.MonkeyPatch) -> None:` | `test_sdd_launch.py:23` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch.py` | MODIFY | `def test_live_worker_sessions_filters_repo_and_dead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:` | `test_sdd_launch.py:1107` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch.py` | MODIFY | `def test_launch_enables_push_protection_before_worker(` | `test_sdd_launch.py:1532` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | `def test_parse_env_assignments_rejects_invalid_names(raw: str, shown: str) -> None:` | `test_sdd_launch_env.py:69` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | `def test_read_env_handoff_refuses_unsafe_files(` | `test_sdd_launch_env.py:183` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | `def _host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, session: bool \| None) -> Path:` | `test_sdd_launch_env.py:268` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | `def test_tmux_launch_hands_off_env_without_argv_or_client_env(` | `test_sdd_launch_env.py:349` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | `def test_worker_environment_techwiki() -> None:` | `test_sdd_launch_env.py:593` | 1 |
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | `The launch captures only PATH, HOME, DISPLAY, WAYLAND_DISPLAY,` | `claude-native-sandbox.md:69` | 1 |
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | `### Worker environment variables (--env)` (with backticks around --env) | `claude-native-sandbox.md:136` | 1 |
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | `excluded from every tmux client the launcher creates (probes, polls, new-session,` | `claude-native-sandbox.md:175` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- **Host-only lazy import.** `feature_launcher.py` runs as the tmux child under `python -S` (module docstring,
  `:1-5`), so any `parrot` import used only on the host goes inside the function, like `_enable_push_protection`
  (`:939-940`). Never import `worktree_signing` at module top.
- **Git through `worktree_sync._git`** with argument lists, never a shell; refusals are `SyncError` with the
  `worktree_sync` exit codes (2 target, 5 sandbox), as `worktree_push_protection` does.
- **Write only `config.worktree`** with `git config --worktree`, and only after `extensions.worktreeConfig` is
  effectively true. Without the extension, `--worktree` writes the shared `.git/config` and would turn signing off
  for every checkout (the same trap as issue:d0c89274743b for the push URL).
- **Tests use real temporary Git** (bare origin, clone, linked worktree), like the `repo` fixture of
  `tests/sdd_scripts/test_worktree_push_protection.py` (lines 24-44), isolated from the operator's global config.
- Launch tests that do not test signing must not read the operator's Git config: stub
  `launcher._defer_commit_signing` the way `_enable_push_protection` is stubbed (`test_sdd_launch_env.py:286`,
  `test_sdd_launch.py:1484`), with an autouse fixture in `test_sdd_launch.py` and inside `_host` in
  `test_sdd_launch_env.py`.
- The launcher prints operator lines on stderr with the existing `launch-worker:` prefix; the new library module
  prints nothing and returns strings.

### Known Risks / Gotchas
- **A worker still running while `push-protection disable` runs** loses its override, and its next commit fails. That
  is the existing rule anyway: disable only after the worker has finished (`/sdd-done` does).
- **GitHub "Verified"** needs the signing key to match the committer email, which is why the committer becomes the
  host identity while the author is kept.
- **SHAs of unpushed commits change.** Nothing references them after the worker ends; coder sub-worktree branches
  are already merged by then.
- **A machine whose global config has `commit.gpgsign=true`** would make unrelated launch tests try to defer signing
  in non-repository temp directories; the autouse stubs above prevent that.
- **Sandbox stubs.** The native sandbox may leave a 0-byte read-only `config.worktree` stub on the host
  (`native_claude_sandbox.py:388-392`); host-side `git config --worktree` replaces it through `config.worktree.lock`,
  as push protection already does.
- **`/sdd-done` Step 8** tolerates a failing `disable` with `|| echo …` and then pushes; the guard is still in place,
  so that push is refused and nothing unsigned leaves the host.
- **The worker cannot edit `.claude/commands/*` or `.agents/skills/*`**; this spec touches none of them.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none (Git ≥ 2.34 and `ssh-keygen` are only needed by the signing tests, which skip without them) |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | refuses commits that carry an `encoding` or `mergetag` header instead of reproducing them | SDD workers do not create such commits | a worker or coder starts producing them |

---

## Decisions

```yaml
schema_version: 1
document_id: dev-loop-feature-launcher-fixes-2
entries:
  - id: worker-commit-signing-deferred-to-host
    statement: When a feature worktree's effective commit.gpgsign is true, the worker launcher sets commit.gpgsign=false only in that worktree's config.worktree before the sandboxed worker starts, and parrot sdd worktree push-protection disable re-signs every unpushed commit on the host before it removes the push guard; the signing key and agent sockets are never exposed to the sandbox.
    relation: constrains
    about: [sdd-tooling, dev-loop]
    targets: [sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch, sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#disable]
    contradicts: []
    supersedes: []
    rationale: A sandboxed worker cannot reach the key, so signing is deferred rather than dropped; re-signing on the host keeps a signing policy intact on the pushed branch, and doing it inside push-protection disable puts it on the one host step /sdd-done already runs before every push.
    rejected_alternatives: [expose ~/.gnupg or the gpg-agent socket to the sandbox, rebase --exec commit --amend -S (linearises merges), a separate /sdd-done step (the command files are read-only to workers)]
  - id: worker-sessions-counted-by-registered-worktrees
    statement: A tmux worker session belongs to a repository when its start directory is inside the primary checkout or inside one of the repository's registered worktrees (git worktree list), never by comparison with the worktree-root setting.
    relation: constrains
    about: [sdd-tooling, dev-loop]
    targets: [sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions]
    contradicts: []
    supersedes: []
    rationale: An absolute WORKTREE_BASE_PATH can live outside the checkout and can be shared by several repositories; registered worktrees are exact in both cases.
    rejected_alternatives: [compare against the configured worktree root]
  - id: notification-desktop-keys-from-operator-snapshot
    statement: PARROT_SDD_NOTIFY_DESKTOP carries the operator snapshot's values of its desktop keys even when the same name is forwarded with --env, and a forwarded value never enters it.
    relation: constrains
    about: [sdd-tooling, dev-loop]
    targets: [sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch]
    contradicts: []
    supersedes: []
    rationale: Notifications are delivered on the operator's desktop, so they need the operator's display values; forwarded values stay out of every tmux transport as FEAT-929 requires.
    rejected_alternatives: [put the forwarded value in the metadata, keep omitting forwarded names]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:4f538badaf5a4a9412c9d1303d480add7626f7f130dc6d9736027e6b43be9505 evaluation_digest=sha256:13129cfe8cea1186def2a3dafbc8ee28e0961396d9dd4ac33235b7c7d7859175 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:dev-loop-feature-launcher-fixes-2#notification-desktop-keys-from-operator-snapshot@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_attach_to_existing_session_runs_no_preflight, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_launch_preflight_exception_still_launches_with_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_new_launch_prints_one_preflight_line_and_exports_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_tmux_new_session_forwards_the_verdict_and_mcp_timeout, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#_go
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:dev-loop-feature-launcher-fixes-2#worker-commit-signing-deferred-to-host@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_attach_to_existing_session_runs_no_preflight, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_launch_preflight_exception_still_launches_with_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_new_launch_prints_one_preflight_line_and_exports_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_tmux_new_session_forwards_the_verdict_and_mcp_timeout, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#_go
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:dev-loop-feature-launcher-fixes-2#worker-sessions-counted-by-registered-worktrees@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#workers; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_live_worker_sessions_filters_repo_and_dead
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:dev-loop-feature-launcher-fixes-2#worker-commit-signing-deferred-to-host@1; scope: sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#disable; message: sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#disable impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#main

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: commit-signing, launcher, ledger-fix, tmux, worker
- Targets resolved: 3/3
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
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "commit-signing",
      "launcher",
      "ledger-fix",
      "tmux",
      "worker"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:13129cfe8cea1186def2a3dafbc8ee28e0961396d9dd4ac33235b7c7d7859175",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:30201a6f6e6959ea461699a6b654cd72a18e5b00e756ccb15bf743e2ea8b27e4",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_attach_to_existing_session_runs_no_preflight, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_launch_preflight_exception_still_launches_with_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_new_launch_prints_one_preflight_line_and_exports_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_tmux_new_session_forwards_the_verdict_and_mcp_timeout, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#_go",
      "participants": [
        {
          "decision_id": "adr:spec:dev-loop-feature-launcher-fixes-2#notification-desktop-keys-from-operator-snapshot",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:4c7942579f5d9fbccbc388886e60e63bf27ff13a32c0c99eda7029d86696d8b9",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_attach_to_existing_session_runs_no_preflight, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_launch_preflight_exception_still_launches_with_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_new_launch_prints_one_preflight_line_and_exports_the_verdict, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#test_tmux_new_session_forwards_the_verdict_and_mcp_timeout, sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#_go",
      "participants": [
        {
          "decision_id": "adr:spec:dev-loop-feature-launcher-fixes-2#worker-commit-signing-deferred-to-host",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:7dae8f5acb2f1574ac9c606dd7cc512a8208fcb88bf7207d25be672eb12ebcb9",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#workers; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_live_worker_sessions_filters_repo_and_dead",
      "participants": [
        {
          "decision_id": "adr:spec:dev-loop-feature-launcher-fixes-2#worker-sessions-counted-by-registered-worktrees",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:be8146fcaaca112d666ac62f5dd9d889c404804e8ee75a9fd0bb7915a075ce9f",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#disable impacts 1 dependent(s): sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#main",
      "participants": [
        {
          "decision_id": "adr:spec:dev-loop-feature-launcher-fixes-2#worker-commit-signing-deferred-to-host",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#disable"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:4f538badaf5a4a9412c9d1303d480add7626f7f130dc6d9736027e6b43be9505",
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
    "structural_revision": "sha256:cfd4aacc90c478630710b7fcc69976df4bb2ba12ff09d4f4d57cc85901607fce",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Compare session paths against the configured worktree root (the issue's wording) or against registered
      worktrees? — *Resolved by /sdd-fix*: registered worktrees, because several repositories can share one absolute
      root (§2, Decision `worker-sessions-counted-by-registered-worktrees`).
- [x] Which value goes into the desktop metadata for a forwarded desktop key? — *Resolved by /sdd-fix*: the
      operator's (§2, Decision `notification-desktop-keys-from-operator-snapshot`).
- [x] Where does the re-sign run? — *Resolved by /sdd-fix*: inside `push-protection disable`, the host step
      `/sdd-done` already runs before every push (§2, Decision `worker-commit-signing-deferred-to-host`).
- [ ] Should `/sdd-done` Step 8 name the re-sign explicitly? — *Owner: repository owner*. Not blocking: the step's
      behaviour is already correct; see the Deferred line in §1.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; ledger-driven `/sdd-fix` spec)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` — update: commit-signing deferral and re-sign, operator
    values in the desktop metadata, PATH/HOME session restore, handoff parent check, tmux minimum, bare-argument
    message.
- **API modules** (informational):
  - `parrot.flows.dev_loop.feature_launcher`
  - `parrot.sdd.scripts.worktree_signing`
  - `parrot.sdd.scripts.worktree_push_protection`

---

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**: M2 → M1 (`disable` imports `resign_deferred_commits`); M3 → M1 (`_defer_commit_signing`
  imports `defer_signing`); M7 → M1–M6 (documents their behaviour). M4, M5 and M6 have no code edge to M1 and can
  run concurrently with it.
- **Shared files**: `feature_launcher.py` (M3, M4, M5, M6); `test_sdd_launch.py` (M3, M4);
  `test_sdd_launch_env.py` (M3 stub, M5, M6, M7). Their tasks are serialized.
- **Exclusive resources**: none (no lockfile, migration or native rebuild).
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-20 | /sdd-fix (agent:sdd-fix:9a9723f1) | Initial spec from `fixgroup:ac679573a279` (4 issues) |
