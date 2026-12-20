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
_AUTHOR_RE = re.compile(r"^(?P<name>.*) <(?P<email>[^>]*)> (?P<epoch>\d+) (?P<tz>[+-]\d{4})$")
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


def _refuse_unsafe_layout(wt: Path) -> None:
    """Refuse a common core.worktree or core.bare=true, as push protection's enable() does (exit 2).

    Turning on extensions.worktreeConfig with either of them in the common config breaks the linked worktrees.
    """
    common = _git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    config = str(Path(common) / "config")
    for key, unsafe in (("core.worktree", None), ("core.bare", "true")):
        values = _git(wt, "config", "--file", config, "--get-all", key).stdout.split("\n")
        if any(value and (unsafe is None or value.lower() == unsafe) for value in values):
            raise SyncError(EXIT_TARGET, f"common {key} is set; migrate it by hand (docs/sdd/worktree-sync-base.md)")


def _set(wt: Path, *args: str) -> None:
    """Run one git config write; raise SyncError(EXIT_TARGET) naming the step on failure."""
    proc = _git(wt, "config", *args)
    if proc.returncode != 0:
        raise SyncError(EXIT_TARGET, f"git config {' '.join(args)} failed: {proc.stderr.strip()}")


def _unset(wt: Path, key: str) -> None:
    """Unset one config.worktree key; a key that is not set (git exit 5) is fine."""
    proc = _git(wt, "config", "--worktree", "--unset-all", key)
    if proc.returncode not in (0, 5):
        raise SyncError(EXIT_TARGET, f"cannot unset worktree {key}: {proc.stderr.strip()}")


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
    """Defer commit signing in wt when its effective commit.gpgsign is true.

    Reads "git -C wt config --type=bool commit.gpgsign" first: anything but true (including a Git error, e.g.
    wt is not a repository) returns None and writes nothing. When the marker is already set, returns
    "commit signing already deferred". Otherwise sets extensions.worktreeConfig=true if it is not effectively
    true, writes SIGNING_DEFERRED_KEY=true and then commit.gpgsign=false with "git config --worktree", and verifies
    the effective commit.gpgsign is now false.

    Returns:
        None when signing is not required, else an operator-facing summary.

    Raises:
        SyncError: EXIT_TRANSPORT inside a sandbox (in_sandbox()); EXIT_TARGET when wt is the primary checkout
            (--git-dir equals --git-common-dir), the common config sets core.worktree or core.bare=true, a git
            config write fails, or the effective value is still true afterwards. Never writes commit.gpgsign outside config.worktree.
    """
    if not _effective_true(wt, "commit.gpgsign"):
        # Already deferred: the override reads false and the marker is set.
        return "commit signing already deferred" if _effective_true(wt, SIGNING_DEFERRED_KEY) else None
    _require_host("deferral")
    _require_linked(wt)
    _refuse_unsafe_layout(wt)
    if not _effective_true(wt, "extensions.worktreeConfig"):
        _set(wt, "extensions.worktreeConfig", "true")
    # Marker first: an override without a marker would never be re-signed.
    _set(wt, "--worktree", SIGNING_DEFERRED_KEY, "true")
    _set(wt, "--worktree", "commit.gpgsign", "false")
    if _effective_true(wt, "commit.gpgsign"):
        raise SyncError(EXIT_TARGET, "commit signing is still required in this worktree; inspect its Git config")
    return "commit signing deferred"


