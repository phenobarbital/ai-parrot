"""Finalize a verified task deterministically without committing or pushing.

Spec `sdd/specs/sdd-execution-optimization.spec.md` (FEAT-584), module M4
(R4 "Cierre de tarea mecánico"). Replaces the multi-step Edit/Write/jq/mv
dance a worker performs to close a task with one verifiable call:

1. Validate identity/evidence/HEAD (never mutates on a stale or incomplete
   input) and reject a divergent active/completed twin before doing
   anything destructive.
2. Render a deterministic Completion Note + metrics table and persist a
   resumable journal, OUTSIDE the worktree, under the same durable root
   `parrot.flows.dev_loop.sdd_coder.telemetry.resolve_durable_root`
   resolves for telemetry/evidence -- a crash between phases resumes from
   observed disk/git state instead of duplicating effects.
3. Invoke the existing `scripts/sdd/close_task.sh` primitive under an
   isolated `GIT_INDEX_FILE`, so its internal `git add -u sdd/tasks/active`
   can never stage another task's pending edits, then transfer ONLY this
   task's own index entries (its active/completed `.md` file and its
   per-spec index) into the real index with a compare-and-swap guard
   against a concurrent change to those same paths.
4. Verify the close_task.sh postconditions itself (no active survivor, a
   completed copy carrying the rendered note, index status "done") before
   reporting success.

This module never runs `git add .`, `git reset`, `git commit`, `git push`
or closes any task other than the one named by the evidence. It returns
staged paths, the removed `active/` path and a suggested commit message; the worker performs the
commit and any semantic review decisions.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from pydantic import ValidationError

from parrot.flows.dev_loop.sdd_coder.fidelity import check_fidelity, parse_task_files
from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef, ReviewArtifact, TaskCompletionEvidence
from parrot.flows.dev_loop.sdd_coder.telemetry import resolve_durable_root
from parrot.sdd.scripts.check_spec_ladder import _mask_fences

try:  # POSIX only -- degrades to a no-op lock, matching evidence.py's convention.
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platform
    fcntl = None  # type: ignore[assignment]

_FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_NOTE_HEADING = re.compile(r"^## Completion Note\s*$", re.M)
_NEXT_HEADING = re.compile(r"^## ", re.M)
_TELEMETRY_ROOT_ENV = "SDD_CODER_TELEMETRY_DIR"
_VERIFICATION = "verified"
# A required check still pending on the host (FEAT-1076): the task closes, but is not verified.
_PENDING_VERIFICATION = "partial"
_HOST_DEFERRED_KEY = "host_deferred"


class FinalizeTaskError(RuntimeError):
    """Base class for every domain error `finalize_task`/`main` can raise."""

    error_code = "operation_error"


class InvalidEvidenceError(FinalizeTaskError):
    """Malformed input: bad SHA shape, missing evidence, unresolvable task file."""

    error_code = "invalid_input"


class TaskEvidenceStaleError(FinalizeTaskError):
    """HEAD moved, the evidence names a commit outside `expected_head`'s
    history, or a closed task's journal already recorded a different
    operation (a new SHA/evidence payload requires a deliberate new
    operation, never a silent redo)."""

    error_code = "task_evidence_stale"


class TaskTwinConflictError(FinalizeTaskError):
    """An active and a completed copy of the same task disagree on content."""

    error_code = "task_twin_conflict"


class ConcurrentChangeError(FinalizeTaskError):
    """The real git index changed for this task's own paths mid-operation."""

    error_code = "concurrent_index_change"


class OperationError(FinalizeTaskError):
    """close_task.sh failed, or a postcondition did not hold afterward."""

    error_code = "operation_error"


def _verification_for(evidence: TaskCompletionEvidence) -> str:
    """Return the label to close with: `partial` while `host_deferred` names a pending check.

    The value is rendered as one Completion Note table cell, so it must be a non-empty
    single line without `|`; anything else is refused before any mutation.
    """
    if _HOST_DEFERRED_KEY not in evidence.completion_facts:
        return _VERIFICATION
    value = evidence.completion_facts[_HOST_DEFERRED_KEY]
    if not isinstance(value, str) or not value.strip() or "|" in value or len(value.splitlines()) != 1:
        raise InvalidEvidenceError(
            f"completion_facts[{_HOST_DEFERRED_KEY!r}] must be a non-empty single line without '|'; "
            "omit the key when no check is pending"
        )
    return _PENDING_VERIFICATION


