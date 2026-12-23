"""Remote-sandbox manifest and fail-closed diff validation for the Antigravity seat (FEAT-966 M5).

Pure and SDK-free. Nothing returned by the remote sandbox is applied locally unless
``validate_remote_diff`` accepted the complete diff first (AC-12).

Manifest key convention: project entries are keyed relative to ``PROJECT_ROOT``; a scratch entry keeps a
``scratch/`` prefix in its key (and carries its ``kind``). ``diff_manifests`` skips keys starting with
``SCRATCH_ROOT + "/"``; ``validate_remote_diff`` still rejects a scratch entry whose ``kind`` is ``"link"``.
Because of that prefix, ``build_baseline`` refuses a declared project path under ``scratch/``: its changes
would otherwise be silently ignored.

Protected paths (``.git/``, ``sdd/``, ``.sdd-coder/``) may appear unchanged in a manifest (the read-only task
file and spec live under ``sdd/``); any addition, modification or deletion of one blocks the application.
"""

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
from typing import Dict, List, Literal, Sequence

from pydantic import BaseModel

from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError
from parrot.flows.dev_loop.sdd_coder.fidelity import (
    has_path_placeholder,
    match_declared_paths,
    validate_path_placeholder,
)

PROJECT_ROOT: str = "project"
SCRATCH_ROOT: str = "scratch"  # sibling of PROJECT_ROOT; never overlaps it
_PROTECTED_PREFIXES = (".git/", "sdd/", ".sdd-coder/")
_CHUNK = 1024 * 1024


class RemoteFidelityError(DispatchExecutionError):
    """A remote change the bridge must not apply.

    ``code`` is one of: undeclared_change, readonly_modified, readonly_deleted, protected_path, unsafe_path,
    unsupported_deletion, incomplete_listing, limit_exceeded, unverifiable_hash.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class RemoteEntry(BaseModel):
    """One file of a manifest."""

    path: str  # normalized, POSIX, relative to PROJECT_ROOT
    sha256: str
    size: int
    writable: bool
    kind: Literal["file", "link", "other"] = "file"


class RemoteManifest(BaseModel):
    """Files keyed by normalized path."""

    entries: Dict[str, RemoteEntry]


class RemoteDiff(BaseModel):
    """Project-root changes between a baseline and a remote manifest."""

    added: List[str]
    modified: List[str]
    deleted: List[str]


def _normalize(path: str) -> str:
    """Validate that a path is a normalized POSIX relative path.

    Args:
        path: Candidate path.

    Returns:
        The path itself, which is already in normalized form.

    Raises:
        RemoteFidelityError: ``unsafe_path`` for an absolute path, a backslash or NUL character, or an empty,
            ``.`` or ``..`` segment.
    """
    if "\\" in path or "\0" in path or PurePosixPath(path).is_absolute():
        raise RemoteFidelityError("unsafe_path", f"not a relative POSIX path: {path!r}")
    # Split the raw string: PurePosixPath would silently collapse empty and '.' segments.
    if any(segment in ("", ".", "..") for segment in path.split("/")):
        raise RemoteFidelityError("unsafe_path", f"path is not normalized: {path!r}")
    return path


def _is_scratch(path: str) -> bool:
    """Whether a manifest key belongs to the scratch root."""
    return path.startswith(SCRATCH_ROOT + "/")


def _is_protected(path: str) -> bool:
    """Whether a path is, or lies under, a protected directory."""
    return f"{path}/".startswith(_PROTECTED_PREFIXES)


def _sha256_file(path: Path) -> tuple[str, int]:
    """Stream a file and return its sha256 hex digest and size in bytes."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest:
    """Hash existing files under cwd. writable = the task's declared files; read_only = contract files.

    A declared writable path that does not exist yet is simply absent from the baseline (it will be an addition).
    Rejects a path that escapes cwd or resolves through a link. A path listed both as writable and read-only is
    treated as read-only.

    Args:
        cwd: Local checkout the paths are relative to.
        writable: Files the task declares as CREATE or MODIFY.
        read_only: Contract files the remote agent may read but never change.

    Returns:
        The manifest of the declared files that exist.

    Raises:
        RemoteFidelityError: ``unsafe_path`` for a path that is not normalized, lies under the scratch root,
            escapes ``cwd``, goes through a symlink, or names something other than a regular file.
    """
    root = Path(cwd).resolve()
    entries: Dict[str, RemoteEntry] = {}
    declared = [(path, True) for path in writable] + [(path, False) for path in read_only]
    for raw, is_writable in declared:
        rel = _normalize(raw)
        if _is_scratch(rel):
            raise RemoteFidelityError("unsafe_path", f"declared path collides with the scratch root: {rel}")
        placeholder_err = validate_path_placeholder(rel)
        if placeholder_err is not None:
            raise RemoteFidelityError("unsafe_path", f"invalid path placeholder in {rel!r}: {placeholder_err}")
        if has_path_placeholder(rel):
            if not is_writable:
                raise RemoteFidelityError("unsafe_path", f"read-only path cannot use <NNN> placeholder: {rel}")
            # A CREATE placeholder has no concrete path yet: never probe or hash it.
            continue
        current = root
        for segment in rel.split("/"):
            current = current / segment
            if current.is_symlink():
                raise RemoteFidelityError("unsafe_path", f"path resolves through a link: {rel}")
        if not current.resolve().is_relative_to(root):
            raise RemoteFidelityError("unsafe_path", f"path escapes the checkout: {rel}")
        if not current.exists():
            continue
        if not current.is_file():
            raise RemoteFidelityError("unsafe_path", f"not a regular file: {rel}")
        sha256, size = _sha256_file(current)
        entries[rel] = RemoteEntry(path=rel, sha256=sha256, size=size, writable=is_writable)
    return RemoteManifest(entries=entries)


