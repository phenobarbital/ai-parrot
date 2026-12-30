"""Arm, inspect and cancel the supervisor that suspends the host once every sdd-worker is quiet."""

from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from parrot.sdd.scripts.worktree_status import WorktreeReport

SESSION_NAME = "parrot-supervision"  # never "sdd-…": live_worker_sessions counts those as workers
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:854
WORKER_PREFIX = "sdd-"
WORKER_MARKERS = (
    "PARROT_SDD_SANDBOX_MODE",
    "PARROT_SDD_SANDBOX_BACKEND",
    "PARROT_SDD_SANDBOX_ROOTS",
    "PARROT_SDD_AGY_UNATTENDED",
)  # verified in §6
POLL_SECONDS = 30.0
BUSY_CPU_PERCENT = 5.0  # of one core, averaged between two polls
SUSPEND_COMMAND = ("systemctl", "suspend")
Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]

_PANE_FIELDS = 7
_PANE_FORMAT = "\t".join(
    (
        "#{session_id}",
        "#{session_name}",
        "#{session_path}",
        "#{pane_id}",
        "#{pane_dead}",
        "#{pane_pid}",
        "#{window_activity}",
    )
)
# -u: without a UTF-8 locale tmux replaces the tab separators (and non-ASCII paths) with "_".
_LIST_PANES = ("tmux", "-u", "-L", "default", "list-panes", "-a", "-F", _PANE_FORMAT)
_TREE_ATTEMPTS = 2

_REPORT_LINES = 20
_REPORT_MODE = 0o600
_UNAVAILABLE = "unavailable"
_TERMINAL_STATUSES = ("done", "done-with-issues")  # mirrors worktree_status._TERMINAL_STATUSES
_BRIEF_KEY = re.compile(r"^key:[ \t]*[\"']?([^\s\"']+)", re.MULTILINE)
_TMUX = ("tmux", "-u", "-L", "default")
_PANE_IDENTITY = "\t".join(("#{session_id}", "#{session_name}", "#{pane_id}", "#{pane_dead}", "#{pane_pid}"))
_RUN_ERRORS = (OSError, subprocess.SubprocessError, UnicodeError)

# Discovery results per repository, scoped to one write_report call.
_DISCOVERY_CACHE: ContextVar[dict[Path, "list[WorktreeReport] | None"] | None] = ContextVar(
    "supervision_discovery_cache", default=None
)

logger = logging.getLogger(__name__)


@dataclass
class _Group:
    """Mutable accumulation of one worker session's rows while a listing is parsed."""

    name: str
    path: str
    panes: dict[str, tuple[int, int]]  # live pane ID -> (PID, window activity)
    dead: list[str]  # dead pane IDs in listing order


@dataclass(frozen=True)
class WorkerSample:
    """One worker tmux session as seen in a single poll."""

    session_id: str
    name: str
    path: Path
    # Each live pane maps to (PID, process start ticks, window_activity epoch, tree CPU ticks).
    # An empty mapping denotes a session with only dead panes.
    panes: Mapping[str, tuple[int, int, int, int]]
    dead_pane_ids: tuple[str, ...]


@dataclass(frozen=True)
class _Proc:
    """Fields of one ``/proc/<pid>/stat`` record used for tree accounting (proc(5) numbering)."""

    ppid: int  # field 4
    start: int  # field 22, identifies a process together with its PID
    utime: int  # field 14
    stime: int  # field 15
    cutime: int  # field 16, CPU of waited children
    cstime: int  # field 17, CPU of waited children


def _is_decimal(text: str) -> bool:
    """Return True for a non-empty run of ASCII digits."""
    return text.isascii() and text.isdigit()


def _parse_stat(text: str) -> _Proc:
    """Parse one proc stat record, splitting after the final closing parenthesis of the command name.

    Raises:
        OSError: The record is truncated or a required field is not an integer.
    """
    close = text.rfind(")")
    if close < 0:
        raise OSError("unparseable proc stat record: no command name")
    fields = text[close + 1 :].split()
    if len(fields) < 20:  # field 3 is fields[0]; field 22 is fields[19]
        raise OSError("truncated proc stat record")
    try:
        ppid, utime, stime, cutime, cstime, start = (int(fields[i]) for i in (1, 11, 12, 13, 14, 19))
    except ValueError as exc:
        raise OSError("non-integer field in proc stat record") from exc
    return _Proc(ppid=ppid, start=start, utime=utime, stime=stime, cutime=cutime, cstime=cstime)


