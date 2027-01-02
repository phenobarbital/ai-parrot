"""Plan ledger issue resolution from explicit assertions and revision-bound evidence."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Literal

import yaml
from pydantic import BaseModel, Field

from parrot.flows.dev_loop.test_scope.verdict import verdict_from_json
from parrot.knowledge.wiki.ledger.closure_store import (
    CLAIMS_LIMIT_ENTRY,
    ClosureScan,
    ClosureStore,
    _git,
    commit_id,
    repository_id,
    tree_entry,
)
from parrot.knowledge.wiki.ledger.resolution_models import (
    ClaimBinding,
    ClosureValidation,
    IssueResolution,
    ResolutionPlan,
)
from parrot.sdd.config import load_sdd_config

_ISSUE_RE = re.compile(r"issue:[0-9a-f]{12}")
_ISSUE_MENTION_RE = re.compile(r"(?<![\w-])issue:[^\s`,;\"'<>\[\](){}]*")
_TASK_ID_RE = re.compile(r"(?:TASK|HOTFIX-[A-Za-z0-9][A-Za-z0-9._-]*)-[0-9]{1,5}")
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_INLINE_KEY_RE = re.compile(r"inline:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_VERDICT_MEDIA_TYPE = "application/vnd.parrot.closure-verdict+json"
_PENDING_PHASES = {"prepared", "pending_merge", "confirmed", "applied", "pending_delivery"}
_ACTIONS = (
    "plan",
    "record-resolution",
    "prepare",
    "confirm",
    "retry",
    "supersede",
    "status",
    "claim",
    "bind-claim",
    "adopt-worker",
    "audit-claims",
    "release-claim",
    "quarantine",
)

#: A task file's link line: ``**Discovered-from**: ...`` or ``discovered_from: ...``.
_DISCOVERED_RE = re.compile(r"^\W*discovered[-_]from\W*:(.*)$", re.IGNORECASE | re.MULTILINE)

#: Whole-run limit for the Jira reconciliation, so an unresponsive Jira cannot stall /sdd-done.
_JIRA_TIMEOUT_SECONDS = 300
LedgerRunner = Callable[[list[str]], subprocess.CompletedProcess]


class IssueOutcome(BaseModel):
    """What happened to one linked ledger issue."""

    issue_id: str
    outcome: Literal["closed", "would-close", "skipped", "read-only", "error"]
    tasks: list[str] = Field(default_factory=list)
    resolved_by: str | None = None
    detail: str = ""


class IndexReadError(ValueError):
    """The ``--index`` file is missing, unreadable, not JSON, or not a JSON object."""

    def __init__(self, path: Path, reason: str) -> None:
        """Record the index path and the reason it could not be read.

        Args:
            path: The index file the helper tried to read.
            reason: One-line description of the failure.
        """
        self.path = path
        self.reason = reason
        super().__init__(f"cannot read index {path}: {reason}")


class CloseReport(BaseModel):
    """The JSON report printed for ``/sdd-done``."""

    feature_id: str | None
    base: str
    issues: list[IssueOutcome] = Field(default_factory=list)
    #: FEAT-986 — parsed report of the close-only Jira reconciliation; ``None`` when it did not run.
    jira: dict | None = None
    #: Why the reconciliation did not run or failed (``""`` when it ran or is not configured).
    jira_detail: str = ""


def _frontmatter(text: str) -> str:
    """Return the YAML frontmatter block of a markdown document, or ``""``."""
    if not text.startswith("---\n"):
        return ""
    end = re.search(r"^---[ \t]*$", text[4:], re.MULTILINE)
    if end is None:
        raise ValueError("unterminated document frontmatter")
    return text[4 : 4 + end.start()]


def _confined(worktree: Path, relative: object) -> Path:
    """Return a canonical worktree path after rejecting traversals and symlinks."""
    if not isinstance(relative, str) or "\\" in relative or "\0" in relative or re.match(r"^[A-Za-z]:", relative):
        raise ValueError(f"expected a repository-relative path: {relative!r}")
    parts = relative.split("/")
    if any(part in {"", ".", "..", ".git"} for part in parts):
        raise ValueError(f"unsafe repository-relative path: {relative!r}")
    path = worktree
    for part in parts:
        path /= part
        if path.is_symlink():
            raise ValueError(f"symlink in repository-relative path: {relative!r}")
    return path


def _task_file(worktree: Path, task_id: str, index_file: str | None = None) -> Path | None:
    """Locate a task's markdown: the index entry's ``file`` when it exists, else the task folders."""
    if index_file is not None:
        path = _confined(worktree, index_file)
        if path.is_file():
            return path
    for folder in ("completed", "active"):
        directory = _confined(worktree, f"sdd/tasks/{folder}")
        matches = sorted(directory.glob(f"{task_id}-*.md"))
        if matches:
            return _confined(worktree, matches[0].relative_to(worktree).as_posix())
    return None


def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:
    """Project explicit issue associations to their attributed task sets."""
    links, _ = _collect_associations(worktree, index)
    return {issue_id: tasks for issue_id, (_, tasks) in links.items()}


def _issue_ids(value: object, source: str, *, prose: bool = False) -> set[str]:
    """Extract canonical issue IDs, allowing owner-request prose in discovery fields."""
    if value is None:
        return set()
    values = value if isinstance(value, list) else [value]
    result: set[str] = set()
    for item in values:
        if not isinstance(item, str):
            raise ValueError(f"{source}: expected an issue identifier or string")
        ids = [match.rstrip(".") for match in _ISSUE_MENTION_RE.findall(item)] if prose else [item]
        for issue_id in ids:
            if not _ISSUE_RE.fullmatch(issue_id):
                raise ValueError(f"{source}: malformed issue identifier {issue_id!r}")
        result.update(ids)
    return result


def _collect_associations(
    worktree: Path, index: dict[str, object]
) -> tuple[dict[str, tuple[set[str], set[str]]], dict[str, dict]]:
    """Collect links and provenance without deriving any visibility from resolution assertions."""
    links: dict[str, tuple[set[str], set[str]]] = {}
    tasks: dict[str, dict] = {}

    def add(source: str, value: object, task_ids: set[str], *, prose: bool = False) -> None:
        """Add each explicit source to its one issue row."""
        for issue_id in _issue_ids(value, source, prose=prose):
            sources, attributed = links.setdefault(issue_id, (set(), set()))
            sources.add(source)
            attributed.update(task_ids)

    for field in ("ledger_issue", "ledger_issues", "discovered_from"):
        add(f"index:{field}", index.get(field), set(), prose=field == "discovered_from")
    entries = index.get("tasks", [])
    if not isinstance(entries, list):
        raise ValueError("index: tasks must be a list")
    for position, entry in enumerate(entries):
        task_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(task_id, str) or not _TASK_ID_RE.fullmatch(task_id) or task_id in tasks:
            raise ValueError(f"index: invalid or repeated task ID at tasks[{position}]: {task_id!r}")
        tasks[task_id] = entry
        add(f"task:{task_id}:discovered_from", entry.get("discovered_from"), {task_id}, prose=True)
        path = _task_file(worktree, task_id, entry.get("file"))
        if path is not None:
            source = f"{path.relative_to(worktree).as_posix()}:discovered_from"
            add(source, _DISCOVERED_RE.findall(path.read_text(encoding="utf-8")), {task_id}, prose=True)
    spec = index.get("spec")
    if spec is not None:
        path = _confined(worktree, spec)
        if path.is_file():
            source = f"{spec}:frontmatter"
            block = _frontmatter(path.read_text(encoding="utf-8"))
            try:
                fields = yaml.safe_load(block)
            except yaml.YAMLError as exc:
                raise ValueError(f"{source}: invalid YAML") from exc
            if fields is not None and not isinstance(fields, dict):
                raise ValueError(f"{source}: expected a YAML mapping")
            for field in ("ledger_issue", "ledger_issues"):
                add(source, (fields or {}).get(field), set(tasks))
            add(source, block, set(tasks), prose=True)
    return links, tasks


def _parse_json(stdout: str) -> dict:
    """Parse CLI JSON that may be preceded by a configuration banner on stdout."""
    start = stdout.find("{")
    if start == -1:
        raise ValueError("no JSON object in output")
    return json.loads(stdout[start:])


def _default_runner(args: list[str]) -> subprocess.CompletedProcess:
    """Run ``wikitoolkit ledger <args>``; only the network-bound ``jira`` call has a time limit."""
    timeout = _JIRA_TIMEOUT_SECONDS if args[:1] == ["jira"] else None
    return subprocess.run(
        ["wikitoolkit", "ledger", *args], capture_output=True, text=True, check=False, timeout=timeout
    )


def _reconcile_jira(worktree: Path, closed: list[str], actor: str, ledger: LedgerRunner) -> tuple[dict | None, str]:
    """Finish the Jira Tasks of ``closed`` through ``ledger jira push --close-only`` (FEAT-986). Never raises.

    Args:
        worktree: Feature worktree root; its ``sdd/config.json`` decides whether the sync is configured.
        closed: Issue ids closed in this run.
        actor: Ledger actor passed to the push.
        ledger: Runs ``wikitoolkit ledger <args>``.

    Returns:
        ``(report, "")`` when the push printed a report; ``(None, "")`` when no ``jira`` block is configured;
        ``(None, detail)`` when the config is invalid or the push produced no parseable report.
    """
    try:
        if load_sdd_config(worktree).jira is None:
            return None, ""
        args = ["jira", "push", "--close-only", "--json", "--actor", actor]
        for issue_id in closed:
            args += ["--issue", issue_id]
        done = ledger(args)
        try:
            return _parse_json(done.stdout), ""
        except ValueError:
            detail = (done.stderr or done.stdout or "no output").strip()[-200:]
            return None, detail
    except subprocess.TimeoutExpired as exc:
        # str(exc) starts with the whole command line, which would push the cause out of the 200 characters.
        return None, f"jira push timed out after {exc.timeout:g}s; run `wikitoolkit ledger jira push --close-only`"
    except Exception as exc:  # noqa: BLE001 — /sdd-done must never fail on the Jira step
        return None, str(exc)[:200]


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON keys before any assertion can be overwritten."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"repeated JSON key {key!r}")
        result[key] = value
    return result


def _load_index(index_file: Path, *, content: bytes | None = None) -> dict:
    """Read and parse a per-spec or brief index.

    Args:
        index_file: The index file to read.

    Returns:
        The parsed index object.

    Raises:
        IndexReadError: The file is missing or unreadable, is not UTF-8 JSON, or is not a JSON object.
    """
    try:
        contents = index_file.read_bytes() if content is None else content
        text = contents.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IndexReadError(index_file, str(exc)) from exc
    except OSError as exc:
        raise IndexReadError(index_file, exc.strerror or str(exc)) from exc
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:  # JSONDecodeError, int-digits limit, deep nesting
        raise IndexReadError(index_file, str(exc)) from exc
    if not isinstance(data, dict):
        raise IndexReadError(index_file, f"expected a JSON object, got {type(data).__name__}")
    return data


def _inline_path(worktree: Path, index: dict[str, object]) -> Path | None:
    """Validate the canonical inline header and return its sole permitted location."""
    feature_key = index.get("feature_id")
    has_inline_key = isinstance(feature_key, str) and feature_key.startswith("inline:")
    if index.get("type") != "inline" and not has_inline_key:
        return None
    if index.get("type") != "inline" or not isinstance(feature_key, str) or not _INLINE_KEY_RE.fullmatch(feature_key):
        raise ValueError("invalid inline feature identity")
    fields = {"type", "feature_id", "base_branch", "claim_actor", "ledger_issues", "tasks", "issue_resolutions"}
    if index.keys() != fields or index["tasks"] != [] or not isinstance(index["issue_resolutions"], dict):
        raise ValueError("invalid inline index fields")
    for field in ("base_branch", "claim_actor"):
        value = index[field]
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"missing or invalid inline {field}")
    issues = index["ledger_issues"]
    if not isinstance(issues, list) or not _issue_ids(issues, "inline:ledger_issues"):
        raise ValueError("inline ledger_issues must be a nonempty list")
    return _confined(worktree, f"sdd/state/.brief/{feature_key[7:]}/closure.index.json")


def _read_closure_index(worktree: Path, index_path: Path, *, content: bytes | None = None) -> dict:
    """Read an index and check that any inline header matches its file boundary."""
    index = _load_index(index_path, content=content)
    inline = _inline_path(worktree, index)
    if inline is not None and inline != index_path:
        raise ValueError("inline index path does not match the run UUID")
    if inline is None and (
        index_path.name == "closure.index.json" and index_path.is_relative_to(worktree / "sdd/state/.brief")
    ):
        raise ValueError("inline index requires an inline header")
    return index


def _assertions(index: dict[str, object], associations: set[str]) -> dict[str, IssueResolution]:
    """Parse the keyed assertions and reject misattributed or injected issue IDs."""
    raw = index.get("issue_resolutions", {})
    if not isinstance(raw, dict):
        raise ValueError("issue_resolutions must be an object keyed by issue ID")
    assertions = {}
    for issue_id, value in raw.items():
        if not isinstance(value, dict):
            raise ValueError(f"issue_resolutions: invalid assertion for {issue_id!r}")
        resolution = IssueResolution.model_validate({"issue_id": issue_id, **value})
        if issue_id != resolution.issue_id or issue_id not in associations:
            raise ValueError(f"issue_resolutions: {issue_id!r} does not match an associated issue")
        assertions[issue_id] = resolution
    return assertions


def _changed_paths(worktree: Path, before: str, after: str) -> set[str]:
    """Read a tree diff including deletions and both sides of renames."""
    return set(_git(worktree, "diff", "--name-only", "--no-renames", "-z", before, after, "--").split("\0")) - {""}


def _resolution_problem(
    worktree: Path, resolution: IssueResolution, base_sha: str, head_sha: str, commit_range: set[str]
) -> str | None:
    """Check that asserted files still differ at HEAD and were changed by the asserted commits."""
    if not resolution.commit_shas or not resolution.resolution_files:
        return "missing_commit_or_file_evidence"
    if not set(resolution.commit_shas) <= commit_range:
        return "commit_outside_range"
    changed = set()
    for sha in set(resolution.commit_shas):
        output = _git(
            worktree,
            "diff-tree",
            "--root",
            "-m",
            "--first-parent",
            "--no-commit-id",
            "--name-only",
            "--no-renames",
            "-r",
            "-z",
            sha,
            "--",
        )
        changed.update(output.split("\0"))
    for path in resolution.resolution_files:
        _confined(worktree, path)
        if path not in changed or tree_entry(worktree, head_sha, path) == tree_entry(worktree, base_sha, path):
            return "resolution_file_not_changed"
    return None


def collect_resolution_plan(
    worktree: Path, index: dict[str, object], *, base_sha: str, head_sha: str
) -> ResolutionPlan:
    """Collect explicit associations and retain every ineligible issue with its cause."""
    root = worktree.resolve(strict=True)
    inline = _inline_path(root, index)
    if inline is not None and _read_closure_index(root, inline) != index:
        raise ValueError("inline index differs from the canonical run index")
    if not all(_SHA_RE.fullmatch(sha) and commit_id(root, sha) == sha for sha in (base_sha, head_sha)):
        raise ValueError("base_sha and head_sha must be full commit IDs")

    links, tasks = _collect_associations(root, index)
    assertions = _assertions(index, set(links))
    commit_range = set(_git(root, "rev-list", f"{base_sha}..{head_sha}").splitlines()) if assertions else set()
    comparison_base = _git(root, "merge-base", base_sha, head_sha).strip() if assertions else base_sha
    candidates = []
    for issue_id, (sources, attributed) in sorted(links.items()):
        resolution = assertions.get(issue_id)
        reasons = []
        if resolution is None:
            reasons.append("missing_resolution")
        elif resolution.outcome != "resolved":
            reasons.append(resolution.outcome)
        if not attributed and inline is None:
            reasons.append("no_attributed_tasks")
        if _unverified(attributed, tasks):
            reasons.append("unverified_tasks")
        if resolution is not None:
            if set(resolution.task_ids) != attributed:
                reasons.append("task_attribution_mismatch")
            if resolution.outcome == "resolved":
                problem = _resolution_problem(root, resolution, comparison_base, head_sha, commit_range)
                if problem:
                    reasons.append(problem)
        candidates.append(
            {
                "issue_id": issue_id,
                "sources": sorted(sources),
                "task_ids": sorted(attributed),
                "resolution": resolution,
                "eligible": False,
                "reason_codes": reasons or ["missing_validation"],
            }
        )
    return ResolutionPlan.model_validate(
        {
            "repository": str(repository_id(root)),
            "feature_key": index.get("feature_id") or index.get("feature"),
            "base_sha": base_sha,
            "head_sha": head_sha,
            "candidates": candidates,
            "valid": True,
        }
    )


def _index_file(worktree: Path, index_path: Path) -> Path:
    """Normalize an index argument without following symlinks or traversal."""
    if index_path.is_absolute():
        index_path = index_path.relative_to(worktree)
    return _confined(worktree, index_path.as_posix())


def _record_base(worktree: Path, index: dict[str, object]) -> str:
    """Resolve the index's declared base, preferring the local tracking ref."""
    branch = index.get("base_branch")
    if not isinstance(branch, str) or not branch:
        raise ValueError("a base_branch is required to record resolution evidence")
    _git(worktree, "check-ref-format", f"refs/heads/{branch}")
    try:
        return commit_id(worktree, f"refs/remotes/origin/{branch}")
    except subprocess.CalledProcessError:
        return commit_id(worktree, f"refs/heads/{branch}")


