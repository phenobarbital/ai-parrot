"""Preview or remove local coder branches already delivered for one SDD feature."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from parrot.sdd.scripts.procedure_advice import CLOSED_STATUSES, feature_index

_ATTEMPT = re.compile(r"(TASK-[0-9]+)-a[1-9][0-9]*(?:-([0-9a-f]{32}))?")


def _git(root: Path, *args: str, commands: str | None = None) -> str:
    """Read Git state or perform a guarded ref transaction."""
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(root), *args],
        input=commands,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


def _reserved_refs(root: Path) -> set[str]:
    """Include branches temporarily detached by a rebase or bisect in any worktree."""
    common = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))
    reserved: set[str] = set()
    linked = common / "worktrees"
    for admin in [common, *(linked.iterdir() if linked.is_dir() else ())]:
        for marker in ("rebase-merge/head-name", "rebase-apply/head-name", "rebase-merge/update-refs", "BISECT_START"):
            try:
                lines = (admin / marker).read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                continue
            for name in lines:
                if name.startswith("refs/heads/"):
                    reserved.add(name)
                elif marker == "BISECT_START":
                    reserved.add(f"refs/heads/{name}")
    return reserved


def _attempts(root: Path, feature: str) -> dict[str, tuple[str, str]]:
    """Collect direct local attempt refs and the feature checkout, excluding symbolic aliases."""
    ref = f"refs/heads/{feature}"
    reserved = _reserved_refs(root)
    if ref in reserved:
        raise ValueError(f"{feature} is being rebased or bisected")
    lines = _git(
        root, "for-each-ref", "--format=%(refname)%09%(objectname)%09%(symref)%09%(worktreepath)", ref, f"{ref}--TASK-*"
    )
    branches = {}
    for line in lines.splitlines():
        name, tip, alias, checkout = line.split("\t", 3)
        if not alias and (name == ref or _ATTEMPT.fullmatch(name.removeprefix(f"{ref}--"))):
            branches[name] = (tip, "reserved" if name in reserved else checkout)
    return branches


def _settled(checkout: str, feature_id: str, execution: str | None) -> bool:
    """Require a closed, idle execution when the feature worktree still holds its journal."""
    if not checkout:
        # Historical closeouts have no worktree or journals. Require the delivered index and ancestry below.
        return True
    if not execution:
        return False
    uid = str(UUID(hex=execution))
    path = Path(checkout) / ".sdd-coder" / "executions" / f"{uid}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(record, dict)
        and record.get("feature_id") == feature_id
        and record.get("execution_id") == uid
        and record.get("worktree_path") == checkout
        and record.get("status") == "closed"
        and record.get("admitted_attempts") == {}
        and record.get("native_reservations") == {}
        and record.get("outstanding_job_ids") == []
    )


def _delivery(root: Path, branch: str, feature_id: str, slug: str) -> tuple[str, set[str]] | None:
    """Read closed tasks from the exact origin commit used for ancestry checks."""
    ref = f"refs/remotes/origin/{branch}"
    _git(root, "check-ref-format", ref)
    rows = _git(root, "for-each-ref", "--format=%(refname) %(objectname) %(symref)", ref)
    for row in rows.splitlines():
        name, tip, alias = row.split(" ", 2)
        if name != ref or alias:
            continue
        path = f"sdd/tasks/index/{slug}.json"
        if not _git(root, "ls-tree", tip, "--", path):
            return None
        index = json.loads(_git(root, "show", f"{tip}:{path}"))
        if (
            not isinstance(index, dict)
            or index.get("feature_id") != feature_id
            or index.get("feature") != slug
            or not index.get("completed_at")
        ):
            return None
        tasks = {
            task["id"]
            for task in index["tasks"]
            if task["status"] in CLOSED_STATUSES and task.get("verification") == "verified"
        }
        return tip, tasks
    return None


def _prune(root: Path, feature_id: str, apply: bool) -> None:
    """Check branch ownership and ancestry, then atomically delete only unchanged refs."""
    if not re.fullmatch(r"FEAT-[0-9]+", feature_id):
        raise ValueError("Expected an exact FEAT-<number> identifier")
    root = Path(_git(root, "rev-parse", "--show-toplevel").rstrip("\n"))
    index = feature_index(root, {"feature": feature_id})
    if not index or index.get("feature_id") != feature_id:
        raise ValueError(f"No index found for {feature_id}")
    slug = index["feature"]
    if not isinstance(slug, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", slug):
        raise ValueError("Invalid feature slug")
    feature = f"feat-{feature_id}-{slug}"
    feature_ref = f"refs/heads/{feature}"
    branches = _attempts(root, feature)
    checkout = branches.get(feature_ref, ("", ""))[1]
    kept: dict[str, str] = {}
    candidates: dict[str, str] = {}
    for ref, (_tip, occupied) in branches.items():
        match = _ATTEMPT.fullmatch(ref.removeprefix(f"{feature_ref}--"))
        if not match:
            continue
        if occupied:
            kept[ref] = "checked out or reserved by Git"
        elif not _settled(checkout, feature_id, match[2]):
            kept[ref] = "execution active or unknown"
        else:
            candidates[ref] = match[1]

    deletes: dict[str, str] = {}
    guards: dict[str, str] = {}
    for target in (feature, index.get("base_branch")):
        if not candidates or not target:
            continue
        delivery = _delivery(root, target, feature_id, slug)
        if not delivery:
            continue
        tip, tasks = delivery
        merged = _git(
            root, "for-each-ref", f"--merged={tip}", "--format=%(refname) %(objectname)", f"{feature_ref}--TASK-*"
        )
        for line in merged.splitlines():
            ref, oid = line.split()
            if ref in candidates and candidates[ref] in tasks and branches[ref][0] == oid:
                guards[f"refs/remotes/origin/{target}"] = tip
                deletes[ref] = oid
                del candidates[ref]
    for ref in candidates:
        kept[ref] = "no verified delivery containing this tip"

    if apply and deletes:
        # Git update-ref does not protect checked-out branches. Recheck occupancy before
        # committing, and bind both the proof of delivery and every deletion to their OIDs.
        if _attempts(root, feature) != branches:
            raise ValueError("Branches or worktrees changed during inspection, retry cleanup")
        commands = [f"verify {ref} {tip}\n" for ref, tip in guards.items()]
        commands.extend(f"delete {ref} {tip}\n" for ref, tip in deletes.items())
        _git(root, "update-ref", "--no-deref", "--stdin", commands="".join(commands))

    action = "deleted" if apply else "would delete"
    for ref in deletes:
        sys.stdout.write(f"{action} {ref.removeprefix('refs/heads/')}\n")
    for ref, reason in kept.items():
        sys.stdout.write(f"kept {ref.removeprefix('refs/heads/')} ({reason})\n")
    sys.stdout.write(f"{feature_id} coder branches: {action} {len(deletes)}, kept {len(kept)}\n")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the closeout helper in preview mode unless explicitly applying."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("feature_id")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Feature worktree or repository checkout")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Delete eligible local branches")
    mode.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    args = parser.parse_args(argv)
    try:
        _prune(args.root, args.feature_id, args.apply)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        sys.stderr.write(f"Branch cleanup refused: {exc}\n")
        return 2
    return 0
