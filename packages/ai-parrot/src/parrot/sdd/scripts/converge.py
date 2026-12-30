"""Check one worktree against its approved acceptance contract."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from parrot.flows.dev_loop.test_scope.contract import parse_validation_commands
from parrot.flows.dev_loop.test_scope.report import RERUN_RECORD, load_records
from parrot.sdd.scripts.check_task_graph import check_acceptance, parse_declared_files


def _identifier(value: object, prefix: str) -> bool:
    """Recognize canonical positive decimal identifiers."""
    number = value.removeprefix(prefix) if isinstance(value, str) and value.startswith(prefix) else ""
    return bool(number and number.isascii() and number.isdecimal() and not number.startswith("0"))


def _token(value: str) -> bool:
    """Recognize a nonempty printable evidence identifier."""
    return bool(value and value.strip() == value and value.isprintable())


def _hex(value: str, *lengths: int) -> bool:
    """Recognize a full lowercase hexadecimal digest."""
    return len(value) in lengths and all(char in "0123456789abcdef" for char in value)


_DISPLAY_FLAGS = frozenset({"-q", "-v", "-vv", "-x", "-s"})
_SELECTIVE_FLAGS = ("-k", "--deselect", "--ignore", "--lf", "--last-failed")
# Tests the planner's default marker expression leaves out.
_DESELECTED_MARK = re.compile(r"\bmark\.(?:integration|e2e|real_llm)\b")


class _InvalidInput(ValueError):
    """Rejection whose message is safe to show in a convergence diagnostic."""


def _require(condition: bool, message: str) -> None:
    """Reject invalid facts with a message that contains no input values."""
    if not condition:
        raise _InvalidInput(message)


def _unique(values: list[str]) -> bool:
    """Check that the provided identities are unique."""
    return len(values) == len(set(values))


def _relative(value: str) -> bool:
    """Recognize a literal, portable repository-relative path."""
    return (
        _token(value)
        and "\\" not in value
        and ":" not in value
        and all(part not in ("", ".", "..") for part in value.split("/"))
    )


class _Input(BaseModel):
    """Common validation policy for the host and history envelopes."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class _RequiredCheck(_Input):
    """A check identity and its current host disposition."""

    check_id: str
    outcome: str

    def model_post_init(self, context: object) -> None:
        """Validate the check ID and outcome."""
        _require(_token(self.check_id), "Invalid required check identity.")
        _require(self.outcome in ("passed", "failed", "pending"), "Invalid required check outcome.")


class _Run(_Input):
    """One explicitly task-attributed validation invocation."""

    task_id: str
    head_sha: str
    command_sha: str
    outcome: str
    passed: int
    failed: int
    errors: int
    skipped: int
    source: str
    check_ids: list[str]

    def model_post_init(self, context: object) -> None:
        """Validate identity, disposition and count consistency."""
        _require(_identifier(self.task_id, "TASK-"), "Invalid run task identity.")
        _require(_hex(self.head_sha, 40, 64) and _hex(self.command_sha, 64), "Invalid run digest.")
        _require(self.source in ("host", "task"), "Invalid run source.")
        _require(self.outcome in ("passed", "failed", "timed_out", "unavailable"), "Invalid run outcome.")
        _require(min(self.passed, self.failed, self.errors, self.skipped) >= 0, "Negative run count.")
        if self.outcome == "passed":
            _require(not (self.failed or self.errors), "Passing run has failing counts.")
        if self.outcome == "unavailable":
            _require(not any((self.passed, self.failed, self.errors, self.skipped)), "Unavailable run has counts.")
        _require(_unique(self.check_ids) and all(map(_token, self.check_ids)), "Invalid run check identities.")


class _TaskVerdict(_Input):
    """The host's verification and implementation references for one task."""

    task_id: str
    verification: str
    commits: list[str]
    files: list[str]
    required_checks: list[_RequiredCheck]
    runs: list[_Run]

    def model_post_init(self, context: object) -> None:
        """Validate the task verdict and its internal references."""
        _require(_identifier(self.task_id, "TASK-"), "Invalid verdict task identity.")
        _require(self.verification in ("verified", "partial", "forced", "missing"), "Invalid task verification.")
        _require(self.verification != "partial" or bool(self.required_checks), "Partial verdict has no required check.")
        _require(_unique(self.commits) and all(_hex(sha, 40, 64) for sha in self.commits), "Invalid commit identities.")
        _require(_unique(self.files) and all(map(_relative, self.files)), "Unsafe or repeated file evidence.")
        checks = [check.check_id for check in self.required_checks]
        _require(_unique(checks), "Repeated required check identity.")
        for run in self.runs:
            _require(run.task_id == self.task_id, "Run task does not match the verdict.")
            _require(set(run.check_ids) <= set(checks), "Run names an unknown required check.")