def _unverified(attributed: set[str], tasks: dict[str, dict]) -> list[str]:
    """Return attributed tasks without a complete, verified outcome."""
    return sorted(
        task
        for task in attributed
        if tasks[task].get("status") != "done" or tasks[task].get("verification") != "verified"
    )


def record_resolution(
    worktree: Path, index_path: Path, resolution: IssueResolution, *, expected_index_hash: str
) -> None:
    """Compare and swap the assertion map without stamping verification or staging files."""
    import fcntl

    root = worktree.resolve(strict=True)
    path = _index_file(root, index_path)
    resolution = IssueResolution.model_validate(resolution.model_dump())
    # Lock the directory so atomic replacement cannot move another recorder onto a new lock inode.
    directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != expected_index_hash:
            raise ValueError("stale index hash: the index changed before recording the assertion")
        index = _read_closure_index(root, path, content=original)
        links, _ = _collect_associations(root, index)
        assertions = _assertions(index, set(links))
        if resolution.issue_id not in links or not set(resolution.task_ids) <= links[resolution.issue_id][1]:
            raise ValueError("resolution must name an associated issue and only its attributed tasks")
        if resolution.outcome == "resolved" and set(resolution.task_ids) != links[resolution.issue_id][1]:
            raise ValueError("a resolved assertion must cover every attributed task")
        has_evidence = resolution.commit_shas or resolution.resolution_files
        if index.get("type") == "inline" or resolution.outcome == "resolved" or has_evidence:
            base_sha, head_sha = _record_base(root, index), commit_id(root, "HEAD")
            commit_range = set(_git(root, "rev-list", f"{base_sha}..{head_sha}").splitlines())
            comparison_base = _git(root, "merge-base", base_sha, head_sha).strip()
            problem = _resolution_problem(root, resolution, comparison_base, head_sha, commit_range)
            if problem:
                raise ValueError(f"invalid resolution evidence: {problem}")
        if assertions.get(resolution.issue_id) == resolution:
            return
        index.setdefault("issue_resolutions", {})[resolution.issue_id] = resolution.model_dump(mode="json")
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                os.fchmod(handle.fileno(), path.stat().st_mode & 0o777)
                json.dump(index, handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
                if _index_file(root, path).read_bytes() != original:
                    raise ValueError("stale index hash: the index changed during assertion recording")
                os.replace(temporary, path)
                os.fsync(directory_fd)
            finally:
                temporary.unlink(missing_ok=True)
    finally:
        os.close(directory_fd)


def _is_bookkeeping(path: str) -> bool:
    """Recognize tracked index and task records allowed after validation."""
    return (
        path.startswith("sdd/tasks/index/")
        and path.endswith(".json")
        or path.startswith(("sdd/tasks/active/", "sdd/tasks/completed/"))
        and path.endswith(".md")
        or path.startswith("sdd/briefs/")
        and path.endswith(".index.json")
        or path.startswith("sdd/briefs/")
        and "/tasks/" in path
        and path.endswith(".md")
    )


def _verified_artifacts(worktree: Path, validation: ClosureValidation) -> None:
    """Verify referenced bytes, review revision and actual selector execution."""
    verdict_refs = [ref for ref in validation.artifacts if ref.media_type == _VERDICT_MEDIA_TYPE]
    if validation.verdict is None:
        if not validation.documentation_only or verdict_refs:
            raise ValueError("missing_validation")
    elif len(verdict_refs) != 1 or verdict_refs[0].relative_path == validation.review.relative_path:
        raise ValueError("invalid_verdict_artifact")

    for ref in [validation.review, *validation.artifacts]:
        path = _confined(worktree, ref.relative_path)
        if not path.is_file() or path.stat().st_size != ref.size_bytes:
            raise ValueError("invalid_evidence_artifact")
        content = path.read_bytes()
        if len(content) != ref.size_bytes or hashlib.sha256(content).hexdigest() != ref.sha256:
            raise ValueError("invalid_evidence_artifact")
        if ref == validation.review:
            review = json.loads(content, object_pairs_hook=_unique_keys)
            if not isinstance(review, dict) or review.get("head_sha") != validation.head_sha:
                raise ValueError("stale_review")
            summary = review.get("summary")
            if not isinstance(summary, str) or not summary.strip():
                raise ValueError("empty_review")
        if ref.media_type == _VERDICT_MEDIA_TYPE:
            verdict = json.loads(content, object_pairs_hook=_unique_keys)
            expected = {"schema_version": 1, "head_sha": validation.head_sha, "verdict": validation.verdict}
            if verdict != expected or type(verdict["schema_version"]) is not int:
                raise ValueError("invalid_verdict_artifact")
    if validation.verdict is not None:
        normalized = verdict_from_json(validation.verdict)
        baseline_runners = {failure.runner for failure in normalized.failures if failure.verdict == "baseline_red"}
        executed = any(
            runner.status in {"ok", "passed", "failed"} and runner.passed + runner.failed + runner.errors > 0
            for runner in normalized.runners
        )
        if (
            normalized.schema != 1
            or normalized.status != "passed"
            or not executed
            or any(failure.verdict != "baseline_red" for failure in normalized.failures)
            or any(
                runner.runner not in baseline_runners
                and (runner.failed + runner.errors > 0 or runner.status == "failed")
                for runner in normalized.runners
            )
        ):
            raise ValueError("validation_not_executed_or_passing")


def _check_validation(worktree: Path, plan: ResolutionPlan, validation: ClosureValidation) -> None:
    """Check evidence lineage and compare the manifest against both Git revisions."""
    if str(repository_id(worktree)) != plan.repository:
        raise ValueError("repository_mismatch")
    if commit_id(worktree, validation.head_sha) != validation.head_sha:
        raise ValueError("stale_validation_head")
    _git(worktree, "merge-base", "--is-ancestor", validation.head_sha, plan.head_sha)
    later_commits = _git(worktree, "rev-list", f"{validation.head_sha}..{plan.head_sha}").splitlines()
    for sha in later_commits:
        parents = _git(worktree, "rev-list", "--parents", "-n", "1", sha).split()[1:]
        if len(parents) != 1 or any(not _is_bookkeeping(path) for path in _changed_paths(worktree, parents[0], sha)):
            raise ValueError("non_bookkeeping_descendant")
    for path, checked_sha in validation.checked_files.items():
        _confined(worktree, path)
        checked = tree_entry(worktree, validation.head_sha, path)
        if (checked[1] if checked else None) != checked_sha or tree_entry(worktree, plan.head_sha, path) != checked:
            raise ValueError("stale_checked_file")

    comparison_base = _git(worktree, "merge-base", plan.base_sha, validation.head_sha).strip()
    changed = {
        path for path in _changed_paths(worktree, comparison_base, validation.head_sha) if not _is_bookkeeping(path)
    }
    if not changed <= validation.checked_files.keys():
        raise ValueError("incomplete_checked_files")
    if validation.documentation_only and any(Path(path).suffix not in {".md", ".rst", ".adoc"} for path in changed):
        raise ValueError("executable_changes_require_tests")
    _verified_artifacts(worktree, validation)


def validate_closure_evidence(worktree: Path, plan: ResolutionPlan, validation: ClosureValidation) -> ResolutionPlan:
    """Promote only candidates with verified review, validation and unchanged checked files."""
    result = plan.model_copy(deep=True)
    if not result.valid:
        return result
    pending = [row for row in result.candidates if row.reason_codes == ["missing_validation"] or row.eligible]
    if not pending:
        return result
    root = worktree.resolve(strict=True)
    try:
        validation = ClosureValidation.model_validate(validation.model_dump())
        _check_validation(root, result, validation)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.CalledProcessError) as exc:
        result.valid = False
        detail = str(exc) if type(exc) is ValueError else "invalid_or_stale_validation"
        for row in pending:
            row.eligible = False
            row.reason_codes = [detail]
        return result

    for row in pending:
        resolution = row.resolution
        row.eligible = (
            resolution is not None
            and resolution.outcome == "resolved"
            and bool(resolution.resolution_files)
            and set(resolution.resolution_files) <= validation.checked_files.keys()
        )
        row.reason_codes = [] if row.eligible else ["unchecked_resolution_files"]
    return result


