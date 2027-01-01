"""Apply a fresh acceptance plan under a feature-scoped lock."""

import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from parrot.flows.dev_loop.protected_paths import STANDING_PREFIX, is_protected_agent_config
from parrot.flows.dev_loop.test_scope.contract import parse_validation_commands
from parrot.sdd.scripts.check_task_graph import check_graph, parse_declared_files
from parrot.sdd.scripts.converge import (
    ConvergenceReport,
    HostVerification,
    _Action,
    _digest,
    _find_index,
    _hex,
    _json,
    _relative,
    check_convergence,
)

_CLOSED = ("done", "done-with-issues")
_MAX_BATCHES = 2
_PATH_TOKEN = re.compile(r"[\w./-]+")


class TaskPacket(BaseModel):
    """Host-authored content for one new task. IDs, ownership and paths are derived by the writer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    obligation_key: str
    title: str
    task_markdown: str
    depends_on: list[str]


class RemediationRequest(BaseModel):
    """Bind the host verification and proposed task packets to the expected report and feature."""

    model_config = ConfigDict(extra="forbid", strict=True)

    verification: HostVerification
    packets: list[TaskPacket]


class _Stop(Exception):
    """End the apply with a disposition. Messages never carry packet or process text."""

    def __init__(self, disposition: str, exit_code: int, message: str, **facts: object) -> None:
        """Save the result fields."""
        super().__init__(message)
        self.result = {"disposition": disposition, "exit_code": exit_code, "message": message, **facts}


def _invalid(message: str, **facts: object) -> _Stop:
    """Build an invalid-input or operational-failure stop."""
    return _Stop("invalid", 2, message, **facts)


def _git(root: Path, *args: str) -> str:
    """Run one bounded Git command with an argument vector."""
    process = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=60,
        check=True,
    )
    return process.stdout.decode("utf-8", errors="surrogateescape").rstrip("\n")


def _common_dir(root: Path) -> Path:
    """Return the Git directory shared by all worktrees of a checkout."""
    if Path(_git(root, "rev-parse", "--show-toplevel")) != root:
        raise _invalid("Both checkouts must be Git worktree roots.")
    return Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()


@contextmanager
def _feature_lock(state_dir: Path, feature: str) -> Iterator[None]:
    """Hold the per-feature apply lock in the common Git directory without waiting."""
    state_dir.mkdir(exist_ok=True)
    with (state_dir / f"{feature}.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise _invalid("Another apply holds this feature. Run the check again after it finishes.") from None
        yield


def _save_journal(path: Path, journal: dict[str, object]) -> None:
    """Persist the intended effects atomically before performing them."""
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(journal))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _slug(title: str) -> str:
    """Derive a bounded file name component from a task title."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48].strip("-") or "remediation"


def _safe_target(root: Path, relative: str) -> Path:
    """Return a write target only when no component is a symlink."""
    target = root / relative
    if target.resolve() != target:
        raise _invalid("A publication path crosses a symlink.")
    return target