# ---------------------------------------------------------------------------
# Small git/process helpers.
# ---------------------------------------------------------------------------


def _run_git(
    args: Sequence[str], *, cwd: Path, env: dict[str, str] | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    """Run one `git` subcommand and capture text output."""
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=check)


def _git_toplevel(worktree: Path) -> Path:
    """Resolve the git repository root for *worktree*, or raise `InvalidEvidenceError`."""
    if not worktree.is_dir():
        raise InvalidEvidenceError(f"worktree path does not exist or is not a directory: {worktree}")
    try:
        out = _run_git(["rev-parse", "--show-toplevel"], cwd=worktree).stdout.strip()
    except subprocess.CalledProcessError as exc:
        raise InvalidEvidenceError(f"worktree is not inside a git repository: {worktree} ({exc.stderr})") from exc
    if not out:
        raise InvalidEvidenceError(f"worktree is not inside a git repository: {worktree}")
    return Path(out).resolve()


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


# ---------------------------------------------------------------------------
# Evidence/identity/HEAD validation -- never mutates anything.
# ---------------------------------------------------------------------------


def _validate_expected_head(evidence: TaskCompletionEvidence, expected_head: str, repo_root: Path) -> None:
    """Reject a malformed or stale `expected_head`, or task commits outside its history, before any mutation.

    `expected_head` must be the worktree HEAD (the stale-input guard). The task's own commits --
    `implementation_sha` and every `fix_commits` entry -- must be ancestors of (or equal to) it, not HEAD
    itself: an unrelated commit on top (a host fix, an earlier task's `sdd:` close commit) must not block the
    close, and the fidelity check diffs only the commits the evidence names (issue:ed7f13cf3767).
    """
    if not _FULL_SHA_RE.match(expected_head or ""):
        raise InvalidEvidenceError(f"expected_head must be a full 40-hex-char git SHA, got {expected_head!r}")
    current_head = _run_git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()
    if current_head != expected_head:
        raise TaskEvidenceStaleError(
            f"worktree HEAD {current_head!r} has moved away from expected_head {expected_head!r}"
        )
    _require_in_history("evidence.implementation_sha", evidence.implementation_sha, expected_head, repo_root)
    for fix_sha in evidence.fix_commits:
        _require_in_history("evidence.fix_commits entry", fix_sha, expected_head, repo_root)


def _is_ancestor(older: str, newer: str, repo_root: Path, *, subject: str, against: str, suffix: str = "") -> bool:
    """Whether *older* is an ancestor of (or equal to) *newer* in *repo_root*.

    Args:
        older: The commit expected to come first.
        newer: The commit whose history is searched.
        repo_root: Repository the commits are resolved in.
        subject: What is being checked, for the error message.
        against: What it is checked against, for the error message.
        suffix: Text appended to the error message.

    Raises:
        InvalidEvidenceError: git cannot compare the commits (any exit code other than 0 or 1).
    """
    lineage = _run_git(["merge-base", "--is-ancestor", older, newer], cwd=repo_root, check=False)
    if lineage.returncode not in (0, 1):
        raise InvalidEvidenceError(
            f"{subject} could not be checked against {against} ({lineage.stderr.strip() or 'git error'}){suffix}"
        )
    return lineage.returncode == 0


def _require_in_history(label: str, sha: str, expected_head: str, repo_root: Path) -> None:
    """Require *sha* to be an ancestor of (or equal to) *expected_head* in *repo_root*.

    Args:
        label: Which evidence field *sha* came from, for the error message.
        sha: The commit the evidence attributes to the task.
        expected_head: The verified worktree HEAD.
        repo_root: Repository the commits are resolved in.

    Raises:
        TaskEvidenceStaleError: *sha* exists but is not in HEAD's history.
        InvalidEvidenceError: *sha* cannot be resolved to a commit in *repo_root*.
    """
    against = f"expected_head {expected_head!r}"
    if not _is_ancestor(sha, expected_head, repo_root, subject=f"{label} {sha!r}", against=against):
        raise TaskEvidenceStaleError(f"{label} {sha!r} is not an ancestor of {against}")