def close_resolved_issues(
    *,
    worktree: Path,
    index_path: Path,
    base: str,
    feature_id: str | None = None,
    actor: str = "agent:sdd-done",
    dry_run: bool = False,
    changed_files: set[str] | None = None,
    ledger: LedgerRunner = _default_runner,
) -> CloseReport:
    """Return a read-only preview using the legacy call and report shape.

    ``actor``, ``dry_run``, ``changed_files`` and ``ledger`` remain accepted for
    compatibility. None supplies evidence for the planner.
    """
    root = worktree.resolve(strict=True)
    path = _index_file(root, index_path)
    index = _read_closure_index(root, path)
    report = CloseReport(feature_id=feature_id or index.get("feature_id"), base=base)
    if index.get("issue_resolutions", {}) == {}:
        links, tasks = _collect_associations(root, index)
        for issue_id, (_, attributed) in sorted(links.items()):
            reasons = ["missing_resolution"]
            if not attributed and index.get("type") != "inline":
                reasons.append("no_attributed_tasks")
            if _unverified(attributed, tasks):
                reasons.append("unverified_tasks")
            report.issues.append(
                IssueOutcome(issue_id=issue_id, outcome="skipped", tasks=sorted(attributed), detail=", ".join(reasons))
            )
        return report
    plan = collect_resolution_plan(root, index, base_sha=commit_id(root, base), head_sha=commit_id(root, "HEAD"))
    for row in plan.candidates:
        report.issues.append(
            IssueOutcome(
                issue_id=row.issue_id, outcome="skipped", tasks=row.task_ids, detail=", ".join(row.reason_codes)
            )
        )
    return report