class HostVerification(_Input):
    """Require one current host verdict per task and reject malformed identities, paths and run facts."""

    schema_version: int
    feature_id: str
    head_sha: str
    index_sha: str
    tasks: list[_TaskVerdict]

    def model_post_init(self, context: object) -> None:
        """Validate envelope version, fingerprints and unique verdicts."""
        _require(self.schema_version == 1, "Unsupported host verification schema.")
        _require(_identifier(self.feature_id, "FEAT-"), "Invalid host feature identity.")
        _require(_hex(self.head_sha, 40, 64) and _hex(self.index_sha, 64), "Invalid host digest.")
        _require(_unique([task.task_id for task in self.tasks]), "Repeated task verdict.")


class _HistoryEvent(_Input):
    """A strict acceptance assignment or recheck event."""

    event: str
    round: int
    report_id: str
    index_sha: str
    evidence_sha: str
    obligation_key: str
    criterion: str
    original_task_id: str | None
    check_id: str | None
    task_ids: list[str]
    attempt_fingerprint: str | None
    outcome: str | None
    followup_report_id: str | None

    def model_post_init(self, context: object) -> None:
        """Validate event-specific fields and original obligation identity."""
        _require(self.event in ("assigned", "rechecked") and self.round > 0, "Invalid acceptance history event.")
        digests = (self.report_id, self.index_sha, self.evidence_sha, self.obligation_key)
        _require(all(_hex(value, 64) for value in digests), "Invalid history digest.")
        _require(_identifier(self.criterion, "AC"), "Invalid history criterion.")
        _require(
            _unique(self.task_ids) and all(_identifier(task, "TASK-") for task in self.task_ids),
            "Invalid history task identities.",
        )
        _require(self.original_task_id is not None or self.check_id is None, "History check has no original task.")
        _require(
            self.original_task_id is None or _identifier(self.original_task_id, "TASK-"),
            "Invalid original task identity.",
        )
        _require(self.check_id is None or _token(self.check_id), "Invalid original check identity.")
        if self.event == "assigned":
            _require(
                self.outcome is self.attempt_fingerprint is self.followup_report_id is None,
                "Assignment contains recheck facts.",
            )
        else:
            _require(
                self.outcome in ("failed", "passed")
                and self.attempt_fingerprint is not None
                and _token(self.attempt_fingerprint)
                and self.followup_report_id is not None
                and _hex(self.followup_report_id, 64),
                "Incomplete history recheck.",
            )


class _Diagnostic(_Input):
    """A bounded diagnostic with optional task and criterion identities."""

    code: str
    message: str
    task_id: str | None = None
    criterion: str | None = None


class _Row(_Input):
    """The decision for one criterion and the reasons visible to the host."""

    criterion: str
    state: str
    owners: list[str]
    reasons: list[str]


class _Action(_Input):
    """One proposed action keyed by its original obligation."""

    kind: str
    obligation_key: str
    criterion: str
    original_task_id: str | None
    check_id: str | None


class _TaskEvidence(_Input):
    """The provenance and independent blockers for an evaluated owner."""

    evidenced: bool
    revalidated: bool
    host_passes: set[str]
    failures: set[str | None]
    reasons: list[str]


class ConvergenceReport(BaseModel):
    """Freeze fingerprints, rows, action keys and disposition without raw commands or secrets."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    schema_version: int = 1
    report_id: str
    feature_id: str | None = None
    policy: str | None = None
    head_sha: str | None = None
    acceptance_contract_sha: str | None = None
    index_sha: str | None = None
    mapping_sha: str | None = None
    evidence_sha: str | None = None
    diagnostics: list[_Diagnostic]
    rows: list[_Row]
    actions: list[_Action]
    exit_code: int


def _digest(value: object) -> str:
    """Fingerprint a value using the acceptance contract's JSON encoding."""
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _json(raw: str) -> object:
    """Read JSON without duplicate keys or nonfinite numbers."""

    def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        """Build an object while rejecting duplicate keys at every depth."""
        result: dict[str, object] = {}
        for key, value in pairs:
            _require(key not in result, "Repeated JSON key.")
            result[key] = value
        return result

    def finite_number(raw_number: str) -> float:
        """Reject nonfinite constants and overflowing numeric literals."""
        value = float(raw_number)
        _require(-float("inf") < value < float("inf"), "Nonfinite JSON number.")
        return value

    return json.loads(raw, object_pairs_hook=unique_keys, parse_float=finite_number, parse_constant=finite_number)


