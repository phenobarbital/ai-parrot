"""Host-side launcher for one prepared SDD feature worktree.

Standard library only: the tmux child runs this file as a script with ``python -S`` so that no
``parrot`` import (and with it navconfig, which loads the project's settings ``.env`` into
``os.environ``) ever happens in the process that execs Claude.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import Iterator, Literal, Mapping, Sequence

if __package__:
    from . import native_claude_sandbox, worktree_environment
else:  # run as a script (the tmux child): this file's directory is sys.path[0]
    import native_claude_sandbox
    import worktree_environment


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FeatureRef:
    """Feature metadata required to prepare a worktree."""

    feature_id: str
    slug: str
    spec: str
    index: str
    worktree: str | None = None  # set for a brief: its worktree (re-attached from its branch when missing)

    @property
    def is_brief(self) -> bool:
        """Whether this ref is a brief held in an existing worktree rather than a feature index."""
        return self.worktree is not None

    @property
    def prompt_id(self) -> str:
        """The id the worker is started with: ``<slug>`` for a brief, the feature id otherwise."""
        return self.slug if self.is_brief else self.feature_id


class LaunchError(Exception):
    """An operator-facing launch failure with its CLI exit code."""

    def __init__(self, exit_code: int, message: str) -> None:
        super().__init__(message)
        self.exit_code = exit_code


ENV_HANDOFF_NAME = "env.json"
_HANDOFF_FALLBACK_DIR = "/tmp"  # host-owned; never derived from a forwarded TMPDIR/TEMP/TMP
_ENV_HANDOFF_MAX_BYTES = 1_048_576
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
RESERVED_ENV_PREFIXES: tuple[str, ...] = ("PARROT_SDD_",)
RESERVED_ENV_NAMES: frozenset[str] = frozenset(
    {
        "PYTHONPATH",
        "PYTHONHOME",
        "PYTHONSTARTUP",
        "PYTHONUSERBASE",
        "PYTHONSAFEPATH",
        "CLAUDE_CODE_SHELL_PREFIX",
        "UV_NO_SYNC",
        "PYTHONDONTWRITEBYTECODE",
        "XDG_CACHE_HOME",
        "UV_CACHE_DIR",
        "TIKTOKEN_CACHE_DIR",
        "TMUX",
        "TMUX_PANE",
    }
)


def is_reserved_env_name(name: str) -> bool:
    """Return whether the launcher, sandbox, tmux or import path owns this name."""
    return name in RESERVED_ENV_NAMES or name.startswith(RESERVED_ENV_PREFIXES)


def _check_env_name(name: str, *, position: int | None = None) -> None:
    """Raise LaunchError(2) for a malformed or reserved name.

    With position (a bare argument that has no "="), a malformed argument is reported as
    "--env argument <position>: invalid variable name (not shown; use NAME=VALUE or NAME)" and its text never
    appears in the message. Reserved names are still named (they are valid names).
    """
    shown = name or "<empty>"
    if _ENV_NAME_RE.fullmatch(name) is None:
        if position is not None:  # a bare argument may be a mistyped value: never echo it
            raise LaunchError(
                2, f"--env argument {position}: invalid variable name (not shown; use NAME=VALUE or NAME)"
            )
        raise LaunchError(2, f"--env {shown}: invalid variable name")
    if is_reserved_env_name(name):
        hint = "; use --sandbox" if name == "PARROT_SDD_SANDBOX_MODE" else ""
        raise LaunchError(2, f"--env {name}: {name} is set by the launcher and cannot be overridden{hint}")


def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]:
    """Parse ``NAME=VALUE`` assignments or bare ``NAME`` snapshot names.

    Args:
        values: Raw ``--env`` values, in order; the last assignment of a name wins.
        base_env: Environment snapshot used to resolve bare names.

    Returns:
        The validated name to value mapping.

    Raises:
        LaunchError: Exit code 2 for an invalid or reserved name, an unset bare name or a NUL in a value.
            Messages carry the variable name only, never its value.
    """
    parsed: dict[str, str] = {}
    for position, raw in enumerate(values, start=1):
        name, separator, value = raw.partition("=")
        _check_env_name(name, position=None if separator else position)
        if not separator:
            if name not in base_env:
                raise LaunchError(2, f"--env {name}: {name} is not set in the launching environment")
            value = base_env[name]
        if "\x00" in value:
            raise LaunchError(2, f"--env {name}: value contains a NUL character")
        parsed[name] = value
    return parsed


def _handoff_parent(extra_env: Mapping[str, str], base_env: Mapping[str, str]) -> str:
    """Pick a host-owned directory for the handoff that never embeds a forwarded value in its path.

    XDG_RUNTIME_DIR is read from base_env (the operator snapshot), never from os.environ, which may hold
    values navconfig loaded from a project .env.
    """
    runtime = base_env.get("XDG_RUNTIME_DIR")
    if runtime and "XDG_RUNTIME_DIR" not in extra_env and os.path.isdir(runtime):
        return runtime
    if not any(name in extra_env for name in ("TMPDIR", "TEMP", "TMP")):
        return tempfile.gettempdir()
    return _HANDOFF_FALLBACK_DIR if os.name == "posix" else tempfile.gettempdir()


def write_env_handoff(extra_env: Mapping[str, str], base_env: Mapping[str, str] | None = None) -> Path:
    """Write a flat JSON mapping to an exclusive 0600 file in a new 0700 directory.

    base_env: operator snapshot for _handoff_parent; None means os.environ.

    Returns:
        The path of the written file; the child consumes and deletes it with :func:`read_env_handoff`.
    """
    parent = _handoff_parent(extra_env, os.environ if base_env is None else base_env)
    directory = tempfile.mkdtemp(prefix="parrot-sdd-env-", dir=parent)
    path = Path(directory) / ENV_HANDOFF_NAME
    try:
        os.chmod(directory, 0o700)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(dict(extra_env), handle)
    except BaseException:
        _discard_env_handoff(path)
        raise
    return path


def _handoff_unreadable() -> LaunchError:
    """Build the value-free error for an unusable handoff."""
    return LaunchError(2, "worker environment handoff is missing, unsafe or malformed")


def _open_handoff_parent(path: Path) -> int:
    """Open the handoff's parent directory once it is proven ours; the caller closes the descriptor.

    Raises:
        LaunchError: _handoff_unreadable() when the parent's name lacks "parrot-sdd-env-", or it is a symlink or
            not a directory, not owned by this user, or has any group/other permission bit.
    """
    if not path.parent.name.startswith("parrot-sdd-env-"):
        raise _handoff_unreadable()
    uid = os.getuid() if hasattr(os, "getuid") else None
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        dir_fd = os.open(path.parent, flags)  # O_NOFOLLOW: a symlinked parent fails here
    except OSError:
        raise _handoff_unreadable() from None
    try:
        info = os.fstat(dir_fd)
    except OSError:
        os.close(dir_fd)
        raise _handoff_unreadable() from None
    if not stat.S_ISDIR(info.st_mode) or (uid is not None and info.st_uid != uid) or info.st_mode & 0o077:
        os.close(dir_fd)
        raise _handoff_unreadable()
    return dir_fd


def read_env_handoff(path: Path) -> dict[str, str]:
    """Validate ownership, mode and payload; delete file and directory before returning.

    Raises:
        LaunchError: Exit code 2 for a missing, symlinked, non-regular, foreign-owned, group/other
            accessible or malformed handoff, or an unsafe parent directory (symlink, not a directory,
            foreign-owned, group/other accessible or not parrot-sdd-env-); nothing inside such a parent
            is deleted. The message never contains payload content.
    """
    dir_fd = _open_handoff_parent(path)
    try:
        uid = os.getuid() if hasattr(os, "getuid") else None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
        try:
            if os.open in os.supports_dir_fd:
                fd = os.open(path.name, flags, dir_fd=dir_fd)
            else:
                fd = os.open(path, flags)
        except OSError:
            _discard_env_handoff(path)
            raise _handoff_unreadable() from None
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or (uid is not None and info.st_uid != uid)
                or info.st_mode & 0o077
                or info.st_size > _ENV_HANDOFF_MAX_BYTES
            ):
                raise _handoff_unreadable()
            with os.fdopen(fd, "rb", closefd=False) as handle:
                raw = handle.read(_ENV_HANDOFF_MAX_BYTES + 1)
        except LaunchError:
            os.close(fd)
            _discard_env_handoff(path)
            raise
        except OSError:
            os.close(fd)
            _discard_env_handoff(path)
            raise _handoff_unreadable() from None
        os.close(fd)
        try:
            # Strict: values must never stay on disk once a worker can start, so a failed delete refuses.
            if os.unlink in os.supports_dir_fd:
                os.unlink(path.name, dir_fd=dir_fd)
            else:
                os.unlink(path)
        except OSError:
            _discard_env_handoff(path)
            raise LaunchError(2, "worker environment handoff could not be deleted; refusing to launch") from None
        _discard_env_handoff(path)  # the file is gone; this removes the now-empty private directory
    finally:
        os.close(dir_fd)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise _handoff_unreadable() from None
    if not isinstance(payload, dict):
        raise _handoff_unreadable()
    for name, value in payload.items():
        if not isinstance(name, str) or not isinstance(value, str) or "\x00" in value:
            raise _handoff_unreadable()
        try:
            _check_env_name(name)
        except LaunchError:
            raise _handoff_unreadable() from None
    return payload


def _discard_env_handoff(path: Path) -> None:
    """Remove an owned handoff entry and its directory best-effort, without raising.

    Never follows a symlink and never deletes recursively: only the entry itself (when owned by this
    user and not a directory) and then its parent directory (when empty, owned and not a symlink).
    """
    uid = os.getuid() if hasattr(os, "getuid") else None
    try:
        info = os.lstat(path)
        if not stat.S_ISDIR(info.st_mode) and (uid is None or info.st_uid == uid):
            os.unlink(path)
    except OSError:
        pass
    try:
        parent = os.path.dirname(os.fspath(path))
        if not os.path.basename(parent).startswith("parrot-sdd-env-"):
            return
        info = os.lstat(parent)
        if stat.S_ISDIR(info.st_mode) and (uid is None or info.st_uid == uid):
            os.rmdir(parent)
    except OSError:
        pass


def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run a host preparation command through the launcher test seam.

    Args:
        argv: Command and arguments.
        cwd: Working directory.
        env: Explicit environment; ``None`` inherits ``os.environ``.
    """
    command: Sequence[str] = argv
    run_env = None if env is None else dict(env)
    transport = _TMUX_TRANSPORT.get()
    if transport is not None and argv and argv[0] == "tmux":
        # Isolated launch: never let a tmux client inherit a value that was forwarded to the worker.
        executable, sanitized, names = transport
        run_env = {name: value for name, value in (sanitized if env is None else env).items() if name not in names}
        if executable:
            command = [executable, *argv[1:]]
    try:
        return subprocess.run(command, cwd=cwd, check=False, capture_output=True, text=True, env=run_env)
    except OSError as exc:
        raise LaunchError(1, str(exc)) from exc