def _read_cli_json(path: Path) -> object:
    """Read one strict JSON input file without changing it."""
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)


def _read_claim_binding(path: Path) -> ClaimBinding:
    """Read one bounded, strict claim binding supplied by the host."""
    if not path.is_file() or path.is_symlink():
        raise ValueError("claim binding file must be a regular file")
    if path.stat().st_size > 2 * 1024**2:
        raise ValueError("claim binding file exceeds size limit")
    payload = _read_cli_json(path)
    if not isinstance(payload, dict):
        raise ValueError("claim binding file must contain a JSON object")
    return ClaimBinding.model_validate(payload, strict=True)


def _index_for_cli(worktree: Path, index_path: Path) -> tuple[Path, dict]:
    """Resolve and validate the one index allowed for a CLI action."""
    root = worktree.resolve(strict=True)
    path = _index_file(root, index_path)
    return path, _read_closure_index(root, path)


def _require_action_args(action: str, values: argparse.Namespace) -> str | None:
    """Return a concise usage error when an action's exact arguments are absent."""
    requirements = {
        "plan": ("worktree", "index", "base"),
        "record-resolution": ("worktree", "index", "resolution_file"),
        "prepare": ("worktree", "index", "base", "validation_file"),
        "confirm": ("root", "operation"),
        "retry": ("root",),
        "supersede": ("root", "operation", "reason"),
        "status": ("root",),
        "claim": ("root", "issue", "actor", "execution_key", "supervisor_pid", "binding_file"),
        "bind-claim": ("root", "binding_file"),
        "adopt-worker": ("root", "issue", "expected_revision", "tmux_session", "reason"),
        "audit-claims": ("root",),
        "release-claim": ("root", "issue", "expected_revision", "reason"),
        "quarantine": ("root", "entry", "reason"),
    }
    missing = [name.replace("_", "-") for name in requirements[action] if getattr(values, name) is None]
    if missing:
        return f"--action {action} requires " + ", ".join(f"--{name}" for name in missing)
    return None