def _require_review_lineage(
    review_head: str, implementation_sha: str, expected_head: str, repo_root: Path, ref_path: str
) -> None:
    """Bind a review to the task's line of history (issue:801b22685410, issue:ff4409b74c35).

    Accepts *review_head* when it is an ancestor of (or equal to) *implementation_sha* (a later lint commit moved HEAD
    past the review), or when *implementation_sha* is an ancestor of *review_head* and *review_head* is an ancestor of
    (or equal to) *expected_head* (the review was recorded after another task's merge or a host commit on the same
    branch).

    Args:
        review_head: The review artifact's ``head_sha``.
        implementation_sha: The commit the evidence attributes to the task.
        expected_head: The verified worktree HEAD.
        repo_root: Repository the commits are resolved in.
        ref_path: The review artifact's relative path; every error ends with it.

    Raises:
        InvalidEvidenceError: *review_head* is on unrelated history, descends from *implementation_sha* outside
            *expected_head*'s history, or git cannot compare the commits.
    """

    subject, suffix = f"review evidence head_sha {review_head!r}", f": {ref_path!r}"
    impl_label = f"implementation_sha {implementation_sha!r}"
    if _is_ancestor(review_head, implementation_sha, repo_root, subject=subject, against=impl_label, suffix=suffix):
        return
    if not _is_ancestor(implementation_sha, review_head, repo_root, subject=subject, against=impl_label, suffix=suffix):
        raise InvalidEvidenceError(
            f"review evidence head_sha {review_head!r} is not an ancestor of implementation_sha "
            f"{implementation_sha!r} and does not descend from it: {ref_path!r}"
        )
    if not _is_ancestor(
        review_head,
        expected_head,
        repo_root,
        subject=subject,
        against=f"expected_head {expected_head!r}",
        suffix=suffix,
    ):
        raise InvalidEvidenceError(
            f"review evidence head_sha {review_head!r} descends from implementation_sha {implementation_sha!r} "
            f"but is not an ancestor of expected_head {expected_head!r}: {ref_path!r}"
        )


def _verify_evidence_refs(
    durable_root: Path, evidence: TaskCompletionEvidence, repo_root: Path, expected_head: str
) -> None:
    """Resolve every evidence reference against durable storage; never trust a claim.

    Rejects an empty `validation_refs` (no settled validation recorded) and
    any `EvidenceRef` whose content does not durably exist with matching
    hash and size under *durable_root*. `review_evidence` must additionally
    be a `ReviewArtifact` bound to this evidence: same `task_id` and
    `feature_slug`, every reviewer correction in `fix_commits` also listed
    by the evidence, and a `head_sha` that `_require_review_lineage` accepts:
    an ancestor of (or equal to) `implementation_sha` in *repo_root* (later
    lint commits may move HEAD past the review), or a descendant of
    `implementation_sha` that is an ancestor of (or equal to) *expected_head*
    (the review was recorded after another task's merge or a host commit).
    Validation references
    remain neutral raw evidence: this function does not inspect them or
    require a passing (`outcome == "completed"`) validation.
    """
    if not evidence.validation_refs:
        raise InvalidEvidenceError("evidence.validation_refs must include at least one settled validation reference")
    review_ref = evidence.review_evidence
    _verify_one_ref(durable_root, review_ref)
    review_path = durable_root / review_ref.relative_path
    try:
        review_payload = json.loads(review_path.read_bytes())
        review_artifact = ReviewArtifact.model_validate(review_payload)
    except (json.JSONDecodeError, UnicodeDecodeError, ValidationError) as exc:
        raise InvalidEvidenceError(
            f"review evidence is not a valid ReviewArtifact: {review_ref.relative_path!r}"
        ) from exc
    if review_artifact.task_id != evidence.task_id:
        raise InvalidEvidenceError(
            f"review evidence task_id does not match {evidence.task_id!r}: {review_ref.relative_path!r}"
        )
    if review_artifact.feature_slug != evidence.feature_slug:
        raise InvalidEvidenceError(
            f"review evidence feature_slug {review_artifact.feature_slug!r} does not match "
            f"{evidence.feature_slug!r} (re-record the review with feature {evidence.feature_slug!r}): "
            f"{review_ref.relative_path!r}"
        )
    missing_fix_commits = sorted(set(review_artifact.fix_commits) - set(evidence.fix_commits))
    if missing_fix_commits:
        raise InvalidEvidenceError(
            f"review evidence fix_commits {missing_fix_commits} are missing from evidence.fix_commits: "
            f"{review_ref.relative_path!r}"
        )
    _require_review_lineage(
        review_artifact.head_sha, evidence.implementation_sha, expected_head, repo_root, review_ref.relative_path
    )

    for ref in evidence.validation_refs:
        _verify_one_ref(durable_root, ref)