def _publish(root: Path, files: dict[str, str], slug: str) -> None:
    """Write and commit exactly the planned files as one feature-branch change."""
    for relative, content in files.items():
        target = _safe_target(root, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(root, "add", "--", *files)
    _git(root, "commit", "-m", f"sdd: record acceptance remediation for {slug}", "--only", "--", *files)


def _recover(root: Path, journal_path: Path, report_id: str) -> tuple[dict[str, object] | None, list[str]]:
    """Reconcile an earlier interrupted apply against committed keys before any new effect.

    Returns the journal whose reserved IDs are still unused (or ``None``), and no IDs. When the
    interrupted publication is completed here, raises the paused stop with the assigned IDs.
    """
    if not journal_path.is_file():
        return None, []
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    if journal["state"] == "filing":
        return journal, []
    facts = {"journal": str(journal_path), "report_id": journal["report_id"]}
    if journal["state"] == "reserving":
        raise _invalid(
            "An ID reservation has an uncertain outcome. Reconcile the ID ledger, then remove the journal.", **facts
        )
    ids = journal["ids"]
    facts["task_ids"] = ids
    committed = _json(_git(root, "show", f"HEAD:{journal['index_path']}"))
    keys = {(task.get("id"), task.get("obligation_key")) for task in committed.get("tasks", [])}
    planned = journal.get("files", {}).get(journal["index_path"])
    if (ids and set(zip(ids, journal["keys"], strict=True)) <= keys) or (planned and committed == _json(planned)):
        journal_path.unlink()
        return None, ids
    if journal["report_id"] != report_id or journal["head_sha"] != _git(root, "rev-parse", "HEAD"):
        raise _Stop("stale", 3, "Inputs changed after IDs were reserved. Reconcile with the journal.", **facts)
    files = journal.get("files")
    if files is None:
        return journal, []
    # The journal lives in the Git directory, which a sandboxed worker can write, and apply runs on the host.
    if not all(_relative(path) and path.startswith(("sdd/tasks/active/", "sdd/tasks/index/")) for path in files):
        raise _invalid("The journal names a path outside the task state. Nothing was written.", **facts)
    dirty = _git(root, "status", "--porcelain", "-z", "--untracked-files=no", "--no-renames").split("\0")
    if {entry[3:] for entry in dirty if entry} - files.keys():
        raise _invalid("Unrelated tracked changes block recovery.", **facts)
    for relative, content in files.items():
        target = _safe_target(root, relative)
        current = target.read_text(encoding="utf-8") if target.is_file() else None
        allowed = (content, journal["old_index"]) if relative == journal["index_path"] else (content, None)
        if current not in allowed:
            raise _invalid("A planned file has other content. It was left untouched.", **facts)
    _publish(root, files, journal["slug"])
    journal_path.unlink()
    raise _Stop("paused", 1, "Recovered the interrupted publication. Implement the tasks, then run check.", **facts)


def _fingerprint(verification: HostVerification, statuses: dict[str, str], task_ids: list[str]) -> str:
    """Identify an implementation attempt independently of the evaluated HEAD."""
    verdicts = {task.task_id: task for task in verification.tasks}
    return _digest(
        [
            [
                task_id,
                statuses.get(task_id),
                verdicts[task_id].verification,
                sorted(verdicts[task_id].commits),
                sorted(_digest(run.model_dump(exclude={"head_sha", "task_id"})) for run in verdicts[task_id].runs),
            ]
            for task_id in sorted(task_ids)
        ]
    )


def _event(
    report: ConvergenceReport,
    identity: dict[str, object],
    event: str,
    number: int,
    task_ids: list[str],
    **facts: object,
) -> dict[str, object]:
    """Build one history event with exactly the specified keys."""
    return {
        "event": event,
        "round": number,
        "report_id": report.report_id,
        "index_sha": report.index_sha,
        "evidence_sha": report.evidence_sha,
        **identity,
        "task_ids": task_ids,
        "attempt_fingerprint": None,
        "outcome": None,
        "followup_report_id": None,
        **facts,
    }


def _identity(action: _Action) -> dict[str, object]:
    """Return the history fields that identify an obligation."""
    return {
        "obligation_key": action.obligation_key,
        "criterion": action.criterion,
        "original_task_id": action.original_task_id,
        "check_id": action.check_id,
    }


def _plan(
    index: dict[str, object], report: ConvergenceReport, verification: HostVerification
) -> tuple[list[dict[str, object]], list[_Action], list[str], list[str]]:
    """Decide the history events, obligations needing a new task, open IDs and escalated keys."""
    statuses = {entry["id"]: entry.get("status") for entry in index["tasks"]}
    history: dict[str, list[dict[str, object]]] = {}
    for raw in index.get("acceptance_rounds", []):
        history.setdefault(raw["obligation_key"], []).append(raw)
    actions = {action.obligation_key: action for action in report.actions}
    rows = {row.criterion: row for row in report.rows}
    events: list[dict[str, object]] = []
    needed: list[_Action] = []
    waiting: list[str] = []
    escalated: list[str] = []

    def recheck(key: str, outcome: str, batch: dict[str, object]) -> None:
        """Record the result of the latest assigned batch."""
        identity = {name: batch[name] for name in ("obligation_key", "criterion", "original_task_id", "check_id")}
        events.append(
            _event(
                report,
                identity,
                "rechecked",
                batch["round"],
                batch["task_ids"],
                report_id=batch["report_id"],
                attempt_fingerprint=_fingerprint(verification, statuses, batch["task_ids"]),
                outcome=outcome,
                followup_report_id=report.report_id,
            )
        )

    for key, past in history.items():
        row = rows.get(past[-1]["criterion"])
        if key in actions or past[-1]["outcome"] == "passed" or row is None:
            continue
        # A missing owner has no original check, so require positive evidence on the whole row.
        if past[-1]["original_task_id"] is not None or row.state == "evidenced":
            recheck(key, "passed", past[-1])

    for key, action in sorted(actions.items()):
        past = history.get(key, [])
        batches = [event for event in past if event["event"] == "assigned"]
        failures = sum(event["outcome"] == "failed" for event in past)
        if past and past[-1]["event"] == "assigned":
            if not all(statuses.get(task_id) in _CLOSED for task_id in past[-1]["task_ids"]):
                waiting.extend(past[-1]["task_ids"])
                continue
            recheck(key, "failed", past[-1])
            failures += 1
        if failures >= _MAX_BATCHES or len(batches) >= _MAX_BATCHES:
            escalated.append(key)
            continue
        existing = sorted(
            entry["id"]
            for entry in index["tasks"]
            if entry.get("obligation_key") == key and entry.get("status") not in _CLOSED
        )
        original = action.original_task_id
        if not existing and original is not None and statuses.get(original) not in _CLOSED:
            existing = [original]
        if existing:
            events.append(_event(report, _identity(action), "assigned", len(batches) + 1, existing))
            waiting.extend(existing)
        else:
            needed.append(action)
    return events, needed, sorted(set(waiting)), escalated


def _check_packet(
    root: Path, index: dict[str, object], packet: TaskPacket, action: _Action, spec_tokens: set[str]
) -> None:
    """Accept only a complete blueprint whose paths and commands come from approved sources."""
    text = packet.task_markdown
    if not packet.title.strip() or not packet.title.isprintable() or len(packet.title) > 200 or len(text) > 100_000:
        raise _invalid("A task packet has an unusable title or size.")
    for heading in ("Files to Create / Modify", "Implementation Blueprint", "Acceptance Criteria"):
        section = re.findall(rf"^## {re.escape(heading)}[ \t]*$\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        if len(section) != 1 or not section[0].strip():
            raise _Stop("paused", 1, f"A task packet lacks the {heading} input.")
    files = parse_declared_files(text)
    commands = parse_validation_commands(text)
    if not text.startswith("# ") or len(re.findall(r"^Covers:.*$", text, re.M)) != 1 or not files or not commands:
        raise _Stop("paused", 1, "A task packet needs a title line, one Covers line, files and validation commands.")

    original: dict[str, object] = next(
        (entry for entry in index["tasks"] if entry["id"] == action.original_task_id), {}
    )
    original_md = (root / original["file"]).read_text(encoding="utf-8") if original else ""
    approved_files = spec_tokens | set(parse_declared_files(original_md))
    for path in files:
        if not _relative(path) or not (root / path).resolve().is_relative_to(root):
            raise _invalid("A task packet declares an unsafe path.")
        resolved = (root / path).resolve().relative_to(root).as_posix()
        for candidate in (path, resolved):
            if (
                is_protected_agent_config(candidate)
                or candidate.startswith((".git/", "sdd/tasks/", "sdd/ledger/", STANDING_PREFIX))
                or candidate == STANDING_PREFIX.rstrip("/")
            ):
                raise _invalid("A task packet declares a protected path.")
        if path not in approved_files:
            raise _Stop("paused", 1, "A declared path is absent from the spec and the original task.")

    contract = index.get("test_contract") or {}
    operands = {
        target.split("::")[0] for runner in contract.get("runners", []) for target in runner.get("targets", [])
    } | {token.split("::")[0] for token in spec_tokens if token.endswith(".py")}
    approved_commands = parse_validation_commands(original_md)
    for argv in commands:
        targets = [arg for arg in argv[1:] if arg not in ("-q", "-v", "-x")]
        scoped = argv[0] == "pytest" and targets and all(target.split("::")[0] in operands for target in targets)
        if argv not in approved_commands and not scoped:
            raise _Stop("paused", 1, "A validation command is not supported by the spec or the original task.")

    indexed = {entry["id"]: entry for entry in index["tasks"]}
    if len(packet.depends_on) != len(set(packet.depends_on)) or not set(packet.depends_on) <= indexed.keys():
        raise _invalid("A task packet names invalid dependencies.")
    for task_id in packet.depends_on:
        entry = indexed[task_id]
        if entry.get("status") not in _CLOSED and action.criterion in entry.get("acceptance_criteria", []):
            raise _invalid("A repair cannot depend on unfinished work it is meant to unblock.")


def _ordering(root: Path, tasks: list[dict[str, object]], packets: dict[str, TaskPacket], action: _Action) -> list[str]:
    """Add the edges the graph needs between tasks declaring the same file.

    The host cannot name IDs that are not reserved yet, so later tasks depend on earlier ones. An unfinished
    original owner is never added, because the new task is meant to unblock it.
    """
    packet = packets[action.obligation_key]
    files = set(parse_declared_files(packet.task_markdown))
    depends_on = list(packet.depends_on)
    for entry in tasks:
        sibling = packets.get(entry.get("obligation_key", ""))
        unfinished_owner = (
            sibling is None
            and entry.get("status") not in _CLOSED
            and action.criterion in entry.get("acceptance_criteria", [])
        )
        if entry["id"] in depends_on or unfinished_owner:
            continue
        path = root / entry["file"]
        text = sibling.task_markdown if sibling else path.read_text(encoding="utf-8") if path.is_file() else ""
        if files & set(parse_declared_files(text)):
            depends_on.append(entry["id"])
    return depends_on


def _candidate(
    root: Path,
    index: dict[str, object],
    report: ConvergenceReport,
    events: list[dict[str, object]],
    needed: list[_Action],
    packets: dict[str, TaskPacket],
    ids: list[str],
) -> tuple[dict[str, object], dict[str, str]]:
    """Render the new index and complete task files for the given IDs."""
    updated = json.loads(json.dumps(index))
    events = list(events)
    files: dict[str, str] = {}
    history = index.get("acceptance_rounds", [])
    for action, task_id in zip(needed, ids, strict=True):
        packet = packets[action.obligation_key]
        slug = _slug(packet.title)
        path = f"sdd/tasks/active/{task_id}-{slug}.md"
        body = packet.task_markdown.split("\n", 1)[1]
        body = re.sub(r"^Covers:.*$", f"Covers: {action.criterion}", body, flags=re.M)
        files[path] = f"# {task_id}: {packet.title}\n{body}"
        depends_on = _ordering(root, updated["tasks"], packets, action)
        updated["tasks"].append(
            {
                "id": task_id,
                "slug": slug,
                "title": packet.title,
                "feature_id": report.feature_id,
                "feature": index["feature"],
                "spec": index["spec"],
                "status": "pending",
                "priority": "high",
                "effort": "M",
                "depends_on": depends_on,
                "parallel": False,
                "parallelism_notes": "Acceptance remediation runs alone.",
                "acceptance_criteria": [action.criterion],
                "assigned_to": None,
                "file": path,
                "discovered_from": f"converge:{report.report_id}",
                "obligation_key": action.obligation_key,
            }
        )
        batches = sum(e["event"] == "assigned" and e["obligation_key"] == action.obligation_key for e in history)
        events.append(_event(report, _identity(action), "assigned", batches + 1, [task_id]))
    if events:
        updated["acceptance_rounds"] = [*history, *events]
    return updated, files


def _validate_graph(root: Path, index_path: str, updated: dict[str, object], files: dict[str, str]) -> None:
    """Check the whole candidate graph in a throwaway clone of HEAD."""
    with tempfile.TemporaryDirectory() as directory:
        clone = Path(directory).resolve() / "candidate"
        _git(root, "clone", "--quiet", "--shared", "--no-tags", str(root), str(clone))
        for relative, content in {**files, index_path: json.dumps(updated)}.items():
            target = _safe_target(clone, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        errors = check_graph(clone / index_path, clone).errors
    if errors:
        codes = ", ".join(sorted({finding.code for finding in errors}))
        raise _invalid(f"The candidate task graph is invalid: {codes}.")


def _base_branch(worktree: Path, base_checkout: Path, index: dict[str, object]) -> str:
    """Require a clean checkout of the configured base that is not the feature worktree."""
    branch = index.get("base_branch")
    if not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", branch):
        raise _invalid("The index names no usable base branch.")
    if (
        base_checkout == worktree
        or _git(base_checkout, "symbolic-ref", "--short", "HEAD") != branch
        or _git(base_checkout, "status", "--porcelain", "--untracked-files=no")
    ):
        raise _invalid("Reserve IDs from a clean checkout of the configured base branch.")
    return branch


def _reserve(base_checkout: Path, branch: str, count: int, slug: str) -> list[str] | None:
    """Reserve exactly the missing IDs. ``None`` means the outcome is uncertain."""
    env = dict(os.environ)
    if env.get("PYTHONPATH"):  # The child runs elsewhere, so relative entries must not move.
        env["PYTHONPATH"] = os.pathsep.join(str(Path(p).resolve()) for p in env["PYTHONPATH"].split(os.pathsep))
    argv = [sys.executable, "-P", "-m", "parrot.sdd.scripts.reserve_ids", "--kind", "task", "--count", str(count)]
    argv += ["--base-branch", branch, "--label", slug]
    try:
        process = subprocess.run(argv, cwd=base_checkout, env=env, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return None
    ids = [line for line in process.stdout.splitlines() if re.fullmatch(r"TASK-[1-9]\d*", line)]
    return ids if process.returncode == 0 and len(set(ids)) == count == len(ids) else None


def _ledger(root: Path, *args: str) -> str | None:
    """Run one bounded ledger request. ``None`` means it failed or its outcome is unknown."""
    try:
        process = subprocess.run(
            ["wikitoolkit", "ledger", *args], cwd=root, capture_output=True, text=True, timeout=120
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return process.stdout if process.returncode == 0 else None


def _open_gaps(root: Path) -> list[dict[str, object]]:
    """List open and claimed feature gaps, stopping when the lookup is not trustworthy."""
    output = _ledger(root, "list", "--kind", "feature_gap", "--json")
    try:
        issues = json.loads(output[output.index("{") :])["issues"]
        return [{"issue_id": str(issue["issue_id"]), "title": str(issue["title"])} for issue in issues]
    except (AttributeError, ValueError, KeyError, TypeError):
        raise _invalid("The ledger lookup failed. Nothing was filed.") from None


def _route_completed(
    root: Path, index: dict[str, object], report: ConvergenceReport, journal_path: Path
) -> dict[str, object]:
    """File or reuse one ledger issue per obligation of a stamped feature, leaving its files untouched."""
    journal = json.loads(journal_path.read_text(encoding="utf-8")) if journal_path.is_file() else None
    issues = _open_gaps(root)
    filed: list[str] = []
    reused: list[str] = []
    owners = {row.criterion: row.owners for row in report.rows}
    for action in report.actions:
        marker = f"[converge:{action.obligation_key}]"
        found = next((issue["issue_id"] for issue in issues if marker in issue["title"]), None)
        if found:
            reused.append(found)
            if journal and journal["key"] == action.obligation_key:
                journal_path.unlink()
                journal = None
            continue
        if journal:
            raise _invalid(
                "An earlier issue filing has an uncertain outcome. Reconcile the ledger, then remove the journal.",
                journal=str(journal_path),
                issue_ids=filed + reused,
            )
        about: list[str] = []
        for entry in index["tasks"]:
            if entry["id"] in owners.get(action.criterion, []):
                declared = parse_declared_files((root / entry["file"]).read_text(encoding="utf-8"))
                about.extend(f"sym:{path}" for path in declared)
        body = (
            f"Obligation {action.obligation_key} of criterion {action.criterion} is unmet in completed feature "
            f"{report.feature_id}. Convergence report {report.report_id}. Original task "
            f"{action.original_task_id or 'none'}. Affected: {', '.join(sorted(set(about))) or 'see the spec'}."
        )
        argv = ["open", "--kind", "feature_gap", "--severity", "major"]
        argv += ["--discovered-from", f"spec:{report.feature_id}"]
        for item in sorted(set(about)):
            argv += ["--about", item]
        argv += ["--title", f"Acceptance gap {action.criterion} in {report.feature_id} {marker}", "--body", body]
        _save_journal(journal_path, {"state": "filing", "key": action.obligation_key})
        output = _ledger(root, *argv)
        match = re.search(r"^Opened (\S+)$", output or "", re.M)
        if not match:
            if output and "NOT filed" in output:
                journal_path.unlink()
            raise _invalid("The ledger write did not confirm an issue.", issue_ids=filed + reused)
        journal_path.unlink()
        filed.append(match[1])
    return {
        "disposition": "routed",
        "exit_code": 1,
        "message": "The completed feature was not changed. Hand the issues to /sdd-fix.",
        "issue_ids": filed + reused,
        "filed": filed,
    }


def _apply_locked(
    root: Path, base: Path, request: RemediationRequest, report_id: str, journal_path: Path
) -> dict[str, object]:
    """Recompute the decision under the lock and publish only its current obligations."""
    feature = request.verification.feature_id
    journal, recovered = _recover(root, journal_path, report_id)
    report = check_convergence(feature, root, request.verification)
    if report.exit_code > 1:
        disposition = "stale" if report.exit_code == 3 else "invalid"
        codes = [diagnostic.code for diagnostic in report.diagnostics]
        raise _Stop(disposition, report.exit_code, "The check no longer passes input validation.", diagnostics=codes)
    if report.report_id != report_id:
        raise _Stop("stale", 3, "The report changed. Run the check again.", task_ids=recovered)
    if report.policy != "required":
        raise _invalid("Legacy features have advisory findings only.")

    index_file, index = _find_index(root, feature)
    index_path = index_file.relative_to(root).as_posix()
    if index.get("completed_at"):
        if not report.actions:
            raise _invalid("No blocked plan to apply.")
        return _route_completed(root, index, report, journal_path)

    events, needed, waiting, escalated = _plan(index, report, request.verification)
    if not report.actions and not events:
        raise _invalid("No blocked plan to apply.")
    packets = {packet.obligation_key: packet for packet in request.packets}
    actionable = {action.obligation_key for action in report.actions}
    if len(packets) != len(request.packets) or not packets.keys() <= actionable:
        raise _invalid("Task packets are repeated or name no current obligation.")
    missing = [action.obligation_key for action in needed if action.obligation_key not in packets]
    if missing:
        raise _Stop("paused", 1, "Missing task packets. Nothing was reserved.", missing=missing, task_ids=waiting)

    spec_tokens = {
        token.rstrip(".") for token in _PATH_TOKEN.findall((root / index["spec"]).read_text(encoding="utf-8"))
    }
    for action in needed:
        _check_packet(root, index, packets[action.obligation_key], action, spec_tokens)

    ids: list[str] = []
    if needed:
        keys = [action.obligation_key for action in needed]
        branch = _base_branch(root, base, index)
        temporary = [f"TASK-{999_000_001 + position}" for position in range(len(needed))]
        _validate_graph(root, index_path, *_candidate(root, index, report, events, needed, packets, temporary))
        if journal:
            if journal["keys"] != keys:
                raise _invalid("Reserved IDs belong to other obligations.", journal=str(journal_path))
            ids = journal["ids"]
        else:
            journal = {
                "state": "reserving",
                "report_id": report_id,
                "head_sha": report.head_sha,
                "index_path": index_path,
                "slug": index["feature"],
                "keys": keys,
            }
            _save_journal(journal_path, journal)
            ids = _reserve(base, branch, len(needed), index["feature"])
            if ids is None:
                raise _invalid(
                    "ID reservation failed or is uncertain. Reconcile the ID ledger, then remove the journal.",
                    journal=str(journal_path),
                )
            journal.update(state="reserved", ids=ids)
            _save_journal(journal_path, journal)

    updated, files = _candidate(root, index, report, events, needed, packets, ids)
    if updated != index:
        if needed:
            if {entry["id"] for entry in index["tasks"]} & set(ids) or any((root / path).exists() for path in files):
                raise _invalid("A reserved ID or task path already exists.", task_ids=ids)
            _validate_graph(root, index_path, updated, files)
        if check_convergence(feature, root, request.verification).report_id != report_id:
            raise _Stop("stale", 3, "Inputs changed during apply. Reserved IDs stay in the journal.", task_ids=ids)
        old_index = index_file.read_text(encoding="utf-8")
        files[index_path] = json.dumps(updated, indent=2, ensure_ascii=False) + "\n"
        journal = journal or {
            "state": "reserved",
            "report_id": report_id,
            "head_sha": report.head_sha,
            "index_path": index_path,
            "slug": index["feature"],
            "keys": [],
            "ids": [],
        }
        journal.update(files=files, old_index=old_index)
        _save_journal(journal_path, journal)
        _publish(root, files, index["feature"])
        journal_path.unlink()

    assigned = sorted(set(ids) | set(waiting))
    return {
        "disposition": "escalated" if escalated else "paused",
        "exit_code": 1,
        "message": (
            "Two remediation rounds failed. No further tasks will be created."
            if escalated
            else f"Implement the tasks with /sdd-start in {root.name}, then run converge check again."
        ),
        "task_ids": assigned,
        "created": ids,
        "reused": waiting,
        "escalated": escalated,
    }


def apply_remediation(
    worktree: Path, base_checkout: Path, request: RemediationRequest, report_id: str
) -> dict[str, object]:
    """Lock, recheck, validate and publish only current obligations. Preserve recoverable failures and return IDs."""
    feature = request.verification.feature_id
    try:
        if not _hex(report_id, 64):
            raise _invalid("The report ID must be a full digest.")
        root = worktree.resolve(strict=True)
        base = base_checkout.resolve(strict=True)
        common = _common_dir(root)
        if _common_dir(base) != common:
            raise _invalid("Both checkouts must belong to one Git repository.")
        state_dir = common / "parrot-acceptance"
        with _feature_lock(state_dir, feature):
            result = _apply_locked(root, base, request, report_id, state_dir / f"{feature}.json")
    except _Stop as stop:
        result = stop.result
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
        result = {
            "disposition": "failed",
            "exit_code": 2,
            "message": "Apply failed. Staged files and any journal were kept for recovery.",
        }
    return {"report_id": report_id, **result}