def _reject_action_args(action: str, values: argparse.Namespace) -> str | None:
    """Reject flags that belong to a different action instead of silently ignoring them."""
    allowed = {
        "plan": {"worktree", "index", "base", "feature_id", "actor", "dry_run"},
        "record-resolution": {"worktree", "index", "resolution_file", "feature_id", "actor", "dry_run"},
        "prepare": {"worktree", "index", "base", "validation_file", "feature_id", "actor", "dry_run"},
        "confirm": {"root", "operation", "pr", "dry_run"},
        "retry": {"root", "operation", "dry_run"},
        "supersede": {"root", "operation", "reason", "pr", "dry_run"},
        "status": {"root"},
        "claim": {"root", "issue", "actor", "execution_key", "supervisor_pid", "binding_file", "dry_run"},
        "bind-claim": {"root", "binding_file", "dry_run"},
        "adopt-worker": {"root", "issue", "expected_revision", "tmux_session", "reason", "dry_run"},
        "audit-claims": {"root"},
        "release-claim": {
            "root",
            "issue",
            "expected_revision",
            "reason",
            "reviewed_orphan",
            "owner_binding",
            "dry_run",
        },
        "quarantine": {"root", "entry", "reason", "dry_run"},
    }
    provided = {
        name
        for name in vars(values)
        if name not in {"action"} and (getattr(values, name) is not None and getattr(values, name) is not False)
    }
    unexpected = sorted(provided - allowed[action])
    if unexpected:
        return f"--action {action} does not accept " + ", ".join(f"--{name.replace('_', '-')}" for name in unexpected)
    return None