def _verify_one_ref(durable_root: Path, ref: EvidenceRef) -> None:
    resolved_root = durable_root.resolve()
    candidate = (durable_root / ref.relative_path).resolve()
    if candidate != resolved_root and resolved_root not in candidate.parents:
        raise InvalidEvidenceError(f"evidence ref escapes the durable root: {ref.relative_path!r}")
    if candidate.is_symlink() or not candidate.is_file():
        raise InvalidEvidenceError(f"evidence ref does not resolve to a durable artifact: {ref.relative_path!r}")
    data = candidate.read_bytes()
    if len(data) != ref.size_bytes or hashlib.sha256(data).hexdigest() != ref.sha256:
        raise InvalidEvidenceError(f"evidence ref content does not match its declared hash/size: {ref.relative_path!r}")


def _note_section_span(text: str) -> tuple[int, int, int] | None:
    """Locate the note section, ignoring headings quoted inside fenced blocks.

    Returns:
        Heading start, heading line end and section end offsets, or None when
        no unfenced note heading exists.
    """
    start = body = None
    offset = 0
    for raw, line in zip(text.splitlines(keepends=True), _mask_fences(text).split("\n"), strict=False):
        if start is None:
            if _NOTE_HEADING.match(line):
                start, body = offset, offset + len(line)
        elif _NEXT_HEADING.match(line):
            return start, body, offset
        offset += len(raw)
    if start is None:
        return None
    if _mask_fences(text + "\n## x").split("\n")[-1] == "":  # a fence is still open at the end of the file
        raw_next = _NEXT_HEADING.search(text, body)
        if raw_next:
            return start, body, raw_next.start()
    return start, body, len(text)


def _strip_note_section(text: str) -> str:
    """Return *text* before its unfenced '## Completion Note' heading."""
    span = _note_section_span(text)
    return text if span is None else text[: span[0]]


def _resolve_task_md(active_matches: list[Path], completed_matches: list[Path]) -> tuple[Path | None, Path | None, str]:
    """Locate the task's active/completed `.md` file(s) and reject a divergent twin.

    Returns `(active_path_or_None, completed_path_or_None, source_text)`.
    Comparison ignores each file's own '## Completion Note' section, since
    that section legitimately differs while a close is in flight.
    """
    if len(active_matches) > 1 or len(completed_matches) > 1:
        raise InvalidEvidenceError("ambiguous task file matches: more than one active/completed candidate")
    active = active_matches[0] if active_matches else None
    completed = completed_matches[0] if completed_matches else None
    if active is None and completed is None:
        raise InvalidEvidenceError("no active or completed task file found for this task_id")

    if active is not None and completed is not None:
        active_text = active.read_text(encoding="utf-8")
        completed_text = completed.read_text(encoding="utf-8")
        if _strip_note_section(active_text) != _strip_note_section(completed_text):
            raise TaskTwinConflictError(
                f"divergent active/completed twins for this task: {active} != {completed}; refusing to close"
            )
        return active, completed, completed_text

    source_path = active if active is not None else completed
    assert source_path is not None
    return active, completed, source_path.read_text(encoding="utf-8")


def _collect_changed_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> list[str]:
    """Union of files changed by `implementation_sha` and every fix commit.

    A merge commit is compared with its first parent: a plain tree diff prints nothing for it, which would
    make the scope check pass without inspecting anything.
    """
    changed: set[str] = set()
    for sha in (implementation_sha, *fix_commits):
        out = _run_git(
            ["show", "--format=", "--name-only", "--no-renames", "--diff-merges=first-parent", sha], cwd=repo_root
        ).stdout
        changed.update(line.strip() for line in out.splitlines() if line.strip())
    return sorted(changed)


# ---------------------------------------------------------------------------
# Deterministic Completion Note rendering.
# ---------------------------------------------------------------------------


