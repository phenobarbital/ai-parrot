"""Plan ledger issue resolution from explicit assertions and revision-bound evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Literal

import yaml
from pydantic import BaseModel, Field

from parrot.flows.dev_loop.test_scope.verdict import verdict_from_json
from parrot.knowledge.wiki.ledger.resolution_models import ClosureValidation, IssueResolution, ResolutionPlan
from parrot.sdd.config import load_sdd_config

_ISSUE_RE = re.compile(r"issue:[0-9a-f]{12}")
_ISSUE_MENTION_RE = re.compile(r"(?<![\w-])issue:[^\s`,;\"'<>\[\](){}]*")
_TASK_ID_RE = re.compile(r"(?:TASK|HOTFIX-[A-Za-z0-9][A-Za-z0-9._-]*)-[0-9]{1,5}")
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_INLINE_KEY_RE = re.compile(r"inline:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_VERDICT_MEDIA_TYPE = "application/vnd.parrot.closure-verdict+json"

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


def _git(worktree: Path, *args: str) -> str:
    """Run Git against literal paths and underlying object IDs."""
    return subprocess.run(
        ["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(worktree), *args],
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8", errors="surrogateescape")


def _commit(worktree: Path, ref: str) -> str:
    """Resolve a base or head ref to the immutable commit it names."""
    sha = _git(worktree, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()
    if not _SHA_RE.fullmatch(sha):
        raise ValueError(f"expected a full SHA-1 commit for {ref!r}")
    return sha


def _repository(worktree: Path) -> str:
    """Identify the shared Git directory of the repository."""
    common_dir = _git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n")
    return str(Path(common_dir).resolve(strict=True))


def _tree_entry(worktree: Path, head_sha: str, path: str) -> tuple[str, str] | None:
    """Return a regular file's mode and blob, or absence at this revision."""
    output = _git(worktree, "ls-tree", "-z", "--full-tree", head_sha, "--", path)
    if not output:
        return None
    mode, kind, sha = output.split("\t", 1)[0].split()
    if kind != "blob" or mode not in {"100644", "100755"}:
        raise ValueError(f"{path!r} is not a regular Git file at {head_sha}")
    return mode, sha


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
        if path not in changed or _tree_entry(worktree, head_sha, path) == _tree_entry(worktree, base_sha, path):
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
    if not all(_SHA_RE.fullmatch(sha) and _commit(root, sha) == sha for sha in (base_sha, head_sha)):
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
            "repository": _repository(root),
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
        return _commit(worktree, f"refs/remotes/origin/{branch}")
    except subprocess.CalledProcessError:
        return _commit(worktree, f"refs/heads/{branch}")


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
            base_sha, head_sha = _record_base(root, index), _commit(root, "HEAD")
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
        if ref.media_type == _VERDICT_MEDIA_TYPE:
            verdict = json.loads(content, object_pairs_hook=_unique_keys)
            expected = {"schema_version": 1, "head_sha": validation.head_sha, "verdict": validation.verdict}
            if verdict != expected or type(verdict["schema_version"]) is not int:
                raise ValueError("invalid_verdict_artifact")
    if validation.verdict is not None:
        normalized = verdict_from_json(validation.verdict)
        executed = any(
            runner.status in {"ok", "passed", "failed"} and runner.passed + runner.failed + runner.errors > 0
            for runner in normalized.runners
        )
        if (
            normalized.schema != 1
            or normalized.status != "passed"
            or not executed
            or any(failure.verdict != "baseline_red" for failure in normalized.failures)
        ):
            raise ValueError("validation_not_executed_or_passing")


def _check_validation(worktree: Path, plan: ResolutionPlan, validation: ClosureValidation) -> None:
    """Check evidence lineage and compare the manifest against both Git revisions."""
    if _repository(worktree) != plan.repository:
        raise ValueError("repository_mismatch")
    if _commit(worktree, validation.head_sha) != validation.head_sha:
        raise ValueError("stale_validation_head")
    _git(worktree, "merge-base", "--is-ancestor", validation.head_sha, plan.head_sha)
    later_commits = _git(worktree, "rev-list", f"{validation.head_sha}..{plan.head_sha}").splitlines()
    for sha in later_commits:
        parents = _git(worktree, "rev-list", "--parents", "-n", "1", sha).split()[1:]
        if len(parents) != 1 or any(not _is_bookkeeping(path) for path in _changed_paths(worktree, parents[0], sha)):
            raise ValueError("non_bookkeeping_descendant")
    for path, checked_sha in validation.checked_files.items():
        _confined(worktree, path)
        checked = _tree_entry(worktree, validation.head_sha, path)
        if (checked[1] if checked else None) != checked_sha or _tree_entry(worktree, plan.head_sha, path) != checked:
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
    plan = collect_resolution_plan(root, index, base_sha=_commit(root, base), head_sha=_commit(root, "HEAD"))
    for row in plan.candidates:
        report.issues.append(
            IssueOutcome(
                issue_id=row.issue_id, outcome="skipped", tasks=row.task_ids, detail=", ".join(row.reason_codes)
            )
        )
    return report


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; prints the JSON report."""
    parser = argparse.ArgumentParser(description="Plan ledger issue resolution from explicit evidence.")
    parser.add_argument("--worktree", type=Path, required=True, help="Feature worktree root.")
    parser.add_argument("--index", type=Path, required=True, help="Per-spec index (relative to the worktree).")
    parser.add_argument("--base", required=True, help="Diff base ref, e.g. origin/dev.")
    parser.add_argument("--feature-id", default=None)
    parser.add_argument("--actor", default="agent:sdd-done")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = close_resolved_issues(
            worktree=args.worktree.resolve(),
            index_path=args.index,
            base=args.base,
            feature_id=args.feature_id,
            actor=args.actor,
            dry_run=args.dry_run,
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.stderr.write(f"close_resolved_issues: {exc}\n")
        return 2
    print(report.model_dump_json(indent=2))  # noqa: T201 — CLI output contract
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