def _invalid_cli_report(action: str, detail: str) -> tuple[dict, int]:
    """Build the stable JSON shape for invalid CLI input."""
    return {"action": action, "status": "invalid", "error": detail}, 2


def _exception_report(action: str, exc: BaseException) -> tuple[dict, int]:
    """Map a bounded coordinator failure to the documented exit precedence."""
    detail = str(exc) or type(exc).__name__
    lowered = detail.casefold()
    if isinstance(exc, sqlite3.OperationalError) and any(token in lowered for token in ("busy", "locked")):
        status, code = "pending", 4
    elif any(token in lowered for token in ("conflict", "stale", "ambiguous", "contradictory", "already_terminal")):
        status, code = "conflict", 3
    elif isinstance(exc, (TimeoutError, subprocess.TimeoutExpired, BlockingIOError)) or any(
        token in lowered
        for token in (
            "pending",
            "transient",
            "network",
            "lock",
            "retry",
            "incomplete",
            "timed out",
            "temporarily unavailable",
        )
    ):
        status, code = "pending", 4
    else:
        status, code = "invalid", 2
    return {"action": action, "status": status, "error": detail}, code


def _receipt_report(action: str, receipt: object) -> tuple[dict, int]:
    """Normalize a coordinator receipt and its operator-facing exit code."""
    from parrot.sdd.scripts.issue_closure import OWNERSHIP_REASONS

    data = receipt.model_dump(mode="json")
    phase = data["phase"]
    unowned = {issue: why for issue, why in data["issue_results"].items() if why in OWNERSHIP_REASONS}
    if action == "prepare" and unowned:
        data["unowned_claims"] = unowned
    if (
        (action == "prepare" and unowned)
        or (action == "prepare" and phase == "superseded")
        or phase == "blocked"
        or data.get("error_code") in {"closure_conflict", "stale_expectation"}
    ):
        code = 3
    elif action == "prepare" and phase == "prepared" and not data.get("error_code"):
        code = 0
    elif phase in _PENDING_PHASES:
        code = 4
    else:
        code = 0
    return {"action": action, "status": phase, "phase": phase, "receipt": data, **data}, code


def _plan_report(action: str, plan: ResolutionPlan, *, migration_warning: bool = False) -> dict:
    """Normalize a read-only planner result."""
    report = {"action": action, "status": "planned", "plan": plan.model_dump(mode="json")}
    if migration_warning:
        report["warning"] = "--action was omitted; this invocation is read-only planning only."
        report["next_command"] = "parrot sdd closeout resolve-issues --action plan"
    return report


def _claim_report(action: str, result: object) -> tuple[dict, int]:
    """Normalize a claim mutation result into the shared action contract."""
    data = result.model_dump(mode="json")
    outcome = data["outcome"]
    code = 0 if outcome in {"applied", "already_applied", "already_terminal"} else 3
    status = "released" if outcome == "applied" else outcome
    return {"action": action, "status": status, "result": data, **data}, code


async def _scan_for_cli(store: ClosureStore) -> ClosureScan:
    """Report a failure to enumerate the closure root as unreadable storage."""
    try:
        return await store.scan()
    except (OSError, ValueError) as exc:
        return ClosureScan(operations={}, unreadable={".": str(exc)})


def _status_report(root: Path) -> tuple[dict, int]:
    """Report readable receipts and unreadable entries without creating closure storage."""
    from parrot.sdd.scripts.issue_closure import _storage

    _, directory, store = _storage(root.resolve(strict=True))
    scan = asyncio.run(_scan_for_cli(store))
    rows = [receipt.model_dump(mode="json") for _, (_, receipt) in sorted(scan.operations.items())]
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["phase"]] = counts.get(row["phase"], 0) + 1
    pending = [row["operation_id"] for row in rows if row["phase"] in _PENDING_PHASES]
    if scan.unreadable:
        status, code = "pending", 4
    elif "blocked" in counts:
        status, code = "conflict", 3
    elif pending:
        status, code = "pending", 4
    else:
        status, code = ("ready" if (directory / "closure").is_dir() else "empty"), 0
    return {
        "action": "status",
        "status": status,
        "operations": rows,
        "pending": pending,
        "counts": counts,
        "unreadable": scan.unreadable,
    }, code


def _claim_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:
    """Reserve the operator's binding file before the ledger claim can change."""
    from parrot.sdd.scripts.issue_claims import UnboundClaimError, claim_and_bind

    path = args.binding_file
    if path.exists() or path.is_symlink():
        return _invalid_cli_report("claim", "--binding-file must name a new file")
    if args.dry_run:
        return {"action": "claim", "status": "would-claim", "issue": args.issue, "binding_file": str(path)}, 0
    try:
        handle = path.open("x", encoding="utf-8")
    except FileExistsError:
        return _invalid_cli_report("claim", "--binding-file must name a new file")
    try:
        with handle:
            binding = asyncio.run(
                claim_and_bind(
                    repo_root=root,
                    issue_id=args.issue,
                    actor=args.actor,
                    execution_key=args.execution_key,
                    supervisor_pid=args.supervisor_pid,
                )
            )
            if binding is not None:
                handle.write(binding.model_dump_json() + "\n")
    except UnboundClaimError as exc:
        path.unlink(missing_ok=True)
        return {
            "action": "claim",
            "status": "claimed_unbound",
            "issue": exc.issue_id,
            "revision": exc.revision,
            "error": str(exc),
        }, 3
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if binding is None:
        path.unlink(missing_ok=True)
        return {"action": "claim", "status": "conflict", "error": "issue is not open"}, 3
    return {"action": "claim", "status": "claimed", "binding": binding.model_dump(mode="json")}, 0