def _report(
    exit_code: int,
    diagnostics: list[_Diagnostic],
    *,
    rows: list[_Row] | None = None,
    actions: list[_Action] | None = None,
    **facts: str | None,
) -> ConvergenceReport:
    """Build and fingerprint all report fields other than the report ID."""
    report = ConvergenceReport(
        report_id="", exit_code=exit_code, diagnostics=diagnostics, rows=rows or [], actions=actions or [], **facts
    )
    report_id = _digest({**report.model_dump(exclude={"report_id"}), "policy_version": 1})
    return report.model_copy(update={"report_id": report_id})


def _git(root: Path, *args: str) -> str:
    """Run a bounded read-only Git query without exposing process output on errors."""
    process = subprocess.run(
        ["git", "--no-optional-locks", "--no-replace-objects", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=30,
        check=True,
    )
    return process.stdout.decode("utf-8", errors="surrogateescape")


def _contained(root: Path, value: object) -> Path:
    """Resolve a declared path and reject traversal and symlink escapes."""
    _require(isinstance(value, str) and _relative(value), "Unsafe repository path.")
    path = (root / value).resolve()
    _require(path.is_relative_to(root), "Repository path escapes the worktree.")
    return path


def _find_index(root: Path, feature: str) -> tuple[Path, dict[str, object]]:
    """Find exactly one feature index by its complete feature ID."""
    directory = _contained(root, "sdd/tasks/index")
    matches: list[tuple[Path, dict[str, object]]] = []
    for path in sorted(directory.glob("*.json")):
        if path.name.startswith("_"):
            continue
        local = _contained(root, path.relative_to(root).as_posix())
        try:
            candidate = _json(local.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if isinstance(candidate, dict) and candidate.get("feature_id") == feature:
            matches.append((path, candidate))
    _require(len(matches) == 1, "Expected one readable index for the feature.")
    path, index = matches[0]
    _require(index.get("feature") == path.stem, "Index slug does not match its filename.")
    return path, index


def _changed_paths(root: Path, sha: str, head: str) -> set[str]:
    """List changes against the commit's first parent, including root commits."""
    _git(root, "merge-base", "--is-ancestor", sha, head)
    revision = _git(root, "rev-list", "--parents", "-n", "1", sha).split()
    _require(bool(revision) and revision[0] == sha, "Commit evidence does not name a commit.")
    args = (revision[1], sha) if len(revision) > 1 else ("--root", sha)
    return set(_git(root, "diff-tree", "--no-commit-id", "--no-renames", "-r", "--name-only", "-z", *args).split("\0"))


def _action(feature: str, criterion: str, task: str | None, check: str | None) -> _Action:
    """Derive a proposed action from the original criterion, task and check."""
    return _Action(
        kind="plan_owner" if task is None else "repair",
        obligation_key=_digest([feature, criterion, task, check]),
        criterion=criterion,
        original_task_id=task,
        check_id=check,
    )


def _suite_payloads(feature: str) -> tuple[dict[str, dict[str, object]], list[_Diagnostic]]:
    """Read the test kernel's records and retain only serializable evidence for the join."""
    warning = _Diagnostic(code="corrupt-record", message="A test record could not be read.")
    try:
        records, notes = load_records(feature)
    except (TypeError, ValueError, RecursionError):
        return {}, [warning]
    payloads: dict[str, dict[str, object]] = {}
    diagnostics = [warning for _ in notes]
    for task_id, record in records.items():
        payload = {**vars(record), "suites": [vars(suite) for suite in record.suites]}
        try:
            _digest(payload)
        except (ValueError, TypeError):
            diagnostics.append(_Diagnostic(code="corrupt-record", message="A test record contains invalid data."))
            continue
        payloads[task_id] = payload
    return payloads, diagnostics


def _plain_operands(argv: list[str]) -> list[str]:
    """Return the test files or node IDs of a ``pytest`` command that only names them, else nothing."""
    if argv[:1] != ["pytest"]:
        return []
    operands: list[str] = []
    for argument in argv[1:]:
        if argument in _DISPLAY_FLAGS or argument.startswith("--tb="):
            continue
        if argument.startswith("-") or not argument.split("::")[0].endswith(".py"):
            return []
        operands.append(argument)
    return operands


def _under(nodeid: str, operand: str) -> bool:
    """Whether a recorded test ID belongs to a declared file or node."""
    return nodeid == operand or nodeid.startswith((f"{operand}::", f"{operand}["))


def _ran_completely(root: Path, suite: dict[str, object], operands: list[str]) -> bool:
    """Whether a passing planner suite ran every declared operand with nothing selected away.

    The planner's argument vector never equals a declared command, so the suite must name the operand (or a
    parent of it), report passing tests for it, and the file must hold no test that the planner deselects.
    """
    argv = list(suite["argv"])
    if not operands or argv[:1] != ["pytest"] or any(argument.startswith(_SELECTIVE_FLAGS) for argument in argv):
        return False
    scopes = [argument for argument in argv[1:] if not argument.startswith("-")]
    for operand in operands:
        path = root / operand.split("::")[0]
        statuses = {status for nodeid, status in suite.get("nodes", ()) if _under(nodeid, operand)}
        if (
            not any(operand == scope or operand.startswith((f"{scope.rstrip('/')}/", f"{scope}::")) for scope in scopes)
            or "passed" not in statuses
            or statuses & {"failed", "error"}
            or not path.resolve().is_relative_to(root)
            or not path.is_file()
            or _DESELECTED_MARK.search(path.read_text(encoding="utf-8", errors="replace"))
        ):
            return False
    return True


def _record_result(
    record: dict[str, object] | None,
    feature: str,
    task_id: str,
    head: str,
    root: Path,
    declared: dict[str, list[str]],
    rechecked: bool,
) -> tuple[set[str], set[str | None]]:
    """Return attributable passes and known failures from an eligible task record.

    Args:
        declared: Each declared command digest with its plain ``pytest`` operands (empty when not plain).
        rechecked: Whether the host freshly passed every declared command at HEAD.
    """
    passed: set[str] = set()
    failed: set[str | None] = set()
    if (
        not record
        or record["feature_id"] != feature
        or record["task_id"] != task_id
        or record["head_sha"] != head
        or record["tier"] == "feature"
    ):
        return passed, failed
    for suite in record["suites"]:
        counts = [suite[key] for key in ("tests", "passed", "failed", "errors", "skipped")]
        argv = suite["argv"]
        if (
            not all(type(count) is int and count >= 0 for count in counts)
            or counts[0] != sum(counts[1:])
            or not all(isinstance(arg, str) for arg in argv)
            or type(suite["exit_code"]) is not int
        ):
            continue
        _, successes, failures, errors, _ = counts
        command = _digest(list(argv)) if argv else None
        status = suite["status"]
        baseline = suite["baseline"]
        baseline_nodes = {
            item[0] for item in baseline if len(item) == 2 and isinstance(item[0], str) and item[1] == "baseline_red"
        }
        baseline_only = (
            status == "failed"
            and failures + errors > 0
            and len(baseline_nodes) == len(baseline) == failures + errors
            and isinstance(suite["suite"], str)
            and ":" not in suite["suite"]
        )
        single = type(record["attempts"]) is int and record["attempts"] == 1
        unmapped = suite.get("unmapped", 0)
        if status in ("failed", "timed_out", "selection_error") or failures or errors:
            if baseline_only:
                continue
            broken = [
                nodeid
                for nodeid, result in suite.get("nodes", ())
                if result in ("failed", "error") and nodeid not in baseline_nodes
            ]
            # Every failure is a named test inside a declared file, and all of those commands passed again.
            covered = (
                status == "failed"
                and not unmapped
                and bool(broken)
                and len(broken) + len(baseline_nodes) == failures + errors
                and all(any(_under(nodeid, op) for ops in declared.values() for op in ops) for nodeid in broken)
            )
            if command in declared:
                failed.add(command)
            elif not (covered and rechecked):
                failed.add(None)
        elif single and status == "ok" and suite["exit_code"] == 0 and successes:
            if command in declared:
                passed.add(command)
            elif not unmapped and not baseline:
                passed.update(sha for sha, operands in declared.items() if _ran_completely(root, suite, operands))
    return passed, failed


def _evaluate_task(
    root: Path,
    head: str,
    feature: str,
    task: _TaskVerdict,
    task_md: str,
    tracked: set[str],
    record: dict[str, object] | None,
    commit_changes: dict[str, set[str]],
    revisions: set[str],
) -> _TaskEvidence:
    """Reconcile a task's Git, optional suite and required check evidence."""
    files = parse_declared_files(task_md)
    for path in set(files) | set(task.files):
        _contained(root, path)
    changed: set[str] = set()
    for commit in task.commits:
        if commit not in commit_changes:
            commit_changes[commit] = _changed_paths(root, commit, head)
        changed.update(commit_changes[commit])

    failed: set[str | None] = set()
    reasons: list[str] = []
    if task.verification != "verified":
        failed.add(None)
        reasons.append(f"{task.task_id} verification is {task.verification}.")
    if (
        set(task.files) != set(files)
        or not set(files) <= changed
        or any(create and path not in tracked for path, create in files.items())
    ):
        failed.add(None)
        reasons.append(f"{task.task_id} is missing declared implementation evidence.")

    declared = {_digest(argv): _plain_operands(argv) for argv in parse_validation_commands(task_md)}
    commands = set(declared)
    fresh: set[str] = set()
    fresh_checks: set[str] = set()
    current_failures: set[str] = set()
    for run in task.runs:
        _require(run.command_sha in commands, "Run does not match a declared validation command.")
        if run.head_sha not in revisions:
            _git(root, "merge-base", "--is-ancestor", run.head_sha, head)
            _require(_git(root, "cat-file", "-t", run.head_sha).strip() == "commit", "Run revision is not a commit.")
            revisions.add(run.head_sha)
        if run.outcome in ("failed", "timed_out"):
            current_failures.add(run.command_sha)
            current_failures.update(run.check_ids)
        if run.source == "host" and run.head_sha == head and run.outcome == "passed" and run.passed:
            fresh.add(run.command_sha)
            fresh_checks.update(run.check_ids)

    rechecked = bool(commands) and commands <= fresh
    recorded_passes, recorded_failures = _record_result(record, feature, task.task_id, head, root, declared, rechecked)
    record_failures = recorded_failures - fresh
    failed.update(current_failures | record_failures)
    if current_failures or record_failures:
        reasons.append(f"{task.task_id} has a known unsuccessful validation.")
    if None in record_failures:
        reasons.append(f"Rerun the {task.task_id} test selection to clear failures outside its declared commands.")
    for check in task.required_checks:
        needs_fresh = check.outcome == "pending" or check.check_id not in commands
        if check.outcome == "failed" or (needs_fresh and check.check_id not in fresh_checks):
            failed.add(check.check_id)
            reasons.append(f"{task.task_id} has an unresolved required check.")

    evidenced = bool(commands) and commands <= (fresh | recorded_passes)
    if evidenced:
        reasons.extend(f"{task.task_id} passed validation {command}." for command in sorted(commands))
    elif not failed:
        reasons.append(f"{task.task_id} lacks attributable passing evidence for every declared validation command.")
    return _TaskEvidence(
        evidenced=evidenced,
        revalidated=bool(commands) and commands <= fresh,
        host_passes=fresh | fresh_checks,
        failures=failed,
        reasons=reasons,
    )


def check_convergence(feature: str, worktree: Path, verification: HostVerification) -> ConvergenceReport:
    """Resolve local facts, reject stale input, join attributable outcomes and never mutate state."""
    # shortcut: task-level evidence, upgrade when an audited example needs per-test attribution
    facts: dict[str, str | None] = {}
    try:
        _require(_identifier(feature, "FEAT-") and feature == verification.feature_id, "Feature identity mismatch.")
        facts["feature_id"] = feature
        root = worktree.resolve(strict=True)
        _require(Path(_git(root, "rev-parse", "--show-toplevel").rstrip("\n")) == root, "Expected a Git worktree root.")
        branch = _git(root, "symbolic-ref", "--short", "HEAD").strip()
        head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
        facts["head_sha"] = head
        if verification.head_sha != head or _git(root, "status", "--porcelain", "--untracked-files=no"):
            return _report(
                3, [_Diagnostic(code="stale-worktree", message="HEAD changed or tracked files are dirty.")], **facts
            )
        index_path, index = _find_index(root, feature)
        _require(
            branch in (f"feat-{feature}-{index_path.stem}", f"feat-{feature[5:]}-{index_path.stem}"),
            "Checked-out branch does not match the feature index.",
        )
        facts["index_sha"] = _digest(index)
        if verification.index_sha != facts["index_sha"]:
            return _report(3, [_Diagnostic(code="stale-index", message="Feature index changed.")], **facts)

        tracked = set(_git(root, "ls-tree", "-r", "--name-only", "-z", head).split("\0"))
        spec = _contained(root, index.get("spec"))
        for path in (index_path, index_path.resolve(), spec):
            _require(path.relative_to(root).as_posix() in tracked, "Index or spec is absent from HEAD.")
        coverage = check_acceptance(index_path, root)
        facts.update(
            policy=coverage.policy, acceptance_contract_sha=coverage.digest, mapping_sha=_digest(coverage.owners)
        )
        diagnostics = [
            _Diagnostic(
                code=finding.code,
                message="Review the spec and task coverage mapping.",
                task_id=finding.tasks[0] if len(finding.tasks) == 1 else None,
            )
            for finding in coverage.findings
        ]
        if coverage.invalid:
            return _report(2, diagnostics, **facts)
        if coverage.stale and coverage.policy == "required":
            return _report(3, diagnostics, **facts)

        task_mds: dict[str, str] = {}
        entries = index.get("tasks")
        _require(isinstance(entries, list), "Index tasks must be a list.")
        for entry in entries:
            _require(isinstance(entry, dict) and _identifier(entry.get("id"), "TASK-"), "Invalid index task identity.")
            task_id = entry["id"]
            _require(
                task_id not in task_mds
                and entry.get("feature_id", feature) == feature
                and entry.get("feature", index_path.stem) == index_path.stem,
                "Inconsistent index task identity.",
            )
            path = _contained(root, entry.get("file"))
            _require(path.relative_to(root).as_posix() in tracked, "Task contract is absent from HEAD.")
            task_mds[task_id] = path.read_text(encoding="utf-8")
        _require(
            set(task_mds) == {task.task_id for task in verification.tasks}, "Host verdicts do not match index tasks."
        )

        history = index.get("acceptance_rounds", [])
        _require(isinstance(history, list), "Acceptance history must be a list.")
        inherited: dict[tuple[str, str], dict[str, _Action]] = {}
        open_failures: dict[str, _HistoryEvent] = {}
        for raw in history:
            event = _HistoryEvent.model_validate(raw)
            action = _action(feature, event.criterion, event.original_task_id, event.check_id)
            _require(
                event.obligation_key == action.obligation_key, "History obligation key does not match its identity."
            )
            _require(
                set(event.task_ids) <= task_mds.keys()
                and (event.original_task_id is None or event.original_task_id in task_mds),
                "History names a task outside the index.",
            )
            for task_id in event.task_ids:
                inherited.setdefault((event.criterion, task_id), {})[action.obligation_key] = action
            if event.outcome == "passed":
                open_failures.pop(action.obligation_key, None)
            elif event.outcome == "failed" or event.original_task_id is not None:
                open_failures[action.obligation_key] = event

        records, record_notes = _suite_payloads(feature)
        diagnostics.extend(record_notes)
        facts["evidence_sha"] = _digest(
            {"verification": verification.model_dump(), "records": records, "corrupt_records": len(record_notes)}
        )
        evaluated: dict[str, _TaskEvidence] = {}
        commit_changes: dict[str, set[str]] = {}
        revisions = {head}
        for task in verification.tasks:
            record = records.get(task.task_id) if task.task_id != RERUN_RECORD else None
            evaluated[task.task_id] = _evaluate_task(
                root, head, feature, task, task_mds[task.task_id], tracked, record, commit_changes, revisions
            )
        rows: list[_Row] = []
        actions: list[_Action] = []
        for criterion in coverage.criteria.criteria:
            owners = sorted(coverage.owners.get(criterion.id, []))
            reasons = ["".join(char if char.isprintable() else " " for char in criterion.text)]
            proposals: dict[str, _Action] = {}
            if not owners:
                action = _action(feature, criterion.id, None, None)
                proposals[action.obligation_key] = action
                reasons.append("No task owns this criterion.")
            for task_id in owners:
                task_evidence = evaluated[task_id]
                reasons.extend(task_evidence.reasons)
                for check in sorted(task_evidence.failures, key=lambda value: (value is not None, value or "")):
                    action = _action(feature, criterion.id, task_id, check)
                    proposals.update(inherited.get((criterion.id, task_id), {action.obligation_key: action}))
            for event in open_failures.values():
                if event.criterion != criterion.id:
                    continue
                original = event.original_task_id
                if original is None:
                    recovered = bool(event.task_ids) and all(
                        evaluated[task_id].evidenced and not evaluated[task_id].failures for task_id in event.task_ids
                    )
                else:
                    evidence = evaluated[original]
                    recovered = not evidence.failures and (
                        event.check_id in evidence.host_passes if event.check_id is not None else evidence.revalidated
                    )
                if not recovered:
                    proposals[event.obligation_key] = _action(feature, criterion.id, original, event.check_id)
                    reasons.append("An original obligation still needs fresh positive revalidation.")
            if not owners:
                state = "uncovered"
            elif proposals:
                state = "failed"
            elif any(not evaluated[owner].evidenced for owner in owners):
                state = "unevidenced"
            else:
                state = "evidenced"
            if coverage.policy == "required":
                for key, proposal in sorted(proposals.items()):
                    actions.append(proposal)
                    reasons.append(f"Proposed {proposal.kind} obligation {key}.")
            rows.append(_Row(criterion=criterion.id, state=state, owners=owners, reasons=reasons))

        if (
            branch != _git(root, "symbolic-ref", "--short", "HEAD").strip()
            or head != _git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
            or _git(root, "status", "--porcelain", "--untracked-files=no")
            or _find_index(root, feature)[1] != index
        ):
            return _report(
                3, [_Diagnostic(code="stale-worktree", message="Worktree changed during evaluation.")], **facts
            )
        return _report(int(bool(actions)), diagnostics, rows=rows, actions=actions, **facts)
    except _InvalidInput as error:
        return _report(2, [_Diagnostic(code="invalid-input", message=str(error))], **facts)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return _report(
            2, [_Diagnostic(code="invalid-input", message="Invalid host evidence or local feature facts.")], **facts
        )


def _apply(options: argparse.Namespace) -> int:
    """Validate the apply envelope, run the handler and emit its disposition, IDs and retry guidance."""
    # Imported here: the action module imports the verification models from this one.
    from parrot.sdd.scripts.acceptance_actions import RemediationRequest, apply_remediation

    try:
        request = RemediationRequest.model_validate(_json(sys.stdin.read()))
        _require(options.feature == request.verification.feature_id, "Feature identity mismatch.")
    except (ValueError, OSError, RuntimeError):
        result: dict[str, object] = {"disposition": "invalid", "exit_code": 2, "message": "Invalid apply input."}
    else:
        result = apply_remediation(options.worktree, options.base_checkout, request, options.report_id)
    if options.json:
        sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    else:
        sys.stdout.write(f"{result['disposition']}: {result['message']}\n")
        for key in ("task_ids", "issue_ids", "missing", "escalated", "journal"):
            if result.get(key):
                sys.stdout.write(f"{key}: {result[key]}\n")
    return int(result["exit_code"])


def main(argv: list[str] | None = None) -> int:
    """Validate the subcommand and stdin envelope. Only apply can mutate. Return §2 codes."""
    parser = argparse.ArgumentParser(description=__doc__)
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb in ("check", "apply"):
        command = verbs.add_parser(verb)
        command.add_argument("--feature", required=True)
        command.add_argument("--worktree", type=Path, required=True)
        command.add_argument("--json", action="store_true")
        if verb == "apply":
            command.add_argument("--base-checkout", type=Path, required=True)
            command.add_argument("--report-id", required=True)
    options = parser.parse_args(argv)
    if options.verb == "apply":
        return _apply(options)
    try:
        verification = HostVerification.model_validate(_json(sys.stdin.read()))
    except (ValueError, OSError, RuntimeError):
        report = _report(2, [_Diagnostic(code="invalid-input", message="Invalid host verification JSON.")])
    else:
        report = check_convergence(options.feature, options.worktree, verification)
    if options.json:
        sys.stdout.write(report.model_dump_json() + "\n")
    else:
        for diagnostic in report.diagnostics:
            sys.stdout.write(f"{diagnostic.code}: {diagnostic.message}\n")
        for row in report.rows:
            sys.stdout.write(f"{row.criterion} | {row.state} | {', '.join(row.owners) or '—'}\n")
            for reason in row.reasons:
                sys.stdout.write(f"  {reason}\n")
        sys.stdout.write(f"Report {report.report_id}\n")
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
