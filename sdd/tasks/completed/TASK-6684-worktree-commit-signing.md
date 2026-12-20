# TASK-6684: Worktree commit-signing module and re-sign in push-protection disable

**Feature**: FEAT-1059 — dev-loop feature launcher fixes 2 (commit signing, worker-slot count, `--env` transport)
**Spec**: `sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:debd8a961b52`

---

## Context

Spec §3 Modules 1 and 2, Goal G1, AC1, AC3, AC4, Decision `worker-commit-signing-deferred-to-host`.
`issue:debd8a961b52` (major): a user whose Git config sets `commit.gpgsign=true` cannot run a worker. The sandbox
hides `~/.gnupg` and the agent socket, but the linked worktree inherits `commit.gpgsign=true`, so the worker's first
commit fails with `gpg: skipped "<key>": No secret key`.

This task builds the host-only library half of the fix:
- `defer_signing(wt)` turns signing off in ONE linked worktree's `config.worktree` and leaves a marker. TASK-6687
  calls it from the launcher before the worker starts.
- `resign_deferred_commits(wt)` re-signs the worktree's unpushed commits on the host and removes the override and
  the marker.
- `worktree_push_protection.disable(wt)` calls it before it removes the push guard. `/sdd-done` Step 8 already runs
  `parrot sdd worktree push-protection disable` right before its push (`.claude/commands/sdd-done.md:555`), so the
  pushed branch is signed again with no change to the command text. If signing fails, the guard stays and the push
  is refused (fail closed).

---

## Scope

**Ladder**: M1 R7 · reuses `worktree_sync._git` (`worktree_sync.py:77`), `SyncError` (`:51`), `in_sandbox` (`:130`) · est. 130 LOC
**Ladder**: M2 R6 · reuses `disable` (`worktree_push_protection.py:138`) · est. 6 LOC

- Create `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` with exactly three public names:
  `SIGNING_DEFERRED_KEY`, `defer_signing`, `resign_deferred_commits` (signatures fixed by spec §3 Module 1).
  Private helpers (`_require_host`, `_effective_true`, `_require_linked`, `_set`, `_commit_tree`) are allowed.
- Modify `worktree_push_protection.disable`: call `resign_deferred_commits(wt)` after the host and common-push-URL
  checks and before the push URL is removed; prefix its summary to every returned message.
- Write the six M1 tests in a new `packages/ai-parrot/tests/sdd/test_worktree_signing.py` and the two M2 tests in
  `tests/sdd_scripts/test_worktree_push_protection.py`.

**NOT in scope**: the launcher call (TASK-6687); the wiki page (TASK-6688); a `parrot sdd worktree signing` CLI
verb; editing `.claude/commands/sdd-done.md` or any twin; exposing `~/.gnupg`, `SSH_AUTH_SOCK` or a gpg-agent socket
to the sandbox; rewriting commits already on `origin`; a `parrot self doctor` check.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` | CREATE | defer / re-sign library (host only) |
| `packages/ai-parrot/tests/sdd/test_worktree_signing.py` | CREATE | six real-Git tests (M1) |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py` | MODIFY | import + re-sign call in `disable` |
| `tests/sdd_scripts/test_worktree_push_protection.py` | MODIFY | two real-Git tests (M2) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` at `c353d2879a` (2026-12-20).

### Verified Imports
```python
from parrot.sdd.scripts.worktree_sync import EXIT_TARGET, EXIT_TRANSPORT, SyncError, _git, in_sandbox  # verified: worktree_sync.py:24 (EXIT_*), :51, :77, :130
from parrot.sdd.scripts import worktree_sync  # verified: tests/sdd_scripts/test_worktree_push_protection.py:12 (tests use worktree_sync.BACKEND_ENV, imported at worktree_sync.py:17)
from parrot.sdd.scripts import worktree_push_protection as protection  # verified: tests/sdd_scripts/test_worktree_push_protection.py:11
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py
EXIT_OK, EXIT_TARGET, EXIT_DIRTY, EXIT_LIVE, EXIT_TRANSPORT, EXIT_CONFLICT = 0, 2, 3, 4, 5, 6  # line 24
class SyncError(Exception):  # line 51
    def __init__(self, exit_code: int, message: str) -> None:  # line 54 — attribute is .exit_code