def _require(result: subprocess.CompletedProcess[str]) -> subprocess.CompletedProcess[str]:
    """Turn an external-command failure into an operator-facing error."""
    if result.returncode:
        raise LaunchError(1, result.stderr.strip() or result.stdout.strip() or "host command failed")
    return result


def _invocation_dir() -> Path:
    """Return the directory the operator launched from.

    Importing ``parrot`` lets navconfig ``chdir`` into its project root, so ``Path.cwd()``
    is no longer where the command was run by the time this module executes. The shell's
    ``PWD`` survives that ``chdir``; fall back to ``Path.cwd()`` only when it is unusable.
    """
    pwd = os.environ.get("PWD")
    if pwd and Path(pwd).is_dir():
        return Path(pwd)
    return Path.cwd()


def _preflight_sandbox(worktree: Path, allowed_domains: Sequence[str]) -> None:
    """Best-effort sync experience state, then fail closed when the sandbox cannot start."""
    try:
        # Keep these imports on the host-side preflight path: this module also runs as the
        # ``python -S`` tmux child, where importing parrot would load project configuration.
        from parrot.knowledge.wiki.experience.fastpath import resolve_plane_dir
        from parrot.knowledge.wiki.experience.sync import sync_global

        plane = resolve_plane_dir(worktree)
        if plane is not None:
            sync_global(plane)
    except Exception:
        logger.debug("experience global sync skipped during sandbox preflight for %s", worktree, exc_info=True)
    try:
        native_claude_sandbox.plan_native_launch(worktree, allowed_domains=allowed_domains)
    except ValueError as exc:
        raise LaunchError(2, str(exc)) from exc
    except RuntimeError as exc:
        raise LaunchError(1, f"native sandbox unavailable ({exc}); refusing to launch") from exc


OFFICIAL_AGY_INSTALL = "curl -fsSL https://antigravity.google/cli/install.sh | bash"

_SNAP_WRAPPER_READ_LIMIT = 4096


def resolve_agy() -> Path:
    """Locate the ``agy`` the launch would exec.

    Returns:
        The path ``shutil.which`` found for ``agy``.

    Raises:
        LaunchError: Exit code 1 when ``agy`` is not on ``PATH``.
    """
    found = shutil.which("agy")
    if found is None:
        raise LaunchError(1, f"missing host prerequisite(s): agy — install the official build: {OFFICIAL_AGY_INSTALL}")
    return Path(found)


def agy_is_snap(agy: Path) -> bool:
    """Tell whether ``agy`` is the community snap.

    True when ``agy`` (as given or after symlink resolution) lives under ``/snap/``, when it resolves to the
    ``snap`` binary itself (the ``snap run`` wrapper, ``/usr/bin/snap``), or when it is a small text wrapper
    script that invokes ``snap run``.

    Args:
        agy: The ``agy`` path found on ``PATH``.

    Returns:
        Whether the launch would exec the community snap.
    """
    if str(agy).startswith("/snap/"):
        return True
    try:
        resolved = agy.resolve()
    except (OSError, RuntimeError):
        resolved = agy
    if str(resolved).startswith("/snap/") or resolved.name == "snap":
        return True
    try:
        with open(resolved, "rb") as handle:
            head = handle.read(_SNAP_WRAPPER_READ_LIMIT)
    except OSError:
        return False
    if b"\0" in head:  # a binary: never a text wrapper
        return False
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return "snap run" in text


