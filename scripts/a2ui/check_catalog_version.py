#!/usr/bin/env python3
"""Trusted-baseline guard for the Parrot A2UI catalog version (FEAT-950 D25 / AC10).

The committed ``parrot_catalog.json`` + ``version.lock`` pair is compared with the pair at a *baseline
commit* (the PR base or the push-before SHA), read with read-only git: no fetch, no network, no writes.

* Each pair must be self-consistent: ``lock.version`` equals the version in the artifact ``title`` and
  ``lock.schema_sha256`` equals the canonical hash of the artifact without its ``title``.
* A changed hash needs a strictly greater numeric ``major.minor.patch``; an equal hash never decreases it.
* Fail closed: missing object, half a pair, unavailable or all-zero SHA, malformed version or lock.
* Bootstrap only when the baseline has neither file and the current pair is consistent at ``1.1.0``.

There is deliberately no bypass flag.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

SPEC_DIR = "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec"
ARTIFACT = f"{SPEC_DIR}/parrot_catalog.json"
LOCK = f"{SPEC_DIR}/version.lock"
BOOTSTRAP_VERSION = "1.1.0"
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


class GuardError(Exception):
    """A condition the guard fails closed on."""


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)  # noqa: S603,S607


def _version_tuple(version: Any) -> tuple[int, int, int]:
    match = _VERSION.fullmatch(version) if isinstance(version, str) else None
    if match is None:
        raise GuardError(f"malformed version {version!r} (expected numeric major.minor.patch)")
    return int(match[1]), int(match[2]), int(match[3])


def schema_sha256(document: dict[str, Any]) -> str:
    """Canonical hash of ``document`` without its ``title``."""
    payload = {key: value for key, value in document.items() if key != "title"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_pair(artifact_text: str, lock_text: str, *, where: str) -> tuple[str, str]:
    """Validate one artifact/lock pair; return ``(version, schema_sha256)``."""
    try:
        document = json.loads(artifact_text)
        lock = json.loads(lock_text)
    except ValueError as exc:
        raise GuardError(f"{where}: unreadable JSON ({exc})") from exc
    if not isinstance(document, dict) or not isinstance(lock, dict):
        raise GuardError(f"{where}: artifact and lock must be JSON objects")
    version = lock.get("version")
    _version_tuple(version)
    title = document.get("title")
    if title != f"parrot-catalog@{version}":
        raise GuardError(f"{where}: artifact title {title!r} does not carry lock version {version!r}")
    digest = schema_sha256(document)
    if lock.get("schema_sha256") != digest:
        raise GuardError(f"{where}: lock schema_sha256 is stale (artifact hashes to {digest})")
    return version, digest


def _baseline_pair(repo: Path, sha: str) -> tuple[str, str] | None:
    """Return the baseline pair, ``None`` when the baseline has neither file; raise on anything else."""
    if _git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
        raise GuardError(f"baseline commit {sha} is not available in this clone")
    texts: dict[str, str] = {}
    for path in (ARTIFACT, LOCK):
        listing = _git(repo, "ls-tree", sha, "--", path)
        if listing.returncode != 0:
            raise GuardError(f"cannot list {path} at {sha}")
        if not listing.stdout.strip():
            continue
        shown = _git(repo, "show", f"{sha}:{path}")
        if shown.returncode != 0:
            raise GuardError(f"cannot read {path} at {sha}")
        texts[path] = shown.stdout.decode("utf-8")
    if not texts:
        return None
    if len(texts) != 2:
        raise GuardError(f"baseline {sha} holds only half of the artifact/lock pair")
    return _load_pair(texts[ARTIFACT], texts[LOCK], where=f"baseline {sha}")


def check(repo: Path, base_commit: str) -> str:
    """Run the guard; return a one-line verdict or raise :class:`GuardError`."""
    if not _SHA.fullmatch(base_commit or "") or set(base_commit) == {"0"}:
        raise GuardError(f"--base-commit must be a full non-zero commit SHA, got {base_commit!r}")
    try:
        artifact_text = (repo / ARTIFACT).read_text(encoding="utf-8")
        lock_text = (repo / LOCK).read_text(encoding="utf-8")
    except OSError as exc:
        raise GuardError(f"current artifact/lock pair is unreadable ({exc})") from exc
    version, digest = _load_pair(artifact_text, lock_text, where="current")
    baseline = _baseline_pair(repo, base_commit)
    if baseline is None:
        if version != BOOTSTRAP_VERSION:
            raise GuardError(f"bootstrap requires version {BOOTSTRAP_VERSION}, found {version}")
        return f"bootstrap ok ({version})"
    base_version, base_digest = baseline
    if digest != base_digest:
        if _version_tuple(version) <= _version_tuple(base_version):
            raise GuardError(
                f"catalog schema changed but version {version} is not greater than the baseline {base_version}"
            )
        return f"schema changed, version bumped {base_version} -> {version}"
    if _version_tuple(version) < _version_tuple(base_version):
        raise GuardError(f"version decreased from {base_version} to {version}")
    return f"unchanged schema, version {version}"


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry: ``--base-commit <full SHA>``; returns 0 on pass, 1 on any failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-commit", required=True, help="full SHA of the trusted baseline commit")
    parser.add_argument("--repo", default=".", help="repository root (default: current directory)")
    args = parser.parse_args(argv)
    try:
        verdict = check(Path(args.repo), args.base_commit)
    except GuardError as exc:
        print(f"check_catalog_version: FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"check_catalog_version: {verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