def _start_ticks(proc_root: Path, pid: int) -> int:
    """Return the start ticks (field 22) of ``pid``; OSError when it is unreadable."""
    return _parse_stat((proc_root / str(pid) / "stat").read_text()).start


def _scan(proc_root: Path) -> dict[int, _Proc]:
    """Read every process once. A process that exits during the scan is skipped; the caller's
    fingerprint comparison decides whether that exit changed the tree."""
    procs: dict[int, _Proc] = {}
    for entry in proc_root.iterdir():
        if not _is_decimal(entry.name):
            continue
        try:
            text = (entry / "stat").read_text()
        except (FileNotFoundError, ProcessLookupError):  # ENOENT or ESRCH: exited during the scan
            continue
        procs[int(entry.name)] = _parse_stat(text)
    return procs


def _members(procs: Mapping[int, _Proc], pid: int) -> dict[int, _Proc]:
    """Return the root and its descendants from one scan, checking parentage along the way.

    Raises:
        OSError: The root is missing, or a child started before its parent.
    """
    root = procs.get(pid)
    if root is None:
        raise OSError(f"process {pid} is not running")
    children: dict[int, list[int]] = {}
    for child, info in procs.items():
        children.setdefault(info.ppid, []).append(child)
    members: dict[int, _Proc] = {pid: root}
    pending = [pid]
    while pending:
        parent = pending.pop()
        for child in children.get(parent, ()):
            if child in members:
                continue
            info = procs[child]
            if info.start < members[parent].start:
                raise OSError(f"inconsistent ancestry: process {child} predates its parent {parent}")
            members[child] = info
            pending.append(child)
    return members


def _tree_snapshot(pid: int, proc_root: Path) -> tuple[frozenset[tuple[int, int, int, int, int]], int]:
    """Return (membership fingerprint, summed CPU ticks) from one scan.

    The fingerprint holds (PID, starttime, ppid, cutime, cstime) per member. utime and stime
    change on every tick, so they are summed but not compared. cutime and cstime change only
    when a child is reaped, so a reap during the scan changes the fingerprint.
    """
    members = _members(_scan(proc_root), pid)
    fingerprint = frozenset(
        (member, info.start, info.ppid, info.cutime, info.cstime) for member, info in members.items()
    )
    ticks = sum(info.utime + info.stime + info.cutime + info.cstime for info in members.values())
    return fingerprint, ticks


def tree_cpu_ticks(pid: int, *, proc_root: Path = Path("/proc")) -> int:
    """Sum utime, stime, cutime and cstime for each live tree member once.

    Include waited children to retain CPU between polls. Identify a process by PID and
    starttime. Retry a changing tree once. Raise OSError for unreadable required data,
    inconsistent ancestry or an unstable snapshot. Never substitute zero for missing data.

    Args:
        pid: The pane's root process.
        proc_root: The proc filesystem root (a temporary tree in tests).

    Returns:
        The total CPU ticks of the tree, including waited children.

    Raises:
        OSError: The tree is missing, inconsistent or still changing after one retry.
    """
    last_error: OSError | None = None
    for _ in range(_TREE_ATTEMPTS):
        try:
            first_key, ticks = _tree_snapshot(pid, proc_root)
            second_key, _ = _tree_snapshot(pid, proc_root)
        except OSError as exc:
            last_error = exc
            continue
        if first_key == second_key:
            return ticks
        last_error = OSError(f"process tree of {pid} changed during sampling")
    raise OSError(f"process tree of {pid} unavailable after {_TREE_ATTEMPTS} attempts: {last_error}") from last_error