def require_official_agy(agy: Path) -> None:
    """Refuse the community snap, naming the official install command.

    Args:
        agy: The ``agy`` path found on ``PATH``.

    Raises:
        LaunchError: Exit code 2 when ``agy`` is the community snap.
    """
    if agy_is_snap(agy):
        raise LaunchError(
            2,
            f"{agy} is the community antigravity-cli snap, which cannot run the SDD flow (no project Python, "
            f"bwrap or ssh inside its confinement). Install the official agy instead: {OFFICIAL_AGY_INSTALL}",
        )


def google_worker_sandbox(sandbox: str | None, allowed_domains: Sequence[str]) -> str:
    """Select the Google worker's sandbox backend, failing closed before ``agy`` starts.

    Args:
        sandbox: The requested sandbox mode; ``None`` means ``required``.
        allowed_domains: Configured network-domain restrictions (unsupported for Google).

    Returns:
        Always :data:`native_claude_sandbox.BACKEND_BUBBLEWRAP`.

    Raises:
        LaunchError: Exit code 2 for ``off``, an invalid mode or domain restrictions; exit code 1 for a
            non-Linux platform, a missing ``bwrap`` or a failed Bubblewrap capability probe.
    """
    mode = (sandbox or "required").strip().lower()
    if mode == "off":
        raise LaunchError(2, "--sandbox off is not allowed for the unattended Google worker")
    if mode not in native_claude_sandbox.SANDBOX_MODES:
        raise LaunchError(2, f"invalid sandbox mode: {sandbox}")
    if allowed_domains:
        raise LaunchError(
            2,
            "network domain restrictions are not supported with --host google (the Bubblewrap wrapper does not "
            "isolate the network); remove --sandbox-allow-domain and the configured domains",
        )
    platform = native_claude_sandbox.sandbox_platform()
    if platform != "linux":
        raise LaunchError(
            1, f"the Google worker requires the Bubblewrap sandbox, which is Linux-only (platform: {platform})"
        )
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        raise LaunchError(1, "missing host prerequisite(s): bwrap — the Google worker requires Bubblewrap")
    usable, reason = native_claude_sandbox.bwrap_probe(bwrap)
    if not usable:
        raise LaunchError(1, f"Bubblewrap probe failed ({reason}); refusing to launch agy")
    return native_claude_sandbox.BACKEND_BUBBLEWRAP


def resolve_primary_checkout(cwd: Path) -> Path:
    """Resolve the primary checkout that owns ``cwd``'s Git directory."""
    try:
        _root, git_dir = worktree_environment.repository_paths(cwd)
    except (OSError, ValueError) as exc:
        raise LaunchError(2, "launch-worker must run inside a Git checkout") from exc
    if git_dir is None:
        raise LaunchError(2, "launch-worker must run inside a Git checkout")
    return git_dir.parent


def resolve_feature(primary: Path, key: str) -> FeatureRef:
    """Resolve a feature id or slug from the primary checkout task indexes."""
    matches: list[FeatureRef] = []
    for index_path in (primary / "sdd" / "tasks" / "index").glob("*.json"):
        if index_path.name == "_orphans.json":
            continue
        try:
            header = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        feature_id = header.get("feature_id")
        slug = header.get("feature")
        spec = header.get("spec")
        if not all(isinstance(value, str) and value for value in (feature_id, slug, spec)):
            continue
        if key.casefold() in {feature_id.casefold(), slug.casefold()}:
            matches.append(
                FeatureRef(feature_id=feature_id, slug=slug, spec=spec, index=str(index_path.relative_to(primary)))
            )
    if not matches:
        matches = _resolve_briefs(primary, key) or _reattach_brief_branch(primary, key)
    if len(matches) != 1:
        raise LaunchError(2, f"could not uniquely resolve feature {key!r}")
    return matches[0]


_BRIEF_KEY = re.compile(r"^key:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", re.MULTILINE)


def _worktree_paths(primary: Path) -> list[Path]:
    """Return every worktree path of the repository (the primary checkout included)."""
    try:
        result = _run(["git", "worktree", "list", "--porcelain"], cwd=primary)
    except LaunchError:
        return []
    if result.returncode:
        return []
    return [Path(line[len("worktree ") :]) for line in result.stdout.splitlines() if line.startswith("worktree ")]


def _repository_roots(primary: Path) -> tuple[Path, ...]:
    """Resolved primary checkout plus every registered worktree of its repository.

    Calls _worktree_paths once; a path that cannot be resolved is skipped. When Git fails, _worktree_paths
    returns [] and the result is (primary.resolve(),), which is today's behaviour.
    """
    roots: list[Path] = [primary.resolve()]
    for path in _worktree_paths(primary):
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


def _brief_frontmatter_key(root: Path, spec: str) -> str | None:
    """Return the ``key:`` of a brief's frontmatter, ``None`` when unreadable or absent."""
    try:
        text = (root / spec).read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    block = text.split("---", 2)[1] if text.count("---") >= 2 else ""
    found = _BRIEF_KEY.search(block)
    return found.group(1) if found else None


def _resolve_briefs(primary: Path, key: str) -> list[FeatureRef]:
    """Find briefs whose slug, ``BRIEF-<slug>`` id or frontmatter key matches ``key`` (case-insensitive).

    A brief lives only in its own worktree (``sdd/briefs/<slug>.index.json`` on its ``fix-*``/``hotfix-*``
    branch), so every worktree of the repository is searched. Each match carries that worktree. When no
    worktree holds it, ``_reattach_brief_branch`` may re-attach its surviving branch.
    """
    wanted = key.casefold()
    matches: list[FeatureRef] = []
    for root in _worktree_paths(primary):
        for index_path in sorted((root / "sdd" / "briefs").glob("*.index.json")):
            try:
                header = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(header, dict) or header.get("type") != "brief":
                continue
            feature_id = header.get("feature_id")
            slug = header.get("feature")
            spec = header.get("spec")
            if not all(isinstance(value, str) and value for value in (feature_id, slug, spec)):
                continue
            names = {feature_id.casefold(), slug.casefold()}
            frontmatter_key = _brief_frontmatter_key(root, spec)
            if frontmatter_key:
                names.add(frontmatter_key.casefold())
            if wanted in names:
                matches.append(
                    FeatureRef(
                        feature_id=feature_id,
                        slug=slug,
                        spec=spec,
                        index=str(index_path.relative_to(root)),
                        worktree=str(root),
                    )
                )
    return matches