def _render_completion_note(evidence: TaskCompletionEvidence, *, closed_at: str) -> str:
    """Render a stable Completion Note + metrics table from evidence alone.

    Deterministic across resumed calls: no wall-clock read here, only the
    journaled `closed_at` and sorted evidence fields.
    """
    fix_commits = ", ".join(evidence.fix_commits) if evidence.fix_commits else "none"
    lines = [
        f"- Task: {evidence.task_id}",
        f"- Feature: {evidence.feature_slug}",
        f"- Implementation SHA: {evidence.implementation_sha}",
        f"- Closed at (UTC): {closed_at}",
        f"- Fix commits: {fix_commits}",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| validation_refs | {len(evidence.validation_refs)} |",
        f"| fix_commits | {len(evidence.fix_commits)} |",
    ]
    for key in sorted(evidence.completion_facts):
        lines.append(f"| {key} | {evidence.completion_facts[key]} |")
    return "\n".join(lines) + "\n"


def _apply_completion_note(task_md: str, note: str) -> str:
    """Replace the unfenced '## Completion Note' section body with *note* (idempotent)."""
    span = _note_section_span(task_md)
    if span is None:
        if note in task_md:
            return task_md
        sep = "" if task_md.endswith("\n") else "\n"
        return f"{task_md}{sep}\n## Completion Note\n\n{note}"
    _, body, end = span
    return f"{task_md[:body]}\n\n{note}{task_md[end:]}"


def _ensure_note_applied(path: Path, note: str) -> None:
    """Write the rendered note into *path* only if it is not already present."""
    text = path.read_text(encoding="utf-8")
    new_text = _apply_completion_note(text, note)
    if new_text != text:
        path.write_text(new_text, encoding="utf-8")


# ---------------------------------------------------------------------------
# Journal: resumable operation state, outside any worktree/code file.
# ---------------------------------------------------------------------------