def _validate_row(fields: Sequence[str]) -> tuple[str, str, str, str, str, str, str]:
    """Check one worker row. Every field must be well-formed; nothing is guessed.

    Raises:
        OSError: Any field is malformed or ambiguous.
    """
    session_id, name, path, pane_id, dead, pid_text, activity = fields
    if not (session_id.startswith("$") and _is_decimal(session_id[1:])):
        raise OSError(f"malformed session id in worker row: {session_id!r}")
    if not (pane_id.startswith("%") and _is_decimal(pane_id[1:])):
        raise OSError(f"malformed pane id in worker row: {pane_id!r}")
    if dead not in ("0", "1"):
        raise OSError(f"malformed dead flag in worker row: {dead!r}")
    if not path.startswith("/"):
        raise OSError(f"malformed session path in worker row: {path!r}")
    if not _is_decimal(activity):
        raise OSError(f"malformed window activity in worker row: {activity!r}")
    if dead == "0":
        if not _is_decimal(pid_text) or int(pid_text) <= 0:
            raise OSError(f"malformed pane PID in live worker row: {pid_text!r}")
    elif pid_text and not _is_decimal(pid_text):
        raise OSError(f"malformed pane PID in dead worker row: {pid_text!r}")
    return session_id, name, path, pane_id, dead, pid_text, activity


def sample_workers(run: Runner, *, proc_root: Path = Path("/proc")) -> list[WorkerSample]:
    """Group all sdd- panes on the default server by session ID, excluding SESSION_NAME.

    Return [] only on a complete successful listing with no workers. Raise OSError on
    tmux failure, timeout, malformed worker or unclassifiable row, or incomplete CPU data.

    Args:
        run: Executes one argv and returns its completed process.
        proc_root: The proc filesystem root (a temporary tree in tests).

    Returns:
        One sample per worker session, sorted by session ID.

    Raises:
        OSError: The listing or any required measurement is unavailable or ambiguous.
    """
    try:
        result = run(_LIST_PANES)
    except subprocess.TimeoutExpired as exc:
        raise OSError("tmux list-panes timed out") from exc
    if result.returncode != 0:
        raise OSError(f"tmux list-panes failed with exit code {result.returncode}")
    if not isinstance(result.stdout, str):
        raise OSError("tmux list-panes returned no text output")

    groups: dict[str, _Group] = {}
    seen_panes: set[str] = set()
    for line in result.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) != _PANE_FIELDS:
            raise OSError(f"unclassifiable tmux row with {len(fields)} fields: {line!r}")
        if fields[1] == SESSION_NAME or not fields[1].startswith(WORKER_PREFIX):
            continue
        session_id, name, path, pane_id, dead, pid_text, activity = _validate_row(fields)
        if pane_id in seen_panes:
            raise OSError(f"duplicate pane {pane_id} in tmux listing")
        seen_panes.add(pane_id)
        group = groups.setdefault(session_id, _Group(name=name, path=path, panes={}, dead=[]))
        if group.name != name or group.path != path:
            raise OSError(f"ambiguous worker session {session_id}: name or path differs between rows")
        if dead == "1":
            group.dead.append(pane_id)
        else:
            group.panes[pane_id] = (int(pid_text), int(activity))

    samples: list[WorkerSample] = []
    for session_id in sorted(groups, key=lambda item: int(item[1:])):
        group = groups[session_id]
        panes: dict[str, tuple[int, int, int, int]] = {}
        for pane_id, (pid, activity) in group.panes.items():
            start = _start_ticks(proc_root, pid)
            cpu = tree_cpu_ticks(pid, proc_root=proc_root)
            if _start_ticks(proc_root, pid) != start:
                raise OSError(f"pane {pane_id} process {pid} was replaced during sampling")
            panes[pane_id] = (pid, start, activity, cpu)
        samples.append(
            WorkerSample(
                session_id=session_id,
                name=group.name,
                path=Path(group.path),
                panes=panes,
                dead_pane_ids=tuple(group.dead),
            )
        )
    return samples


def _stronger(first: str | None, second: str | None) -> str | None:
    """Return the stronger of two signals: output outranks cpu, which outranks nothing."""
    if "output" in (first, second):
        return "output"
    if "cpu" in (first, second):
        return "cpu"
    return None