def _reattach_brief_branch(primary: Path, key: str) -> list[FeatureRef]:
    """Re-attach a surviving ``hotfix-<key>-*`` / ``fix-<key>-*`` branch whose worktree is gone.

    Only a branch no worktree has checked out qualifies; it is added under the resolved worktree root and the
    brief is then resolved from it (issue:1b8289182630).

    Args:
        primary: The primary checkout.
        key: The brief key the operator passed (e.g. a Jira key).

    Returns:
        The brief refs resolved from the re-attached worktree, or ``[]`` when no branch qualifies.

    Raises:
        LaunchError: exit 2 for ambiguous candidates or an occupied destination; exit 1 when git fails.
    """
    pattern = re.compile(rf"^(?:hotfix|fix)-{re.escape(key)}-.+$", re.IGNORECASE)
    refs = _run(["git", "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"], cwd=primary)
    if refs.returncode:
        return []
    local: set[str] = set()
    remote: set[str] = set()
    for line in refs.stdout.splitlines():
        ref = line.strip()
        if ref.startswith("refs/heads/"):
            name, bucket = ref.removeprefix("refs/heads/"), local
        elif ref.startswith("refs/remotes/origin/"):
            name, bucket = ref.removeprefix("refs/remotes/origin/"), remote
        else:
            continue
        if pattern.match(name):
            bucket.add(name)
    listing = _run(["git", "worktree", "list", "--porcelain"], cwd=primary)
    checked_out = {
        line.removeprefix("branch refs/heads/")
        for line in (listing.stdout.splitlines() if not listing.returncode else [])
        if line.startswith("branch refs/heads/")
    }
    candidates = sorted((local | remote) - checked_out)
    if not candidates:
        return []
    if len(candidates) > 1:
        raise LaunchError(2, f"ambiguous brief branches for {key!r}: {', '.join(candidates)}")
    branch = candidates[0]
    root = _require(
        _run([sys.executable, "-m", "parrot.sdd.scripts.worktree_root", "--root", str(primary)], cwd=primary)
    ).stdout.strip()
    destination = Path(root) / branch
    if os.path.lexists(destination):
        raise LaunchError(2, f"cannot re-attach {branch}: {destination} already exists")
    if branch in local:
        argv = ["git", "worktree", "add", str(destination), branch]
    else:
        argv = ["git", "worktree", "add", "--no-track", "-b", branch, str(destination), f"origin/{branch}"]
    _require(_run(argv, cwd=primary))
    print(f"launch-worker: re-attached brief branch {branch} at {destination}", file=sys.stderr)
    return _resolve_briefs(primary, key)


def ensure_feature_worktree(primary: Path, ref: FeatureRef) -> Path:
    """Provision or reuse the feature worktree using the existing host runner."""
    # Packaged runner (FEAT-633): works in consumer repositories that have no `scripts/` tree.
    result = _run(
        [
            sys.executable,
            "-m",
            "parrot.sdd.scripts.ensure_worktree",
            "--slug",
            ref.slug,
            "--feature-id",
            ref.feature_id,
            "--spec",
            ref.spec,
            "--index",
            ref.index,
            "--json",
        ],
        cwd=primary,
    )
    _require(result)
    try:
        payload = json.loads(result.stdout)
        return Path(payload["path"])
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise LaunchError(1, "ensure_worktree returned invalid JSON") from exc