def _git(wt: Path, *args: str, timeout: int | None = None) -> subprocess.CompletedProcess[str]:  # line 77
    # runs ["git", "-C", str(wt), *args], text=True, capture_output=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}
def in_sandbox() -> bool:  # line 130 — bool(os.environ.get(BACKEND_ENV))

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py
from parrot.sdd.scripts.worktree_sync import (  # line 19 — the block closes with ")" at line 28
_PUSHURL = "remote.origin.pushurl"  # line 31
def _require_host(action: str) -> None:  # line 44
def _common_config(wt: Path) -> Path:  # line 59
def _worktree_config_enabled(wt: Path) -> bool:  # line 73
def _refuse_common_pushurl(wt: Path, config: Path) -> None:  # line 82
def enable(wt: Path) -> str:  # line 100 — sets extensions.worktreeConfig at 125-127, then the --worktree push URL
def disable(wt: Path) -> str:  # line 138 — body after the docstring is lines 152-161

# tests/sdd_scripts/test_worktree_push_protection.py
def _run(path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:  # line 15
def _out(path: Path, *args: str) -> str:  # line 20
@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:  # lines 24-44: (primary, feature, sibling); bare origin, branch dev pushed, worktrees feat-FEAT-999-x / feat-FEAT-998-y
def _pushurls(path: Path) -> list[str]:  # line 47
```

### Does NOT Exist
- ~~`parrot.sdd.scripts.worktree_signing`~~ — this task creates it; nothing under `parrot/sdd` or `parrot/flows` mentions `gpgsign` today.
- ~~`_git(wt, ..., env=..., input=...)`~~ — `_git` accepts only `*args` and `timeout`. `commit-tree` needs the message on stdin and `GIT_AUTHOR_*` in its environment: use the private `_commit_tree` helper of the blueprint.
- ~~importing `worktree_push_protection` from `worktree_signing`~~ — forbidden: push protection imports `worktree_signing`, so the reverse import is a cycle. Re-implement the primary-checkout test (`_require_linked`).
- ~~`SyncError.code`~~ — the attribute is `exit_code`.
- ~~`git rebase --exec 'git commit --amend -S'`~~ — not used (linearises merges); `commit-tree -S` reuses trees.
- ~~a `--sign` flag on `push-protection disable`~~ / ~~`parrot sdd worktree signing`~~ — re-signing is automatic when the marker exists; no CLI change.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/sdd/test_worktree_signing.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_worktree_push_protection.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py#disable",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py#_git",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py#SyncError",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py#in_sandbox",
    "sym:tests/sdd_scripts/test_worktree_push_protection.py#repo"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
`worktree_push_protection.enable` (`:100-135`): host check, Git through `_git` with argument lists, refusal as
`SyncError(EXIT_TARGET, ...)`, re-check the effective value after writing, return an operator-facing string.

### Key Constraints
- **Write only `config.worktree`**, with `git config --worktree`, and only after `extensions.worktreeConfig` is
  effectively true — because without the extension `--worktree` writes the shared `.git/config` and would turn signing
  off for every checkout (the trap of issue:d0c89274743b).
- **No ref and no config value changes on a refusal**: build every replacement commit first, move `HEAD` once with
  `git update-ref HEAD <new> <old>`, then unset the override and the marker — because a half-rewritten branch is
  worse than an unsigned one.
- **Committer = host identity** (what `commit-tree` takes from config), **author kept** — because GitHub "Verified"
  matches the signing key to the committer email.
- Prints nothing and does not log values; returns strings like `worktree_push_protection`.
- Host only: `_require_host` before any write (`SyncError(EXIT_TRANSPORT)` = exit 5 in a sandbox).
- Known Shortcut (spec §7): refuse a commit with an `encoding` or `mergetag` header instead of reproducing it.

### References in Codebase
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py` — host-only pattern, `disable` edit site
- `tests/sdd_scripts/test_worktree_push_protection.py:24-44` — real temporary Git fixture to copy

---

## Implementation Blueprint

### Steps (in order)
1. Create `worktree_signing.py` from the block below — *why*: the signatures and the marker key are fixed by spec §3 Module 1.
2. Fill in `resign_deferred_commits` — *why*: it is the only non-mechanical part; the FILL IN lines list every step.
3. Edit `worktree_push_protection.py` (import + `disable` body) — *why*: `/sdd-done` Step 8 already calls `disable` before every push.
4. Write `test_worktree_signing.py` and the two push-protection tests; run both validation commands.

### `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` (CREATE)
```python
"""Defer and restore commit signing for one SDD linked worktree (host only).

A sandboxed worker cannot reach the operator's signing key (~/.gnupg and agent sockets stay hidden), but a
linked worktree inherits commit.gpgsign=true. The worker launcher defers signing in that worktree's
config.worktree; push-protection disable re-signs the unpushed commits on the host before the push.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

from parrot.sdd.scripts.worktree_sync import EXIT_TARGET, EXIT_TRANSPORT, SyncError, _git, in_sandbox

SIGNING_DEFERRED_KEY = "parrot-sdd.signingDeferred"
_AUTHOR_RE = re.compile(r"^(?P<name>.*) <(?P<email>[^>]*)> (?P<date>\d+ [+-]\d{4})$")
_UNSUPPORTED_HEADERS = ("encoding", "mergetag")  # spec §7 Known Shortcut


def _require_host(action: str) -> None:
    """Refuse writes from inside a sandbox (exit 5)."""
    if in_sandbox():
        raise SyncError(EXIT_TRANSPORT, f"commit signing {action} is a host operation; never run it in a sandbox")


def _effective_true(wt: Path, key: str) -> bool:
    """Return whether the Git config key is effectively true in wt; a Git error reads as false."""
    proc = _git(wt, "config", "--type=bool", key)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _require_linked(wt: Path) -> None:
    """Refuse the primary checkout: only a linked worktree has its own config.worktree (exit 2)."""
    proc = _git(wt, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    lines = proc.stdout.splitlines()
    if proc.returncode != 0 or len(lines) != 2:
        raise SyncError(EXIT_TARGET, f"not a Git worktree: {wt} ({proc.stderr.strip()})")
    if Path(lines[0]).resolve() == Path(lines[1]).resolve():
        raise SyncError(EXIT_TARGET, f"{wt} is the primary checkout; signing is deferred in linked worktrees only")


def _set(wt: Path, *args: str) -> None:
    """Run one git config write; raise SyncError(EXIT_TARGET) naming the step on failure."""
    proc = _git(wt, "config", *args)
    if proc.returncode != 0:
        raise SyncError(EXIT_TARGET, f"git config {' '.join(args)} failed: {proc.stderr.strip()}")


def _commit_tree(wt: Path, args: list[str], message: str, author: dict[str, str]) -> str:
    """Run git commit-tree with the message on stdin and the original author; return the new SHA."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **author}
    proc = subprocess.run(
        ["git", "-C", str(wt), "commit-tree", *args], input=message, text=True, capture_output=True, env=env
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise SyncError(EXIT_TARGET, f"cannot re-sign commits: git commit-tree -S failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def defer_signing(wt: Path) -> str | None:
    """COPY the docstring of spec §3 Module 1 verbatim (Returns / Raises included)."""
    if not _effective_true(wt, "commit.gpgsign"):
        # Already deferred: the override reads false and the marker is set.
        return "commit signing already deferred" if _effective_true(wt, SIGNING_DEFERRED_KEY) else None
    _require_host("deferral")
    _require_linked(wt)
    if not _effective_true(wt, "extensions.worktreeConfig"):
        _set(wt, "extensions.worktreeConfig", "true")
    _set(wt, "--worktree", "commit.gpgsign", "false")
    _set(wt, "--worktree", SIGNING_DEFERRED_KEY, "true")
    if _effective_true(wt, "commit.gpgsign"):
        raise SyncError(EXIT_TARGET, "commit signing is still required in this worktree; inspect its Git config")
    return "commit signing deferred"


def resign_deferred_commits(wt: Path) -> str | None:
    """COPY the docstring of spec §3 Module 1 verbatim (Returns / Raises included)."""
    if not _effective_true(wt, SIGNING_DEFERRED_KEY):
        return None
    _require_host("re-sign")
    # FILL IN: old = rev-parse HEAD; rev-list --topo-order --reverse --parents HEAD --not --remotes=origin
    #   (each line "<sha> <parent>..."); a Git error -> SyncError(EXIT_TARGET) — bounded by AC3 (exactly the
    #   commits no refs/remotes/origin/* ref reaches).
    # FILL IN: per commit, in that order: raw = cat-file commit <sha>; split headers / message at the first
    #   blank line; header lines starting with " " continue the previous header (a gpgsig spans several lines);
    #   refuse _UNSUPPORTED_HEADERS with SyncError(EXIT_TARGET); parse "author" with _AUTHOR_RE into
    #   GIT_AUTHOR_NAME / GIT_AUTHOR_EMAIL / GIT_AUTHOR_DATE ("@<epoch> <tz>"); new = _commit_tree(wt,
    #   ["-S", tree, "-p", rewritten.get(parent, parent), ...], message, author) — bounded by AC3 (same tree,
    #   author, message and parent count).
    # FILL IN: no unpushed commit -> skip the ref move; else update-ref HEAD <rewritten[old]> <old>; a refusal
    #   -> SyncError(EXIT_TARGET, "HEAD moved ...") with nothing else changed — bounded by AC4.
    # FILL IN: unset commit.gpgsign and SIGNING_DEFERRED_KEY with "config --worktree --unset" (exit 5 = not
    #   set is fine); return f"re-signed {count} commit(s)" — bounded by AC3 (override and marker are gone).
    raise NotImplementedError
```
**Why this shape**: `defer_signing` checks the effective value first, so a user without signing pays one `git config`
read and nothing is written. The "already deferred" branch keeps a relaunch idempotent: after a deferral
`commit.gpgsign` reads false, and the marker tells that state apart from "never needed". `_commit_tree` exists because
`_git` cannot pass stdin or extra environment. Do not change a public name, the marker key or an exit code:
TASK-6687 and the tests depend on them.

### `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from parrot.sdd.scripts.worktree_sync import (' worktree_push_protection.py) — :19
# AFTER — insert below the ")" that closes that import block (line 28), before NO_PUSH = "no_push":
from parrot.sdd.scripts.worktree_signing import resign_deferred_commits
```
```python
# occurrences: 1 (verified: grep -c 'def disable(wt: Path) -> str:' worktree_push_protection.py) — :138
# REPLACE the body after the docstring (lines 152-161) with:
    _require_host("disable")
    config = _common_config(wt)
    _refuse_common_pushurl(wt, config)
    # Re-sign before the guard goes: a SyncError here keeps push protection on, so the push is refused.
    signed = resign_deferred_commits(wt)
    prefix = f"{signed}; " if signed else ""
    if not _worktree_config_enabled(wt):
        return prefix + "push protection not enabled"
    proc = _git(wt, "config", "--worktree", "--unset-all", _PUSHURL)
    if proc.returncode == 5:  # git: the key was not set
        return prefix + "push protection not enabled"
    if proc.returncode != 0:
        raise SyncError(EXIT_TARGET, f"cannot remove worktree {_PUSHURL}: {proc.stderr.strip()}")
    return prefix + "push protection disabled"
```
**Why**: the call sits after the host and common-push-URL checks (spec §3 Module 2) and before the early
"not enabled" return, because a deferred worktree always has `extensions.worktreeConfig` on. Without the marker,
`prefix` is empty and every message is exactly as before (AC4). Add to the `Raises:` section of the docstring:
"or when deferred commits cannot be re-signed (exit 2; push protection stays enabled)".

### `packages/ai-parrot/tests/sdd/test_worktree_signing.py` (CREATE)
```python
"""Real temporary Git tests for deferred commit signing (FEAT-1059, issue:debd8a961b52)."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest

from parrot.sdd.scripts import worktree_signing as signing
from parrot.sdd.scripts import worktree_sync


def _git(path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(path), *args], text=True, capture_output=True, check=check)


def _git_version() -> tuple[int, int]:
    out = subprocess.run(["git", "--version"], text=True, capture_output=True).stdout.split()[2]
    major, minor = out.split(".")[:2]
    return int(major), int(minor)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    """(primary, feature, sibling) signed with a throwaway ssh key; the operator's Git config is isolated."""
    if shutil.which("ssh-keygen") is None or _git_version() < (2, 34):
        pytest.skip("needs ssh-keygen and git >= 2.34 for ssh commit signing")
    monkeypatch.delenv(worktree_sync.BACKEND_ENV, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    key = tmp_path / "signing_key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    settings = (("user.name", "Signer"), ("user.email", "signer@example.invalid"), ("gpg.format", "ssh"),
                ("user.signingkey", str(key)), ("commit.gpgsign", "true"))
    for name, value in settings:
        subprocess.run(["git", "config", "--global", name, value], check=True)
    # FILL IN: bare origin + clone "primary" + commit + branch -M dev + push -u origin dev, then
    #   worktree add -b feat-FEAT-999-x <tmp>/feature dev and -b feat-FEAT-998-y <tmp>/sibling dev — copy
    #   tests/sdd_scripts/test_worktree_push_protection.py:24-44; return (primary, feature, sibling).
    raise NotImplementedError


def test_defer_signing_noop_without_gpgsign(repo) -> None:
    """FILL IN: unset commit.gpgsign globally -> None; config.worktree untouched (AC1)."""


def test_defer_signing_writes_only_worktree_config(repo) -> None:
    """FILL IN: feature reads false + marker; primary and sibling read true; the common config gains only
    extensions.worktreeConfig; a second call returns "commit signing already deferred" (AC1)."""


def test_defer_signing_refuses_primary_and_sandbox(repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """FILL IN: primary -> SyncError exit_code 2; BACKEND_ENV set -> exit_code 5; nothing written."""


def test_resign_rewrites_only_unpushed_commits(repo) -> None:
    """FILL IN: defer; two commits + a --no-ff merge in feature; the pushed dev commit keeps its SHA; every new
    commit has a gpgsig header and the same tree/author/message; the merge keeps 2 parents; status clean;
    override and marker gone (AC3)."""


def test_resign_noop_without_marker(repo) -> None:
    """FILL IN: no marker -> None and HEAD unchanged."""


def test_resign_failure_rewrites_nothing(repo) -> None:
    """FILL IN: defer, commit, point user.signingkey at a missing file -> SyncError(2); HEAD, override and
    marker unchanged (AC4)."""
```
**Why**: the fixture isolates the operator's Git config (a global `commit.gpgsign=true` or a real key must never be
used) and signs with a throwaway ssh key, so the tests need no gpg. Test bodies are yours; the names are fixed by
spec §4.

### `tests/sdd_scripts/test_worktree_push_protection.py` (MODIFY)
```python
# APPEND at the end of the file (after the last test):
@pytest.fixture
def signed_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest):
    """The repo fixture built under an isolated global config that signs with a throwaway ssh key."""
    # FILL IN: the same skip + GIT_CONFIG_GLOBAL / GIT_CONFIG_NOSYSTEM + ssh-keygen + git config --global lines as
    #   test_worktree_signing.py's fixture, THEN return request.getfixturevalue("repo") — the environment must be
    #   set before repo builds.


def test_disable_resigns_before_removing_guard(signed_repo) -> None:
    """FILL IN: enable; defer_signing(feature); commit in feature; disable -> "re-signed 1 commit(s); push
    protection disabled"; HEAD has a gpgsig header; _pushurls(feature) == []; a real push to origin succeeds."""


def test_disable_keeps_guard_when_resign_fails(signed_repo) -> None:
    """FILL IN: enable; defer; commit; break user.signingkey -> pytest.raises(worktree_sync.SyncError) with
    exit_code 2; worktree_sync.push_protection_ok(feature) still true; HEAD unchanged (AC4)."""
```
**Why**: `disable`'s contract is end to end (guard, signature, real push), so the M2 tests reuse the existing real-Git
fixture. Leave the existing tests in this file alone: without the marker, `disable` behaves as before.

### FILL IN checklist
- [ ] `worktree_signing.py::resign_deferred_commits` — commit walk, header parsing, rebuild, ref move, config restore; bounded by AC3, AC4
- [ ] `test_worktree_signing.py::repo` — repository build; bounded by spec §4 Test Data
- [ ] six M1 test bodies; bounded by spec §4 Unit Tests rows M1
- [ ] `test_worktree_push_protection.py::signed_repo` and the two M2 test bodies; bounded by AC4

---

## Acceptance Criteria

- [ ] AC1: `defer_signing` leaves `commit.gpgsign` effectively `false` in the feature worktree only; primary and sibling read `true`; the common `.git/config` gains only `extensions.worktreeConfig=true`.
- [ ] AC3: `resign_deferred_commits` re-signs exactly the unpushed commits (gpgsig header, same tree, author, message, parent count); pushed commits keep their SHA; the work tree stays clean; the override and the marker are gone.
- [ ] AC4: `disable` re-signs before removing `remote.origin.pushurl`; on a signing failure it raises `SyncError` (exit 2) with HEAD, override and guard unchanged; without the marker it behaves exactly as before.
- [ ] All tests pass (commands below), the existing push-protection tests included.
- [ ] `ruff check` is clean on the four files.
- [ ] No public symbol beyond `SIGNING_DEFERRED_KEY`, `defer_signing`, `resign_deferred_commits` (AC16).

---

## Validation Commands

> From the worktree, prefix with `PYTHONPATH=packages/ai-parrot/src` (the shared venv imports the main checkout).

- `pytest packages/ai-parrot/tests/sdd/test_worktree_signing.py -q`
- `pytest tests/sdd_scripts/test_worktree_push_protection.py -q`

---

## Test Specification

See the blueprint blocks above; the test names are fixed by spec §4 (rows M1, M2).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dev-loop-feature-launcher-fixes-2 --feature-id FEAT-1059`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** before writing any code; if anything moved, update the contract first
5. **Implement** exactly the files above; commit `feat(dev-loop-feature-launcher-fixes-2): TASK-6684 — <title>`
6. **Close** the task with the SDD close script and fill in the Completion Note

---

## Completion Note


- Task: TASK-6684
- Feature: dev-loop-feature-launcher-fixes-2
- Implementation SHA: b6c091ce657770f278096fcee38d862ec31c300b
- Closed at (UTC): 2026-12-20T00:46:34+00:00
- Fix commits: b6c091ce657770f278096fcee38d862ec31c300b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 2 (attempt 1 glm zai.glm-4.7-flash, salvaged) · Duration: 1079s · Tokens: 5828k/47k. Feedback: coder-feedback:55a59158cad286ad125aee12, coder-feedback:0493a93a1a0d0bdfbb86c7b8 |