def observe(
    last_active: dict[str, float],
    previous: Mapping[str, WorkerSample],
    samples: Sequence[WorkerSample],
    *,
    now: float,
    elapsed: float,
) -> dict[str, str | None]:
    """Fold one poll into ``last_active`` and return each worker's signal (``output``, ``cpu`` or ``None``).

    Key both maps by session ID. Drop vanished sessions only from active tracking.
    A new live pane or changed (PID, starttime) starts at now. For stable live panes
    compare window activity and CPU deltas. A pane is busy when delta ticks reach
    elapsed * SC_CLK_TCK * BUSY_CPU_PERCENT / 100. Read SC_CLK_TCK via os.sysconf.
    Raise OSError on clock or counter regression or nonpositive elapsed. A dead pane
    cannot signal. Keep the last non-null signal separately for status and reports.

    Every check runs before any mutation, so a rejected poll leaves ``last_active`` unchanged.

    Args:
        last_active: Monotonic time each session's quiet window started, keyed by session ID.
        previous: The previous complete poll, keyed by session ID.
        samples: The current complete poll.
        now: Current monotonic time.
        elapsed: Monotonic seconds since the previous poll.

    Returns:
        The signal of this poll for each sampled session ID.

    Raises:
        OSError: Elapsed time is not positive, a clock or counter moved backwards, or the poll is ambiguous.
    """
    if not 0 < elapsed < float("inf"):
        raise OSError(f"invalid poll interval: {elapsed!r}")
    clk_tck = os.sysconf("SC_CLK_TCK")
    busy_ticks = elapsed * clk_tck * BUSY_CPU_PERCENT / 100.0

    session_ids = [sample.session_id for sample in samples]
    if len(set(session_ids)) != len(session_ids):
        raise OSError("duplicate session ID in poll")
    for session_id, started in last_active.items():
        if started > now:
            raise OSError(f"clock regression for session {session_id}")

    signals: dict[str, str | None] = {}
    updates: dict[str, float] = {}
    for sample in samples:
        if not sample.panes:
            signals[sample.session_id] = None  # dead-only: cannot signal and cannot block
            continue
        prior = previous.get(sample.session_id)
        prior_panes = prior.panes if prior is not None else {}
        restart = sample.session_id not in last_active
        signal: str | None = None
        for pane_id, (pid, start, activity, cpu) in sample.panes.items():
            before = prior_panes.get(pane_id)
            if before is None or before[0] != pid or before[1] != start:
                restart = True
                continue
            if activity < before[2] or cpu < before[3]:
                raise OSError(f"counter regression in pane {pane_id}")
            if activity > before[2]:
                pane_signal: str | None = "output"
            elif cpu - before[3] >= busy_ticks:
                pane_signal = "cpu"
            else:
                pane_signal = None
            signal = _stronger(signal, pane_signal)
        signals[sample.session_id] = signal
        if restart or signal is not None:
            updates[sample.session_id] = now

    current = set(session_ids)
    vanished = [session_id for session_id in last_active if session_id not in current]
    for session_id in vanished:
        del last_active[session_id]
    last_active.update(updates)
    return signals


def all_quiet(
    last_active: Mapping[str, float], samples: Sequence[WorkerSample], *, now: float, quiet_seconds: float
) -> bool:
    """Require a known full window for every live session in a complete poll.

    Only a successfully observed absence of live workers qualifies immediately.
    Never call on failed observations or before the initial live-worker check.

    Args:
        last_active: Monotonic time each session's quiet window started, keyed by session ID.
        samples: A complete poll.
        now: Current monotonic time.
        quiet_seconds: Required length of the quiet window.

    Returns:
        True when every live session has been quiet for ``quiet_seconds``; dead-only sessions and
        an empty poll do not block.
    """
    for sample in samples:
        if not sample.panes:
            continue
        started = last_active.get(sample.session_id)
        if started is None or now - started < quiet_seconds:
            return False
    return True


def _stdout(run: Runner, argv: Sequence[str]) -> str | None:
    """Return the stdout of a successful command, ``None`` when it fails in any way."""
    try:
        result = run(argv)
    except _RUN_ERRORS as exc:
        logger.warning("report command %s failed: %s", argv[0], exc)
        return None
    if result.returncode != 0 or not isinstance(result.stdout, str):
        return None
    return result.stdout


def _repository(worktree: Path, run: Runner) -> Path | None:
    """Return the primary checkout that owns ``worktree``, ``None`` when Git cannot tell."""
    argv = ("git", "-C", str(worktree), "rev-parse", "--path-format=absolute", "--git-common-dir")
    output = _stdout(run, argv)
    if output is None:
        return None
    common = Path(output.rstrip("\n"))
    if not common.is_absolute():
        return None
    return common.parent if common.name == ".git" else common