def _hash_evidence(evidence: TaskCompletionEvidence) -> str:
    canonical = json.dumps(evidence.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _journal_paths(durable_root: Path, feature_slug: str, task_id: str) -> tuple[Path, Path]:
    journal_dir = durable_root / "finalize_task" / feature_slug
    return journal_dir / f"{task_id}.json", journal_dir / f".{task_id}.lock"


def _load_journal(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_journal(path: Path, **fields: object) -> dict[str, object]:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = _load_journal(path) or {}
    existing.update(fields)
    existing["updated_at"] = _utcnow_iso()
    existing.setdefault("created_at", existing["updated_at"])
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(existing, sort_keys=True, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return existing


@contextlib.contextmanager
def _serialized(lock_path: Path):
    """Hold an exclusive, blocking lock on *lock_path* -- one operation per task/index at a time."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# close_task.sh, invoked under an isolated GIT_INDEX_FILE.
# ---------------------------------------------------------------------------


def _stage_snapshot(repo_root: Path, real_index_path: Path, paths: Iterable[str]) -> dict[str, str | None]:
    """One `git ls-files --stage` line per owned path in the REAL index (CAS baseline)."""
    env = {**os.environ, "GIT_INDEX_FILE": str(real_index_path)}
    snapshot: dict[str, str | None] = {}
    for path in sorted(paths):
        out = _run_git(["ls-files", "--stage", "--", path], cwd=repo_root, env=env, check=False).stdout.strip()
        snapshot[path] = out or None
    return snapshot


def _parse_name_status(diff_output: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for line in diff_output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0][0]
        entries.append((status, parts[1]))
    return entries


def _belongs_to_task(path: str, task_id: str, feature_slug: str) -> bool:
    if path == f"sdd/tasks/index/{feature_slug}.json":
        return True
    name = Path(path).name
    if path.startswith("sdd/tasks/active/") and name.startswith(f"{task_id}-"):
        return True
    if path.startswith("sdd/tasks/completed/") and name.startswith(f"{task_id}-"):
        return True
    return False


def _ls_tree_entry(repo_root: Path, tree: str, path: str) -> tuple[str, str]:
    out = _run_git(["ls-tree", tree, "--", path], cwd=repo_root).stdout.strip()
    if not out:
        raise OperationError(f"path {path!r} unexpectedly missing from tree {tree}")
    meta, _, _ = out.partition("\t")
    mode, _obj_type, blob_sha = meta.split()
    return mode, blob_sha


def _close_task_isolated(repo_root: Path, task_id: str, feature_slug: str, verification: str) -> tuple[list[str], list[str]]:
    """Run `close_task.sh` under a throwaway index and transfer only this task's entries.

    `close_task.sh` internally runs `git add -u sdd/tasks/active`, which
    would stage any OTHER task's pending edits if invoked directly against
    the real index. Running it with `GIT_INDEX_FILE` pointed at a private
    copy confines every index mutation there; only the entries this task
    owns (its own active/completed `.md` and its per-spec index) are then
    replayed onto the real index via targeted `git update-index` calls,
    guarded by a compare-and-swap check against a concurrent change.

    Returns:
        ``(staged, removed)``: paths added/updated in the real index, and
        paths deleted from it (the task's old ``active/`` copy). Both are
        already applied to the real index; ``removed`` is reported separately
        because ``git add`` on a path gone from disk and index fails, yet a
        pathspec-limited ``git commit -- <staged>`` would silently leave the
        deletion out and the ``active/`` copy alive in HEAD.
    """
    close_script = repo_root / "scripts" / "sdd" / "close_task.sh"
    if close_script.is_file():
        close_argv = ["bash", str(close_script)]
    else:
        # Foreign repo (installed flow): the repo-local wrapper does not exist.
        close_argv = [sys.executable, "-m", "parrot.sdd.scripts.close_task"]

    real_index_path = Path(
        _run_git(["rev-parse", "--path-format=absolute", "--git-path", "index"], cwd=repo_root).stdout.strip()
    )
    real_env = {**os.environ, "GIT_INDEX_FILE": str(real_index_path)}

    active_dir = repo_root / "sdd" / "tasks" / "active"
    completed_dir = repo_root / "sdd" / "tasks" / "completed"
    index_json = repo_root / "sdd" / "tasks" / "index" / f"{feature_slug}.json"

    owned_paths = {
        p.relative_to(repo_root).as_posix()
        for p in (*active_dir.glob(f"{task_id}-*.md"), *completed_dir.glob(f"{task_id}-*.md"))
    }
    owned_paths.add(index_json.relative_to(repo_root).as_posix())

    before_snapshot = _stage_snapshot(repo_root, real_index_path, owned_paths)
    orig_tree = _run_git(["write-tree"], cwd=repo_root, env=real_env).stdout.strip()

    with tempfile.TemporaryDirectory(prefix="sdd-finalize-index-") as tmp_dir:
        tmp_index_path = Path(tmp_dir) / "index"
        if real_index_path.exists():
            shutil.copyfile(real_index_path, tmp_index_path)
        tmp_env = {**os.environ, "GIT_INDEX_FILE": str(tmp_index_path)}

        proc = subprocess.run(
            [*close_argv, task_id, feature_slug, verification],
            cwd=repo_root,
            env=tmp_env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise OperationError(
                f"close_task.sh failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
            )

        new_tree = _run_git(["write-tree"], cwd=repo_root, env=tmp_env).stdout.strip()

    diff_output = _run_git(["diff", "--no-renames", "--name-status", orig_tree, new_tree], cwd=repo_root).stdout
    changed = _parse_name_status(diff_output)
    own_changed = [(status, path) for status, path in changed if _belongs_to_task(path, task_id, feature_slug)]
    foreign_changed = [(status, path) for status, path in changed if not _belongs_to_task(path, task_id, feature_slug)]
    if foreign_changed:
        sys.stderr.write(
            "finalize_task: ignoring foreign index entries close_task.sh staged in the isolated index: "
            f"{foreign_changed}\n"
        )

    after_snapshot = _stage_snapshot(repo_root, real_index_path, owned_paths)
    if after_snapshot != before_snapshot:
        raise ConcurrentChangeError("the real git index changed concurrently for this task's own paths")

    staged: list[str] = []
    removed: list[str] = []
    for status, path in own_changed:
        if status == "D":
            _run_git(["update-index", "--force-remove", "--", path], cwd=repo_root, env=real_env)
            removed.append(path)
        else:
            mode, blob_sha = _ls_tree_entry(repo_root, new_tree, path)
            _run_git(
                ["update-index", "--add", "--cacheinfo", f"{mode},{blob_sha},{path}"],
                cwd=repo_root,
                env=real_env,
            )
            staged.append(path)
    return sorted(staged), sorted(removed)


def _verify_postconditions(repo_root: Path, task_id: str, feature_slug: str, note: str) -> None:
    """Hard-verify no active survivor, a completed copy with the note, and index status done."""
    active_dir = repo_root / "sdd" / "tasks" / "active"
    completed_dir = repo_root / "sdd" / "tasks" / "completed"

    survivors = list(active_dir.glob(f"{task_id}-*.md"))
    if survivors:
        raise OperationError(f"postcondition failed: active copy still present: {survivors}")

    completed_matches = list(completed_dir.glob(f"{task_id}-*.md"))
    if not completed_matches:
        raise OperationError(f"postcondition failed: no completed copy found for {task_id}")
    completed_text = completed_matches[0].read_text(encoding="utf-8")
    if note.strip() not in completed_text:
        raise OperationError("postcondition failed: rendered completion note missing from completed file")

    index_path = repo_root / "sdd" / "tasks" / "index" / f"{feature_slug}.json"
    data = json.loads(index_path.read_text(encoding="utf-8"))
    entry = next((t for t in data.get("tasks", []) if t.get("id") == task_id), None)
    if entry is None or entry.get("status") != "done":
        raise OperationError(f"postcondition failed: index status for {task_id} is not 'done'")


# ---------------------------------------------------------------------------
# Public entry point.
# ---------------------------------------------------------------------------


def finalize_task(*, evidence: TaskCompletionEvidence, worktree: Path, expected_head: str) -> dict[str, object]:
    """Validate evidence, journal intent, close one task and return staged paths.

    Never `git add .`, reset, commit or push, and never closes a task other
    than `evidence.task_id`. Idempotent replay for an identical
    `task_id + implementation_sha + evidence` triple; a different SHA or
    evidence for an already-closed task raises `TaskEvidenceStaleError`
    instead of silently redoing the close.
    """
    worktree = Path(worktree)
    repo_root = _git_toplevel(worktree)
    _validate_expected_head(evidence, expected_head, repo_root)

    configured_root = os.environ.get(_TELEMETRY_ROOT_ENV) or None
    durable_root = resolve_durable_root(configured_root, worktree_base_path=str(repo_root))
    journal_path, lock_path = _journal_paths(durable_root, evidence.feature_slug, evidence.task_id)

    evidence_hash = _hash_evidence(evidence)
    operation_key = f"{evidence.task_id}:{evidence.implementation_sha}:{evidence_hash}"

    with _serialized(lock_path):
        journal = _load_journal(journal_path)

        if journal is not None and journal.get("phase") == "done":
            if journal.get("operation_key") != operation_key:
                raise TaskEvidenceStaleError(
                    f"{evidence.task_id} was already closed under a different implementation_sha/evidence; "
                    "a changed SHA or evidence requires a new, deliberate operation"
                )
            _verify_postconditions(repo_root, evidence.task_id, evidence.feature_slug, str(journal["note"]))
            result = dict(journal["result"])  # type: ignore[arg-type]
            result["replayed"] = True
            return result

        # -- validation: never mutates anything below this point until it passes. --
        _verify_evidence_refs(durable_root, evidence, repo_root, expected_head)
        verification = _verification_for(evidence)

        index_path = repo_root / "sdd" / "tasks" / "index" / f"{evidence.feature_slug}.json"
        if not index_path.is_file():
            raise InvalidEvidenceError(f"no per-spec index for feature_slug {evidence.feature_slug!r}: {index_path}")

        active_dir = repo_root / "sdd" / "tasks" / "active"
        completed_dir = repo_root / "sdd" / "tasks" / "completed"
        active_matches = sorted(active_dir.glob(f"{evidence.task_id}-*.md"))
        completed_matches = sorted(completed_dir.glob(f"{evidence.task_id}-*.md"))
        active_path, completed_path, task_md_text = _resolve_task_md(active_matches, completed_matches)

        expected_files = parse_task_files(task_md_text)
        changed_files = _collect_changed_files(repo_root, evidence.implementation_sha, evidence.fix_commits)
        report = check_fidelity(expected_files, changed_files)
        if not report.ok:
            message = (
                f"fidelity check failed for {evidence.task_id}: unexpected={report.unexpected} "
                f"sdd_touched={report.sdd_touched} host_protected={report.host_protected} (only implementation_sha "
                "and fix_commits are diffed, a merge commit against its first parent: name this task's own commit or "
                "merge commit as implementation_sha, never HEAD when HEAD holds another task's merge or an unrelated "
                "commit)"
            )
            if report.host_protected:
                message += (
                    "; host_protected paths are host-applied agent configuration that no coder commit may change: "
                    "leave the host commit out of implementation_sha and fix_commits and name the coder's own commit "
                    "(a review recorded after the host commit is accepted), or, when the task has no coder commit, "
                    f"close it from the host with parrot sdd task close {evidence.task_id} {evidence.feature_slug} "
                    "verified and write its Completion Note by hand"
                )
            raise InvalidEvidenceError(message)

        if expected_files and not changed_files:
            raise InvalidEvidenceError(
                f"{evidence.task_id} declares files but implementation_sha and fix_commits changed none: name this "
                "task's own commit or merge commit as implementation_sha or, when the task needed no commit, close it "
                f"from the host with parrot sdd task close {evidence.task_id} {evidence.feature_slug} verified and "
                "write its Completion Note by hand"
            )

        closed_at = journal.get("closed_at") if journal and journal.get("operation_key") == operation_key else None
        closed_at = str(closed_at) if closed_at else _utcnow_iso()
        note = _render_completion_note(evidence, closed_at=closed_at)

        journal = _write_journal(
            journal_path,
            operation_key=operation_key,
            phase="validated",
            note=note,
            closed_at=closed_at,
            feature_slug=evidence.feature_slug,
            task_id=evidence.task_id,
        )

        # -- mutation: apply the note to whichever copy currently exists. --
        source_path = active_path if active_path is not None else completed_path
        assert source_path is not None
        _ensure_note_applied(source_path, note)

        staged_paths, removed_paths = _close_task_isolated(
            repo_root, evidence.task_id, evidence.feature_slug, verification
        )
        _verify_postconditions(repo_root, evidence.task_id, evidence.feature_slug, note)

        result: dict[str, object] = {
            "task_id": evidence.task_id,
            "feature_slug": evidence.feature_slug,
            "implementation_sha": evidence.implementation_sha,
            "staged_paths": staged_paths,
            "removed_paths": removed_paths,
            "note": note,
            "message": f"sdd: complete {evidence.task_id} for {evidence.feature_slug}",
            "replayed": False,
        }
        _write_journal(
            journal_path,
            operation_key=operation_key,
            phase="done",
            note=note,
            closed_at=closed_at,
            feature_slug=evidence.feature_slug,
            task_id=evidence.task_id,
            result=result,
        )
        return result


def main(argv: list[str] | None = None) -> int:
    """Exit 0 success/replay, 1 operation error, 2 invalid input, 3 stale/busy."""
    parser = argparse.ArgumentParser(prog="python -m scripts.sdd.finalize_task", description=__doc__)
    parser.add_argument("--evidence", required=True, help="Path to a JSON file with a TaskCompletionEvidence payload")
    parser.add_argument("--worktree", required=True, help="Path to the task's git worktree")
    parser.add_argument(
        "--expected-head",
        required=True,
        help=(
            "Full 40-hex git SHA the caller expects HEAD to be; the evidence's implementation_sha and "
            "fix_commits must be ancestors of (or equal to) it"
        ),
    )
    args = parser.parse_args(argv)

    evidence_path = Path(args.evidence)
    try:
        raw = json.loads(evidence_path.read_text(encoding="utf-8"))
        evidence = TaskCompletionEvidence.model_validate(raw)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        print(json.dumps({"ok": False, "error": "invalid_input", "message": str(exc)}))
        return 2

    try:
        result = finalize_task(evidence=evidence, worktree=Path(args.worktree), expected_head=args.expected_head)
    except InvalidEvidenceError as exc:
        print(json.dumps({"ok": False, "error": exc.error_code, "message": str(exc)}))
        return 2
    except (TaskEvidenceStaleError, TaskTwinConflictError, ConcurrentChangeError) as exc:
        print(json.dumps({"ok": False, "error": exc.error_code, "message": str(exc)}))
        return 3
    except OperationError as exc:
        print(json.dumps({"ok": False, "error": exc.error_code, "message": str(exc)}))
        return 1

    print(json.dumps({"ok": True, **result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