def _git(worktree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one Git command through the shared subprocess seam."""
    return _run(["git", *args], cwd=worktree)


_UPSTREAM_RETRY_DELAYS = (0.2, 0.4, 0.8, 1.6)


def _set_upstream(worktree: Path, branch: str) -> None:
    """Make ``branch`` track ``origin/<branch>``, tolerating short-lived ``.git/config`` locks.

    Nothing is written when the upstream is already correct. Sandboxed workers of the same repository leave
    an empty read-only ``config.lock`` stub behind for moments at a time, so a failed config write is retried
    briefly; only that stub is ever removed, a real lock is waited for and then reported.

    Args:
        worktree: The feature worktree.
        branch: Its branch, already present on origin.

    Raises:
        LaunchError: Git still fails after the retries, or failed for another reason.
    """
    upstream = f"origin/{branch}"
    current = _git(worktree, "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}")
    if current.returncode == 0 and current.stdout.strip() == upstream:
        return
    for delay in _UPSTREAM_RETRY_DELAYS:
        result = _git(worktree, "branch", "--set-upstream-to", upstream, branch)
        # Git's messages are localized; the path of the file it could not lock is not.
        if result.returncode == 0 or ".git/config" not in result.stderr:
            _require(result)
            return
        # Host-only; imported here because the tmux child runs under python -S.
        from parrot.sdd.scripts.ensure_worktree import _clear_sandbox_config_lock

        if not _clear_sandbox_config_lock(worktree):
            time.sleep(delay)
    _require(_git(worktree, "branch", "--set-upstream-to", upstream, branch))


def _is_ancestor(worktree: Path, older: str, newer: str) -> bool:
    """Return Git's ancestry result while distinguishing command failures."""
    result = _git(worktree, "merge-base", "--is-ancestor", older, newer)
    if result.returncode in (0, 1):
        return result.returncode == 0
    _require(result)
    return False


def prepare_upstream(worktree: Path) -> str:
    """Synchronize a feature branch with origin without resolving divergence."""
    branch = _require(_git(worktree, "rev-parse", "--abbrev-ref", "HEAD")).stdout.strip()
    remote = _require(_git(worktree, "ls-remote", "--heads", "origin", branch)).stdout.strip()
    if not remote:
        # Not ``push -u``: it writes .git/config after pushing, so a lock would fail a push that landed.
        _require(_git(worktree, "push", "origin", branch))
        _set_upstream(worktree, branch)
        return f"launch-worker: pushed and tracking origin/{branch}"

    _require(_git(worktree, "fetch", "origin", branch))
    local = _require(_git(worktree, "rev-parse", "HEAD")).stdout.strip()
    remote_ref = f"origin/{branch}"
    remote_sha = _require(_git(worktree, "rev-parse", remote_ref)).stdout.strip()
    if local == remote_sha:
        _set_upstream(worktree, branch)
        return f"launch-worker: tracking origin/{branch} (up to date)"
    if _is_ancestor(worktree, local, remote_sha):
        _require(_git(worktree, "merge", "--ff-only", remote_ref))
        _set_upstream(worktree, branch)
        return f"launch-worker: fast-forwarded and tracking origin/{branch}"
    if _is_ancestor(worktree, remote_sha, local):
        _set_upstream(worktree, branch)
        return f"launch-worker: tracking origin/{branch} (local ahead)"
    raise LaunchError(2, f"branch diverged from origin/{branch}; reconcile it before launching")


_TMUX_NAME_MAX = 64
_TMUX_UNSAFE = re.compile(r"[^a-z0-9_-]+")


def tmux_session_name(feature_id: str, slug: str) -> str:
    """Return the deterministic tmux session name for a feature.

    The tmux server is shared by every repository of the user and FEAT ids restart at ``FEAT-1`` in each
    one, so the spec slug is part of the name. It stays deterministic so reattach and the duplicate-worker
    guard keep working.

    Args:
        feature_id: Feature id, e.g. ``FEAT-2``.
        slug: Feature (spec) slug, e.g. ``simple-agent``.

    Returns:
        ``sdd-<feature id>-<slug>`` lower-cased, with characters tmux rejects (``.``, ``:``) replaced by
        ``-`` and the slug truncated to keep the name within 64 characters.
    """
    prefix = "sdd-" + _TMUX_UNSAFE.sub("-", feature_id.lower()).strip("-")
    tail = _TMUX_UNSAFE.sub("-", slug.lower()).strip("-")
    tail = tail[: max(_TMUX_NAME_MAX - len(prefix) - 1, 0)].rstrip("-")
    return f"{prefix}-{tail}" if tail else prefix


def legacy_tmux_session_name(feature_id: str) -> str:
    """Return the pre-TASK-5119 session name ``sdd-<FEAT-ID>``, still honoured for live sessions."""
    return f"sdd-{feature_id}"


def _session_path(name: str) -> Path | None:
    """Return the start directory of a tmux session, ``None`` when unknown."""
    try:
        result = _run(["tmux", "display-message", "-p", "-t", f"={name}:", "#{session_path}"], cwd=Path.cwd())
    except LaunchError:
        return None
    path = result.stdout.strip()
    return Path(path) if result.returncode == 0 and path else None


def _existing_session(primary: Path, ref: FeatureRef) -> str:
    """Return the session name to use for ``ref``: the new name, or a live legacy session of this repo.

    A legacy ``sdd-<FEAT-ID>`` session is reused only when it was started inside ``primary`` or one of its
    registered worktrees; one from another repository is ignored, so it can never be attached to.
    """
    name = tmux_session_name(ref.feature_id, ref.slug)
    if tmux_session_exists(name):
        return name
    legacy = legacy_tmux_session_name(ref.feature_id)
    if tmux_session_exists(legacy):
        path = _session_path(legacy)
        if path is not None and any(path.resolve().is_relative_to(root) for root in _repository_roots(primary)):
            return legacy
    return name


def tmux_session_exists(name: str) -> bool:
    """Return whether a tmux session exists, treating absent tmux as absent session."""
    if shutil.which("tmux") is None:
        return False
    try:
        return _run(["tmux", "has-session", "-t", f"={name}"], cwd=Path.cwd()).returncode == 0
    except LaunchError:
        return False


def live_worker_sessions(primary: Path) -> list[str]:
    """Names (sorted) of this repository's live worker tmux sessions (FEAT-965).

    A session counts when its name starts with ``sdd-``, its start directory is inside ``primary`` or one
    of the repository's registered worktrees (``git worktree list``), and its pane is not dead
    (``_dead_worker_status``). No tmux, or no server ⇒ ``[]``. Read-only.

    Args:
        primary: The repository's primary checkout.

    Returns:
        Sorted session names.
    """
    if shutil.which("tmux") is None:
        return []
    try:
        result = _run(["tmux", "list-sessions", "-F", "#{session_name}"], cwd=Path.cwd())
    except LaunchError:
        return []
    if result.returncode != 0:
        return []

    roots = _repository_roots(primary)
    live: list[str] = []
    for name in result.stdout.splitlines():
        name = name.strip()
        if not name.startswith("sdd-"):
            continue
        session_path = _session_path(name)
        if session_path is None:
            continue
        try:
            in_repository = any(session_path.resolve().is_relative_to(root) for root in roots)
        except OSError:
            continue
        if in_repository and _dead_worker_status(name) is None:
            live.append(name)
    return sorted(live)


# A detached launch polls the new pane until the launcher process has exec'ed into claude (the
# worker started) or the pane died. The child imports parrot first, which takes seconds, so a fixed
# short sleep would report success before a failure could happen.
_DETACH_START_TIMEOUT_SECONDS = 30.0
_DETACH_POLL_SECONDS = 0.25


def _dead_worker_status(name: str) -> str | None:
    """Return how a dead worker pane kept by ``remain-on-exit`` ended, or ``None`` when it is not dead.

    Args:
        name: tmux session name.

    Returns:
        ``"status N"`` / ``"signal N"`` for a dead pane, ``None`` for a live pane or a missing session.
    """
    state = _pane_state(name)
    if state is None or not state[0]:
        return None
    return state[1]


def _pane_state(name: str) -> tuple[bool, str, str] | None:
    """Return ``(dead, how_it_ended, current_command)`` for the session's pane, ``None`` when unknown."""
    try:
        result = _run(
            [
                "tmux",
                "display-message",
                "-p",
                "-t",
                f"={name}:",
                "#{pane_dead}|#{pane_dead_status}|#{pane_dead_signal}|#{pane_current_command}",
            ],
            cwd=Path.cwd(),
        )
    except LaunchError:
        return None
    if result.returncode:
        return None
    fields = result.stdout.strip().split("|")
    if len(fields) != 4:
        return None
    dead, status, signal, command = fields
    if dead != "1":
        return False, "", command
    if status:
        return True, f"status {status}", command
    return True, f"signal {signal}" if signal else "unknown status", command


def _await_worker_start(name: str) -> None:
    """Block until a detached worker has exec'ed into claude; raise when it died first."""
    deadline = time.monotonic() + _DETACH_START_TIMEOUT_SECONDS
    while True:
        state = _pane_state(name)
        if state is not None:
            dead, ended, command = state
            if dead:
                raise _dead_worker_error(name, ended)
            if command and not command.startswith("python"):
                return
        if time.monotonic() >= deadline:
            print(
                f"launch-worker: WARNING could not confirm the worker in {name} started within "
                f"{_DETACH_START_TIMEOUT_SECONDS:.0f}s; check it with: tmux attach -t {name}",
                file=sys.stderr,
            )
            return
        time.sleep(_DETACH_POLL_SECONDS)


def _dead_worker_error(name: str, ended: str) -> LaunchError:
    """Build the operator-facing error for a worker that exited inside its tmux session."""
    return LaunchError(
        1,
        f"the worker in tmux session {name} exited ({ended}); inspect it with "
        f"`tmux attach -t {name}`, then remove it with `tmux kill-session -t {name}` before relaunching",
    )


def _attach_session(name: str) -> int:
    """Attach or switch to the requested tmux session.

    attach-session -E needs tmux >= 2.1 (tmux CHANGES, "CHANGES FROM 2.0 TO 2.1": "'update-environment'
    understands '-E' when attach-session is used on an already attached client"). CHANGES records no version
    for switch-client -E; it is verified on tmux 3.4.
    """
    transport = _TMUX_TRANSPORT.get()
    if os.environ.get("TMUX"):
        # -E: do not apply tmux's update-environment from the (forwarded-value-bearing) client.
        flags = ["-E"] if transport is not None else []
        _require(_run(["tmux", "switch-client", *flags, "-t", name], cwd=Path.cwd()))
        return 0
    if transport is not None:
        executable, sanitized, names = transport
        env = {key: value for key, value in sanitized.items() if key not in names}
        os.execvpe(executable or "tmux", ["tmux", "attach-session", "-E", "-t", name], env)
        return 1
    os.execvp("tmux", ["tmux", "attach-session", "-t", name])
    return 1


_TMUX_TRANSPORT: ContextVar[tuple[str | None, Mapping[str, str], frozenset[str]] | None] = ContextVar(
    "sdd_tmux_transport", default=None
)


@contextmanager
def _isolated_tmux_transport(base_env: Mapping[str, str], extra_env: Mapping[str, str]) -> Iterator[None]:
    """Scope explicit, sanitized tmux client environments without mutating ``os.environ``.

    Every tmux client this launch creates (probes, polls, new-session, switch, attach) runs with the
    operator snapshot minus the forwarded names, and with the tmux executable resolved up front.
    """
    executable = shutil.which("tmux", path=base_env.get("PATH") or os.defpath)
    names = frozenset(extra_env)
    sanitized = {name: value for name, value in base_env.items() if name not in names}
    token = _TMUX_TRANSPORT.set((executable, sanitized, names))
    try:
        yield
    finally:
        _TMUX_TRANSPORT.reset(token)


def _tmux_environment(env: Mapping[str, str]) -> list[str]:
    """Build tmux ``-e`` environment assignments for the child server from the launch environment."""
    names = sorted(name for name in env if name.startswith("PARROT_SDD_"))
    for name in ("PATH", "VIRTUAL_ENV", "MCP_TIMEOUT"):
        if name in env and name not in names:
            names.append(name)
    return [f"{name}={env[name]}" for name in names]


def _coder_preflight(worktree: Path, env: dict[str, str]) -> str:
    """Run the host-side parrot-sdd-coder MCP handshake and export its verdict to the worker.

    Fills ``env`` with ``PARROT_SDD_CODER_PREFLIGHT`` (``reachable`` or ``unreachable:<reason>``)
    and a default ``MCP_TIMEOUT`` for the worker's MCP client; an operator-set ``MCP_TIMEOUT``
    is kept. A preflight that raises never aborts the launch: the verdict becomes
    ``unreachable:preflight_error:<ExceptionType>`` and the line says so.

    Args:
        worktree: The prepared worker worktree (its primary checkout holds the ``.mcp.json``).
        env: The worker environment being built; mutated in place.

    Returns:
        The one-line verdict the caller prints on stderr.
    """
    # Host-only; imported here because the tmux child runs under python -S.
    from parrot.sdd.scripts import coder_preflight

    try:
        result = coder_preflight.run_coder_preflight(worktree, environ=env)
    except Exception as exc:  # noqa: BLE001 — a broken preflight must not crash the launch
        env[coder_preflight.PREFLIGHT_ENV] = f"unreachable:preflight_error:{type(exc).__name__}"
        env.setdefault("MCP_TIMEOUT", "90000")
        return (
            f"launch-worker: WARNING parrot-sdd-coder preflight: unreachable "
            f"(preflight_error:{type(exc).__name__}: {exc}); the worker will run the sequential fallback"
        )
    env[coder_preflight.PREFLIGHT_ENV] = result.env_value()
    env.setdefault("MCP_TIMEOUT", "90000")
    if result.reachable:
        return (
            f"launch-worker: parrot-sdd-coder preflight: reachable "
            f"({len(result.tools)} tools, {result.elapsed_s:.1f}s)"
        )
    return (
        f"launch-worker: WARNING parrot-sdd-coder preflight: unreachable ({result.reason}); "
        f"the worker will run the sequential fallback"
    )


def _enable_push_protection(worktree: Path) -> str:
    """Provision the sandbox ``no_push`` guard on the host; a refusal is reported, never fatal.

    ``/sdd-done`` disables it again before pushing the branch.
    """
    # Host-only; imported here because the tmux child runs under python -S.
    from parrot.sdd.scripts import worktree_push_protection

    try:
        return f"launch-worker: {worktree_push_protection.enable(worktree)}"
    except (worktree_push_protection.SyncError, OSError, subprocess.SubprocessError) as exc:
        return f"launch-worker: push protection skipped: {exc}"


def _defer_commit_signing(worktree: Path) -> str | None:
    """Defer commit signing in the worker worktree (worktree_signing.defer_signing), host only.

    Imports parrot.sdd.scripts.worktree_signing inside the function, like _enable_push_protection, because the
    tmux child runs this file under python -S.

    Returns:
        None when signing is not required; otherwise the operator line to print on stderr.

    Raises:
        LaunchError: exit 2 with the SyncError / OSError text when signing is required but could not be deferred.
    """
    # Host-only; imported here because the tmux child runs under python -S.
    from parrot.sdd.scripts import worktree_signing

    try:
        summary = worktree_signing.defer_signing(worktree)
    except (worktree_signing.SyncError, OSError, subprocess.SubprocessError) as exc:
        raise LaunchError(2, f"commit.gpgsign=true but signing could not be deferred: {exc}") from exc
    if summary is None:
        return None
    if summary == "commit signing deferred":
        return (
            "launch-worker: commit.gpgsign=true: signing deferred in this worktree (the sandbox cannot reach your "
            "key); 'parrot sdd worktree push-protection disable' re-signs the worker's commits before /sdd-done pushes"
        )
    return f"launch-worker: {summary}"


_SESSION_RESTORED_NAMES: tuple[str, ...] = ("PATH", "HOME")
"""Forwarded names whose operator value is set in the new session instead of being removed (later windows)."""


def launch(
    key: str,
    *,
    tmux: bool,
    detach: bool,
    sandbox: str | None,
    allowed_domains: Sequence[str],
    no_upstream: bool,
    claude_args: Sequence[str],
    base_env: Mapping[str, str] | None = None,
    gh_token: bool = True,
    host: Literal["claude", "google"] = "claude",
    extra_env: Mapping[str, str] | None = None,
) -> int:
    """Launch a worker; ``extra_env`` overrides reach only that worker, isolated from tmux and ``os.environ``."""
    arguments = dict(
        tmux=tmux,
        detach=detach,
        sandbox=sandbox,
        allowed_domains=allowed_domains,
        no_upstream=no_upstream,
        claude_args=claude_args,
        base_env=base_env,
        gh_token=gh_token,
        host=host,
        extra_env=extra_env,
    )
    if not extra_env:
        return _launch(key, **arguments)
    with _isolated_tmux_transport(dict(os.environ if base_env is None else base_env), extra_env):
        return _launch(key, **arguments)


def _launch(
    key: str,
    *,
    tmux: bool,
    detach: bool,
    sandbox: str | None,
    allowed_domains: Sequence[str],
    no_upstream: bool,
    claude_args: Sequence[str],
    base_env: Mapping[str, str] | None = None,
    gh_token: bool = True,
    host: Literal["claude", "google"] = "claude",
    extra_env: Mapping[str, str] | None = None,
) -> int:
    """Prepare and launch or attach to the worker for one feature.

    ``gh_token=False`` forwards ``--no-gh-token`` so the launcher skips host-side ``GH_TOKEN`` resolution.

    ``base_env`` is the operator's environment captured BEFORE anything imported ``parrot``:
    that import lets navconfig load the project's settings ``.env`` (API keys and other secrets)
    into ``os.environ``. The worker and the tmux client get ``base_env``, never the loaded
    ``os.environ``. ``None`` falls back to ``os.environ`` for callers that never imported parrot.
    """
    extra_env = dict(extra_env or {})
    if host == "google":
        agy = resolve_agy()
        require_official_agy(agy)

    snapshot = dict(os.environ if base_env is None else base_env)  # operator values; never edited below
    env = dict(snapshot)
    for key_to_clear in tuple(env):
        if key_to_clear.startswith("PARROT_SDD_NOTIFY_"):
            env.pop(key_to_clear)
    if sandbox is not None and host == "claude":
        if sandbox not in native_claude_sandbox.SANDBOX_MODES:
            raise LaunchError(2, f"invalid sandbox mode: {sandbox}")
        env[native_claude_sandbox.MODE_ENV] = sandbox
        os.environ[native_claude_sandbox.MODE_ENV] = sandbox  # read by the in-process host preflight
    primary = resolve_primary_checkout(_invocation_dir())
    ref = resolve_feature(primary, key)
    name = _existing_session(primary, ref)
    if tmux_session_exists(name):
        if not tmux:
            raise LaunchError(
                2, f"a worker for {ref.feature_id} already runs in tmux session {name}; use --tmux to attach"
            )
        if extra_env:
            sys.stderr.write(
                f"launch-worker: --env ignored: a worker already runs in tmux session {name}; "
                f"stop it to relaunch with new variables ({', '.join(sorted(extra_env))})\n"
            )
        if detach:
            status = _dead_worker_status(name)
            if status is not None:
                raise _dead_worker_error(name, status)
            print(f"launch-worker: attach with: tmux attach -t {name}", file=sys.stderr)
            return 0
        return _attach_session(name)

    if ref.worktree is not None:
        # A brief: /sdd-brief already provisioned its worktree; never create one here.
        worktree = Path(ref.worktree)
        if not worktree.is_dir():
            raise LaunchError(2, f"brief worktree {worktree} does not exist")
    else:
        worktree = ensure_feature_worktree(primary, ref)
    try:
        # Primary checkout only: the sandboxed session can rewrite its own worktree pyproject.
        config_domains, _config_gh_token = native_claude_sandbox.load_launch_config(primary)
        effective_domains = native_claude_sandbox.merge_domains(
            config_domains, native_claude_sandbox.validate_allowed_domains(allowed_domains)
        )
    except ValueError as exc:
        raise LaunchError(2, str(exc)) from exc
    if host == "google":
        google_worker_sandbox(sandbox or os.environ.get(native_claude_sandbox.MODE_ENV), effective_domains)
        _require_agy_hooks(worktree)
    else:
        _preflight_sandbox(worktree, effective_domains)
    print(_coder_preflight(worktree, env), file=sys.stderr)
    if not no_upstream:
        print(prepare_upstream(worktree), file=sys.stderr)
        # Host-only advisory; imported here because the tmux child runs under python -S.
        from parrot.sdd.scripts.worktree_sync import stale_base_summary

        print(stale_base_summary(worktree), file=sys.stderr)
    print(_enable_push_protection(worktree), file=sys.stderr)
    signing = _defer_commit_signing(worktree)
    if signing is not None:
        print(signing, file=sys.stderr)
    if extra_env:
        sys.stderr.write(f"launch-worker: worker environment: {', '.join(sorted(extra_env))}\n")
    domain_args = (
        [] if host == "google" else [item for domain in allowed_domains for item in ("--sandbox-allow-domain", domain)]
    )
    token_args = [] if host == "google" or gh_token else ["--no-gh-token"]
    if not tmux:
        worker_env = {**env, **extra_env}
        if host == "google":
            return launch_agy_worker(
                list(claude_args), cwd=worktree, initial_prompt=f"run {ref.prompt_id}", base_env=worker_env
            )
        return native_claude_sandbox.launch_worker(
            [*token_args, *domain_args, *claude_args],
            cwd=worktree,
            initial_prompt=f"run {ref.prompt_id}",
            base_env=worker_env,
        )
    if native_claude_sandbox.sandbox_platform() == "windows":
        raise LaunchError(1, "--tmux is not available on native Windows")
    if shutil.which("tmux") is None:
        raise LaunchError(1, "tmux is not available on PATH")
    desktop_keys = ("PATH", "HOME", "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")
    # Built before the forwarded names are popped: notifications need the operator's display values (AC7).
    desktop = {key: env[key] for key in desktop_keys if key in env}
    for forwarded in extra_env:  # never transmit a forwarded name through the tmux client or -e pairs
        env.pop(forwarded, None)
    handoff: Path | None = None
    started = False
    try:
        handoff = write_env_handoff(extra_env, base_env=snapshot) if extra_env else None
        env["PARROT_SDD_NOTIFY_FEATURE"] = ref.feature_id
        env["PARROT_SDD_NOTIFY_SLUG"] = ref.slug
        env["PARROT_SDD_NOTIFY_DESKTOP"] = json.dumps(desktop)
        command = ["tmux", "new-session", "-d", "-s", name, "-c", str(worktree)]
        for assignment in _tmux_environment(env):
            command.extend(("-e", assignment))
        command.extend(
            [
                "--",
                sys.executable,
                "-S",  # no site-packages: parrot (and navconfig's .env loading) cannot be imported by the child
                str(Path(__file__).resolve()),
                "--in-session",
                ref.prompt_id,
                "--cwd",
                str(worktree),
                *(("--host", "google") if host == "google" else ()),
                *domain_args,
                *token_args,
                *(("--env-file", str(handoff)) if handoff is not None else ()),
            ]
        )
        if claude_args:
            command.extend(("--", *claude_args))
        for forwarded in sorted(extra_env):
            if forwarded in _SESSION_RESTORED_NAMES and forwarded in snapshot:
                # Later windows of the session keep the operator's PATH/HOME instead of none at all (AC8).
                command.extend((";", "set-environment", "-t", f"={name}:", forwarded, snapshot[forwarded]))
            else:  # name-only: mark the name removed in the new session (the child re-applies the value itself)
                command.extend((";", "set-environment", "-t", f"={name}:", "-r", forwarded))
        # Same tmux invocation, so the option is set before the child's exit can be processed: a worker
        # that fails keeps its pane (and output) instead of silently taking the session with it.
        command.extend((";", "set-option", "-w", "-t", f"={name}:", "remain-on-exit", "failed"))
        # The tmux client's environment seeds a new server's global environment, which the pane inherits.
        _require(_run(command, cwd=worktree, env=env))
        started = True  # from here on the child owns the handoff
        if detach:
            _await_worker_start(name)
            print(f"launch-worker: attach with: tmux attach -t {name}", file=sys.stderr)
            return 0
    except BaseException:
        # Remove the handoff only when no live child can read it; a starting child deletes it itself (AC9).
        if handoff is not None and (
            not started or not tmux_session_exists(name) or _dead_worker_status(name) is not None
        ):
            _discard_env_handoff(handoff)
        raise
    return _attach_session(name)


AGY_UNATTENDED_ENV = "PARROT_SDD_AGY_UNATTENDED"
AGY_WORKER_ARGS: tuple[str, ...] = ("--agent", "sdd-worker", "--dangerously-skip-permissions")


def agy_environment(base_env: Mapping[str, str] | None, *, unattended: bool) -> dict[str, str]:
    """Build an AGY environment without Claude-native sandbox markers.

    Args:
        base_env: Operator environment, or ``None`` to copy ``os.environ``.
        unattended: Whether to enable the guarded Bubblewrap worker mode.

    Returns:
        A fresh environment mapping for the AGY process.
    """
    env = dict(os.environ if base_env is None else base_env)
    for name in (
        native_claude_sandbox.CACHE_DIR_ENV,
        native_claude_sandbox.ROOTS_ENV,
        native_claude_sandbox.DEGRADED_ENV,
        native_claude_sandbox.BACKEND_ENV,
        AGY_UNATTENDED_ENV,
    ):
        env.pop(name, None)
    if unattended:
        env[AGY_UNATTENDED_ENV] = "1"
        env[native_claude_sandbox.BACKEND_ENV] = native_claude_sandbox.BACKEND_BUBBLEWRAP
    return env


def launch_agy_worker(
    agy_args: Sequence[str],
    *,
    cwd: Path,
    initial_prompt: str,
    base_env: Mapping[str, str] | None = None,
) -> int:
    """Exec the guarded unattended ``sdd-worker`` AGY process.

    Args:
        agy_args: Additional arguments forwarded verbatim to AGY.
        cwd: Feature worktree in which AGY runs.
        initial_prompt: Prompt passed to AGY's print mode.
        base_env: Operator environment, or ``None`` to copy ``os.environ``.

    Returns:
        A launch error code, or 1 if ``execvpe`` unexpectedly returns.
    """
    try:
        agy = resolve_agy()
        require_official_agy(agy)
    except LaunchError as exc:
        print(f"launch-worker: {exc}", file=sys.stderr)
        return exc.exit_code
    command = [str(agy), *AGY_WORKER_ARGS, *agy_args, "-p", initial_prompt]
    env = agy_environment(base_env, unattended=True)
    os.chdir(cwd)
    os.execvpe(command[0], command, env)
    return 1


def _require_agy_hooks(checkout: Path) -> None:
    """Require a current, runnable managed AGY permission hook in ``checkout``.

    Args:
        checkout: Worktree that will host the AGY session.

    Raises:
        LaunchError: Exit code 2 when the hook is absent, stale, or cannot execute.
    """
    from parrot.sdd.installer import _agy_permissions_report

    report = _agy_permissions_report(checkout)
    hint = "run `parrot sdd install --host google` in this repository"
    if report.get("command") is None:
        raise LaunchError(2, f"the agy permission hook is not installed in {checkout}/.agents/hooks.json; {hint}")
    if report.get("stale"):
        raise LaunchError(2, f"the agy permission hook matcher is stale ({report.get('matcher')!r}); {hint}")

    form = report.get("form")
    command = str(report["command"])
    runnable = False
    if form == "launcher":
        runnable = (checkout / "scripts" / "sdd" / "agy_hook.sh").is_file()
    elif form == "bare":
        runnable = shutil.which("parrot") is not None
    elif form == "baked":
        try:
            executable = Path(shlex.split(command)[0])
        except (IndexError, ValueError):
            executable = Path()
        runnable = executable.is_file() and os.access(executable, os.X_OK)
    if not runnable:
        raise LaunchError(2, f"the agy permission hook command is not runnable ({command!r}); {hint}")


def launch_session(
    initial_prompt: str,
    *,
    cwd: Path,
    claude_args: Sequence[str] = (),
    base_env: Mapping[str, str] | None = None,
    host: Literal["claude", "google"] = "claude",
) -> int:
    """Open an interactive Claude or AGY session in ``cwd`` with an initial prompt.

    Used by ``parrot sdd launch brief|fix``: no agent, no sandbox settings, no tmux — identical to typing the
    slash command by hand, except that the operator environment (``base_env``, captured before ``parrot`` was
    imported) is what the host starts from. AGY never receives ``--dangerously-skip-permissions``. Returns a
    host prerequisite error code, or 1 if ``execvpe`` unexpectedly returns.
    """
    if host == "google":
        try:
            agy = resolve_agy()
            require_official_agy(agy)
            _require_agy_hooks(cwd)
        except LaunchError as exc:
            print(f"launch: {exc}", file=sys.stderr)
            return exc.exit_code
        command = [str(agy), *claude_args, "-i", initial_prompt]
        env = agy_environment(base_env, unattended=False)
        os.chdir(cwd)
        os.execvpe(command[0], command, env)
        return 1
    claude = shutil.which("claude")
    if claude is None:
        print("launch: missing host prerequisite(s): claude", file=sys.stderr)
        return 1
    command = [
        claude,
        "--setting-sources",
        "project,local",
        "--model",
        native_claude_sandbox._DEFAULT_MODEL,
        *claude_args,
        initial_prompt,
    ]
    env = dict(os.environ if base_env is None else base_env)
    os.chdir(cwd)
    os.execvpe(command[0], command, env)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the tmux child mode and launch Claude from its prepared worktree."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-session", metavar="FEAT-ID")
    # The worktree is passed explicitly rather than trusted from the process cwd.
    parser.add_argument("--cwd", type=Path, default=None)
    parser.add_argument("--host", choices=("claude", "google"), default="claude")
    parser.add_argument("--sandbox-allow-domain", action="append", default=[])
    parser.add_argument("--no-gh-token", action="store_true", default=False)
    parser.add_argument("--env-file", type=Path, default=None)
    parser.add_argument("claude_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.in_session is None:
        parser.error("--in-session is required")
    if args.env_file is not None:
        # Consume (and delete) the private handoff before any host is resolved or launched.
        try:
            os.environ.update(read_env_handoff(args.env_file))
        except LaunchError as exc:
            sys.stderr.write(f"launch-worker: {exc}\n")
            return exc.exit_code
    forwarded = list(args.claude_args)
    if forwarded[:1] == ["--"]:
        forwarded.pop(0)
    if args.host == "google":
        return launch_agy_worker(forwarded, cwd=args.cwd or _invocation_dir(), initial_prompt=f"run {args.in_session}")
    domain_args = [item for domain in args.sandbox_allow_domain for item in ("--sandbox-allow-domain", domain)]
    token_args = ["--no-gh-token"] if args.no_gh_token else []
    return native_claude_sandbox.launch_worker(
        [*token_args, *domain_args, *forwarded],
        cwd=args.cwd or _invocation_dir(),
        initial_prompt=f"run {args.in_session}",
    )


if __name__ == "__main__":
    raise SystemExit(main())