def _brief_indexes(worktree: Path, branch: str) -> list[tuple[str, Path]]:
    """Return (slug, index path) of every brief in ``worktree`` whose key and slug name ``branch``."""
    if not branch.startswith(("fix-", "hotfix-")):
        return []
    matches: list[tuple[str, Path]] = []
    for index_path in sorted((worktree / "sdd" / "briefs").glob("*.index.json")):
        slug = index_path.name.removesuffix(".index.json")
        if not branch.endswith(f"-{slug}"):
            continue
        try:
            text = index_path.with_name(f"{slug}.brief.md").read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        parts = text.split("---", 2)
        found = _BRIEF_KEY.search(parts[1]) if len(parts) == 3 and not parts[0] else None
        if found is None:
            continue
        names = {f"{prefix}-{found.group(1)}-{slug}".casefold() for prefix in ("fix", "hotfix")}
        if branch.casefold() in names:
            matches.append((slug, index_path))
    return matches


def _brief_statuses(slug: str, index_path: Path) -> list[str] | None:
    """Return the task statuses of one brief index, ``None`` when any part is unreadable or malformed."""
    try:
        header = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(header, dict) or header.get("type") != "brief" or header.get("feature") != slug:
        return None
    tasks = header.get("tasks")
    if not isinstance(tasks, list):
        return None
    statuses = [task.get("status") if isinstance(task, dict) else None for task in tasks]
    if not all(isinstance(status, str) for status in statuses):
        return None
    return statuses


def _task_statuses(report: "WorktreeReport", worktree: Path) -> list[str] | None:
    """Return the statuses that decide this worktree's verdict, ``None`` when they are unknown."""
    if report.flow_type != "feature":
        briefs = _brief_indexes(worktree, report.branch)
        if briefs:
            return _brief_statuses(*briefs[0]) if len(briefs) == 1 else None
    if report.flow_type not in ("feature", "hotfix") or not report.index_found:
        return None
    return [task.status for task in report.tasks]


def _pane_output(sample: WorkerSample, pane_id: str, run: Runner) -> list[str] | str:
    """Capture the last lines of one pane only while it still is the pane that was sampled."""
    identity = _stdout(run, (*_TMUX, "display-message", "-p", "-t", pane_id, _PANE_IDENTITY))
    fields = identity.rstrip("\n").split("\t") if identity is not None else []
    live = sample.panes.get(pane_id)
    expected = [sample.session_id, sample.name, pane_id, "1" if live is None else "0"]
    if len(fields) != 5 or fields[:4] != expected or (live is not None and fields[4] != str(live[0])):
        return _UNAVAILABLE
    output = _stdout(run, (*_TMUX, "capture-pane", "-p", "-t", pane_id, "-S", f"-{_REPORT_LINES}"))
    if output is None:
        return _UNAVAILABLE
    lines = output.rstrip().splitlines()
    return lines[-_REPORT_LINES:]


def worker_report(
    sample: WorkerSample, *, vanished: bool, quiet_seconds: float | None, run: Runner
) -> dict[str, object]:
    """Report one last-known worker, using its worktree and exact surviving pane IDs only.

    Match discover_worktree_reports by resolved worktree path. For a brief, match its own
    sdd/briefs/<slug>.index.json. Missing, unreadable, ambiguous or empty indexes are unknown.
    Every task done or done-with-issues means finished. Any open task means unfinished.
    Respect dirty_unknown. Mark unavailable output explicitly, including for vanished workers.

    Args:
        sample: The last observation of the worker.
        vanished: True when the session is gone. Its panes are then never captured.
        quiet_seconds: The quiet duration at the last observation, ``None`` when unknown.
        run: Executes one argv and returns its completed process.

    Returns:
        The report fields. Unknown counts are ``None``; unavailable output and health are explicit.
    """
    from parrot.sdd.scripts.worktree_status import discover_worktree_reports

    cache = _DISCOVERY_CACHE.get()
    if cache is None:
        cache = {}

    statuses: list[str] | None = None
    health = _UNAVAILABLE
    dirty_count: int | None = None
    repository = _repository(sample.path, run)
    if repository is not None:
        try:
            if repository not in cache:
                cache[repository] = None  # a failed discovery is not repeated within one report
                cache[repository] = discover_worktree_reports(repository)
            worktree = sample.path.resolve()
            matches = [item for item in cache[repository] or () if Path(item.worktree_path).resolve() == worktree]
            if len(matches) == 1:
                if not matches[0].health.dirty_unknown:
                    dirty_count = matches[0].health.dirty_count
                    health = "dirty" if dirty_count else "clean"
                statuses = _task_statuses(matches[0], worktree)
        except Exception:  # noqa: BLE001 - task and Git data are optional; the report must still be written
            logger.warning("worktree data unavailable for %s", sample.path, exc_info=True)

    done: int | None = None
    total: int | None = None
    verdict = "unknown"
    if statuses:
        done = sum(status in _TERMINAL_STATUSES for status in statuses)
        total = len(statuses)
        verdict = "finished" if done == total else "unfinished"

    last_lines: dict[str, list[str] | str] | str = _UNAVAILABLE
    pane_ids = [*sample.panes, *sample.dead_pane_ids]
    if not vanished and pane_ids:
        last_lines = {pane_id: _pane_output(sample, pane_id, run) for pane_id in pane_ids}

    return {
        "session_id": sample.session_id,
        "name": sample.name,
        "worktree": str(sample.path),
        "presence": "vanished" if vanished else ("live" if sample.panes else "dead"),
        "tasks_done": done,
        "tasks_total": total,
        "verdict": verdict,
        "health": health,
        "dirty_count": dirty_count,
        "quiet_seconds": quiet_seconds,
        "last_lines": last_lines,
    }