def resign_deferred_commits(wt: Path) -> str | None:
    """Re-sign the unpushed commits of wt and restore its signing configuration.

    Without SIGNING_DEFERRED_KEY in wt's config, returns None and writes nothing. Otherwise takes
    "git rev-list --topo-order --reverse --parents HEAD --not --remotes=origin"; for each commit, in that order,
    reads the raw object ("git cat-file commit") and creates its replacement with
    "git commit-tree -S <tree> -p <mapped parent>..." (message on stdin, GIT_AUTHOR_NAME / GIT_AUTHOR_EMAIL /
    GIT_AUTHOR_DATE from the original author header, committer from the host configuration). A parent that was
    not rewritten keeps its SHA. After the last commit, moves HEAD with "git update-ref HEAD <new> <old>",
    then unsets commit.gpgsign and SIGNING_DEFERRED_KEY in config.worktree. With no unpushed commit, only the
    configuration is restored.

    Returns:
        None when signing was never deferred, else a summary such as "re-signed 3 commit(s)".

    Raises:
        SyncError: EXIT_TRANSPORT inside a sandbox; EXIT_TARGET when a commit-tree -S fails (no key, locked
            agent), a commit carries an encoding or mergetag header, or update-ref refuses because HEAD moved.
            On any of those refusals no ref and no config value has changed. EXIT_TARGET also when restoring
            the worktree config fails; the marker then stays, so a retry completes the restore.
    """
    if not _effective_true(wt, SIGNING_DEFERRED_KEY):
        return None
    _require_host("re-sign")

    # Get the list of unpushed commits
    proc = _git(wt, "rev-parse", "HEAD")
    if proc.returncode != 0:
        raise SyncError(EXIT_TARGET, f"cannot find HEAD: {proc.stderr.strip()}")
    old = proc.stdout.strip()

    # Get the list of unpushed commits in topo-order, reverse
    proc = _git(wt, "rev-list", "--topo-order", "--reverse", "--parents", "HEAD", "--not", "--remotes=origin")
    if proc.returncode != 0:
        raise SyncError(EXIT_TARGET, f"cannot list unpushed commits: {proc.stderr.strip()}")
    commit_lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]

    if not commit_lines:
        # No unpushed commits, just restore the config
        _unset(wt, "commit.gpgsign")
        _unset(wt, SIGNING_DEFERRED_KEY)
        return "re-signed 0 commit(s)"

    # Re-sign each commit (config stays until all commits are rebuilt)
    rewritten: dict[str, str] = {}
    for commit_line in commit_lines:
        parts = commit_line.split()
        commit = parts[0]
        parents = parts[1:]

        # Get the raw commit object
        proc = _git(wt, "cat-file", "commit", commit)
        if proc.returncode != 0:
            raise SyncError(EXIT_TARGET, f"cannot read commit {commit}: {proc.stderr.strip()}")
        raw = proc.stdout

        # Split headers and message
        split_parts = raw.split("\n\n", 1)
        if len(split_parts) != 2:
            raise SyncError(EXIT_TARGET, f"malformed commit {commit}: no blank line between headers and message")
        headers, message = split_parts

        # Parse headers - handle continuation lines (lines starting with space continue previous header)
        header_lines = headers.splitlines()
        tree = None
        author = None
        i = 0
        while i < len(header_lines):
            line = header_lines[i]
            if line.startswith("tree "):
                tree = line[5:].strip()
                i += 1
            elif line.startswith("parent "):
                # Parents are collected from rev-list, not from headers
                i += 1
            elif line.startswith("author "):
                author = _AUTHOR_RE.match(line[7:].strip())
                if not author:
                    raise SyncError(EXIT_TARGET, f"malformed author header in commit {commit}")
                i += 1
            elif line.startswith("encoding "):
                raise SyncError(EXIT_TARGET, f"commit {commit} has an encoding header (unsupported)")
            elif line.startswith("mergetag "):
                raise SyncError(EXIT_TARGET, f"commit {commit} has a mergetag header (unsupported)")
            elif line.startswith(" "):
                # Continuation line (part of gpgsig or similar), skip
                i += 1
            else:
                # Unknown header, skip
                i += 1

        if tree is None:
            raise SyncError(EXIT_TARGET, f"commit {commit} has no tree header")
        if author is None:
            raise SyncError(EXIT_TARGET, f"commit {commit} has no author header")

        # Map parents to their rewritten versions
        mapped_parents = [rewritten.get(p, p) for p in parents]

        # Re-sign the commit
        args = ["-S", tree] + [f"-p{p}" for p in mapped_parents]
        author_env = {
            "GIT_AUTHOR_NAME": author.group("name"),
            "GIT_AUTHOR_EMAIL": author.group("email"),
            "GIT_AUTHOR_DATE": f"@{author.group('epoch')} {author.group('tz')}",
        }
        new = _commit_tree(wt, args, message, author_env)
        rewritten[commit] = new

    # Move HEAD to the new commit
    proc = _git(wt, "update-ref", "HEAD", rewritten[old], old)
    if proc.returncode != 0:
        raise SyncError(EXIT_TARGET, f"cannot move HEAD: {proc.stderr.strip()}")

    # Restore the config (only after successful ref move)
    _unset(wt, "commit.gpgsign")
    _unset(wt, SIGNING_DEFERRED_KEY)

    return f"re-signed {len(commit_lines)} commit(s)"