async def _retry_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:
    """Report every result and keep unreadable operations visible beside healthy ones."""
    from parrot.sdd.scripts.issue_closure import _storage, _unreadable_operation_id, retry_report

    _, directory, store = await asyncio.to_thread(_storage, root)
    if args.dry_run:
        scan = await _scan_for_cli(store)
        ids = sorted(scan.operations)
        if args.operation and (directory / "closure").is_dir():
            ids = [args.operation]
        return {"action": "retry", "status": "would-retry", "operations": ids, "unreadable": scan.unreadable}, 0

    reports = await retry_report(repo_root=root, operation_id=args.operation)
    # Retry rows carry error text. The scan identifies corrupt records independently of that text.
    scan = await _scan_for_cli(store)
    unreadable = {}
    for entry, error in scan.unreadable.items():
        if not entry.startswith("operations/"):
            continue
        key = _unreadable_operation_id(entry) or entry
        if args.operation is None or args.operation == key:
            unreadable[key] = error
    by_operation = {row["operation_id"]: row for row in reports}
    for key, error in unreadable.items():
        by_operation[key] = {"operation_id": key, "phase": "error", "error": error}
    rows = [by_operation[key] for key in sorted(by_operation)]
    codes = set()
    for row in rows:
        if row["operation_id"] in unreadable or row["phase"] == "blocked":
            codes.add(3)
        elif row["phase"] == "error":
            codes.add(_exception_report("retry", ValueError(str(row["error"])))[1])
        else:
            codes.add(4 if row["phase"] in _PENDING_PHASES else 0)
    code = 3 if 3 in codes else 4 if 4 in codes else 2 if codes == {2} else 0
    status = {0: "complete", 2: "invalid", 3: "conflict", 4: "pending"}[code]
    return {"action": "retry", "status": status, "receipts": rows}, code


def _dispatch_action(args: argparse.Namespace, *, migration_warning: bool) -> tuple[dict, int]:
    """Execute one closure action, importing mutators only when selected."""
    action = args.action or "plan"
    unexpected = _reject_action_args(action, args)
    if unexpected:
        return _invalid_cli_report(action, unexpected)
    missing = _require_action_args(action, args)
    if missing:
        return _invalid_cli_report(action, missing)

    if migration_warning:
        root = args.worktree.resolve(strict=True)
        report = close_resolved_issues(
            worktree=root,
            index_path=args.index,
            base=args.base,
            feature_id=args.feature_id,
            actor=args.actor or "agent:sdd-done",
            dry_run=True,
        )
        return {
            "action": "plan",
            "status": "planned",
            "feature_id": report.feature_id,
            "base": report.base,
            "issues": [issue.model_dump(mode="json") for issue in report.issues],
            "jira": report.jira,
            "jira_detail": report.jira_detail,
            "warning": "--action was omitted; this invocation is read-only planning only.",
            "next_command": "parrot sdd closeout resolve-issues --action plan",
        }, 0

    if action == "status":
        return _status_report(args.root)

    if action == "bind-claim":
        binding = _read_claim_binding(args.binding_file)
        if args.dry_run:
            return {"action": action, "status": "would-bind", "binding": binding.model_dump(mode="json")}, 0
        from parrot.sdd.scripts.issue_claims import bind_claim

        bound = asyncio.run(bind_claim(repo_root=args.root.resolve(strict=True), binding=binding))
        return {"action": action, "status": "bound", "binding": bound.model_dump(mode="json")}, 0

    if action == "claim":
        return _claim_action(args.root.resolve(strict=True), args)

    if action == "adopt-worker":
        from parrot.sdd.scripts.issue_claims import adopt_worker

        root = args.root.resolve(strict=True)
        if args.dry_run:
            return {
                "action": action,
                "status": "would-adopt",
                "issue": args.issue,
                "tmux_session": args.tmux_session,
            }, 0
        binding = asyncio.run(
            adopt_worker(
                repo_root=root,
                issue_id=args.issue,
                expected_revision=args.expected_revision,
                tmux_session=args.tmux_session,
                reason=args.reason,
            )
        )
        return {"action": action, "status": "adopted", "binding": binding.model_dump(mode="json")}, 0

    if action == "quarantine":
        from parrot.sdd.scripts.issue_claims import _validate_reason
        from parrot.sdd.scripts.issue_closure import _host_only, _storage

        reason = _validate_reason(args.reason)
        _, _, store = _storage(args.root.resolve(strict=True))
        if args.dry_run:
            if args.entry == CLAIMS_LIMIT_ENTRY or args.entry not in asyncio.run(store.scan()).unreadable:
                return _invalid_cli_report(action, "unknown or readable closure entry")
            return {"action": action, "status": "would-quarantine", "entry": args.entry}, 0
        _host_only()
        destination = asyncio.run(store.quarantine(args.entry, reason=reason))
        return {"action": action, "status": "quarantined", "entry": args.entry, "path": str(destination)}, 0

    if action == "audit-claims":
        from parrot.sdd.scripts.issue_claims import audit_claims
        from parrot.sdd.scripts.issue_closure import _storage

        root = args.root.resolve(strict=True)
        _, _, store = _storage(root)
        scan = asyncio.run(_scan_for_cli(store))
        audits = asyncio.run(audit_claims(repo_root=root))
        rows = [audit.model_dump(mode="json") for audit in audits]
        # An unreadable closure operation may own any claim, so the audit is incomplete whatever the owner's state.
        pending = bool(scan.unreadable) or any(
            row["state"] in {"unknown", "handoff_pending", "closure_pending"}
            or "closure_storage_error" in row["observations"]
            for row in rows
        )
        return {
            "action": action,
            "status": "pending" if pending else "audited",
            "audits": rows,
            "unreadable": scan.unreadable,
        }, (4 if pending else 0)

    if action == "release-claim":
        if args.reviewed_orphan and args.owner_binding:
            return _invalid_cli_report(action, "--reviewed-orphan and --owner-binding are mutually exclusive")
        owner_binding = _read_claim_binding(args.owner_binding) if args.owner_binding else None
        if args.dry_run:
            return {
                "action": action,
                "status": "would-release",
                "issue": args.issue,
                "expected_revision": args.expected_revision,
                "reason": args.reason,
                "reviewed_orphan": args.reviewed_orphan,
                "owner_binding": owner_binding.model_dump(mode="json") if owner_binding else None,
            }, 0
        from parrot.sdd.scripts.issue_claims import release_claim

        result = asyncio.run(
            release_claim(
                repo_root=args.root.resolve(strict=True),
                issue_id=args.issue,
                expected_revision=args.expected_revision,
                reason=args.reason,
                reviewed_orphan=args.reviewed_orphan,
                owner_binding=owner_binding,
            )
        )
        return _claim_report(action, result)

    if action == "plan":
        root = args.worktree.resolve(strict=True)
        _, index = _index_for_cli(root, args.index)
        plan = collect_resolution_plan(
            root, index, base_sha=commit_id(root, args.base), head_sha=commit_id(root, "HEAD")
        )
        return _plan_report(action, plan, migration_warning=migration_warning), 0

    if action == "record-resolution":
        root = args.worktree.resolve(strict=True)
        index_path, _ = _index_for_cli(root, args.index)
        payload = _read_cli_json(args.resolution_file)
        if not isinstance(payload, dict):
            raise ValueError("resolution file must contain a JSON object")
        expected_hash = payload.pop("expected_index_hash", None)
        raw_resolution = payload.pop("resolution", payload)
        if not isinstance(raw_resolution, dict):
            raise ValueError("resolution must be a JSON object")
        resolution = IssueResolution.model_validate(raw_resolution)
        if expected_hash is None:
            expected_hash = hashlib.sha256(index_path.read_bytes()).hexdigest()
        if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
            raise ValueError("expected_index_hash must be 64 lowercase hexadecimal characters")
        if args.dry_run:
            return {
                "action": action,
                "status": "would-record",
                "resolution": resolution.model_dump(mode="json"),
                "expected_index_hash": expected_hash,
            }, 0
        record_resolution(root, args.index, resolution, expected_index_hash=expected_hash)
        return {"action": action, "status": "recorded", "resolution": resolution.model_dump(mode="json")}, 0

    if action == "prepare":
        root = args.worktree.resolve(strict=True)
        _, index = _index_for_cli(root, args.index)
        validation = ClosureValidation.model_validate(_read_cli_json(args.validation_file))
        if args.dry_run:
            plan = collect_resolution_plan(
                root, index, base_sha=commit_id(root, args.base), head_sha=commit_id(root, "HEAD")
            )
            checked = validate_closure_evidence(root, plan, validation)
            return {"action": action, "status": "would-prepare", "plan": checked.model_dump(mode="json")}, 0
        from parrot.sdd.scripts.issue_closure import prepare_closure

        receipt = asyncio.run(
            prepare_closure(worktree=root, index_path=args.index, base=args.base, validation=validation)
        )
        return _receipt_report(action, receipt)

    root = args.root.resolve(strict=True)
    if action == "supersede":
        if args.dry_run:
            return {"action": action, "status": "would-supersede", "operation": args.operation}, 0
        from parrot.sdd.scripts.issue_closure import supersede_closure

        receipt = asyncio.run(
            supersede_closure(repo_root=root, operation_id=args.operation, reason=args.reason, pr_number=args.pr)
        )
        return _receipt_report(action, receipt)

    if action == "confirm":
        if args.dry_run:
            from parrot.sdd.scripts.issue_closure import _storage

            _, _, store = _storage(root)
            receipt = asyncio.run(store.load(args.operation))[1]
            return _receipt_report(action, receipt)
        from parrot.sdd.scripts.issue_closure import confirm_closure

        receipt = asyncio.run(confirm_closure(repo_root=root, operation_id=args.operation, pr_number=args.pr))
        return _receipt_report(action, receipt)

    return asyncio.run(_retry_action(root, args))