def _render_section(report: Mapping[str, object]) -> list[str]:
    """Render one worker report as Markdown. Pane text is indented so it cannot break the layout."""
    done, total, quiet = report["tasks_done"], report["tasks_total"], report["quiet_seconds"]
    health = report["health"]
    if health == "dirty":
        health = f"dirty ({report['dirty_count']} changed files)"
    lines = [
        f"## {report['name']} (session {report['session_id']})",
        "",
        f"- Worktree: {report['worktree']}",
        f"- Presence: {report['presence']}",
        f"- Tasks done/total: {_UNAVAILABLE if total is None else f'{done}/{total}'}",
        f"- Verdict: {report['verdict']}",
        f"- Tree health: {health}",
        f"- Quiet time: {_UNAVAILABLE if quiet is None else f'{quiet:.0f} s'}",
    ]
    output = report["last_lines"]
    if not isinstance(output, Mapping):
        return [*lines, f"- Last output: {output}", ""]
    for pane_id, captured in output.items():
        if isinstance(captured, str) or not captured:
            lines.append(f"- Last output of pane {pane_id}: {captured or '(empty)'}")
        else:
            lines.extend([f"- Last output of pane {pane_id}:", "", *(f"      {line}" for line in captured), ""])
    return [*lines, ""]


def write_report(
    history: Mapping[str, WorkerSample],
    current_ids: set[str],
    quiet_seconds: Mapping[str, float | None],
    *,
    wall_now: float,
    run: Runner,
    directory: Path,
) -> Path:
    """Write one section per observed session, including history IDs absent from current_ids.

    Use a private atomic file. Propagate write errors so the watcher cannot suspend.

    Args:
        history: Last observation of every session seen during the run, keyed by session ID.
        current_ids: Session IDs present in the latest complete poll.
        quiet_seconds: Quiet duration per session ID, frozen for vanished ones.
        wall_now: Current UTC wall time as an epoch, used for the file name.
        run: Executes one argv and returns its completed process.
        directory: Existing directory that receives the report.

    Returns:
        The path of the published report.

    Raises:
        OSError: The report could not be written and published.
    """
    stamp = datetime.fromtimestamp(wall_now, tz=timezone.utc)
    lines = ["# SDD supervision report", "", f"Generated: {stamp.isoformat()}", ""]
    token = _DISCOVERY_CACHE.set({})
    try:
        for session_id, sample in history.items():
            report = worker_report(
                sample,
                vanished=session_id not in current_ids,
                quiet_seconds=quiet_seconds.get(session_id),
                run=run,
            )
            lines.extend(_render_section(report))
    finally:
        _DISCOVERY_CACHE.reset(token)

    target = directory / f"report-{stamp.strftime('%Y%m%dT%H%M%S%fZ')}.md"
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", errors="backslashreplace") as handle:
            os.fchmod(handle.fileno(), _REPORT_MODE)
            handle.write("\n".join(lines))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)  # already renamed on success
    return target
