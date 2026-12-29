"""Discover SDD worktrees and report their task state and health.

Read-only: never writes files or runs mutating git commands.
CLI: ``python -m scripts.sdd.worktree_status [--json]``
Library: ``from scripts.sdd.worktree_status import discover_worktree_reports``
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Literal, Sequence, get_args

from pydantic import BaseModel, Field, computed_field

from parrot.sdd.config import LEGACY_WORKTREE_ROOT, worktree_root

# ---------------------------------------------------------------------------
# Branch-name patterns
# ---------------------------------------------------------------------------

_FEAT_BRANCH_RE = re.compile(r"^feat-(?:FEAT-)?(\d+)-(.+)$")
_HOTFIX_BRANCH_RE = re.compile(r"^hotfix-([A-Z]+-\d+)-(.+)$")
# sdd-coder pool sub-worktree suffix, e.g. "...--TASK-3505-a1-6818142afc1542a0bdd479267b8ccb6e"
# (FEAT-549). These are task-level attempt branches nested inside a feature
# worktree, not feature worktrees themselves, and must never be reported as
# one (they would otherwise pass _FEAT_BRANCH_RE with a garbage slug).
_POOL_SUB_WORKTREE_RE = re.compile(r"--TASK-\d+-a\d+-[0-9a-f]+$")

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


#: The four task states the per-spec index schema allows (sdd/WORKFLOW.md).
TaskStatus = Literal["pending", "in-progress", "done", "done-with-issues"]
_KNOWN_STATUSES: frozenset[str] = frozenset(get_args(TaskStatus))


class _IndexTask(BaseModel):
    """A task entry read from a per-spec index, schema-valid status or not.

    ``status`` is normally one of :data:`TaskStatus`, but an index can carry a
    value outside it (FEAT-892's ``/sdd-task`` run wrote ``"blocked"``). Such a
    value is kept verbatim and flagged by ``unknown_status`` instead of being
    guessed into a known state or raising: one off-schema entry used to crash
    the whole ``--reconcile`` board, and dropping it made a worktree look
    finished (``ready_for_done``) while a task was still open.
    """

    id: str
    status: str

    @computed_field  # type: ignore[prop-decorator]
    @property
    def unknown_status(self) -> bool:
        """Whether ``status`` is outside the four-value index schema."""
        return self.status not in _KNOWN_STATUSES


class WorktreeTaskStatus(_IndexTask):
    """Per-task status as seen from a worktree's index."""

    completed_at: str | None = None


class WorktreeHealth(BaseModel):
    """Health signals for a single worktree."""

    dirty_count: int = 0
    unpushed_count: int = 0
    live_process_count: int = 0
    #: ``git status`` failed — ``dirty_count`` is not trustworthy. Never report
    #: this worktree as clean (FEAT-619 / issue:6b0b91e1f5b2).
    dirty_unknown: bool = False
    #: ``git log origin/<base>..HEAD`` failed (commonly: the remote-tracking ref
    #: does not exist locally) — ``unpushed_count`` is not trustworthy.
    unpushed_unknown: bool = False


class WorktreeReport(BaseModel):
    """Complete worktree state for one feature."""

    feature_slug: str
    feature_id: str | None = None
    #: ``"non-sdd"`` marks a worktree under the resolved worktree root whose branch is not an SDD branch;
    #: ``"legacy"`` marks one still registered under ``.claude/worktrees/`` (FEAT-802 — move it). Both are
    #: health only, no tasks, never ready_for_done (FEAT-582 §8).
    flow_type: Literal["feature", "hotfix", "non-sdd", "legacy"]
    worktree_path: str
    branch: str
    base_branch: str = "dev"
    health: WorktreeHealth = Field(default_factory=WorktreeHealth)
    tasks: list[WorktreeTaskStatus] = Field(default_factory=list)
    index_found: bool = True
    ready_for_done: bool = False


# ---------------------------------------------------------------------------
# Git helper
# ---------------------------------------------------------------------------


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run a git command, return CompletedProcess (never raises on failure).

    A missing/deleted ``cwd`` (e.g. a worktree directory removed without
    ``git worktree remove``/``prune``) would otherwise raise ``OSError``
    before git even runs; that is caught here and reported as a synthetic
    non-zero-exit failure instead, matching the "never raises" contract.
    """
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            text=True,
            capture_output=True,
        )
    except OSError as exc:
        return subprocess.CompletedProcess(args=["git", *args], returncode=1, stdout="", stderr=str(exc))


# ---------------------------------------------------------------------------
# Branch parsing
# ---------------------------------------------------------------------------


def _parse_branch(
    branch: str,
) -> tuple[str, str | None, Literal["feature", "hotfix"]] | None:
    """Parse an SDD branch name into (slug, feature_id_or_jira_key, flow_type).

    Returns None for non-SDD branches (chore-*, fix-*, detached, etc.) and for
    sdd-coder pool sub-worktree branches (FEAT-549), which are task-level
    attempts nested inside a feature worktree, not feature worktrees.
    Handles both ``feat-FEAT-550-slug`` and legacy ``feat-550-slug``.
    """
    if _POOL_SUB_WORKTREE_RE.search(branch):
        return None
    m = _FEAT_BRANCH_RE.match(branch)
    if m:
        return m.group(2), f"FEAT-{m.group(1)}", "feature"
    m = _HOTFIX_BRANCH_RE.match(branch)
    if m:
        return m.group(2), m.group(1), "hotfix"
    return None


# ---------------------------------------------------------------------------
# Index reading
# ---------------------------------------------------------------------------


def _read_worktree_index(
    wt_path: Path,
    slug: str,
) -> tuple[list[WorktreeTaskStatus], str]:
    """Read the per-spec index inside a worktree.

    Returns (task_list, base_branch).  task_list is empty if not found or
    malformed.  base_branch defaults to ``"dev"`` on any failure.
    """
    index_path = wt_path / "sdd" / "tasks" / "index" / f"{slug}.json"
    try:
        with open(index_path, encoding="utf-8") as f:
            data = json.load(f)
    # OSError subsumes FileNotFoundError, PermissionError and IsADirectoryError.
    # UnicodeDecodeError is a ValueError subclass and is NOT covered by OSError,
    # so it must be named explicitly (issue:8aef2c10c7fd).
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, KeyError):
        return [], "dev"

    base_branch = data.get("base_branch", "dev")
    tasks = []
    for task in data.get("tasks", []):
        try:
            tasks.append(
                WorktreeTaskStatus(
                    id=task["id"],
                    status=task["status"],
                    completed_at=task.get("completed_at"),
                )
            )
        except (KeyError, TypeError, ValueError):
            # Skip malformed task entries: a missing id/status, or a non-string
            # value (ValueError also covers pydantic's ValidationError). An
            # off-schema status *string* such as "blocked" is NOT malformed —
            # it is kept and flagged via WorktreeTaskStatus.unknown_status.
            continue
    return tasks, base_branch


# ---------------------------------------------------------------------------
# Health checks
# ---------------------------------------------------------------------------


def _live_process_count(path: Path) -> int:
    """Count processes with cwd inside path (Linux /proc, best-effort)."""
    try:
        resolved = path.resolve()
    except OSError:
        return 0

    # Non-Linux systems don't have /proc
    proc_dir = Path("/proc")
    if not proc_dir.exists():
        return 0

    count = 0
    for entry in proc_dir.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            pid = int(entry.name)
            cwd = Path(os.readlink(f"/proc/{pid}/cwd"))
            if cwd == resolved or resolved in cwd.parents:
                count += 1
        except (OSError, PermissionError):
            continue
    return count


def _check_health(wt_path: Path, base_branch: str) -> WorktreeHealth:
    """Dirty files, unpushed commits, live processes."""
    # Count dirty files. A non-zero exit means git could not tell us — stdout is
    # empty in that case, which is indistinguishable from a clean tree, so the
    # count stays 0 and the uncertainty is carried by the flag instead.
    status_proc = _git("status", "--porcelain", cwd=wt_path)
    dirty_unknown = status_proc.returncode != 0
    dirty_count = 0 if dirty_unknown else len([line for line in status_proc.stdout.splitlines() if line.strip()])

    # Count unpushed commits. The common real failure is a missing
    # origin/<base_branch> ref (worktree cut from staging during a freeze, or an
    # unfetched remote) — git exits non-zero and prints nothing.
    log_proc = _git("log", f"origin/{base_branch}..HEAD", "--oneline", cwd=wt_path)
    unpushed_unknown = log_proc.returncode != 0
    unpushed_count = 0 if unpushed_unknown else len([line for line in log_proc.stdout.splitlines() if line.strip()])

    # Count live processes
    live_process_count = _live_process_count(wt_path)

    return WorktreeHealth(
        dirty_count=dirty_count,
        unpushed_count=unpushed_count,
        live_process_count=live_process_count,
        dirty_unknown=dirty_unknown,
        unpushed_unknown=unpushed_unknown,
    )


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def _is_under_worktree_root(path: Path, worktree_root: Path) -> bool:
    """Return True when ``path`` is ``worktree_root`` itself or nested inside it.

    Both arguments must already be resolved — the caller resolves once and
    passes the result, so a symlinked resolved worktree root cannot make this
    silently return False for every candidate.

    Args:
        path: A resolved worktree path.
        worktree_root: The resolved worktree root.

    Returns:
        Whether ``path`` lives in the SDD worktree pool.
    """
    return path == worktree_root or worktree_root in path.parents


def _parse_porcelain(output: str) -> list[tuple[Path, str | None]]:
    """Parse ``git worktree list --porcelain`` into [(path, branch_or_None)].

    Every ``worktree`` block is registered exactly once, even when it has no
    ``branch refs/heads/...`` line (detached HEAD, or a bare repository) — in
    that case the branch is ``None`` rather than the block being dropped.
    """
    worktrees: list[tuple[Path, str | None]] = []
    current: Path | None = None
    current_branch: str | None = None

    def _flush() -> None:
        nonlocal current, current_branch
        if current is not None:
            worktrees.append((current, current_branch))
        current = None
        current_branch = None

    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith("worktree "):
            _flush()
            current = Path(line[len("worktree ") :]).resolve()
        elif line.startswith("branch refs/heads/") and current is not None:
            current_branch = line[len("branch refs/heads/") :]
        elif not line:
            # Blank line ends the current block
            _flush()

    _flush()
    return worktrees


def discover_worktree_reports(repo_root: Path) -> list[WorktreeReport]:
    """Main entry point: discover all SDD worktrees and their task state.

    1. Parse ``git worktree list --porcelain``.
    2. Also scan the resolved worktree root for orphan directories (not in porcelain).
    3. For each SDD branch, parse slug/id, read worktree index, check health.
    4. Compute ready_for_done.
    """
    # Get worktrees from git
    porcelain_proc = _git("worktree", "list", "--porcelain", cwd=repo_root)
    git_worktrees = _parse_porcelain(porcelain_proc.stdout)

    # Get all worktree paths from git
    git_worktree_paths = {path for path, _ in git_worktrees}

    # Scan the resolved worktree root for orphan directories. The resolver
    # handles relative settings against repo_root and honours absolute settings.
    worktree_root_path = worktree_root(repo_root).resolve()
    legacy_root = (repo_root / LEGACY_WORKTREE_ROOT).resolve()
    orphan_paths: list[Path] = []
    if worktree_root_path.exists():
        for entry in worktree_root_path.iterdir():
            if entry.is_dir() and entry.resolve() not in git_worktree_paths:
                orphan_paths.append(entry)

    # Build set of all worktree paths (git + orphans)
    all_worktree_paths = set(git_worktree_paths) | {p.resolve() for p in orphan_paths}

    reports: list[WorktreeReport] = []

    # Sorted, not set order: the output of a status tool must be screen-diffable
    # run to run (issue:f3dabdbe09a8).
    for wt_path in sorted(all_worktree_paths):
        # Try to get branch from git porcelain
        branch = None
        for path, b in git_worktrees:
            if path == wt_path:
                branch = b
                break

        # If not found in porcelain, try to get it from git
        if branch is None:
            # Only a real worktree carries its own ``.git`` (a file pointing at
            # the admin dir). Without this check, ``git rev-parse`` run inside a
            # plain directory under the resolved worktree root — an sdd-coder ``--pool``
            # container, or a leftover directory whose worktree was removed —
            # walks UP to the primary checkout and reports ITS branch, which
            # used to be harmless (``dev`` never parsed as an SDD branch) but
            # would now surface dozens of bogus non-SDD rows.
            if not (wt_path / ".git").exists():
                continue
            branch_proc = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt_path)
            if branch_proc.returncode == 0:
                branch = branch_proc.stdout.strip()
            else:
                # Detached HEAD or error
                continue

        # sdd-coder pool sub-worktrees are task-level attempts nested inside a
        # feature worktree (FEAT-549), not worktrees in their own right. They
        # live under the resolved worktree root, so the containment guard below does not
        # exclude them, and _parse_branch() returns None for them exactly as it
        # does for a non-SDD branch — hence the explicit test here.
        if _POOL_SUB_WORKTREE_RE.search(branch):
            continue

        if _is_under_worktree_root(wt_path, legacy_root):
            reports.append(
                WorktreeReport(
                    feature_slug=branch,
                    feature_id=None,
                    flow_type="legacy",
                    worktree_path=str(wt_path),
                    branch=branch,
                    base_branch="dev",
                    health=_check_health(wt_path, "dev"),
                    tasks=[],
                    index_found=False,
                    ready_for_done=False,
                )
            )
            continue

        parsed = _parse_branch(branch)
        if parsed is None:
            # Non-SDD branch (chore-*, fix-*, a detached "HEAD", a branch whose
            # name does not match the SDD patterns). FEAT-582 §8 resolved these
            # to appear in the Worktrees panel, health only. Only those under
            # the resolved worktree root qualify: the primary checkout is itself a porcelain
            # entry and must never report itself (issue:07b75dc7dfae).
            if not _is_under_worktree_root(wt_path, worktree_root_path):
                continue
            reports.append(
                WorktreeReport(
                    feature_slug=branch,
                    feature_id=None,
                    flow_type="non-sdd",
                    worktree_path=str(wt_path),
                    branch=branch,
                    base_branch="dev",
                    health=_check_health(wt_path, "dev"),
                    tasks=[],
                    index_found=False,
                    ready_for_done=False,
                )
            )
            continue

        slug, feature_id, flow_type = parsed

        # Read worktree index
        tasks, base_branch = _read_worktree_index(wt_path, slug)
        index_found = len(tasks) > 0 or base_branch != "dev"

        # Check health
        health = _check_health(wt_path, base_branch)

        # Compute ready_for_done
        # All tasks must be done or done-with-issues, no dirty files, no unpushed commits
        all_done = all(t.status in ("done", "done-with-issues") for t in tasks) and len(tasks) > 0
        # Fail closed: an unreadable health signal must never present as ready.
        # This gate's whole purpose is to avoid suggesting an unsafe /sdd-done.
        ready_for_done = (
            all_done
            and health.dirty_count == 0
            and health.unpushed_count == 0
            and not health.dirty_unknown
            and not health.unpushed_unknown
            and index_found
        )

        reports.append(
            WorktreeReport(
                feature_slug=slug,
                feature_id=feature_id,
                flow_type=flow_type,
                worktree_path=str(wt_path),
                branch=branch,
                base_branch=base_branch,
                health=health,
                tasks=tasks,
                index_found=index_found,
                ready_for_done=ready_for_done,
            )
        )

    # Stable output contract: identical underlying state yields identical
    # --json array order and table row order (issue:f3dabdbe09a8).
    return sorted(reports, key=lambda r: (r.branch, r.worktree_path))


# ---------------------------------------------------------------------------
# Dev-index reconciliation
# ---------------------------------------------------------------------------

# A worktree may only ever ADVANCE a task's status, never roll it back.
# The dev-branch index is the merged, authoritative record; the worktree index
# is a live-but-unmerged one that can also be a stale pre-branch snapshot (a
# worktree branched before /sdd-task ran carries every task at "pending", and
# a worktree left behind after /sdd-done still carries its own copy long after
# the feature closed).  Taking the worktree as truth re-opens finished
# features; taking the maximum of the two shows work that started in a
# worktree without ever losing what dev already knows.
#
# "done" and "done-with-issues" share a rank so neither side can silently flip
# a finished task between the two terminal states; on a tie the dev value wins.
#
# An off-schema status (e.g. "blocked") ranks as not started (0): a worktree
# that really advanced the task still wins, and on a tie dev's raw value is
# shown as-is rather than rewritten to "pending".
_STATUS_RANK: dict[str, int] = {
    "pending": 0,
    "in-progress": 1,
    "done": 2,
    "done-with-issues": 2,
}

_TERMINAL_STATUSES = ("done", "done-with-issues")


class ReconciledTask(_IndexTask):
    """One task after merging the dev-branch index with a worktree index."""

    source: Literal["dev", "worktree"] = "dev"


class ReconciledFeature(BaseModel):
    """A feature's task state after dev/worktree reconciliation."""

    feature_slug: str
    feature_id: str | None = None
    spec: str | None = None
    index_path: str | None = None
    worktree_branch: str | None = None
    worktree_path: str | None = None
    #: at least one task's status was advanced by the worktree index
    worktree_ahead: bool = False
    #: the worktree index is behind dev everywhere it differs (leftover worktree)
    worktree_stale: bool = False
    #: dev considers the feature finished (required features need a completion stamp)
    dev_closed: bool = False
    #: the feature has no index on dev at all — spec/tasks live only in the worktree
    worktree_only: bool = False
    tasks: list[ReconciledTask] = Field(default_factory=list)


def reconcile_feature(
    dev_index: dict | None,
    report: WorktreeReport | None,
) -> ReconciledFeature:
    """Merge one feature's dev-branch index with its worktree index.

    The worktree may only advance a task (``pending`` → ``in-progress`` →
    terminal); a lower-ranked worktree status is ignored and marks the
    worktree stale instead.  Tasks that exist only in the worktree index are
    appended (they were generated inside the worktree and never merged).

    Args:
        dev_index: The parsed ``sdd/tasks/index/<slug>.json`` from the current
            branch, or ``None`` when the feature exists only in a worktree.
        report: The worktree report for the same feature, or ``None``.

    Returns:
        The reconciled feature, carrying per-task provenance and the
        ``worktree_ahead`` / ``worktree_stale`` / ``dev_closed`` flags the
        task board uses for labelling.
    """
    dev_index = dev_index or {}
    dev_tasks = [t for t in dev_index.get("tasks", []) if isinstance(t, dict) and "id" in t]
    dev_by_id = {t["id"]: t for t in dev_tasks}

    required = dev_index.get("type") == "feature" and dev_index.get("acceptance_contract") == "required"
    dev_closed = bool(dev_index.get("completed_at")) or (
        not required and bool(dev_tasks) and all(t.get("status") in _TERMINAL_STATUSES for t in dev_tasks)
    )

    wt_by_id: dict[str, WorktreeTaskStatus] = {}
    if report is not None and report.index_found:
        wt_by_id = {t.id: t for t in report.tasks}

    merged: list[ReconciledTask] = []
    ahead = False
    behind = False

    for task in dev_tasks:
        # str(): a non-string status (null, a number) must surface as an
        # unknown_status task on the board, never raise and kill the run.
        dev_status = str(task.get("status", "pending"))
        wt_task = wt_by_id.get(task["id"])
        if wt_task is None:
            merged.append(ReconciledTask(id=task["id"], status=dev_status, source="dev"))
            continue
        dev_rank = _STATUS_RANK.get(dev_status, 0)
        wt_rank = _STATUS_RANK.get(wt_task.status, 0)
        if wt_rank > dev_rank:
            ahead = True
            merged.append(ReconciledTask(id=task["id"], status=wt_task.status, source="worktree"))
        else:
            behind = behind or wt_rank < dev_rank
            merged.append(ReconciledTask(id=task["id"], status=dev_status, source="dev"))

    # Tasks the worktree knows about and dev does not (generated in-worktree).
    for task_id, wt_task in wt_by_id.items():
        if task_id in dev_by_id:
            continue
        ahead = True
        merged.append(ReconciledTask(id=task_id, status=wt_task.status, source="worktree"))

    return ReconciledFeature(
        feature_slug=dev_index.get("feature") or (report.feature_slug if report else ""),
        feature_id=dev_index.get("feature_id") or (report.feature_id if report else None),
        spec=dev_index.get("spec"),
        index_path=dev_index.get("_index_path"),
        worktree_branch=report.branch if report else None,
        worktree_path=report.worktree_path if report else None,
        worktree_ahead=ahead,
        worktree_stale=bool(wt_by_id) and not ahead and behind,
        dev_closed=dev_closed,
        worktree_only=not dev_tasks and bool(wt_by_id),
        tasks=merged,
    )


def _load_dev_indexes(repo_root: Path) -> list[dict]:
    """Load every per-spec index on the current branch (``_orphans.json`` aside)."""
    index_dir = repo_root / "sdd" / "tasks" / "index"
    indexes: list[dict] = []
    if not index_dir.is_dir():
        return indexes
    for path in sorted(index_dir.glob("*.json")):
        if path.name == "_orphans.json":
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            data["_index_path"] = str(path.relative_to(repo_root))
            indexes.append(data)
    return indexes


def reconcile_reports(
    repo_root: Path,
    reports: list[WorktreeReport],
) -> list[ReconciledFeature]:
    """Reconcile every per-spec index on this branch with its worktree, if any.

    Features whose work only ever existed inside a worktree (no index on the
    current branch) are appended so the task board can surface them too.

    Args:
        repo_root: The primary checkout's root.
        reports: Worktree reports from :func:`discover_worktree_reports`.

    Returns:
        One :class:`ReconciledFeature` per dev index, plus one per
        worktree-only feature, in index-filename order.
    """
    # Non-SDD worktrees carry no per-spec index and never belong on the task
    # board (FEAT-582 §8: Worktrees panel only). Filter them explicitly rather
    # than relying on index_found=False to exclude them by accident.
    sdd_reports = [r for r in reports if r.flow_type != "non-sdd"]
    by_feature_id = {r.feature_id: r for r in sdd_reports if r.feature_id}
    by_slug = {r.feature_slug: r for r in sdd_reports}

    reconciled: list[ReconciledFeature] = []
    matched: set[str] = set()

    for dev_index in _load_dev_indexes(repo_root):
        report = by_feature_id.get(dev_index.get("feature_id")) or by_slug.get(dev_index.get("feature"))
        if report is not None:
            matched.add(report.branch)
        reconciled.append(reconcile_feature(dev_index, report))

    for report in sdd_reports:
        if report.branch in matched or not report.index_found:
            continue
        reconciled.append(reconcile_feature(None, report))

    return reconciled


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point.

    ``--json`` prints ``list[WorktreeReport]``; plain prints a table.
    ``--reconcile`` switches both outputs to ``list[ReconciledFeature]``, the
    dev-index/worktree merge the ``/sdd-status`` task board consumes.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Discover SDD worktrees and report their task state and health.")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON array of WorktreeReport objects",
    )
    parser.add_argument(
        "--reconcile",
        action="store_true",
        help=(
            "Merge each worktree index into the dev-branch index (worktree may only advance a task) "
            "and report list[ReconciledFeature] instead of the raw worktree reports"
        ),
    )
    args = parser.parse_args(argv)

    # Resolve repo root
    repo_root_proc = _git("rev-parse", "--show-toplevel", cwd=Path.cwd())
    if repo_root_proc.returncode != 0:
        print("error: not a git repository", file=sys.stderr)
        return 1
    repo_root = Path(repo_root_proc.stdout.strip())

    # Get reports
    reports = discover_worktree_reports(repo_root)

    if args.reconcile:
        features = reconcile_reports(repo_root, reports)
        if args.json:
            print(json.dumps([f.model_dump() for f in features], indent=2))
        else:
            print(f"{'Feature':<45} {'Id':<12} {'Tasks (done/total)':<20} {'Source'}")
            print("-" * 100)
            for feature in features:
                done = sum(1 for t in feature.tasks if t.status in ("done", "done-with-issues"))
                flags = []
                if feature.worktree_ahead:
                    flags.append(f"worktree ahead: {feature.worktree_branch}")
                if feature.worktree_stale:
                    flags.append(f"stale worktree: {feature.worktree_branch}")
                if feature.worktree_only:
                    flags.append("worktree only")
                unknown = sorted({t.status for t in feature.tasks if t.unknown_status})
                if unknown:
                    flags.append(f"off-schema status: {', '.join(unknown)}")
                source = ", ".join(flags) if flags else "dev"
                tasks_str = f"{done}/{len(feature.tasks)}"
                print(f"{feature.feature_slug:<45} {feature.feature_id or '-':<12} {tasks_str:<20} {source}")
        return 0

    if args.json:
        # JSON output
        output = json.dumps([r.model_dump() for r in reports], indent=2)
        print(output)
    else:
        # Plain table output
        print(f"{'Name':<40} {'Branch':<30} {'Feature':<15} {'Tasks':<12} {'Health':<20} {'Ready'}")
        print("-" * 130)
        for r in reports:
            # Name: feature_slug only — the Feature column below already prints
            # feature_id, and printing it twice was issue:4456385c283c.
            name = r.feature_slug
            if r.flow_type == "non-sdd":
                name = f"{r.feature_slug} (non-SDD)"

            # Branch
            branch = r.branch

            # Tasks: N done / M total
            done_count = sum(1 for t in r.tasks if t.status in ("done", "done-with-issues"))
            total_count = len(r.tasks)
            tasks_str = f"{done_count}/{total_count}" if total_count > 0 else "0/0"

            # Health flags
            health_parts = []
            if r.health.dirty_count > 0:
                health_parts.append(f"dirty:{r.health.dirty_count}")
            if r.health.unpushed_count > 0:
                health_parts.append(f"unpushed:{r.health.unpushed_count}")
            if r.health.live_process_count > 0:
                health_parts.append(f"live:{r.health.live_process_count}")
            # An unreadable signal is its own token, so the "clean" fallback is
            # reached only when nothing at all is flagged (issue:6b0b91e1f5b2).
            if r.health.dirty_unknown:
                health_parts.append("dirty:unknown")
            if r.health.unpushed_unknown:
                health_parts.append("unpushed:unknown")
            health_str = ", ".join(health_parts) if health_parts else "clean"

            # Ready flag
            ready_str = "✓" if r.ready_for_done else ""

            print(f"{name:<40} {branch:<30} {r.feature_id or '-':<15} {tasks_str:<12} {health_str:<20} {ready_str}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
