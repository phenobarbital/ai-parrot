"""Arm, inspect and cancel the supervisor that suspends the host once every sdd-worker is quiet."""

import argparse
from collections.abc import Callable, Iterator, Mapping, Sequence
import contextlib
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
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

_PANE_FIELDS = 8
_PANE_FORMAT = "\t".join(
    (
        "#{session_id}",
        "#{session_name}",
        "#{session_path}",
        "#{pane_id}",
        "#{pane_dead}",
        "#{pane_pid}",
        "#{window_activity}",
        "#{session_created}",
    )
)
# -u: without a UTF-8 locale tmux replaces the tab separators (and non-ASCII paths) with "_".
_LIST_PANES = ("tmux", "-u", "-L", "default", "list-panes", "-a", "-F", _PANE_FORMAT)
_TREE_ATTEMPTS = 2

_REPORT_LINES = 20
_REPORT_MODE = 0o600
_UNAVAILABLE = "unavailable"
_TERMINAL_STATUSES = ("done", "done-with-issues")  # mirrors worktree_status._TERMINAL_STATUSES
# The brief key is read with a regex on purpose, not with brief_meta.parse_brief. The watcher runs
# with the state directory as its working directory and reports workers of any repository, while
# parse_brief validates base_branch against the SDD configuration of the current repository and
# imports yaml, pydantic and the ledger models. The report needs only ``key``.
_BRIEF_KEY = re.compile(r"^key:[ \t]*[\"']?([^\s\"']+)", re.MULTILINE)
_TMUX = ("tmux", "-u", "-L", "default")
_PANE_IDENTITY = "\t".join(("#{session_id}", "#{session_name}", "#{pane_id}", "#{pane_dead}", "#{pane_pid}"))
_RUN_ERRORS = (OSError, subprocess.SubprocessError, UnicodeError)

_MODULE = "parrot.sdd.scripts.supervision"
_RUN_ID_ENV = "PARROT_SUPERVISION_RUN_ID"
_SCHEMA_VERSION = 1
_STATE_NAME = "state.json"
_LOCK_NAME = "control.lock"
_FAILURE_NAME = "last-failure.json"
_FAILURE_LIMIT = 2000  # characters of diagnostics kept
_TOOLS = ("tmux", "systemctl", "busctl", "env")
_CAN_SUSPEND = (
    "busctl",
    "call",
    "org.freedesktop.login1",
    "/org/freedesktop/login1",
    "org.freedesktop.login1.Manager",
    "CanSuspend",
)
_CAN_SUSPEND_YES = 's "yes"'
_LIST_SESSIONS = (*_TMUX, "list-panes", "-a", "-F", _PANE_IDENTITY)
_CREATED_FORMAT = "#{session_id}\t#{pane_id}"
# tmux 3.4 client messages that prove no server, and therefore no session, exists.
_NO_SERVER = re.compile(r"^(no server running on .+|error connecting to .+ \(No such file or directory\))$")
_SAMPLING_PHASES = ("watching", "observation-failed", "grace")
_PHASES = ("starting", *_SAMPLING_PHASES, "suspending", "cancelling", "suspend-failed")
_ARM_TIMEOUT_SECONDS = 10.0
_EXIT_TIMEOUT_SECONDS = 5.0
_WAIT_STEP_SECONDS = 0.1
# Shortest interval a CPU comparison may cover: over less, one tick exceeds BUSY_CPU_PERCENT.
_MIN_SAMPLE_SECONDS = 5.0
_COMMAND_TIMEOUT_SECONDS = 10.0
_CANCEL_COMMAND = "parrot sdd supervision cancel"

# Discovery results per repository, scoped to one write_report call.
_DISCOVERY_CACHE: ContextVar[dict[Path, "list[WorktreeReport] | None"] | None] = ContextVar(
    "supervision_discovery_cache", default=None
)

# Diagnostics printed by the running watcher, kept so a failed run can persist why it stopped.
_FAILURE_SINK: ContextVar[list[str] | None] = ContextVar("supervision_failure_sink", default=None)

logger = logging.getLogger(__name__)