def diff_manifests(baseline: RemoteManifest, remote: RemoteManifest) -> RemoteDiff:
    """Additions, modifications (by sha256) and deletions under PROJECT_ROOT. Scratch entries are ignored.

    Args:
        baseline: Manifest of the local files that were uploaded.
        remote: Manifest of the remote tree after the agent ran.

    Returns:
        The sorted project-root changes.
    """
    project = {key: entry for key, entry in remote.entries.items() if not _is_scratch(key)}
    return RemoteDiff(
        added=sorted(key for key in project if key not in baseline.entries),
        modified=sorted(
            key
            for key, entry in project.items()
            if key in baseline.entries and baseline.entries[key].sha256 != entry.sha256
        ),
        deleted=sorted(key for key in baseline.entries if key not in project),
    )


def validate_remote_diff(
    diff: RemoteDiff,
    baseline: RemoteManifest,
    remote: RemoteManifest,
    *,
    writable: Sequence[str],
    max_files: int,
    max_bytes: int,
) -> List[str]:
    """Return the paths safe to apply, or raise RemoteFidelityError.

    Checked in this order, before any download is selected: limits -> unsafe paths/links -> protected paths
    (sdd/, .git/, .sdd-coder/) -> read-only modified/deleted -> undeclared additions/modifications ->
    deletions (always unsupported_deletion).

    Args:
        diff: Changes returned by ``diff_manifests``.
        baseline: Manifest of the local files that were uploaded.
        remote: Manifest of the remote tree, scratch entries included.
        writable: Files the task declares as CREATE or MODIFY.
        max_files: Maximum number of remote entries, scratch included.
        max_bytes: Maximum total size of the remote entries, scratch included.

    Returns:
        The sorted added and modified paths, all of them declared writable.

    Raises:
        RemoteFidelityError: For the first failing check; ``code`` names it.
    """
    count = len(remote.entries)
    if count > max_files:
        raise RemoteFidelityError("limit_exceeded", f"remote file count {count} exceeds {max_files}")
    total = sum(max(entry.size, 0) for entry in remote.entries.values())
    if total > max_bytes:
        raise RemoteFidelityError("limit_exceeded", f"remote size {total} bytes exceeds {max_bytes}")

    for key, entry in sorted(remote.entries.items()):
        _normalize(key)
        if _is_scratch(key):
            if entry.kind == "link":
                raise RemoteFidelityError("unsafe_path", f"link in the scratch root: {key}")
            continue
        if entry.path != key:
            raise RemoteFidelityError("unsafe_path", f"entry path {entry.path!r} does not match its key {key!r}")
        if entry.kind != "file":
            raise RemoteFidelityError("unsafe_path", f"{entry.kind} entry under the project: {key}")

    changed = [*diff.added, *diff.modified, *diff.deleted]
    for path in changed:
        _normalize(path)
    for path in changed:
        if _is_protected(path):
            raise RemoteFidelityError("protected_path", f"change to a protected path: {path}")

    read_only = {key for key, entry in baseline.entries.items() if not entry.writable}
    for path in diff.modified:
        if path in read_only:
            raise RemoteFidelityError("readonly_modified", f"read-only file modified: {path}")
    for path in diff.deleted:
        if path in read_only:
            raise RemoteFidelityError("readonly_deleted", f"read-only file deleted: {path}")

    changed_writable = [*diff.added, *diff.modified]
    matched = match_declared_paths(writable, changed_writable)
    for path in changed_writable:
        if path not in matched:
            raise RemoteFidelityError("undeclared_change", f"change to an undeclared file: {path}")

    if diff.deleted:
        raise RemoteFidelityError("unsupported_deletion", f"deletions are not supported: {', '.join(diff.deleted)}")

    return sorted([*diff.added, *diff.modified])