def main(argv: list[str] | None = None) -> int:
    """Dispatch bounded closure actions, returning one JSON report and meaningful exit status."""
    parser = argparse.ArgumentParser(description="Plan and coordinate ledger issue closure from explicit evidence.")
    parser.add_argument("--action", default=None)
    parser.add_argument("--worktree", type=Path, default=None, help="Feature worktree root.")
    parser.add_argument("--root", type=Path, default=None, help="Repository root for host closure operations.")
    parser.add_argument("--index", type=Path, default=None, help="Per-spec index (relative to the worktree).")
    parser.add_argument("--base", help="Diff base ref, e.g. origin/dev.")
    parser.add_argument("--feature-id", default=None)
    parser.add_argument("--actor", default=None)
    parser.add_argument("--resolution-file", type=Path, default=None)
    parser.add_argument("--validation-file", type=Path, default=None)
    parser.add_argument("--operation", default=None)
    parser.add_argument("--pr", type=int, default=None)
    parser.add_argument("--binding-file", type=Path, default=None)
    parser.add_argument("--execution-key")
    parser.add_argument("--supervisor-pid", type=int)
    parser.add_argument("--tmux-session")
    parser.add_argument("--entry")
    parser.add_argument("--issue", default=None)
    parser.add_argument("--expected-revision", default=None)
    parser.add_argument("--reason", default=None)
    parser.add_argument("--reviewed-orphan", action="store_true")
    parser.add_argument("--owner-binding", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.action is not None and args.action not in _ACTIONS:
        report, code = _invalid_cli_report(args.action, f"unsupported action: {args.action}")
        print(json.dumps(report, indent=2, sort_keys=True))  # noqa: T201 — CLI output contract
        return code
    migration_warning = args.action is None
    try:
        report, code = _dispatch_action(args, migration_warning=migration_warning)
    except IndexReadError as exc:
        if migration_warning:
            sys.stderr.write(f"close_resolved_issues: {exc}\n")
            return 2
        report, code = _exception_report(args.action or "plan", exc)
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError, sqlite3.Error) as exc:
        if migration_warning:
            sys.stderr.write(f"close_resolved_issues: {exc}\n")
            return 2
        report, code = _exception_report(args.action or "plan", exc)
    print(json.dumps(report, indent=2, sort_keys=True, default=str))  # noqa: T201 — CLI output contract
    return code


if __name__ == "__main__":
    raise SystemExit(main())