@dataclass
class _Group:
    """Mutable accumulation of one worker session's rows while a listing is parsed."""

    name: str
    path: str
    panes: dict[str, tuple[int, int]]  # live pane ID -> (PID, window activity)
    dead: list[str]  # dead pane IDs in listing order
    created: int  # session creation, epoch seconds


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
    transcript_mtime: int | None = None  # nanoseconds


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
    return _parse_stat((proc_root / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")).start


def _scan(proc_root: Path) -> dict[int, _Proc]:
    """Read every process once. A process that exits during the scan is skipped; the caller's
    fingerprint comparison decides whether that exit changed the tree. A command name that is not
    valid UTF-8 is decoded with replacement: only the fields after it are used."""
    procs: dict[int, _Proc] = {}
    for entry in proc_root.iterdir():
        if not _is_decimal(entry.name):
            continue
        try:
            text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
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


def _validate_row(fields: Sequence[str]) -> tuple[str, str, str, str, str, str, str, str]:
    """Check one worker row. Every field must be well-formed; nothing is guessed.

    Raises:
        OSError: Any field is malformed or ambiguous.
    """
    session_id, name, path, pane_id, dead, pid_text, activity, created = fields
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
    if not _is_decimal(created):
        raise OSError(f"malformed session creation time in worker row: {created!r}")
    if dead == "0":
        if not _is_decimal(pid_text) or int(pid_text) <= 0:
            raise OSError(f"malformed pane PID in live worker row: {pid_text!r}")
    elif pid_text and not _is_decimal(pid_text):
        raise OSError(f"malformed pane PID in dead worker row: {pid_text!r}")
    return session_id, name, path, pane_id, dead, pid_text, activity, created


def transcript_mtime(worktree: Path, *, since: int, env: Mapping[str, str] | None = None) -> int | None:
    """Return the newest Claude transcript mtime in nanoseconds using only file metadata.

    Args:
        worktree: Session path used to derive the Claude project directory.
        since: The tmux session's creation, epoch seconds. Older transcripts belong to earlier work.
        env: Environment containing HOME. Defaults to ``os.environ``.

    Returns:
        The newest mtime at or after ``since``, or ``None`` if there is none.

    Raises:
        OSError: A directory or transcript's metadata is unreadable.
    """
    values = os.environ if env is None else env
    home = values.get("HOME")
    if not home:
        return None
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(worktree.resolve()))
    pending = [Path(home) / ".claude" / "projects" / slug]
    newest: int | None = None
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                    elif entry.name.endswith(".jsonl"):
                        try:
                            info = Path(entry.path).stat()
                        except FileNotFoundError:
                            continue
                        if not stat.S_ISREG(info.st_mode) or info.st_mtime_ns < since * 1_000_000_000:
                            continue
                        if newest is None or info.st_mtime_ns > newest:
                            newest = info.st_mtime_ns
        except FileNotFoundError:
            continue  # The project directory is absent, or a subdirectory disappeared.
    return newest


def sample_workers(
    run: Runner, *, proc_root: Path = Path("/proc"), env: Mapping[str, str] | None = None
) -> list[WorkerSample]:
    """Group all sdd- panes on the default server by session ID, excluding SESSION_NAME.

    Return [] only on a complete successful listing with no workers. Raise OSError on
    tmux failure, timeout, malformed worker or unclassifiable row, or incomplete CPU or transcript data.

    Args:
        run: Executes one argv and returns its completed process.
        proc_root: The proc filesystem root (a temporary tree in tests).
        env: Environment used to locate Claude transcripts.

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
        session_id, name, path, pane_id, dead, pid_text, activity, created = _validate_row(fields)
        if pane_id in seen_panes:
            raise OSError(f"duplicate pane {pane_id} in tmux listing")
        seen_panes.add(pane_id)
        group = groups.setdefault(session_id, _Group(name=name, path=path, panes={}, dead=[], created=int(created)))
        if group.name != name or group.path != path or group.created != int(created):
            raise OSError(f"ambiguous worker session {session_id}: name, path or creation differs between rows")
        if dead == "1":
            group.dead.append(pane_id)
        else:
            group.panes[pane_id] = (int(pid_text), int(activity))

    samples: list[WorkerSample] = []
    for session_id in sorted(groups, key=lambda item: int(item[1:])):
        group = groups[session_id]
        path = Path(group.path)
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
                path=path,
                panes=panes,
                dead_pane_ids=tuple(group.dead),
                transcript_mtime=transcript_mtime(path, since=group.created, env=env),
            )
        )
    return samples


def _stronger(first: str | None, second: str | None) -> str | None:
    """Return the stronger signal in transcript, output, CPU order."""
    if "transcript" in (first, second):
        return "transcript"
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
    """Fold one poll into ``last_active`` and return each worker's signal.

    Key both maps by session ID. Drop vanished sessions only from active tracking.
    A new live pane, changed (PID, starttime) or changed signal source starts at now.
    Compare transcript mtimes when both exist, or window activity when neither does.
    Always compare CPU deltas for stable live panes. A pane is busy when delta ticks reach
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
        previous_mtime = prior.transcript_mtime if prior is not None else None
        current_mtime = sample.transcript_mtime
        had_transcript = previous_mtime is not None
        has_transcript = current_mtime is not None
        restart = sample.session_id not in last_active or has_transcript != had_transcript
        use_output = not (had_transcript or has_transcript)
        signal: str | None = None
        if had_transcript and has_transcript and current_mtime != previous_mtime:
            signal = "transcript"
        for pane_id, (pid, start, activity, cpu) in sample.panes.items():
            before = prior_panes.get(pane_id)
            if before is None or before[0] != pid or before[1] != start:
                restart = True
                continue
            if cpu < before[3] or (use_output and activity < before[2]):
                raise OSError(f"counter regression in pane {pane_id}")
            if use_output and activity > before[2]:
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


def _run(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run one bounded probe or control command without a shell."""
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=_COMMAND_TIMEOUT_SECONDS, check=False)


def _say(text: str) -> None:
    """Write one line of operator output."""
    sys.stdout.write(f"{text}\n")


def _complain(text: str) -> None:
    """Write one operator diagnostic and keep it for the running watcher's failure record."""
    sink = _FAILURE_SINK.get()
    if sink is not None:
        sink.append(text)
    sys.stderr.write(f"supervision: {text}\n")


def _duration_error(quiet_minutes: float, grace_seconds: float) -> str | None:
    """Return why the two durations are unusable, ``None`` when both launch paths accept them."""
    if not (math.isfinite(quiet_minutes) and quiet_minutes > 0):
        return f"--quiet-minutes must be a finite positive number, got {quiet_minutes!r}"
    if not (math.isfinite(grace_seconds) and grace_seconds >= 0):
        return f"--grace-seconds must be a finite non-negative number, got {grace_seconds!r}"
    return None


def state_dir(env: Mapping[str, str] | None = None) -> Path:
    """Return $XDG_STATE_HOME/parrot-sdd/supervision, else ~/.local/state/parrot-sdd/supervision (created 0700).

    A relative ``XDG_STATE_HOME`` is ignored, as the XDG base directory specification requires.

    Args:
        env: The environment to resolve from; ``os.environ`` when omitted.

    Returns:
        The absolute private state directory.

    Raises:
        OSError: The directory cannot be created, or it is a symlink or owned by another user.
    """
    values = os.environ if env is None else env
    configured = values.get("XDG_STATE_HOME", "")
    if configured and Path(configured).is_absolute():
        state_home = Path(configured)
    else:
        home = Path(values.get("HOME") or Path.home())
        state_home = home.absolute() / ".local" / "state"
    directory = state_home / "parrot-sdd" / "supervision"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise OSError(f"state directory is not a private directory of this user: {directory}")
    directory.chmod(0o700)
    return directory


def preflight(run: Runner, *, env: Mapping[str, str], platform: str = sys.platform) -> str | None:
    """Return why supervision cannot run here, ``None`` when it can.

    Refuse non-Linux, presence of any WORKER_MARKERS key (even empty), missing tmux,
    systemctl, busctl or env, and any CanSuspend result other than yes.

    Args:
        run: Executes one argv and returns its completed process.
        env: The environment of the process that would supervise.
        platform: The ``sys.platform`` value.

    Returns:
        The refusal reason, or ``None``.
    """
    if platform != "linux":
        return f"supervision needs Linux, this host is {platform}"
    present = [key for key in WORKER_MARKERS if key in env]
    if present:
        return f"refusing to run inside an sdd-worker session ({', '.join(present)} is set)"
    missing = [tool for tool in _TOOLS if shutil.which(tool, path=env.get("PATH")) is None]
    if missing:
        return f"missing required tools: {', '.join(missing)}"
    try:
        result = run(_CAN_SUSPEND)
    except _RUN_ERRORS as exc:
        return f"logind CanSuspend probe failed: {exc}"
    if result.returncode != 0 or (result.stdout or "").strip() != _CAN_SUSPEND_YES:
        return f"logind does not report that this host can suspend (exit {result.returncode}: {result.stdout!r})"
    return None


@contextlib.contextmanager
def _locked(directory: Path) -> Iterator[None]:
    """Hold the stable ``control.lock``; state files change inodes, this file never does. Do not sleep inside."""
    import fcntl

    descriptor = os.open(directory / _LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)  # closing releases the lock


def _is_id(value: object, sigil: str) -> bool:
    """Return True for a tmux ID such as ``$3`` or ``%7``."""
    return isinstance(value, str) and value.startswith(sigil) and _is_decimal(value[1:])


def _load_state(directory: Path) -> dict[str, object] | None:
    """Read ``state.json``; ``None`` when there is none.

    Raises:
        OSError: The file cannot be read.
        ValueError: The content is not a schema 1 state with targetable tmux IDs.
    """
    try:
        descriptor = os.open(directory / _STATE_NAME, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
        state = json.load(handle)
    valid = (
        isinstance(state, dict)
        and state.get("schema_version") == _SCHEMA_VERSION
        and state.get("phase") in _PHASES
        and isinstance(state.get("run_id"), str)
        and _is_id(state.get("session_id"), "$")
        and _is_id(state.get("pane_id"), "%")
        and (state.get("pid") is None or (type(state["pid"]) is int and state["pid"] > 0))
        and isinstance(state.get("workers"), list)
        and all(isinstance(worker, dict) for worker in state["workers"])
    )
    if not valid:
        raise ValueError(f"unrecognised supervision state in {directory / _STATE_NAME}")
    return state


def _save_state(directory: Path, state: dict[str, object], wall_clock: Callable[[], float]) -> None:
    """Atomically replace ``state.json`` (0600). Call only while holding the control lock.

    Raises:
        OSError: The state could not be published.
    """
    from parrot.sdd.scripts.worker_notification import write_json

    state["updated_at"] = datetime.fromtimestamp(wall_clock(), tz=timezone.utc).isoformat()
    if not write_json(directory / _STATE_NAME, state):
        raise OSError(f"cannot write {directory / _STATE_NAME}")


def _remove_state(directory: Path) -> None:
    """Delete ``state.json``. Call only while holding the control lock."""
    (directory / _STATE_NAME).unlink(missing_ok=True)


def _record_failure(
    env: Mapping[str, str], run_id: str, messages: Sequence[str], wall_clock: Callable[[], float]
) -> None:
    """Persist why an owned watcher run stopped.

    Best effort: the pane that showed the diagnostics closes with the process, so this record is
    the only trace, but failing to write it never raises and never changes the exit code.

    Args:
        env: The watcher's environment, used to resolve the state directory.
        run_id: The run ID ``arm`` forwarded to this watcher.
        messages: Every diagnostic the watcher printed, in order.
        wall_clock: UTC epoch clock.
    """
    from parrot.sdd.scripts.worker_notification import write_json

    record = {
        "schema_version": _SCHEMA_VERSION,
        "run_id": run_id,
        "recorded_at": datetime.fromtimestamp(wall_clock(), tz=timezone.utc).isoformat(),
        "message": "; ".join(messages)[:_FAILURE_LIMIT],
    }
    try:
        written = write_json(state_dir(env) / _FAILURE_NAME, record)
    except (OSError, ValueError) as exc:
        logger.warning("cannot record the watcher failure: %s", exc)
        return
    if not written:
        logger.warning("cannot record the watcher failure in %s", _FAILURE_NAME)


def _load_failure(directory: Path) -> dict[str, str] | None:
    """Return ``run_id``, ``recorded_at`` and ``message`` of the last watcher failure.

    Returns:
        The three fields, or ``None`` when there is no record or it is unreadable. Never raises.
    """
    try:
        descriptor = os.open(directory / _FAILURE_NAME, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    fields = {key: record.get(key) for key in ("run_id", "recorded_at", "message")}
    if not all(isinstance(value, str) for value in fields.values()):
        return None
    return fields


def _list_sessions(run: Runner) -> list[list[str]] | None:
    """List every pane identity on the default server.

    Returns:
        The rows (empty when the server is confirmed absent), or ``None`` when the probe is inconclusive.
    """
    try:
        result = run(_LIST_SESSIONS)
    except _RUN_ERRORS as exc:
        logger.warning("tmux probe failed: %s", exc)
        return None
    if result.returncode != 0:
        return [] if _NO_SERVER.match((result.stderr or "").strip()) else None
    rows = [line.split("\t") for line in (result.stdout or "").splitlines()]
    return rows if all(len(row) == 5 for row in rows) else None


def _watcher_running(pid: int, proc_root: Path) -> bool | None:
    """Return whether ``pid`` is still a watcher process; ``None`` when proc cannot tell.

    A reused PID has another command line and a zombie has none, so neither counts.
    """
    try:
        arguments = (proc_root / str(pid) / "cmdline").read_bytes().split(b"\0")
    except (FileNotFoundError, ProcessLookupError):
        return False
    except OSError:
        return None
    return _MODULE.encode() in arguments


def _owns(row: Sequence[str], state: Mapping[str, object]) -> bool:
    """Return whether a pane row has this run's session ID, pane ID and exact session name."""
    return row[0] == state["session_id"] and row[1] == SESSION_NAME and row[2] == state["pane_id"]


def _probe(state: Mapping[str, object], rows: list[list[str]] | None, proc_root: Path) -> str:
    """Classify the owner recorded in ``state``.

    Returns:
        ``owned`` (its pane is live), ``dead`` (its pane is retained but exited), ``absent`` (confirmed
        gone), ``ambiguous`` (something else holds part of the identity) or ``unknown`` (probe failed).
    """
    if rows is None:
        return "unknown"
    pid = state["pid"]
    for row in rows:
        if _owns(row, state):
            if row[3] == "1":
                return "dead"
            return "owned" if pid is None or row[4] == str(pid) else "ambiguous"
    if any(row[1] == SESSION_NAME for row in rows):
        return "ambiguous"
    if pid is None:
        return "ambiguous" if any(row[0] == state["session_id"] for row in rows) else "absent"
    running = _watcher_running(int(str(pid)), proc_root)
    if running is None:
        return "unknown"
    return "ambiguous" if running else "absent"


def _kill_session(run: Runner, session_id: str) -> bool:
    """Kill exactly one session by ID; return whether tmux accepted the command."""
    try:
        return run((*_TMUX, "kill-session", "-t", session_id)).returncode == 0
    except _RUN_ERRORS as exc:
        logger.warning("tmux kill-session failed: %s", exc)
        return False


def _revoke(
    directory: Path,
    state: dict[str, object],
    verdict: str,
    *,
    run: Runner,
    proc_root: Path,
    wall_clock: Callable[[], float],
) -> str | None:
    """Revoke a run and target its owned session. Call only while holding the control lock.

    The revocation is written first, so no later watcher write or dispatch can succeed.

    Returns:
        ``None`` when exit can now be confirmed, otherwise why the run stays revoked.
    """
    state["phase"] = "cancelling"
    _save_state(directory, state, wall_clock)
    if verdict == "absent":
        return None
    if verdict not in ("owned", "dead"):
        return f"cannot verify ownership of the watcher session ({verdict}); run revoked, nothing killed"
    if _kill_session(run, str(state["session_id"])):
        return None
    if _probe(state, _list_sessions(run), proc_root) == "absent":
        return None
    return f"could not kill watcher session {state['session_id']}; run stays revoked"


def _confirm_exit(
    directory: Path,
    state: Mapping[str, object],
    *,
    run: Runner,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    proc_root: Path,
) -> bool:
    """Wait outside the lock for the revoked watcher to be gone, then remove only that run's state."""
    deadline = clock() + _EXIT_TIMEOUT_SECONDS
    while _probe(state, _list_sessions(run), proc_root) != "absent":
        if clock() >= deadline:
            return False
        sleep(_WAIT_STEP_SECONDS)
    with _locked(directory):
        current = _load_state(directory)
        if current is not None and current["run_id"] == state["run_id"]:
            _remove_state(directory)
    return True


def _newest_report(directory: Path) -> str | None:
    """Return the newest report path; the UTC timestamp in the name sorts chronologically."""
    reports = sorted(directory.glob("report-*.md"))
    return str(reports[-1]) if reports else None


def _worker_entries(samples: Sequence[WorkerSample]) -> list[dict[str, object]]:
    """Build the state entries of a first poll, where quiet time and signal are not yet known."""
    return [
        {
            "session_id": sample.session_id,
            "name": sample.name,
            "path": str(sample.path),
            "presence": "live" if sample.panes else "dead",
            "quiet_seconds": None,
            "last_signal": None,
        }
        for sample in samples
    ]


def _describe_workers(state: Mapping[str, object]) -> list[str]:
    """Render one line per watched worker, then the closed sessions without quiet time or signal.

    A session that left the tmux listing is no longer watched; its last activity would read as a
    worker still being waited on, so only its name and session ID are shown.
    """
    lines: list[str] = []
    closed: list[str] = []
    for worker in state["workers"]:
        label = f"- {worker.get('name')} ({worker.get('session_id')})"
        if worker.get("presence") == "vanished":
            closed.append(label)
            continue
        quiet = worker.get("quiet_seconds")
        activity = "quiet time unknown" if quiet is None else f"quiet {quiet:.0f} s"
        signal = worker.get("last_signal") or "none"
        lines.append(f"{label}: {worker.get('presence')}, {activity}, last signal {signal}")
    if closed:
        lines.extend(("Closed sessions (no longer watched):", *closed))
    return lines


def _initial_samples(run: Runner, proc_root: Path, *, env: Mapping[str, str]) -> list[WorkerSample] | str:
    """Take the startup poll: the complete samples with a live worker, or why startup is refused."""
    try:
        samples = sample_workers(run, proc_root=proc_root, env=env)
    except (OSError, UnicodeError) as exc:
        return f"incomplete worker poll: {exc}"
    if not any(sample.panes for sample in samples):
        return "no live sdd- worker session to watch"
    return samples


def _launch_refusal(directory: Path, run: Runner, proc_root: Path) -> str | None:
    """Return why a new watcher may not be launched. Call only while holding the control lock."""
    try:
        state = _load_state(directory)
    except (OSError, ValueError) as exc:
        return f"unreadable supervision state: {exc}"
    rows = _list_sessions(run)
    if rows is None:
        return "cannot check for an existing watcher: tmux probe inconclusive"
    if any(row[1] == SESSION_NAME for row in rows):
        return f"a {SESSION_NAME} session already exists; see status, or disarm with {_CANCEL_COMMAND}"
    if state is None or state["phase"] == "suspend-failed":
        return None
    verdict = _probe(state, rows, proc_root)
    if verdict != "absent":
        return f"an earlier watcher is not confirmed gone ({verdict}); disarm with {_CANCEL_COMMAND}"
    return None


def _create_session(run: Runner, argv: Sequence[str]) -> tuple[str, str] | str:
    """Start the detached watcher session: its (session ID, pane ID), or why it failed."""
    try:
        result = run(argv)
    except _RUN_ERRORS as exc:
        return f"tmux new-session failed: {exc}"
    if result.returncode != 0:
        return f"tmux new-session failed with exit code {result.returncode}: {(result.stderr or '').strip()}"
    fields = (result.stdout or "").rstrip("\n").split("\t")
    if len(fields) != 2 or not (_is_id(fields[0], "$") and _is_id(fields[1], "%")):
        return f"tmux new-session returned no usable IDs: {result.stdout!r}"
    return fields[0], fields[1]


def _arm(
    *,
    quiet_minutes: float,
    grace_seconds: float,
    dry_run: bool,
    run: Runner = _run,
    clock: Callable[[], float] = time.monotonic,
    wall_clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    proc_root: Path = Path("/proc"),
    env: Mapping[str, str] | None = None,
    platform: str = sys.platform,
) -> int:
    """Launch one owned watcher session and wait for its ``watching`` handshake.

    Args:
        quiet_minutes: Required quiet window.
        grace_seconds: Cancellable delay before the suspend.
        dry_run: Never dispatch the suspend.
        run: Executes one argv and returns its completed process.
        clock: Monotonic clock.
        wall_clock: UTC epoch clock.
        sleep: Delay function, never called under the lock.
        proc_root: The proc filesystem root.
        env: The operator environment; ``os.environ`` when omitted.
        platform: The ``sys.platform`` value.

    Returns:
        0 when this launch is watching, 2 on refusal, 1 on operational failure.
    """
    values = dict(os.environ if env is None else env)
    reason = _duration_error(quiet_minutes, grace_seconds) or preflight(run, env=values, platform=platform)
    if reason is not None:
        _complain(reason)
        return 2
    from parrot.sdd.scripts.worker_notification import DESKTOP_KEYS

    directory = state_dir(values)
    samples = _initial_samples(run, proc_root, env=values)
    if isinstance(samples, str):
        _complain(samples)
        return 2
    run_id = secrets.token_hex(16)
    forwarded = {key: values[key] for key in DESKTOP_KEYS if key in values}
    forwarded["XDG_STATE_HOME"] = str(directory.parents[1])
    forwarded[_RUN_ID_ENV] = run_id
    argv = [*_TMUX, "new-session", "-d", "-P", "-F", _CREATED_FORMAT, "-s", SESSION_NAME, "-c", str(directory)]
    for key, value in forwarded.items():
        argv.extend(("-e", f"{key}={value}"))
    # A tmux server started by a worker launch keeps the worker markers in its global environment,
    # which every new pane inherits. The operator environment passed preflight above, so the
    # watcher starts without them; its own preflight still refuses a real worker session.
    argv.append("env")
    for marker in WORKER_MARKERS:
        argv.extend(("-u", marker))
    argv.extend((sys.executable, "-m", _MODULE, "watch"))
    argv.extend(("--quiet-minutes", str(quiet_minutes), "--grace-seconds", str(grace_seconds)))
    if dry_run:
        argv.append("--dry-run")

    with _locked(directory):
        refusal = _launch_refusal(directory, run, proc_root)
        if refusal is not None:
            _complain(refusal)
            return 2
        # A record always belongs to this launch or to a run after it.
        (directory / _FAILURE_NAME).unlink(missing_ok=True)
        created = _create_session(run, argv)
        if isinstance(created, str):
            _complain(created)
            return 1
        stamp = datetime.fromtimestamp(wall_clock(), tz=timezone.utc).isoformat()
        state: dict[str, object] = {
            "schema_version": _SCHEMA_VERSION,
            "pid": None,
            "armed_at": stamp,
            "updated_at": stamp,
            "run_id": run_id,
            "session_id": created[0],
            "pane_id": created[1],
            "phase": "starting",
            "report_path": None,
            "quiet_minutes": quiet_minutes,
            "grace_seconds": grace_seconds,
            "dry_run": dry_run,
            "error": None,
            "workers": _worker_entries(samples),
        }
        try:
            _save_state(directory, state, wall_clock)
        except OSError as exc:
            _kill_session(run, created[0])
            _complain(f"{exc}; the new watcher session was removed")
            return 1
    return _await_watching(
        directory, run_id, run=run, clock=clock, wall_clock=wall_clock, sleep=sleep, proc_root=proc_root
    )


def _await_watching(
    directory: Path,
    run_id: str,
    *,
    run: Runner,
    clock: Callable[[], float],
    wall_clock: Callable[[], float],
    sleep: Callable[[float], None],
    proc_root: Path,
) -> int:
    """Wait for this run's acknowledgement; on death or timeout revoke and clean up only this launch."""
    deadline = clock() + _ARM_TIMEOUT_SECONDS
    while True:
        with _locked(directory):
            state = _load_state(directory)
            if state is None or state["run_id"] != run_id or state["phase"] == "cancelling":
                _complain("the launch was cancelled or replaced before it started watching")
                return 1
            if state["phase"] == "watching":
                break
            verdict = _probe(state, _list_sessions(run), proc_root)
            expired = clock() >= deadline
            if expired or verdict in ("absent", "dead"):
                failure = _revoke(directory, state, verdict, run=run, proc_root=proc_root, wall_clock=wall_clock)
                break
        sleep(_WAIT_STEP_SECONDS)

    if state["phase"] == "watching":
        _say(f"Supervisor armed{' (dry run)' if state['dry_run'] else ''}. Watching:")
        for line in _describe_workers(state):
            _say(line)
        _say(f"Quiet: {state['quiet_minutes']:g} min, grace: {state['grace_seconds']:g} s")
        _say(f"State directory: {directory}")
        _say(f"Cancel with: {_CANCEL_COMMAND}")
        return 0
    cause = "did not acknowledge in time" if expired else "exited before watching"
    record = _load_failure(directory)
    reason = f": {record['message']}" if record is not None and record["run_id"] == run_id else ""
    _complain(f"the watcher {cause}{reason}")
    if failure is None and not _confirm_exit(directory, state, run=run, clock=clock, sleep=sleep, proc_root=proc_root):
        failure = "watcher exit unconfirmed; run stays revoked"
    if failure is not None:
        _complain(failure)
    return 1


@dataclass(frozen=True)
class _Claim:
    """A watcher's ownership of its run, with the initial poll that justified ``watching``."""

    directory: Path
    run_id: str
    samples: tuple[WorkerSample, ...]


def _claim(
    *,
    quiet_minutes: float,
    grace_seconds: float,
    dry_run: bool,
    run: Runner = _run,
    wall_clock: Callable[[], float] = time.time,
    proc_root: Path = Path("/proc"),
    env: Mapping[str, str] | None = None,
    platform: str = sys.platform,
    pid: int | None = None,
) -> _Claim | None:
    """Claim the matching ``starting`` launch once and publish ``watching``.

    Returns:
        The claim, or ``None`` for an unauthorized or unfit start (the watcher exits 2). A refusal
        changes no state.
    """
    values = os.environ if env is None else env
    own_pid = os.getpid() if pid is None else pid
    run_id = values.get(_RUN_ID_ENV)
    reason = _duration_error(quiet_minutes, grace_seconds) or preflight(run, env=values, platform=platform)
    if reason is None and not run_id:
        reason = "watch only runs as the child of an arm launch"
    if reason is not None:
        _complain(reason)
        return None

    directory = state_dir(values)
    with _locked(directory):
        try:
            state = _load_state(directory)
        except (OSError, ValueError) as exc:
            _complain(f"unreadable supervision state: {exc}")
            return None
        expected = {
            "run_id": run_id,
            "phase": "starting",
            "pid": None,
            "quiet_minutes": quiet_minutes,
            "grace_seconds": grace_seconds,
            "dry_run": dry_run,
        }
        if state is None or any(state.get(key) != value for key, value in expected.items()):
            _complain("no matching launch to claim")
            return None
        rows = _list_sessions(run) or []
        if not any(_owns(row, state) and row[3] == "0" and row[4] == str(own_pid) for row in rows):
            _complain("this process is not the pane of the launched watcher session")
            return None
        samples = _initial_samples(run, proc_root, env=values)
        if isinstance(samples, str):
            _complain(samples)
            return None
        state.update(pid=own_pid, phase="watching", workers=_worker_entries(samples))
        _save_state(directory, state, wall_clock)
    return _Claim(directory=directory, run_id=str(run_id), samples=tuple(samples))


def _publish(directory: Path, run_id: str, *, wall_clock: Callable[[], float] = time.time, **changes: object) -> bool:
    """Apply one watcher write if ``run_id`` still owns a sampling phase.

    Returns:
        False when the run was revoked, replaced or has moved on; the watcher must then stop writing.

    Raises:
        ValueError: ``changes`` asks for a phase only ownership transitions may set.
    """
    if changes.get("phase", "watching") not in _SAMPLING_PHASES:
        raise ValueError(f"watcher writes cannot set phase {changes['phase']!r}")
    with _locked(directory):
        state = _load_state(directory)
        if state is None or state["run_id"] != run_id or state["phase"] not in _SAMPLING_PHASES:
            return False
        state.update(changes)
        _save_state(directory, state, wall_clock)
    return True


def _begin_dispatch(
    directory: Path,
    run_id: str,
    *,
    run: Runner = _run,
    wall_clock: Callable[[], float] = time.time,
    pid: int | None = None,
    start: Callable[[], None] | None = None,
    dry_run: bool = False,
) -> bool:
    """Verify ownership and finish a dry run or start the suspend under the lock.

    Returns:
        True when this run crossed the deadline. False aborts grace.
    """
    own_pid = os.getpid() if pid is None else pid
    with _locked(directory):
        state = _load_state(directory)
        if state is None or state["run_id"] != run_id or state["pid"] != own_pid:
            return False
        if state["phase"] not in ("watching", "grace"):
            return False
        if (start is not None or dry_run) and state["phase"] != "grace":
            return False
        rows = _list_sessions(run) or []
        if not any(_owns(row, state) and row[3] == "0" and row[4] == str(own_pid) for row in rows):
            return False
        if dry_run:
            _remove_state(directory)
            return True
        state["phase"] = "suspending"
        _save_state(directory, state, wall_clock)
        if start is not None:
            start()
    return True


def _finish(directory: Path, run_id: str) -> bool:
    """Remove this run's state on a normal exit; never touch a revoked or replaced run."""
    with _locked(directory):
        state = _load_state(directory)
        if state is None or state["run_id"] != run_id or state["phase"] == "cancelling":
            return False
        _remove_state(directory)
    return True


def _fail_suspend(directory: Path, run_id: str, error: str, *, wall_clock: Callable[[], float] = time.time) -> bool:
    """Persist the terminal, disarmed ``suspend-failed`` record of a dispatched run."""
    with _locked(directory):
        state = _load_state(directory)
        if state is None or state["run_id"] != run_id or state["phase"] != "suspending":
            return False
        state.update(phase="suspend-failed", error=error)
        _save_state(directory, state, wall_clock)
    return True


def _status(
    *,
    as_json: bool,
    run: Runner = _run,
    proc_root: Path = Path("/proc"),
    env: Mapping[str, str] | None = None,
    platform: str = sys.platform,
) -> int:
    """Show the supervisor without destroying terminal evidence.

    Stale active state is removed only once its owner is confirmed gone.

    Returns:
        0 when armed or confirmed disarmed, 1 when that cannot be established (state left intact).
    """
    if platform != "linux":
        _say("null" if as_json else "Supervisor: not armed")
        return 0
    directory = state_dir(env)
    problem: str | None = None
    state: dict[str, object] | None = None
    with _locked(directory):
        try:
            state = _load_state(directory)
        except (OSError, ValueError) as exc:
            problem = f"unreadable supervision state: {exc}"
        if problem is None and state is None:
            rows = _list_sessions(run)
            if rows is None:
                problem = "unknown: tmux probe inconclusive"
            elif any(row[1] == SESSION_NAME for row in rows):
                problem = f"unknown: a {SESSION_NAME} session exists without state"
        elif state is not None and state["phase"] != "suspend-failed":
            verdict = _probe(state, _list_sessions(run), proc_root)
            # A retained dead pane is our own exited watcher: reap it so the next arm is not refused.
            if verdict == "absent" or (verdict == "dead" and _kill_session(run, str(state["session_id"]))):
                _remove_state(directory)
                state = None
            elif verdict != "owned":
                problem = f"unknown: watcher ownership is {verdict}; state left intact"

    if problem is not None:
        _complain(problem)
    if as_json:
        if state is not None or problem is None:
            _say(json.dumps(state))
        return 1 if problem else 0
    failure = _load_failure(directory)
    failure_line = None if failure is None else f"Last watcher failure ({failure['recorded_at']}): {failure['message']}"
    if state is None:
        if problem is None:
            _say("Supervisor: not armed")
        report = _newest_report(directory)
        if report:
            _say(f"Newest report: {report}")
        if failure_line:
            _say(failure_line)
        return 1 if problem else 0
    terminal = state["phase"] == "suspend-failed"
    _say(f"Supervisor: {'disarmed' if terminal else 'armed'} (phase {state['phase']})")
    dry = "yes" if state.get("dry_run") else "no"
    _say(f"Quiet: {state.get('quiet_minutes')} min, grace: {state.get('grace_seconds')} s, dry run: {dry}")
    for line in _describe_workers(state):
        _say(line)
    if state.get("error"):
        _say(f"Error: {state['error']}")
    report = state.get("report_path") or _newest_report(directory)
    if report:
        _say(f"Report: {report}")
    if failure_line:
        _say(failure_line)
    return 1 if problem else 0


def _cancel(
    *,
    run: Runner = _run,
    clock: Callable[[], float] = time.monotonic,
    wall_clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    proc_root: Path = Path("/proc"),
    env: Mapping[str, str] | None = None,
    platform: str = sys.platform,
) -> int:
    """Disarm: revoke the verified run, kill only its session and confirm the exit.

    Returns:
        0 on confirmed cancellation or absence; 1 when too late, ambiguous or unconfirmed.
    """
    if platform != "linux":
        _say("Supervisor: not armed")
        return 0
    directory = state_dir(env)
    with _locked(directory):
        try:
            state = _load_state(directory)
        except (OSError, ValueError) as exc:
            _complain(f"unreadable supervision state, nothing cancelled: {exc}")
            return 1
        rows = _list_sessions(run)
        if state is None:
            if rows is None:
                _complain("unknown: tmux probe inconclusive")
                return 1
            if any(row[1] == SESSION_NAME for row in rows):
                _complain(f"a {SESSION_NAME} session exists without state; not killing an unverified session")
                return 1
            _say("Supervisor: not armed")
            return 0
        verdict = _probe(state, rows, proc_root)
        if state["phase"] == "suspend-failed":
            if verdict in ("owned", "dead"):
                _kill_session(run, str(state["session_id"]))
            _remove_state(directory)
            _say("Cleared the failed suspend record")
            return 0
        if verdict in ("unknown", "ambiguous"):
            _complain(f"cannot verify the watcher ({verdict}); state left intact")
            return 1
        if state["phase"] == "suspending" and verdict == "owned":
            _complain("too late to cancel: the suspend has already been dispatched")
            return 1
        if verdict == "absent":
            _remove_state(directory)
            _say("Supervisor cancelled: the watcher was already gone")
            return 0
        failure = _revoke(directory, state, verdict, run=run, proc_root=proc_root, wall_clock=wall_clock)
    if failure is None and not _confirm_exit(directory, state, run=run, clock=clock, sleep=sleep, proc_root=proc_root):
        failure = "watcher exit unconfirmed; run stays revoked"
    if failure is not None:
        _complain(failure)
        return 1
    _say("Supervisor cancelled")
    return 0


class _WatchHistory:
    """Keep the activity baseline separate from the last complete view of each worker."""

    def __init__(self, samples: Sequence[WorkerSample], now: float) -> None:
        """Start every live worker's window at the first owned observation."""
        self.current = {sample.session_id: sample for sample in samples}
        self.samples = self.current.copy()
        self.baseline = self.current
        self.last_active = {sample.session_id: now for sample in samples if sample.panes}
        self.quiet = {sample.session_id: 0.0 if sample.panes else None for sample in samples}
        self.last_signal: dict[str, str] = {}

    def fold(self, samples: Sequence[WorkerSample], *, now: float, elapsed: float) -> None:
        """Update live windows and freeze durations for workers missing from a complete listing."""
        signals = observe(self.last_active, self.baseline, samples, now=now, elapsed=elapsed)
        self.current = {sample.session_id: sample for sample in samples}
        self.baseline = self.current
        self.samples.update(self.current)
        for session_id in self.current:
            since = self.last_active.get(session_id)
            self.quiet[session_id] = None if since is None else now - since
            signal = signals[session_id]
            if signal is not None:
                self.last_signal[session_id] = signal

    def invalidate(self) -> None:
        """Discard every live baseline until another complete poll arrives."""
        self.baseline = {}
        self.last_active.clear()

    def entries(self, *, incomplete: bool = False) -> list[dict[str, object]]:
        """Render last-known presence, duration and signal for status."""
        workers = _worker_entries(list(self.samples.values()))
        for worker in workers:
            session_id = str(worker["session_id"])
            if session_id not in self.current:
                worker["presence"] = "vanished"
            if not incomplete or worker["presence"] != "live":
                worker["quiet_seconds"] = self.quiet[session_id]
            worker["last_signal"] = self.last_signal.get(session_id)
        return workers


def _report_grace(
    claim: _Claim, history: _WatchHistory, *, run: Runner, wall_clock: Callable[[], float]
) -> Path | None:
    """Write the report with no lock held, then publish it only while this run still owns a sampling phase.

    Report generation runs Git and tmux for every worktree, so the control lock stays free for
    ``cancel`` and ``status`` meanwhile. The report is staged in a hidden directory and moved into
    place under the lock: ``cancel`` kills the watcher's session, so a process that dies before
    that move must leave no visible report. A run revoked or replaced meanwhile gets ``None``.

    Raises:
        OSError: The report or state could not be written. The caller must not suspend.
    """
    with tempfile.TemporaryDirectory(prefix=".report-", dir=claim.directory) as staging:
        staged = write_report(
            history.samples,
            set(history.current),
            history.quiet,
            wall_now=wall_clock(),
            run=run,
            directory=Path(staging),
        )
        with _locked(claim.directory):
            state = _load_state(claim.directory)
            if state is None or state["run_id"] != claim.run_id or state["phase"] not in _SAMPLING_PHASES:
                return None
            path = claim.directory / staged.name
            os.replace(staged, path)
            state.update(phase="grace", report_path=str(path), workers=history.entries(), error=None)
            _save_state(claim.directory, state, wall_clock)
    return path


def _notify_grace(path: Path, *, run: Runner, env: Mapping[str, str]) -> None:
    """Send the optional notification after the report is available."""
    executable = shutil.which("notify-send", path=env.get("PATH"))
    if executable is None:
        return
    try:
        result = run((executable, "SDD supervision", f"Workers are quiet. Report: {path}"))
        if result.returncode:
            logger.warning("notify-send exited %s", result.returncode)
    except _RUN_ERRORS as exc:
        logger.warning("notify-send failed: %s", exc)


def _dispatch_watch(claim: _Claim, *, dry_run: bool, run: Runner, wall_clock: Callable[[], float]) -> int | None:
    """Start at most one suspend and reap it outside the lock. None means ownership was unverified."""
    process: subprocess.Popen[str] | None = None
    result: subprocess.CompletedProcess[str] | None = None
    error: str | None = None

    def start() -> None:
        """Start the host child or run the injected command double under the lock."""
        nonlocal process, result, error
        try:
            if run is _run:
                process = subprocess.Popen(
                    SUSPEND_COMMAND, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
                )
            else:
                result = run(SUSPEND_COMMAND)
        except _RUN_ERRORS as exc:
            error = str(exc)

    if not _begin_dispatch(claim.directory, claim.run_id, run=run, wall_clock=wall_clock, start=start, dry_run=dry_run):
        return None
    if dry_run:
        return 0
    if process is not None:
        try:
            with process:
                try:
                    _, stderr = process.communicate(timeout=_COMMAND_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise
                result = subprocess.CompletedProcess(SUSPEND_COMMAND, process.returncode, stderr=stderr)
        except _RUN_ERRORS as exc:
            error = str(exc)
    if result is not None and result.returncode:
        error = f"exit {result.returncode}"
        if result.stderr and result.stderr.strip():
            error = f"{error}: {result.stderr.strip()}"
    if error is not None:
        message = f"systemctl suspend failed: {error}"
        _fail_suspend(claim.directory, claim.run_id, message, wall_clock=wall_clock)
        _complain(message)
        return 1
    _finish(claim.directory, claim.run_id)
    return 0


def _watch_claimed(
    claim: _Claim,
    *,
    quiet_seconds: float,
    grace_seconds: float,
    dry_run: bool,
    run: Runner,
    clock: Callable[[], float],
    wall_clock: Callable[[], float],
    sleep: Callable[[float], None],
    proc_root: Path,
    env: Mapping[str, str],
) -> int:
    """Poll an owned run until cancellation, verified quiet or an operational error."""
    last_poll = clock()
    history = _WatchHistory(claim.samples, last_poll)
    deadline: float | None = None
    reported_presence: dict[str, bool] = {}
    delay = POLL_SECONDS
    while True:
        sleep(delay)
        delay = POLL_SECONDS
        poll_started = clock()
        error = None
        try:
            samples = sample_workers(run, proc_root=proc_root, env=env)
            now = clock()
            history.fold(samples, now=now, elapsed=now - last_poll)
        except _RUN_ERRORS as exc:
            error = str(exc)
            now = clock()
        last_poll = now
        if error is None:
            quiet = all_quiet(history.last_active, samples, now=now, quiet_seconds=quiet_seconds)
            if not quiet:
                deadline = None
                if not _publish(
                    claim.directory,
                    claim.run_id,
                    wall_clock=wall_clock,
                    phase="watching",
                    workers=history.entries(),
                    error=None,
                ):
                    return 0
                continue

            presence = {session_id: bool(sample.panes) for session_id, sample in history.current.items()}
            if deadline is None or presence != reported_presence:
                try:
                    path = _report_grace(claim, history, run=run, wall_clock=wall_clock)
                except _RUN_ERRORS:
                    _finish(claim.directory, claim.run_id)
                    raise
                if path is None:
                    return 0
                reported_presence = presence
                if deadline is None:
                    _notify_grace(path, run=run, env=env)
                    deadline = clock() + grace_seconds
            else:
                if not _publish(
                    claim.directory,
                    claim.run_id,
                    wall_clock=wall_clock,
                    phase="grace",
                    workers=history.entries(),
                    error=None,
                ):
                    return 0
                if poll_started >= deadline:
                    result = _dispatch_watch(claim, dry_run=dry_run, run=run, wall_clock=wall_clock)
                    if result is not None:
                        return result
                    error = "could not verify the live watcher pane at the grace deadline"

            if error is None:
                remaining = deadline - clock()
                delay = max(_MIN_SAMPLE_SECONDS, min(POLL_SECONDS, remaining))
                continue

        history.invalidate()
        deadline = None
        if not _publish(
            claim.directory,
            claim.run_id,
            wall_clock=wall_clock,
            phase="observation-failed",
            workers=history.entries(incomplete=True),
            error=error,
        ):
            return 0


def watch(
    *,
    quiet_minutes: float,
    grace_seconds: float,
    dry_run: bool,
    run: Runner,
    clock: Callable[[], float] = time.monotonic,
    wall_clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    proc_root: Path = Path("/proc"),
    env: Mapping[str, str] | None = None,
) -> int:
    """Claim the matching arm launch and watch until disarm, dispatch or failure.

    A run started by ``arm`` that ends with a non-zero code records its diagnostics in
    ``last-failure.json``, because the pane that showed them closes with the process.
    """
    values = os.environ if env is None else env
    messages: list[str] = []
    token = _FAILURE_SINK.set(messages)
    code = 1  # an exception that escapes below is a failed run
    try:
        try:
            claim = _claim(
                quiet_minutes=quiet_minutes,
                grace_seconds=grace_seconds,
                dry_run=dry_run,
                run=run,
                wall_clock=wall_clock,
                proc_root=proc_root,
                env=values,
            )
            if claim is None:
                code = 2
            else:
                code = _watch_claimed(
                    claim,
                    quiet_seconds=quiet_minutes * 60,
                    grace_seconds=grace_seconds,
                    dry_run=dry_run,
                    run=run,
                    clock=clock,
                    wall_clock=wall_clock,
                    sleep=sleep,
                    proc_root=proc_root,
                    env=values,
                )
        except (*_RUN_ERRORS, ValueError) as exc:
            _complain(str(exc))
            code = 1
        except Exception as exc:
            messages.append(f"unexpected {type(exc).__name__}: {exc}")
            raise
    finally:
        _FAILURE_SINK.reset(token)
        run_id = values.get(_RUN_ID_ENV)
        if code != 0 and run_id and messages:
            _record_failure(values, run_id, messages, wall_clock)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch ``arm``, ``status``, ``cancel`` and ``watch`` with argparse."""
    parser = argparse.ArgumentParser(description=__doc__)
    verbs = parser.add_subparsers(dest="verb", required=True)
    status = verbs.add_parser("status", help="Show the supervisor and worker activity.")
    status.add_argument("--json", action="store_true", help="Return the state as JSON.")
    verbs.add_parser("cancel", help="Disarm the supervisor.")
    arm = verbs.add_parser("arm", help="Arm the worker supervisor.")
    child = verbs.add_parser("watch", help="Run the internal watcher for an owned launch.")
    for subcommand in (arm, child):
        required = subcommand is child
        subcommand.add_argument("--quiet-minutes", type=float, default=30.0, required=required)
        subcommand.add_argument("--grace-seconds", type=float, default=120.0, required=required)
        subcommand.add_argument("--dry-run", action="store_true", help="Disarm after grace without suspending.")
    args = parser.parse_args(argv)
    try:
        if args.verb == "status":
            return _status(as_json=args.json)
        if args.verb == "cancel":
            return _cancel()
        reason = _duration_error(args.quiet_minutes, args.grace_seconds)
        if reason is not None:
            _complain(reason)
            return 2
        command = _arm if args.verb == "arm" else watch
        return command(
            quiet_minutes=args.quiet_minutes, grace_seconds=args.grace_seconds, dry_run=args.dry_run, run=_run
        )
    except (OSError, ValueError) as exc:
        _complain(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
