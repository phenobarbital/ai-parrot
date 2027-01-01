"""Isolated tests for SDD worker supervision."""

from collections.abc import Callable, Sequence
import json
from pathlib import Path
import shutil
import subprocess
import threading
import pytest
from parrot.sdd.scripts import supervision, worktree_status


class FakeRun:
    """Script argv, collect calls and reject unexpected subprocesses."""

    def __init__(self) -> None:
        """Start with no permitted calls."""
        self.calls: list[tuple[str, ...]] = []
        self._script: list[tuple[tuple[str, ...], subprocess.CompletedProcess[str] | BaseException]] = []

    def expect(
        self, argv: Sequence[str], *, stdout: str = "", returncode: int = 0, error: BaseException | None = None
    ) -> None:
        """Queue one permitted invocation and its completed result or error."""
        outcome: subprocess.CompletedProcess[str] | BaseException
        if error is not None:
            outcome = error
        else:
            outcome = subprocess.CompletedProcess(list(argv), returncode, stdout, "")
        self._script.append((tuple(argv), outcome))

    def __call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Match one exact invocation without executing any program."""
        self.calls.append(tuple(argv))
        if not self._script:
            raise AssertionError(f"unexpected subprocess call: {tuple(argv)!r}")
        expected, outcome = self._script.pop(0)
        if tuple(argv) != expected:
            raise AssertionError(f"unexpected argv {tuple(argv)!r}, expected {expected!r}")
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def assert_drained(self) -> None:
        """Fail when a scripted call was never made."""
        assert not self._script, f"scripted calls never made: {[argv for argv, _ in self._script]!r}"


@pytest.fixture
def fake_run() -> FakeRun:
    """Provide an isolated runner per test."""
    return FakeRun()


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep transcript lookup and supervision state away from the real home directory."""
    monkeypatch.setenv("HOME", str(tmp_path / "isolated-home"))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)


@pytest.fixture(autouse=True)
def host_processes(monkeypatch: pytest.MonkeyPatch):
    """Fail any test that starts a real process: suspend, tmux, logind or a desktop notification.

    ``subprocess.run`` builds on ``Popen``, so this covers the dispatch and the ``_run`` helper. The
    recorded attempts fail the test at teardown even when a thread or a broad handler ate the failure.
    A private patch context keeps the guard in place if a test undoes its own ``monkeypatch``.
    """
    attempts: list[tuple[str, ...]] = []

    class RefusedProcess:
        """Stand in for ``subprocess.Popen`` and never start anything."""

        def __init__(self, argv: Sequence[str], *args: object, **kwargs: object) -> None:
            """Record the attempt and fail outside the ``Exception`` hierarchy."""
            attempts.append(tuple(argv))
            pytest.fail(f"test reached a real host process: {tuple(argv)!r}")

    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(subprocess, "Popen", RefusedProcess)
        yield attempts
        # Undo the test's own patches while the guard is still installed. A test that patched Popen
        # saved the refusal as the "original"; undoing afterwards would leave it in place for good.
        monkeypatch.undo()
    assert not attempts, f"real host processes attempted: {attempts!r}"


@pytest.fixture
def clock_100(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin SC_CLK_TCK to 100 so the 5 % threshold over 30 s is exactly 150 ticks."""
    real_sysconf = supervision.os.sysconf

    def sysconf(name: str) -> int:
        if name == "SC_CLK_TCK":
            return 100
        return real_sysconf(name)

    monkeypatch.setattr(supervision.os, "sysconf", sysconf)


def write_proc(
    root: Path,
    pid: int,
    *,
    ppid: int = 1,
    start: int = 1000,
    utime: int = 0,
    stime: int = 0,
    cutime: int = 0,
    cstime: int = 0,
    comm: str = "bash",
) -> None:
    """Write one fake ``/proc/<pid>/stat`` record with the named fields and zeros elsewhere."""
    values = {3: "S", 4: ppid, 14: utime, 15: stime, 16: cutime, 17: cstime, 22: start}
    fields = [str(values.get(number, 0)) for number in range(3, 53)]
    directory = root / str(pid)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields) + "\n")


def remove_proc(root: Path, pid: int) -> None:
    """Remove one fake process, as a reaped child disappears from proc."""
    shutil.rmtree(root / str(pid))


def pane_row(
    session_id: str,
    name: str,
    pane_id: str,
    *,
    dead: str = "0",
    pid: str = "100",
    activity: str = "1000",
    path: str = "/repo/a",
    created: str = "0",
) -> str:
    """Build one tmux listing row in the column order the supervisor requests."""
    return "\t".join((session_id, name, path, pane_id, dead, pid, activity, created))


LIST_ARGV = supervision._LIST_PANES
GOOD_ROW = pane_row("$1", "sdd-feat-a", "%1")


def test_stale_transcript_is_ignored(fake_run: FakeRun, tmp_path: Path) -> None:
    """A transcript older than the session leaves pane output as the signal until Claude writes."""
    env = {"HOME": str(tmp_path / "worker-home")}
    transcript = Path(env["HOME"]) / ".claude" / "projects" / "-repo-a" / "main.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.touch()
    supervision.os.utime(transcript, ns=(1_000_000_000, 1_000_000_000))
    write_proc(tmp_path, 100)

    def poll(activity: str) -> supervision.WorkerSample:
        fake_run.expect(LIST_ARGV, stdout=pane_row("$1", "sdd-feat-a", "%1", activity=activity, created="2"))
        [sample] = supervision.sample_workers(fake_run, proc_root=tmp_path, env=env)
        return sample

    first, second = poll("1000"), poll("1001")
    assert first.transcript_mtime is None
    last_active = {"$1": 0.0}
    assert supervision.observe(last_active, {"$1": first}, [second], now=30.0, elapsed=30.0) == {"$1": "output"}
    assert last_active == {"$1": 30.0}

    supervision.os.utime(transcript, ns=(2_000_000_000, 2_000_000_000))  # written at creation: current
    third = poll("1001")
    assert third.transcript_mtime == 2_000_000_000
    assert supervision.observe(last_active, {"$1": second}, [third], now=60.0, elapsed=30.0) == {"$1": None}
    assert last_active == {"$1": 60.0}


def test_transcript_since_boundary(tmp_path: Path) -> None:
    """Only a transcript modified at or after the session's creation second counts (issue:d69b31c31068)."""
    env = {"HOME": str(tmp_path / "worker-home")}
    transcript = Path(env["HOME"]) / ".claude" / "projects" / "-repo-a" / "main.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.touch()

    supervision.os.utime(transcript, ns=(1_999_999_999, 1_999_999_999))
    assert supervision.transcript_mtime(Path("/repo/a"), since=2, env=env) is None

    supervision.os.utime(transcript, ns=(2_000_000_000, 2_000_000_000))
    assert supervision.transcript_mtime(Path("/repo/a"), since=2, env=env) == 2_000_000_000


def test_sample_workers_keeps_only_worker_sessions(fake_run: FakeRun, tmp_path: Path) -> None:
    """Group multiple panes across repositories, exclude supervisor, distinguish dead panes from vanished sessions."""
    write_proc(tmp_path, 100, start=5000, utime=10, stime=2)
    write_proc(tmp_path, 300, start=6000, cutime=7)
    rows = [
        pane_row("$1", "sdd-feat-a", "%1", pid="100", activity="1000"),
        pane_row("$1", "sdd-feat-a", "%2", dead="1", pid="", activity="1000"),
        pane_row("$2", "sdd-feat-b", "%3", dead="1", pid="", activity="2000", path="/repo/b"),
        pane_row("$3", "parrot-supervision", "%4", pid="100", activity="3000", path="/repo/s"),
        pane_row("$4", "shell", "%5", pid="100", activity="3000", path="/repo/x"),
        pane_row("$5", "sdd-feat-c", "%6", pid="300", activity="4000", path="/other/c"),
    ]
    fake_run.expect(LIST_ARGV, stdout="\n".join(rows) + "\n")

    samples = supervision.sample_workers(fake_run, proc_root=tmp_path)
    fake_run.assert_drained()

    assert fake_run.calls == [LIST_ARGV]
    assert [sample.session_id for sample in samples] == ["$1", "$2", "$5"]
    first, dead_only, other = samples
    assert first.name == "sdd-feat-a"
    assert first.path == Path("/repo/a")
    assert dict(first.panes) == {"%1": (100, 5000, 1000, 12)}
    assert first.dead_pane_ids == ("%2",)
    assert dead_only.panes == {}
    assert dead_only.dead_pane_ids == ("%3",)
    assert dict(other.panes) == {"%6": (300, 6000, 4000, 7)}


def test_transcript_lookup(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve the worktree slug, scan subagents and restart on either source change."""
    worktree = tmp_path / "work tree_v2.á"
    worktree.mkdir()
    session_path = tmp_path / "alias"
    session_path.symlink_to(worktree)
    slug = "".join(char if char.isascii() and char.isalnum() else "-" for char in str(worktree.resolve()))
    env = {"HOME": str(tmp_path / "worker-home")}
    project = Path(env["HOME"]) / ".claude" / "projects" / slug
    assert supervision.transcript_mtime(session_path, since=0, env=env) is None
    project.mkdir(parents=True)
    assert supervision.transcript_mtime(session_path, since=0, env=env) is None

    write_proc(tmp_path, 100)
    row = pane_row("$1", "sdd-feat-a", "%1", path=str(session_path))
    fake_run.expect(LIST_ARGV, stdout=row)
    [without] = supervision.sample_workers(fake_run, proc_root=tmp_path, env=env)
    assert without.transcript_mtime is None

    main = project / "main.jsonl"
    subagent = project / "session" / "subagents" / "agent.jsonl"
    subagent.parent.mkdir(parents=True)
    watched_files = (main, subagent, project / "unrelated.log")
    for path, stamp in zip(watched_files, (1_000_000_001, 2_000_000_002, 3_000_000_003), strict=True):
        path.touch()
        supervision.os.utime(path, ns=(stamp, stamp))

    fake_run.expect(LIST_ARGV, stdout=row)
    [with_transcript] = supervision.sample_workers(fake_run, proc_root=tmp_path, env=env)
    assert with_transcript.transcript_mtime == 2_000_000_002
    assert supervision.transcript_mtime(session_path, since=0) is None  # The explicitly supplied HOME differs.

    last_active = {"$1": 0.0}
    for before, after, now in ((without, with_transcript, 30.0), (with_transcript, without, 60.0)):
        assert supervision.observe(last_active, {"$1": before}, [after], now=now, elapsed=30.0) == {"$1": None}
        assert last_active == {"$1": now}

    real_stat = Path.stat

    def vanished(path: Path, *, follow_symlinks: bool = True) -> supervision.os.stat_result:
        """Simulate a transcript removed after listing and before stat."""
        if path == subagent:
            path.unlink()
        return real_stat(path, follow_symlinks=follow_symlinks)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "stat", vanished)
        assert supervision.transcript_mtime(session_path, since=0, env=env) == 1_000_000_001

    def unreadable(path: Path, *, follow_symlinks: bool = True) -> supervision.os.stat_result:
        """Simulate an inaccessible transcript independent of test-user privileges."""
        if path == main:
            raise PermissionError("transcript metadata is unreadable")
        return real_stat(path, follow_symlinks=follow_symlinks)

    fake_run.expect(LIST_ARGV, stdout=row)
    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "stat", unreadable)
        with pytest.raises(OSError, match="transcript metadata is unreadable"):
            supervision.sample_workers(fake_run, proc_root=tmp_path, env=env)
    fake_run.assert_drained()


def test_listing_forces_utf8_on_the_default_server() -> None:
    """The tab-separated format must survive a watcher started without a UTF-8 locale."""
    assert LIST_ARGV[:4] == ("tmux", "-u", "-L", "default")


def test_sample_workers_empty_listing_is_complete_absence(fake_run: FakeRun, tmp_path: Path) -> None:
    """A successful empty listing is the only way to observe zero workers."""
    fake_run.expect(LIST_ARGV, stdout="")
    assert supervision.sample_workers(fake_run, proc_root=tmp_path) == []


def test_sample_workers_ignores_only_non_worker_rows(fake_run: FakeRun, tmp_path: Path) -> None:
    """A non-worker session with a well-formed row is skipped, not treated as malformed."""
    fake_run.expect(LIST_ARGV, stdout=pane_row("$4", "shell", "%5", pid="", dead="1") + "\n")
    assert supervision.sample_workers(fake_run, proc_root=tmp_path) == []


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(subprocess.TimeoutExpired(LIST_ARGV, 5), id="timeout"),
        pytest.param(OSError("tmux vanished"), id="os-error"),
    ],
)
def test_sample_workers_raises_on_runner_failure(fake_run: FakeRun, tmp_path: Path, error: BaseException) -> None:
    """Timeouts and runner errors become OSError, never an empty result."""
    fake_run.expect(LIST_ARGV, error=error)
    with pytest.raises(OSError):
        supervision.sample_workers(fake_run, proc_root=tmp_path)


def test_sample_workers_raises_on_nonzero_exit(fake_run: FakeRun, tmp_path: Path) -> None:
    """A failed tmux listing, such as no server, is not evidence of absence."""
    fake_run.expect(LIST_ARGV, returncode=1, stdout="")
    with pytest.raises(OSError):
        supervision.sample_workers(fake_run, proc_root=tmp_path)


BAD_LISTINGS = {
    "six-fields": "\t".join(("$1", "sdd-feat-a", "/repo/a", "%1", "0", "100")),
    "extra-field": GOOD_ROW + "\textra",
    "blank-line": GOOD_ROW + "\n\n",
    "bad-session-id": pane_row("1", "sdd-feat-a", "%1"),
    "bad-pane-id": pane_row("$1", "sdd-feat-a", "1"),
    "dead-flag-yes": pane_row("$1", "sdd-feat-a", "%1", dead="yes"),
    "pid-not-digits": pane_row("$1", "sdd-feat-a", "%1", pid="12x"),
    "zero-pid": pane_row("$1", "sdd-feat-a", "%1", pid="0"),
    "activity-empty": pane_row("$1", "sdd-feat-a", "%1", activity=""),
    "relative-path": pane_row("$1", "sdd-feat-a", "%1", path="repo"),
    "duplicate-pane": GOOD_ROW + "\n" + pane_row("$2", "sdd-feat-b", "%1"),
    "same-session-two-names": GOOD_ROW + "\n" + pane_row("$1", "sdd-feat-z", "%2"),
}


@pytest.mark.parametrize("listing", list(BAD_LISTINGS.values()), ids=list(BAD_LISTINGS))
def test_sample_workers_rejects_malformed_rows(fake_run: FakeRun, tmp_path: Path, listing: str) -> None:
    """Every near-miss worker row raises OSError; a mistyped row can never erase a worker."""
    write_proc(tmp_path, 100, start=5000)
    fake_run.expect(LIST_ARGV, stdout=listing)
    with pytest.raises(OSError):
        supervision.sample_workers(fake_run, proc_root=tmp_path)


def test_tree_cpu_ticks_sums_descendants(tmp_path: Path) -> None:
    """Sum parent, child and grandchild, exclude unrelated PIDs and reject unreadable required data."""
    write_proc(tmp_path, 100, start=1000, utime=10, stime=5)
    write_proc(tmp_path, 101, ppid=100, start=1100, utime=20, stime=1, cutime=4)
    write_proc(tmp_path, 102, ppid=101, start=1200, utime=7, stime=3)
    write_proc(tmp_path, 900, ppid=1, start=1050, utime=500)  # unrelated

    assert supervision.tree_cpu_ticks(100, proc_root=tmp_path) == (10 + 5) + (20 + 1 + 4) + (7 + 3)


def test_tree_cpu_ticks_skips_a_process_exiting_mid_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ESRCH from an unrelated exiting process must not discard the whole poll."""
    write_proc(tmp_path, 100, start=5000, utime=10)
    write_proc(tmp_path, 999, start=5001)
    real_read_text = Path.read_text

    def read_text(path: Path, *args: object, **kwargs: object) -> str:
        if path.parent.name == "999":
            raise ProcessLookupError(3, "No such process")
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    assert supervision.tree_cpu_ticks(100, proc_root=tmp_path) == 10


def test_tree_cpu_ticks_tolerates_non_utf8_process_name(tmp_path: Path) -> None:
    """A command name that is not valid UTF-8 never fails the scan (issue:c12173930dcc)."""
    write_proc(tmp_path, 100, start=1000, utime=10)
    write_proc(tmp_path, 900, ppid=1, start=1050, utime=500)  # unrelated
    for pid in (100, 900):
        record = tmp_path / str(pid) / "stat"
        record.write_bytes(record.read_bytes().replace(b"(bash)", b"(\xff\xfe) x)"))

    assert supervision.tree_cpu_ticks(100, proc_root=tmp_path) == 10
    assert supervision._start_ticks(tmp_path, 100) == 1000


def test_tree_cpu_ticks_rejects_missing_root(tmp_path: Path) -> None:
    """A missing root is unreadable required data, never zero."""
    write_proc(tmp_path, 900, ppid=1, start=1050, utime=500)
    with pytest.raises(OSError):
        supervision.tree_cpu_ticks(100, proc_root=tmp_path)


def test_tree_cpu_ticks_rejects_malformed_stat(tmp_path: Path) -> None:
    """A truncated record raises instead of undercounting the tree."""
    write_proc(tmp_path, 100, start=1000)
    (tmp_path / "100" / "stat").write_text("100 (bash) S 1 2")
    with pytest.raises(OSError):
        supervision.tree_cpu_ticks(100, proc_root=tmp_path)


def test_tree_cpu_ticks_rejects_inconsistent_ancestry(tmp_path: Path) -> None:
    """A child that started before its parent means the PID was reused under it."""
    write_proc(tmp_path, 100, start=2000)
    write_proc(tmp_path, 101, ppid=100, start=1500)
    with pytest.raises(OSError):
        supervision.tree_cpu_ticks(100, proc_root=tmp_path)


def test_tree_cpu_ticks_retries_once_then_succeeds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tree that changes during the first attempt is sampled again."""
    write_proc(tmp_path, 100, start=1000, utime=1)
    real_scan = supervision._scan
    calls = {"count": 0}

    def flaky_scan(root: Path) -> dict:
        calls["count"] += 1
        if calls["count"] == 2:  # second scan of the first attempt sees a child reaped in between
            write_proc(root, 100, start=1000, utime=1, cutime=9)
        return real_scan(root)

    monkeypatch.setattr(supervision, "_scan", flaky_scan)
    assert supervision.tree_cpu_ticks(100, proc_root=tmp_path) == 1 + 9


def test_tree_cpu_ticks_fails_when_tree_never_settles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tree that keeps changing after the retry raises OSError."""
    write_proc(tmp_path, 100, start=1000)
    real_scan = supervision._scan
    counter = {"value": 0}

    def churning_scan(root: Path) -> dict:
        counter["value"] += 1
        write_proc(root, 100, start=1000, cutime=counter["value"])
        return real_scan(root)

    monkeypatch.setattr(supervision, "_scan", churning_scan)
    with pytest.raises(OSError):
        supervision.tree_cpu_ticks(100, proc_root=tmp_path)


@pytest.mark.usefixtures("clock_100")
def test_reaped_child_cpu_counts(tmp_path: Path) -> None:
    """At 100 ticks/s a reaped child's 165 ticks over 30 s exceed 150. A live child transferring to waited totals is counted once."""
    write_proc(tmp_path, 100, start=1000)
    baseline = supervision.tree_cpu_ticks(100, proc_root=tmp_path)
    assert baseline == 0

    write_proc(tmp_path, 101, ppid=100, start=1100, utime=165)
    alive = supervision.tree_cpu_ticks(100, proc_root=tmp_path)
    assert alive == 165  # live child counted once, from its own fields

    remove_proc(tmp_path, 101)  # reaped: its 165 ticks move into the parent's cutime
    write_proc(tmp_path, 100, start=1000, cutime=165)
    reaped = supervision.tree_cpu_ticks(100, proc_root=tmp_path)
    assert reaped == 165  # counted once, not 330

    previous = {"$1": supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, baseline)}, ())}
    current = [supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, reaped)}, ())]
    last_active = {"$1": 0.0}
    signals = supervision.observe(last_active, previous, current, now=30.0, elapsed=30.0)
    assert signals == {"$1": "cpu"}  # 165 >= 150 over the 30 s window
    assert last_active == {"$1": 30.0}


@pytest.mark.usefixtures("clock_100")
def test_process_replacement_resets_window(tmp_path: Path) -> None:
    """Reused PID with new starttime, session name reuse and new pane each restart timing."""
    before = {"$1": supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 500)}, ())}
    last_active = {"$1": 0.0}

    # Same PID, new starttime, and a smaller counter: a replacement, not a regression.
    replaced = [supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 9000, 500, 0)}, ())]
    assert supervision.observe(last_active, before, replaced, now=30.0, elapsed=30.0) == {"$1": None}
    assert last_active == {"$1": 30.0}

    # Session name reused under a new session ID: starts a full window now, and the vanished $1 is dropped.
    reused_name = [supervision.WorkerSample("$7", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 0)}, ())]
    assert supervision.observe(
        last_active, {s.session_id: s for s in replaced}, reused_name, now=40.0, elapsed=10.0
    ) == {"$7": None}
    assert last_active == {"$7": 40.0}

    # A new pane in an existing session restarts that session's window.
    grown = [
        supervision.WorkerSample("$7", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 0), "%9": (200, 50, 500, 0)}, ())
    ]
    assert supervision.observe(last_active, {"$7": reused_name[0]}, grown, now=50.0, elapsed=10.0) == {"$7": None}
    assert last_active == {"$7": 50.0}


@pytest.mark.usefixtures("clock_100")
def test_observe_output_signal_resets_quiet_window(tmp_path: Path) -> None:
    """Changed window activity resets monotonic quiet time. Wall-clock jumps cannot shorten quiet or grace."""
    first = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 0)}, ())
    last_active: dict[str, float] = {}
    assert supervision.observe(last_active, {}, [first], now=0.0, elapsed=30.0) == {"$1": None}
    assert last_active == {"$1": 0.0}

    second = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 520, 0)}, ())
    assert supervision.observe(last_active, {"$1": first}, [second], now=20.0, elapsed=20.0) == {"$1": "output"}
    assert last_active == {"$1": 20.0}
    assert not supervision.all_quiet(last_active, [second], now=40.0, quiet_seconds=30.0)
    assert supervision.all_quiet(last_active, [second], now=50.0, quiet_seconds=30.0)


@pytest.mark.usefixtures("clock_100")
@pytest.mark.parametrize("activity", [450, 520])
def test_redraw_does_not_reset_transcript_session(tmp_path: Path, activity: int) -> None:
    """Ignore redraws while honoring CPU and preferring transcript progress when both occur."""
    first = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 0)}, (), 100)
    redraw = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, activity, 0)}, (), 100)
    busy = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, activity, 150)}, (), 100)
    progress = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, activity, 300)}, (), 99)
    last_active = {"$1": 0.0}

    assert supervision.observe(last_active, {"$1": first}, [redraw], now=30.0, elapsed=30.0) == {"$1": None}
    assert supervision.all_quiet(last_active, [redraw], now=30.0, quiet_seconds=30.0)
    assert supervision.observe(last_active, {"$1": redraw}, [busy], now=60.0, elapsed=30.0) == {"$1": "cpu"}
    assert last_active == {"$1": 60.0}
    assert supervision.observe(last_active, {"$1": busy}, [progress], now=90.0, elapsed=30.0) == {"$1": "transcript"}
    assert last_active == {"$1": 90.0}


@pytest.mark.usefixtures("clock_100")
@pytest.mark.parametrize(("delta", "expected"), [(149, None), (150, "cpu"), (165, "cpu")])
def test_observe_cpu_signal_resets_quiet_window(tmp_path: Path, delta: int, expected: str | None) -> None:
    """tick delta at or above 5 % of 30 s at 100 Hz (150 ticks) gives `cpu`; below gives `None`."""
    first = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 1000)}, ())
    last_active = {"$1": 0.0}
    second = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 1000 + delta)}, ())

    assert supervision.observe(last_active, {"$1": first}, [second], now=30.0, elapsed=30.0) == {"$1": expected}
    assert last_active == ({"$1": 30.0} if expected else {"$1": 0.0})


@pytest.mark.usefixtures("clock_100")
def test_observe_new_worker_starts_full_window(tmp_path: Path) -> None:
    """a worker first seen now is not quiet, whatever its output age."""
    sample = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 1, 0)}, ())
    last_active: dict[str, float] = {}
    assert supervision.observe(last_active, {}, [sample], now=100.0, elapsed=30.0) == {"$1": None}
    assert last_active == {"$1": 100.0}
    assert not supervision.all_quiet(last_active, [sample], now=110.0, quiet_seconds=30.0)
    assert supervision.all_quiet(last_active, [sample], now=130.0, quiet_seconds=30.0)


@pytest.mark.usefixtures("clock_100")
def test_observe_rejects_invalid_poll_without_partial_update(tmp_path: Path) -> None:
    """A counter regression in one session leaves every baseline untouched."""
    previous = {
        "$1": supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 500, 0)}, ()),
        "$2": supervision.WorkerSample("$2", "sdd-b", tmp_path, {"%2": (200, 1000, 500, 900)}, ()),
    }
    last_active = {"$1": 0.0, "$2": 0.0}
    current = [
        supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 600, 0)}, ()),
        supervision.WorkerSample("$2", "sdd-b", tmp_path, {"%2": (200, 1000, 500, 10)}, ()),
    ]
    with pytest.raises(OSError):
        supervision.observe(last_active, previous, current, now=30.0, elapsed=30.0)
    assert last_active == {"$1": 0.0, "$2": 0.0}


@pytest.mark.usefixtures("clock_100")
@pytest.mark.parametrize("elapsed", [0.0, -1.0, float("nan")])
def test_observe_rejects_nonpositive_elapsed(tmp_path: Path, elapsed: float) -> None:
    """Zero, negative or undefined elapsed time cannot be compared against a busy threshold."""
    sample = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 1, 0)}, ())
    with pytest.raises(OSError):
        supervision.observe({}, {}, [sample], now=30.0, elapsed=elapsed)


@pytest.mark.usefixtures("clock_100")
def test_observe_drops_vanished_and_ignores_dead_panes(tmp_path: Path) -> None:
    """Vanished sessions leave active tracking; dead-only sessions cannot signal or block."""
    previous = {"$1": supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 1, 0)}, (), 100)}
    last_active = {"$1": 0.0, "$9": 0.0}
    current = [supervision.WorkerSample("$1", "sdd-a", tmp_path, {}, ("%1",), 101)]
    assert supervision.observe(last_active, previous, current, now=40.0, elapsed=40.0) == {"$1": None}
    assert last_active == {"$1": 0.0}
    assert supervision.all_quiet(last_active, current, now=40.0, quiet_seconds=30.0)


def test_all_quiet_requires_every_worker(tmp_path: Path) -> None:
    """one active worker blocks; dead pane and no workers count as quiet."""
    quiet = supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 1, 0)}, ())
    busy = supervision.WorkerSample("$2", "sdd-b", tmp_path, {"%2": (200, 1000, 1, 0)}, ())
    dead = supervision.WorkerSample("$3", "sdd-c", tmp_path, {}, ("%3",))
    last_active = {"$1": 0.0, "$2": 90.0}

    assert not supervision.all_quiet(last_active, [quiet, busy], now=100.0, quiet_seconds=30.0)
    assert not supervision.all_quiet(last_active, [quiet, busy, dead], now=110.0, quiet_seconds=30.0)
    assert supervision.all_quiet(last_active, [quiet, busy, dead], now=120.0, quiet_seconds=30.0)
    assert supervision.all_quiet(last_active, [quiet], now=100.0, quiet_seconds=30.0)
    assert supervision.all_quiet({"$3": 0.0}, [dead], now=0.0, quiet_seconds=30.0)
    assert supervision.all_quiet({}, [], now=0.0, quiet_seconds=30.0)
    assert not supervision.all_quiet({}, [quiet], now=100.0, quiet_seconds=30.0)


def git_argv(worktree: Path) -> tuple[str, ...]:
    """The repository probe the report issues for one worktree."""
    return ("git", "-C", str(worktree), "rev-parse", "--path-format=absolute", "--git-common-dir")


def identity_argv(pane_id: str) -> tuple[str, ...]:
    """The pane identity probe."""
    return (*supervision._TMUX, "display-message", "-p", "-t", pane_id, supervision._PANE_IDENTITY)


def capture_argv(pane_id: str) -> tuple[str, ...]:
    """The bounded pane capture."""
    return (*supervision._TMUX, "capture-pane", "-p", "-t", pane_id, "-S", "-20")


def worktree_report(
    worktree: Path,
    statuses: Sequence[str] = (),
    *,
    flow_type: str = "feature",
    branch: str = "feat-FEAT-1-a",
    **health: object,
) -> worktree_status.WorktreeReport:
    """Build one discovery result without touching Git or proc."""
    return worktree_status.WorktreeReport(
        feature_slug="a",
        flow_type=flow_type,
        worktree_path=str(worktree),
        branch=branch,
        health=worktree_status.WorktreeHealth(**health),
        tasks=[worktree_status.WorktreeTaskStatus(id=f"TASK-{i}", status=s) for i, s in enumerate(statuses)],
        index_found=bool(statuses),
    )


def stub_discovery(monkeypatch: pytest.MonkeyPatch, reports: list) -> list[Path]:
    """Replace discovery in its defining module and record the scanned repositories."""
    scanned: list[Path] = []

    def discover(repo_root: Path) -> list:
        scanned.append(repo_root)
        return reports

    monkeypatch.setattr(worktree_status, "discover_worktree_reports", discover)
    return scanned


def gone_worker(worktree: Path, session_id: str = "$1", name: str = "sdd-a") -> supervision.WorkerSample:
    """A worker whose panes must never be captured."""
    return supervision.WorkerSample(session_id, name, worktree, {"%1": (100, 1000, 500, 0)}, ())


def report_for(fake_run: FakeRun, worktree: Path) -> dict[str, object]:
    """Report one vanished worker, so only the repository probe runs."""
    fake_run.expect(git_argv(worktree), stdout="/repo/.git\n")
    return supervision.worker_report(gone_worker(worktree), vanished=True, quiet_seconds=None, run=fake_run)


def write_brief(worktree: Path, slug: str, key: str, index: str) -> None:
    """Write one brief and its index text inside a worktree."""
    briefs = worktree / "sdd" / "briefs"
    briefs.mkdir(parents=True, exist_ok=True)
    (briefs / f"{slug}.brief.md").write_text(f"---\nkind: brief\nslug: {slug}\nkey: {key}\n---\nBody\n")
    (briefs / f"{slug}.index.json").write_text(index)


def brief_index(slug: str, *statuses: str) -> str:
    """Serialize a minimal brief index."""
    return json.dumps({"type": "brief", "feature": slug, "tasks": [{"status": status} for status in statuses]})


@pytest.mark.parametrize(
    ("statuses", "verdict", "counts"),
    [
        (("done", "done-with-issues"), "finished", (2, 2)),
        (("done", "in-progress"), "unfinished", (1, 2)),
        (("done", "blocked"), "unfinished", (1, 2)),
        ((), "unknown", (None, None)),
    ],
)
def test_worker_report_verdicts(
    fake_run: FakeRun,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    statuses: tuple[str, ...],
    verdict: str,
    counts: tuple[int | None, int | None],
) -> None:
    """finished / unfinished / unknown from the worktree's feature index."""
    scanned = stub_discovery(monkeypatch, [worktree_report(tmp_path, statuses, dirty_count=3)])

    report = report_for(fake_run, tmp_path)

    fake_run.assert_drained()
    assert scanned == [Path("/repo")]
    assert report["verdict"] == verdict
    assert (report["tasks_done"], report["tasks_total"]) == counts
    assert (report["health"], report["dirty_count"]) == ("dirty", 3)
    assert (report["name"], report["worktree"], report["presence"]) == ("sdd-a", str(tmp_path), "vanished")
    assert report["quiet_seconds"] is None
    assert report["last_lines"] == "unavailable"


@pytest.mark.parametrize(
    ("index", "verdict"),
    [
        (brief_index("add-thing", "done"), "finished"),
        (brief_index("add-thing", "pending"), "unfinished"),
        (brief_index("add-thing"), "unknown"),
        (brief_index("other", "done"), "unknown"),
        ("{not json", "unknown"),
    ],
)
def test_worker_report_brief_index_fallback(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, index: str, verdict: str
) -> None:
    """A brief worktree uses only its own index, never another brief merged into the tree."""
    write_brief(tmp_path, "add-thing", "abc123", index)
    write_brief(tmp_path, "thing", "zzz999", brief_index("thing", "done"))
    stub_discovery(monkeypatch, [worktree_report(tmp_path, flow_type="non-sdd", branch="fix-abc123-add-thing")])

    assert report_for(fake_run, tmp_path)["verdict"] == verdict


def test_worker_report_without_matching_brief_is_unknown(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finished brief of another branch never supplies a verdict; unknown health is not clean."""
    write_brief(tmp_path, "thing", "zzz999", brief_index("thing", "done"))
    other = worktree_report(tmp_path, flow_type="non-sdd", branch="fix-abc123-add-thing", dirty_unknown=True)
    stub_discovery(monkeypatch, [other])

    report = report_for(fake_run, tmp_path)

    assert report["verdict"] == "unknown"
    assert (report["health"], report["dirty_count"]) == ("unavailable", None)


@pytest.mark.parametrize("failure", ["git", "discovery", "no-match"])
def test_worker_report_survives_unavailable_metadata(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """Missing Git metadata, failing discovery or no matching worktree leave an unknown verdict."""
    stub_discovery(monkeypatch, [worktree_report(tmp_path / "elsewhere", ("done",))])
    if failure == "discovery":

        def broken(repo_root: Path) -> list:
            raise OSError("scan failed")

        monkeypatch.setattr(worktree_status, "discover_worktree_reports", broken)
    fake_run.expect(git_argv(tmp_path), stdout="/repo/.git\n", returncode=128 if failure == "git" else 0)

    report = supervision.worker_report(gone_worker(tmp_path), vanished=True, quiet_seconds=5.0, run=fake_run)

    fake_run.assert_drained()
    assert (report["verdict"], report["health"], report["tasks_total"]) == ("unknown", "unavailable", None)


@pytest.mark.parametrize(
    ("identity", "captured"),
    [
        ("$1\tsdd-a\t%1\t0\t100\n", True),
        ("$1\tsdd-a\t%1\t0\t999\n", False),  # pane respawned with a replacement process
        ("$4\tsdd-a\t%1\t0\t100\n", False),  # pane ID now belongs to another session
        ("$1\tsdd-z\t%1\t0\t100\n", False),  # IDs reused by a restarted server
        ("\t\t\t\t\n", False),
    ],
)
def test_worker_report_captures_only_the_sampled_pane(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, identity: str, captured: bool
) -> None:
    """Surviving panes give at most 20 lines; a replacement pane is never read."""
    stub_discovery(monkeypatch, [])
    fake_run.expect(git_argv(tmp_path), stdout="/repo/.git\n")
    fake_run.expect(identity_argv("%1"), stdout=identity)
    if captured:
        fake_run.expect(capture_argv("%1"), stdout="".join(f"line {i}\n" for i in range(30)) + "\n\n")

    report = supervision.worker_report(gone_worker(tmp_path), vanished=False, quiet_seconds=1.0, run=fake_run)

    fake_run.assert_drained()
    expected = [f"line {i}" for i in range(10, 30)] if captured else "unavailable"
    assert report["last_lines"] == {"%1": expected}
    assert report["presence"] == "live"


def test_worker_report_captures_a_dead_pane(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A retained failed pane still shows its output; a failed capture is explicit."""
    stub_discovery(monkeypatch, [])
    dead = supervision.WorkerSample("$1", "sdd-a", tmp_path, {}, ("%1", "%2"))
    fake_run.expect(git_argv(tmp_path), stdout="/repo/.git\n")
    fake_run.expect(identity_argv("%1"), stdout="$1\tsdd-a\t%1\t1\t\n")
    fake_run.expect(capture_argv("%1"), stdout="Traceback\n")
    fake_run.expect(identity_argv("%2"), stdout="$1\tsdd-a\t%2\t1\t\n")
    fake_run.expect(capture_argv("%2"), error=subprocess.TimeoutExpired("tmux", 5))

    report = supervision.worker_report(dead, vanished=False, quiet_seconds=None, run=fake_run)

    fake_run.assert_drained()
    assert report["presence"] == "dead"
    assert report["last_lines"] == {"%1": ["Traceback"], "%2": "unavailable"}


def test_vanished_workers_remain_in_report(fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """History survives the last worker's exit; one discovery per repository per report."""
    first, second = tmp_path / "a", tmp_path / "b"
    scanned = stub_discovery(
        monkeypatch, [worktree_report(first, ("done",)), worktree_report(second, ("done", "pending"))]
    )
    history = {"$1": gone_worker(first), "$2": gone_worker(second, "$2", "sdd-b")}

    for attempt in range(2):
        fake_run.expect(git_argv(first), stdout="/repo/.git\n")
        fake_run.expect(git_argv(second), stdout="/repo/.git\n")
        path = supervision.write_report(
            history, set(), {"$1": 1800.0}, wall_now=float(attempt), run=fake_run, directory=tmp_path
        )

    fake_run.assert_drained()  # no tmux call: vanished panes are never captured
    assert scanned == [Path("/repo"), Path("/repo")]
    assert path.name == "report-19700101T000001000000Z.md"
    assert path.stat().st_mode & 0o777 == 0o600
    text = path.read_text()
    first_section, second_section = text.split("## ")[1:]
    for expected in ("sdd-a (session $1)", f"Worktree: {first}", "Presence: vanished", "Tasks done/total: 1/1"):
        assert expected in first_section
    for expected in ("Verdict: finished", "Tree health: clean", "Quiet time: 1800 s", "Last output: unavailable"):
        assert expected in first_section
    for expected in ("sdd-b (session $2)", "Tasks done/total: 1/2", "Verdict: unfinished", "Quiet time: unavailable"):
        assert expected in second_section
    assert sorted(entry.name for entry in tmp_path.iterdir()) == [
        "report-19700101T000000000000Z.md",
        "report-19700101T000001000000Z.md",
    ]


def test_write_report_marks_present_workers_and_indents_output(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Current sessions are captured and pane text cannot forge a report section."""
    stub_discovery(monkeypatch, [])
    fake_run.expect(git_argv(tmp_path), stdout="/repo/.git\n")
    fake_run.expect(identity_argv("%1"), stdout="$1\tsdd-a\t%1\t0\t100\n")
    fake_run.expect(capture_argv("%1"), stdout="## forged\n")

    path = supervision.write_report(
        {"$1": gone_worker(tmp_path)}, {"$1"}, {}, wall_now=0.0, run=fake_run, directory=tmp_path
    )

    text = path.read_text()
    assert "Presence: live" in text
    assert "\n      ## forged" in text
    assert "\n## forged" not in text


@pytest.mark.parametrize("step", ["mkstemp", "fsync", "replace"])
def test_report_failure_prevents_suspend(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str, watch_host: "Host"
) -> None:
    """A failed private report write raises, leaves no file and dispatches nothing."""
    stub_discovery(monkeypatch, [])
    fake_run.expect(git_argv(tmp_path), stdout="/repo/.git\n")
    report_dir = tmp_path / "reports"
    report_dir.mkdir()

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as scoped:
        scoped.setattr(supervision.tempfile if step == "mkstemp" else supervision.os, step, fail)
        with pytest.raises(OSError, match="disk full"):
            supervision.write_report(
                {"$1": gone_worker(tmp_path)}, set(), {}, wall_now=0.0, run=fake_run, directory=report_dir
            )

    assert list(report_dir.iterdir()) == []
    assert supervision.SUSPEND_COMMAND not in fake_run.calls

    # State writes also use replace and fsync. Inject the failure only during report generation.
    original = supervision.write_report

    def failed_report(*args: object, **kwargs: object) -> Path:
        with monkeypatch.context() as scoped:
            scoped.setattr(supervision.tempfile if step == "mkstemp" else supervision.os, step, fail)
            return original(*args, **kwargs)

    monkeypatch.setattr(supervision, "write_report", failed_report)
    result = run_watch(watch_host, monkeypatch)
    assert result == 1
    assert watch_host.state() is None
    assert list(watch_host.directory.glob("report-*.md")) == []
    assert supervision.SUSPEND_COMMAND not in watch_host.calls


WATCHER_PID = 4242
CAN_SUSPEND = supervision._CAN_SUSPEND


class FakeClock:
    """Monotonic clock advanced only by the fake sleep, which also runs one scripted event per call."""

    def __init__(self) -> None:
        """Start at zero with no events."""
        self.now = 0.0
        self.events: list[Callable[[], object]] = []

    def __call__(self) -> float:
        """Return the fake time."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """Advance time, then run the next event. The control lock must be free while sleeping."""
        self.now += seconds
        if self.events:
            self.events.pop(0)()


class Host:
    """Strict stateful double of tmux, logind and proc for the control operations."""

    def __init__(self, root: Path) -> None:
        """One live worker, no watcher."""
        self.proc = root / "proc"
        self.env = {
            "HOME": str(root / "home"),
            "XDG_STATE_HOME": str(root / "state"),
            "PATH": "/usr/bin",
            "DISPLAY": "",
        }
        self.calls: list[tuple[str, ...]] = []
        self.workers = [pane_row("$1", "sdd-feat-a", "%1")]
        self.sessions: dict[str, list[str]] = {}
        self.killed: list[str] = []
        self.created: list[tuple[str, ...]] = []
        self.clock = FakeClock()
        self.wall_offset = 0.0
        self.can_suspend = 's "yes"\n'
        self.broken: set[str] = set()
        write_proc(self.proc, 100, start=5000)

    @property
    def directory(self) -> Path:
        """The private state directory."""
        return supervision.state_dir(self.env)

    def state(self) -> dict | None:
        """Read the published state."""
        path = self.directory / "state.json"
        return json.loads(path.read_text()) if path.exists() else None

    def add_watcher(self, session_id: str = "$9", pane_id: str = "%9", pid: int = WATCHER_PID) -> None:
        """Start a watcher pane and its proc entry."""
        self.sessions[session_id] = [session_id, "parrot-supervision", pane_id, "0", str(pid)]
        write_proc(self.proc, pid, start=7000)
        (self.proc / str(pid) / "cmdline").write_bytes(b"python\0-m\0parrot.sdd.scripts.supervision\0watch\0")

    def end(self, session_id: str) -> None:
        """Remove a session and its process."""
        row = self.sessions.pop(session_id)
        shutil.rmtree(self.proc / row[4])

    def __call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Answer exactly the known commands."""
        argv = tuple(argv)
        self.calls.append(argv)
        code, out, err = 0, "", ""
        if argv == CAN_SUSPEND:
            out = self.can_suspend
        elif argv == LIST_ARGV:
            if "workers-timeout" in self.broken:
                raise subprocess.TimeoutExpired(argv, 10)
            if "workers-failed" in self.broken:
                code = 1
            else:
                out = "".join(f"{row}\n" for row in self.workers)
        elif argv == supervision._LIST_SESSIONS:
            if "list" in self.broken:
                code, err = 1, "server exited unexpectedly"
            elif not self.sessions:
                code, err = 1, "no server running on /tmp/tmux-1000/default"
            else:
                out = "".join("\t".join(row) + "\n" for row in self.sessions.values())
        elif argv[:5] == (*supervision._TMUX, "new-session"):
            self.created.append(argv)
            self.add_watcher()
            out = "$9\t%9\n"
        elif argv[:5] == (*supervision._TMUX, "kill-session") and argv[5] == "-t":
            if "kill" in self.broken:
                code = 1
            else:
                self.killed.append(argv[6])
                self.end(argv[6])
        elif argv == supervision.SUSPEND_COMMAND:
            assert self.state()["phase"] == "suspending"
            if "suspend-timeout" in self.broken:
                raise subprocess.TimeoutExpired(argv, 10)
            if "suspend" in self.broken:
                code, err = 1, "denied by logind"
        elif argv[:2] == ("/usr/bin/notify-send", "SDD supervision"):
            assert Path(self.state()["report_path"]).is_file()
            if "notify" in self.broken:
                code = 1
        elif argv in (git_argv(Path("/repo/a")), git_argv(Path("/repo/b"))):
            out = "/repo/.git\n"
        elif argv in (identity_argv("%1"), identity_argv("%2")):
            for worker in self.workers:
                session, name, _, pane, dead, pid, *_ = worker.split("\t")
                if argv == identity_argv(pane):
                    out = "\t".join((session, name, pane, dead, pid)) + "\n"
                    break
        elif argv in (capture_argv("%1"), capture_argv("%2")):
            out = "idle prompt\n"
        else:
            raise AssertionError(f"unexpected argv {argv!r}")
        return subprocess.CompletedProcess(list(argv), code, out, err)

    def arm(self, **options: object) -> int:
        """Arm with test doubles."""
        values: dict = {"quiet_minutes": 30.0, "grace_seconds": 120.0, "dry_run": False}
        values.update(options)
        return supervision._arm(
            run=self,
            clock=self.clock,
            wall_clock=lambda: 0.0,
            sleep=self.clock.sleep,
            proc_root=self.proc,
            env=self.env,
            platform=values.pop("platform", "linux"),
            **values,
        )

    def claim(self, *, pid: int = WATCHER_PID, **options: object) -> object:
        """Claim as the child would, with the run ID arm forwarded."""
        values: dict = {"quiet_minutes": 30.0, "grace_seconds": 120.0, "dry_run": False}
        values.update(options)
        env = values.pop("env", None)
        if env is None:
            state = self.state()
            env = {**self.env, supervision._RUN_ID_ENV: state["run_id"] if state else "none"}
        return supervision._claim(
            run=self, wall_clock=lambda: 0.0, proc_root=self.proc, env=env, platform="linux", pid=pid, **values
        )

    def watching(self) -> str:
        """Arm with a child that acknowledges, and return the run ID."""
        self.clock.events.append(self.claim)
        assert self.arm() == 0
        return self.state()["run_id"]

    def cancel(self) -> int:
        """Cancel with test doubles."""
        return supervision._cancel(
            run=self,
            clock=self.clock,
            wall_clock=lambda: 0.0,
            sleep=self.clock.sleep,
            proc_root=self.proc,
            env=self.env,
            platform="linux",
        )

    def status(self, *, as_json: bool = False) -> int:
        """Read status with test doubles."""
        return supervision._status(as_json=as_json, run=self, proc_root=self.proc, env=self.env, platform="linux")

    def dispatch(self, run_id: str) -> bool:
        """Ask for dispatch permission as the watcher."""
        return supervision._begin_dispatch(self.directory, run_id, run=self, wall_clock=lambda: 0.0, pid=WATCHER_PID)


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Host:
    """A Linux host with every tool present."""
    monkeypatch.setattr(supervision.shutil, "which", lambda tool, path=None: f"/usr/bin/{tool}")
    return Host(tmp_path)


@pytest.mark.parametrize("marker", supervision.WORKER_MARKERS)
def test_preflight_refuses_worker_markers(host: Host, marker: str) -> None:
    """Each marker alone, even empty, refuses both arm and watch before any subprocess."""
    host.env[marker] = ""
    assert host.arm() == 2
    assert host.claim(env={**host.env, supervision._RUN_ID_ENV: "x"}) is None
    assert host.calls == []
    assert not Path(host.env["XDG_STATE_HOME"]).exists()


@pytest.mark.parametrize("failure", ["platform", "tmux", "systemctl", "busctl", "env", "logind", "probe"])
def test_preflight_refusals(host: Host, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """Non-Linux, a missing binary and unavailable logind refuse without launching."""
    monkeypatch.setattr(
        supervision.shutil, "which", lambda tool, path=None: None if tool == failure else f"/usr/bin/{tool}"
    )
    if failure == "logind":
        host.can_suspend = 's "challenge"\n'

    def run(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if failure == "probe":
            raise subprocess.TimeoutExpired(argv, 10)
        return host(argv)

    platform = "darwin" if failure == "platform" else "linux"
    assert supervision.preflight(run, env=host.env, platform=platform) is not None
    if failure != "probe":
        assert host.arm(platform=platform) == 2
    assert host.created == []


@pytest.mark.parametrize("case", ["collision", "no-worker", "dead-worker", "bad-poll", "unknown", "owner", "corrupt"])
def test_arm_refuses_when_armed_or_no_workers(host: Host, case: str) -> None:
    """Exit 2 and no session started."""
    if case == "collision":
        host.add_watcher()
    elif case == "no-worker":
        host.workers = []
    elif case == "dead-worker":
        host.workers = [pane_row("$1", "sdd-feat-a", "%1", dead="1", pid="")]
    elif case == "bad-poll":
        host.workers = ["garbage"]
    elif case == "unknown":
        host.broken.add("list")
    elif case == "owner":
        host.watching()
        host.sessions["$9"][1] = "renamed"
        host.created.clear()
    else:
        (host.directory / "state.json").write_text("{not json")
    assert host.arm() == 2
    assert host.created == []
    assert host.killed == []


@pytest.mark.parametrize(
    ("quiet", "grace"),
    [
        (0.0, 1.0),
        (-1.0, 1.0),
        (float("nan"), 1.0),
        (float("inf"), 1.0),
        (1.0, -1.0),
        (1.0, float("nan")),
        (1.0, float("inf")),
    ],
)
def test_invalid_durations(host: Host, quiet: float, grace: float) -> None:
    """Both launch paths reject bad durations before any side effect."""
    assert host.arm(quiet_minutes=quiet, grace_seconds=grace) == 2
    env = {**host.env, supervision._RUN_ID_ENV: "x"}
    assert host.claim(quiet_minutes=quiet, grace_seconds=grace, env=env) is None
    assert host.calls == []
    assert not Path(host.env["XDG_STATE_HOME"]).exists()


@pytest.mark.parametrize(
    "case", ["direct", "wrong-run", "wrong-pid", "options", "duplicate", "no-worker", "cancelling"]
)
def test_watch_requires_owned_launch(host: Host, case: str) -> None:
    """Unauthorized, replayed or unfit claims change no state and never dispatch."""
    attempts: list[object] = []

    def child() -> None:
        options: dict = {}
        if case == "direct":
            options["env"] = dict(host.env)
        elif case == "wrong-run":
            options["env"] = {**host.env, supervision._RUN_ID_ENV: "stale"}
        elif case == "wrong-pid":
            options["pid"] = WATCHER_PID + 1
        elif case == "options":
            options["dry_run"] = True
        elif case == "no-worker":
            host.workers = []
        elif case == "cancelling":
            state = host.state()
            state["phase"] = "cancelling"
            (host.directory / "state.json").write_text(json.dumps(state))
        elif case == "duplicate":
            assert host.claim() is not None
        before = (host.directory / "state.json").read_bytes()
        attempts.append(host.claim(**options))
        assert (host.directory / "state.json").read_bytes() == before

    host.clock.events.append(child)
    host.arm()
    assert attempts == [None]
    assert supervision.SUSPEND_COMMAND not in host.calls


def test_arm_handshake(host: Host, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Fresh state, forwarded environment, private files, and success output only after the acknowledgement."""
    stale = host.directory / "report-19700101T000000000000Z.md"
    stale.write_text("old")

    def child() -> None:
        assert host.state()["phase"] == "starting"
        assert "Supervisor armed" not in capsys.readouterr().out
        assert host.claim() is None

    host.clock.events.append(child)
    assert host.arm(dry_run=True) == 1  # the child claims without --dry-run, so it is refused
    assert host.killed == ["$9"]
    assert host.state() is None

    arm = supervision._arm

    def cli_arm(*, quiet_minutes: float, grace_seconds: float, dry_run: bool, run: supervision.Runner) -> int:
        """Bind the CLI launch to the temporary host."""
        return arm(
            quiet_minutes=quiet_minutes,
            grace_seconds=grace_seconds,
            dry_run=dry_run,
            run=run,
            clock=host.clock,
            wall_clock=lambda: 0.0,
            sleep=host.clock.sleep,
            proc_root=host.proc,
            env=host.env,
        )

    host.clock.events.append(lambda: host.claim(dry_run=True))
    with monkeypatch.context() as scoped:
        scoped.setattr(supervision, "_arm", cli_arm)
        scoped.setattr(supervision, "_run", host)
        assert supervision.main(["arm", "--dry-run"]) == 0
    out = capsys.readouterr().out
    for expected in ("sdd-feat-a", "30 min", "120 s", str(host.directory), "parrot sdd supervision cancel"):
        assert expected in out
    argv = host.created[-1]
    assert argv[:4] == ("tmux", "-u", "-L", "default")
    state = host.state()
    forwarded = [argv[i + 1] for i, item in enumerate(argv) if item == "-e"]
    assert f"XDG_STATE_HOME={host.env['XDG_STATE_HOME']}" in forwarded
    assert f"PARROT_SUPERVISION_RUN_ID={state['run_id']}" in forwarded
    assert "DISPLAY=" in forwarded and "PATH=/usr/bin" in forwarded
    assert argv[argv.index("watch") - 2 : argv.index("watch")] == ("-m", "parrot.sdd.scripts.supervision")
    assert (state["phase"], state["pid"], state["session_id"], state["pane_id"]) == ("watching", 4242, "$9", "%9")
    assert host.directory.stat().st_mode & 0o777 == 0o700
    for name in ("state.json", "control.lock"):
        assert (host.directory / name).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("death", ["timeout", "exit"])
def test_arm_cleans_up_only_its_launch(host: Host, death: str) -> None:
    """Silent or exiting children are revoked; unrelated sessions stay."""
    host.sessions["$2"] = ["$2", "sdd-feat-a", "%1", "0", "100"]
    if death == "exit":
        host.clock.events.append(lambda: host.end("$9"))
    assert host.arm() == 1
    assert host.killed == ([] if death == "exit" else ["$9"])
    assert list(host.sessions) == ["$2"]
    assert host.state() is None
    assert host.clock.now <= 11.0


def test_concurrent_arms_have_one_owner(host: Host) -> None:
    """Two threads racing on the stable lock start exactly one watcher."""
    results: list[int] = []
    barrier = threading.Barrier(2)

    def arm() -> None:
        barrier.wait()
        results.append(
            supervision._arm(
                quiet_minutes=30.0,
                grace_seconds=0.0,
                dry_run=False,
                run=host,
                sleep=lambda seconds: host.claim(grace_seconds=0.0),
                proc_root=host.proc,
                env=host.env,
                platform="linux",
            )
        )

    threads = [threading.Thread(target=arm) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == [0, 2]
    assert len(host.created) == 1


def test_cancel_serializes_with_dispatch(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel first prevents dispatch and writes; dispatch first makes cancel too late."""
    run_id = host.watching()
    directory = host.directory
    assert supervision._publish(directory, run_id, phase="grace") is True
    cancel = supervision._cancel
    with monkeypatch.context() as scoped:
        scoped.setattr(supervision, "_cancel", lambda: cancel(run=host, proc_root=host.proc, env=host.env))
        assert supervision.main(["cancel"]) == 0
    assert host.killed == ["$9"]
    assert host.dispatch(run_id) is False
    assert supervision._publish(directory, run_id, phase="watching") is False
    assert supervision._finish(directory, run_id) is False
    assert supervision._fail_suspend(directory, run_id, "x") is False
    assert host.state() is None

    run_id = host.watching()
    assert host.dispatch(run_id) is True
    assert host.dispatch(run_id) is False
    assert supervision._publish(directory, run_id, phase="watching") is False
    assert host.cancel() == 1
    assert host.state()["phase"] == "suspending"
    assert host.killed == ["$9"]
    assert supervision._finish(directory, run_id) is True
    assert host.state() is None


def test_cancel_during_startup(host: Host) -> None:
    """A launch cancelled before its child claims cannot be claimed, and arm reports failure."""
    claims: list[object] = []

    def interrupt() -> None:
        env = {**host.env, supervision._RUN_ID_ENV: host.state()["run_id"]}
        assert host.cancel() == 0
        claims.append(host.claim(env=env))

    host.clock.events.append(interrupt)
    assert host.arm() == 1
    assert claims == [None]
    assert host.state() is None
    assert host.killed == ["$9"]


@pytest.mark.parametrize("failure", ["kill", "unconfirmed", "renamed", "replaced", "unknown", "stateless"])
def test_cancel_refuses_unverified(host: Host, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """Kill failures, unconfirmed exits and ambiguous ownership return 1 and kill nothing unrelated."""
    run_id = host.watching()
    if failure == "kill":
        host.broken.add("kill")
    elif failure == "unconfirmed":
        monkeypatch.setattr(host, "end", lambda session_id: None)
    elif failure == "renamed":
        host.sessions["$9"][1] = "mine-now"
    elif failure == "replaced":
        host.sessions = {"$4": ["$4", "parrot-supervision", "%4", "0", "555"]}
    elif failure == "unknown":
        host.broken.add("list")
    else:
        (host.directory / "state.json").unlink()

    assert host.cancel() == 1
    if failure in ("kill", "unconfirmed"):
        assert host.state()["phase"] == "cancelling"
        assert host.dispatch(run_id) is False
    else:
        assert host.killed == []
        if failure != "stateless":
            assert host.state()["phase"] == "watching"
    if failure == "kill":  # a retry completes the cleanup
        host.broken.clear()
        assert host.cancel() == 0
        assert host.state() is None


def test_dispatch_needs_a_live_pane(host: Host) -> None:
    """An inconclusive pane probe at the deadline aborts instead of dispatching."""
    run_id = host.watching()
    host.broken.add("list")
    assert host.dispatch(run_id) is False
    assert host.state()["phase"] == "watching"


def test_status_and_cancel_handle_stale_state(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """Stale state is removed only on confirmed exit; an uncertain probe keeps it."""
    assert host.status(as_json=True) == 0
    assert capsys.readouterr().out == "null\n"
    assert host.cancel() == 0

    host.watching()
    capsys.readouterr()
    assert host.status() == 0
    out = capsys.readouterr().out
    assert "phase watching" in out and "sdd-feat-a ($1): live" in out and "last signal none" in out

    host.broken.add("list")
    for as_json in (False, True):
        assert host.status(as_json=as_json) == 1
        assert host.state() is not None
    host.broken.clear()

    host.end("$9")
    capsys.readouterr()
    assert host.status(as_json=True) == 0
    assert capsys.readouterr().out == "null\n"
    assert host.state() is None

    host.watching()
    host.end("$9")
    assert host.cancel() == 0
    assert host.state() is None

    host.watching()
    host.sessions["$9"][3] = "1"  # retained dead pane
    assert host.status() == 0
    assert host.state() is None and host.sessions == {}


def test_status_lists_closed_sessions_separately(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """A closed session is listed by name only, below the watched workers (issue:f8231a4a9f4d)."""
    run_id = host.watching()
    closed = {
        "session_id": "$2",
        "name": "sdd-feat-b",
        "path": "/repo/b",
        "presence": "vanished",
        "quiet_seconds": 0.0,
        "last_signal": "output",
    }
    assert supervision._publish(host.directory, run_id, workers=[closed, *host.state()["workers"]])
    capsys.readouterr()

    assert host.status() == 0
    out = capsys.readouterr().out

    assert "- sdd-feat-a ($1): live, quiet time unknown, last signal none\n" in out
    assert "Closed sessions (no longer watched):\n- sdd-feat-b ($2)\n" in out
    assert out.index("sdd-feat-a") < out.index("Closed sessions")
    assert "vanished" not in out and "quiet 0 s" not in out and "last signal output" not in out
    assert host.state()["workers"][0] == closed

    assert supervision._describe_workers({"workers": host.state()["workers"][1:]}) == [
        "- sdd-feat-a ($1): live, quiet time unknown, last signal none"
    ]


def test_failed_suspend_survives_status(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """Reads keep the evidence; cancel clears it and a rearm replaces it."""
    run_id = host.watching()
    report = str(host.directory / "report-x.md")
    assert supervision._publish(host.directory, run_id, report_path=report)
    assert host.dispatch(run_id)
    assert supervision._fail_suspend(host.directory, run_id, "Access denied")
    host.end("$9")
    capsys.readouterr()

    for as_json in (False, True, False, True):
        assert host.status(as_json=as_json) == 0
        out = capsys.readouterr().out
        assert "suspend-failed" in out and "Access denied" in out and report in out

    assert host.arm() == 1  # the old record cannot acknowledge the silent new child
    assert host.state() is None

    run_id = host.watching()
    assert host.state()["error"] is None
    assert host.dispatch(run_id)
    assert supervision._fail_suspend(host.directory, run_id, "again")
    host.end("$9")
    assert host.cancel() == 0
    assert host.state() is None


def test_arm_starts_watcher_without_worker_markers(host: Host) -> None:
    """The watcher command drops every worker marker the tmux server may hand down (issue:48331d46c0c9)."""
    host.watching()
    argv = host.created[-1]
    start = argv.index("env")
    expected = ["env"]
    for marker in supervision.WORKER_MARKERS:
        expected.extend(("-u", marker))
    expected.extend((supervision.sys.executable, "-m", "parrot.sdd.scripts.supervision", "watch"))

    assert list(argv[start : start + len(expected)]) == expected
    assert "-e" not in argv[start:]


def test_state_dir_fallback_and_symlink(tmp_path: Path) -> None:
    """A relative XDG_STATE_HOME is ignored; a symlinked state directory is refused."""
    env = {"HOME": str(tmp_path), "XDG_STATE_HOME": "relative"}
    assert supervision.state_dir(env) == tmp_path / ".local" / "state" / "parrot-sdd" / "supervision"
    (tmp_path / "x" / "parrot-sdd").mkdir(parents=True)
    (tmp_path / "x" / "parrot-sdd" / "supervision").symlink_to(tmp_path)
    with pytest.raises(OSError):
        supervision.state_dir({"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "x")})


@pytest.mark.parametrize(("key", "value"), [("session_id", "sdd-feat-a"), ("pane_id", "$1"), ("pid", True)])
def test_tampered_state_is_never_targeted(host: Host, key: str, value: object) -> None:
    """A state file naming anything but tmux IDs and a PID is rejected before any kill."""
    host.watching()
    state = host.state()
    state[key] = value
    (host.directory / "state.json").write_text(json.dumps(state))

    assert host.cancel() == 1
    assert host.status() == 1
    assert host.arm() == 2
    assert host.killed == []
    assert host.state() == state


@pytest.fixture
def watch_host(host: Host, monkeypatch: pytest.MonkeyPatch) -> Host:
    """Use the control fixture and keep report discovery off the host."""
    stub_discovery(monkeypatch, [worktree_report(Path("/repo/a"), ["done"])])
    return host


def run_watch(
    host: Host,
    monkeypatch: pytest.MonkeyPatch,
    *,
    grace: float = 15.0,
    dry_run: bool = False,
    cli: bool = False,
) -> int:
    """Launch with the real arm wiring, then run its child with fake clocks and commands."""
    with monkeypatch.context() as scoped:
        scoped.setattr(supervision, "_await_watching", lambda *args, **kwargs: 0)
        assert host.arm(quiet_minutes=0.5, grace_seconds=grace, dry_run=dry_run) == 0
    host.end("$9")
    host.add_watcher(pid=supervision.os.getpid())
    env = {**host.env, supervision._RUN_ID_ENV: host.state()["run_id"]}
    watch = supervision.watch

    def sleep(seconds: float) -> None:
        """Guard against a loop that fails to disarm in the scripted scenario."""
        assert 0 < seconds <= 30
        assert host.clock.now < 240
        host.clock.sleep(seconds)

    def child(*, quiet_minutes: float, grace_seconds: float, dry_run: bool, run: supervision.Runner) -> int:
        """Supply the controlled environment and clocks to the wired watcher."""
        return watch(
            quiet_minutes=quiet_minutes,
            grace_seconds=grace_seconds,
            dry_run=dry_run,
            run=run,
            clock=host.clock,
            wall_clock=lambda: host.wall_offset + host.clock.now,
            sleep=sleep,
            proc_root=host.proc,
            env=env,
        )

    if cli:
        with monkeypatch.context() as scoped:
            scoped.setattr(supervision, "_run", host)
            scoped.setattr(supervision, "watch", child)
            args = ["watch", "--quiet-minutes", "0.5", "--grace-seconds", str(grace)]
            if dry_run:
                args.append("--dry-run")
            return supervision.main(args)
    return child(quiet_minutes=0.5, grace_seconds=grace, dry_run=dry_run, run=host)


@pytest.mark.parametrize("phase", ["watching", "grace", "final"])
@pytest.mark.parametrize("failure", ["workers-failed", "workers-timeout", "row", "proc", "ticks", "transcript"])
def test_incomplete_poll_inhibits_suspend(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, phase: str, failure: str
) -> None:
    """A failed poll discards grace and restarts the live worker's full quiet window."""
    host = watch_host
    write_proc(host.proc, 100, start=5000, utime=10)
    recovery: list[float] = []
    project = Path(host.env["HOME"]) / ".claude" / "projects" / "-repo-a"

    def break_poll() -> None:
        if failure == "row":
            host.workers = ["$1\tsdd-feat-a"]
        elif failure == "proc":
            remove_proc(host.proc, 100)
        elif failure == "ticks":
            write_proc(host.proc, 100, start=5000, utime=9)
        elif failure == "transcript":
            project.parent.mkdir(parents=True)
            project.touch()  # A non-directory project path is a read error, not absence.
        else:
            host.broken.add(failure)

    def recover() -> None:
        state = host.state()
        assert state["phase"] == "observation-failed"
        assert state["error"]
        assert state["workers"][0]["quiet_seconds"] is None
        assert supervision.SUSPEND_COMMAND not in host.calls
        recovery.append(host.clock.now)
        host.broken.clear()
        if failure == "transcript":
            project.unlink()
        host.workers = [GOOD_ROW]
        write_proc(host.proc, 100, start=5000, utime=10)

    def check_restarted_window() -> None:
        assert host.state()["phase"] == "watching"
        assert host.state()["workers"][0]["quiet_seconds"] == 0

    grace = 45.0 if phase == "grace" else 15.0
    if phase != "watching":
        host.clock.events.append(lambda: None)
    host.clock.events.extend((break_poll, recover, check_restarted_window))
    assert run_watch(host, monkeypatch, grace=grace) == 0
    assert host.clock.now == recovery[0] + 30 + grace
    assert host.calls.count(supervision.SUSPEND_COMMAND) == 1


@pytest.mark.parametrize("grace", [0.0, 17.0])
@pytest.mark.parametrize("change", ["new-worker", "activity", "failed-poll"])
def test_final_poll_is_required(watch_host: Host, monkeypatch: pytest.MonkeyPatch, grace: float, change: str) -> None:
    """A new worker, activity or a failed poll at the deadline prevents dispatch."""
    host = watch_host

    def at_deadline() -> None:
        assert host.state()["phase"] == "grace"
        assert host.clock.now == 30 + max(grace, supervision._MIN_SAMPLE_SECONDS)
        if change == "new-worker":
            write_proc(host.proc, 200, start=6000)
            host.workers.append(pane_row("$2", "sdd-feat-b", "%2", pid="200", path="/repo/b"))
        elif change == "activity":
            host.workers = [pane_row("$1", "sdd-feat-a", "%1", activity="1001")]
        else:
            host.broken.add("workers-failed")

    def cancel() -> None:
        expected = "observation-failed" if change == "failed-poll" else "watching"
        assert host.state()["phase"] == expected
        assert host.cancel() == 0

    host.clock.events.extend((lambda: None, at_deadline, cancel))
    assert run_watch(host, monkeypatch, grace=grace) == 0
    assert host.state() is None
    assert supervision.SUSPEND_COMMAND not in host.calls


def test_final_interval_is_long_enough_for_cpu(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, clock_100: None
) -> None:
    """With zero grace one CPU tick in the final interval stays below the busy threshold (issue:b93f0985a823)."""
    host = watch_host

    def one_tick() -> None:
        assert host.state()["phase"] == "grace"
        assert host.clock.now == 30 + supervision._MIN_SAMPLE_SECONDS
        write_proc(host.proc, 100, start=5000, utime=1)

    host.clock.events.extend((lambda: None, one_tick))
    assert run_watch(host, monkeypatch, grace=0.0) == 0
    assert host.clock.now == 30 + supervision._MIN_SAMPLE_SECONDS
    assert host.calls.count(supervision.SUSPEND_COMMAND) == 1
    assert host.state() is None


def test_watch_suspends_once_and_disarms(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """Report precedes a best-effort notification and monotonic grace precedes one suspend."""
    host = watch_host
    host.broken.add("notify")

    def adjust_wall_clock() -> None:
        assert host.state()["phase"] == "grace"
        host.wall_offset = -300

    host.clock.events.extend((lambda: None, adjust_wall_clock))
    assert run_watch(host, monkeypatch, grace=120) == 0
    assert host.clock.now == 150
    assert host.calls.count(LIST_ARGV) == 7
    assert host.calls.count(supervision.SUSPEND_COMMAND) == 1
    assert host.state() is None
    (report,) = host.directory.glob("report-*.md")
    assert "Generated: 1970-01-01T00:00:30+00:00" in report.read_text()
    assert report.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("signal", ["output", "transcript"])
def test_watch_grace_aborts_when_worker_turns_active(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], signal: str
) -> None:
    """Progress during grace returns to watching and resets the recorded worker's quiet time."""
    host = watch_host
    transcript = Path(host.env["HOME"]) / ".claude" / "projects" / "-repo-a" / "main.jsonl"
    if signal == "transcript":
        transcript.parent.mkdir(parents=True)
        transcript.touch()
        supervision.os.utime(transcript, ns=(1_000_000_000, 1_000_000_000))

    def progress() -> None:
        assert host.state()["phase"] == "grace"
        if signal == "transcript":
            supervision.os.utime(transcript, ns=(2_000_000_000, 2_000_000_000))
        else:
            host.workers = [pane_row("$1", "sdd-feat-a", "%1", activity="1001")]

    def verify() -> None:
        state = host.state()
        assert state["phase"] == "watching"
        assert state["workers"][0]["quiet_seconds"] == 0
        assert state["workers"][0]["last_signal"] == signal
        assert host.status() == 0
        assert f"last signal {signal}" in capsys.readouterr().out
        assert host.cancel() == 0

    host.clock.events.extend((lambda: None, progress, verify))
    assert run_watch(host, monkeypatch, grace=120) == 0
    assert supervision.SUSPEND_COMMAND not in host.calls


def test_watch_dry_run_never_suspends(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """The watch CLI reports quiet workers and disarms without invoking the power manager."""
    host = watch_host
    assert run_watch(host, monkeypatch, dry_run=True, cli=True) == 0
    assert host.clock.now == 45
    assert host.state() is None
    assert len(list(host.directory.glob("report-*.md"))) == 1
    assert supervision.SUSPEND_COMMAND not in host.calls


@pytest.mark.parametrize("failure", ["suspend", "suspend-timeout"])
def test_watch_records_suspend_failure(watch_host: Host, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """An unsuccessful suspend remains disarmed and is visible in both status formats."""
    host = watch_host
    host.broken.add(failure)
    assert run_watch(host, monkeypatch) == 1
    assert host.calls.count(supervision.SUSPEND_COMMAND) == 1
    state = host.state()
    assert state["phase"] == "suspend-failed"
    expected_error = "denied by logind" if failure == "suspend" else "timed out"
    assert expected_error in state["error"]
    assert Path(state["report_path"]).is_file()
    assert host.status() == host.status(as_json=True) == 0
    assert host.state() == state


@pytest.mark.parametrize("launch_failure", [False, True])
def test_watch_dispatch_releases_lock_before_waiting(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, launch_failure: bool
) -> None:
    """The process starts once after the phase change and a late cancel can complete while it runs."""
    host = watch_host
    launches: list[tuple[str, ...]] = []

    class Process:
        """Double the host suspend process without launching any executable."""

        returncode = 0

        def __init__(self, argv: Sequence[str], **kwargs: object) -> None:
            """Confirm that the cancellation deadline is durable before process creation."""
            assert tuple(argv) == supervision.SUSPEND_COMMAND
            assert kwargs == {"stdout": subprocess.DEVNULL, "stderr": subprocess.PIPE, "text": True}
            assert host.state()["phase"] == "suspending"
            launches.append(tuple(argv))
            if launch_failure:
                raise OSError("cannot start systemctl")

        def __enter__(self) -> "Process":
            """Return the controlled process."""
            return self

        def __exit__(self, *exc: object) -> None:
            """Close the fake process context."""

        def communicate(self, *, timeout: float) -> tuple[None, str]:
            """Allow a competing cancellation to acquire the lock before this result arrives."""
            assert timeout == supervision._COMMAND_TIMEOUT_SECONDS
            results: list[int] = []
            cancel = threading.Thread(target=lambda: results.append(host.cancel()), daemon=True)
            cancel.start()
            cancel.join(timeout=2)
            assert results == [1]
            return None, ""

    monkeypatch.setattr(supervision.subprocess, "Popen", Process)
    assert run_watch(host, monkeypatch, cli=True) == int(launch_failure)
    assert launches == [supervision.SUSPEND_COMMAND]
    if launch_failure:
        assert host.state()["phase"] == "suspend-failed"
        assert "cannot start systemctl" in host.state()["error"]
    else:
        assert host.state() is None


@pytest.mark.parametrize("vanish_on", [30, 45])
def test_watch_reports_workers_that_vanish(watch_host: Host, monkeypatch: pytest.MonkeyPatch, vanish_on: int) -> None:
    """An empty listing can qualify and a departure at the deadline refreshes the report first."""
    host = watch_host
    if vanish_on == 45:
        host.clock.events.append(lambda: None)
    host.clock.events.append(host.workers.clear)
    assert run_watch(host, monkeypatch) == 0
    reports = sorted(host.directory.glob("report-*.md"))
    assert len(reports) == (2 if vanish_on == 45 else 1)
    assert host.clock.now > vanish_on
    if vanish_on == 45:
        assert host.clock.now == 45 + supervision._MIN_SAMPLE_SECONDS
    report = reports[-1].read_text()
    quiet = 30 if vanish_on == 45 else 0
    for line in ("sdd-feat-a (session $1)", "Presence: vanished", "Verdict: finished", f"Quiet time: {quiet} s"):
        assert line in report
    assert "Last output: unavailable" in report
    assert host.calls.count(capture_argv("%1")) == (1 if vanish_on == 45 else 0)


def test_report_is_written_without_the_control_lock(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """Status completes while a report is being generated (issue:1658d923370e)."""
    host = watch_host
    original = supervision.write_report
    results: list[int] = []

    def slow_report(*args: object, **kwargs: object) -> Path:
        """Require status to complete before report generation resumes."""
        reader = threading.Thread(target=lambda: results.append(host.status()), daemon=True)
        reader.start()
        reader.join(timeout=2)
        assert not reader.is_alive()
        return original(*args, **kwargs)

    monkeypatch.setattr(supervision, "write_report", slow_report)
    assert run_watch(host, monkeypatch) == 0
    assert results == [0]
    assert host.calls.count(supervision.SUSPEND_COMMAND) == 1


def test_cancel_during_report_discards_it(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run cancelled while its report is generated publishes nothing and deletes that report."""
    host = watch_host
    original = supervision.write_report
    results: list[int] = []

    def interrupted_report(*args: object, **kwargs: object) -> Path:
        """Revoke the watcher after the file exists and before it can publish grace."""
        path = original(*args, **kwargs)
        # A cancel may kill the watcher here, so nothing must be visible yet.
        assert list(host.directory.glob("report-*.md")) == []
        canceller = threading.Thread(target=lambda: results.append(host.cancel()), daemon=True)
        canceller.start()
        canceller.join(timeout=2)
        assert not canceller.is_alive()
        return path

    monkeypatch.setattr(supervision, "write_report", interrupted_report)
    assert run_watch(host, monkeypatch) == 0
    assert results == [0]
    assert host.state() is None
    assert list(host.directory.glob("report-*.md")) == []
    assert list(host.directory.glob(".report-*")) == []
    assert supervision.SUSPEND_COMMAND not in host.calls


def test_watch_failure_is_recorded_and_shown(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A watcher that fails leaves its reason in the state directory and status shows it (issue:426c3c865a1c)."""
    host = watch_host

    def failed_report(*args: object, **kwargs: object) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(supervision, "write_report", failed_report)
    assert run_watch(host, monkeypatch) == 1
    host.end("$9")  # the pane closes with the process
    assert host.state() is None

    record_path = host.directory / "last-failure.json"
    assert record_path.stat().st_mode & 0o777 == 0o600
    record = json.loads(record_path.read_text())
    assert record["schema_version"] == 1
    assert len(record["run_id"]) == 32
    assert "disk full" in record["message"]
    assert record["recorded_at"].endswith("+00:00")

    capsys.readouterr()
    assert host.status() == 0
    out = capsys.readouterr().out
    assert "Supervisor: not armed" in out
    assert f"Last watcher failure ({record['recorded_at']}): " in out
    assert "disk full" in out
    assert host.status(as_json=True) == 0
    assert capsys.readouterr().out == "null\n"


def test_arm_reports_the_watcher_reason_and_rearm_clears_it(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """arm prints the reason of its own watcher only, and a new launch deletes an older record."""

    def die_with(run_id_of: Callable[[], str]) -> Callable[[], None]:
        def child() -> None:
            supervision._record_failure(host.env, run_id_of(), ["no live sdd- worker session to watch"], lambda: 0.0)
            host.end("$9")

        return child

    host.clock.events.append(die_with(lambda: host.state()["run_id"]))
    assert host.arm() == 1
    assert "the watcher exited before watching: no live sdd- worker session to watch" in capsys.readouterr().err

    host.clock.events.append(die_with(lambda: "another-run"))
    assert host.arm() == 1
    err = capsys.readouterr().err
    assert "the watcher exited before watching\n" in err
    assert "no live sdd-" not in err

    host.watching()
    assert not (host.directory / "last-failure.json").exists()


def test_direct_watch_records_nothing(host: Host) -> None:
    """A watch that no arm launched is refused and leaves no record and no state directory."""
    code = supervision.watch(
        quiet_minutes=30.0, grace_seconds=120.0, dry_run=True, run=host, proc_root=host.proc, env=dict(host.env)
    )
    assert code == 2
    assert not Path(host.env["XDG_STATE_HOME"]).exists()


def test_unreadable_failure_record_is_ignored(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """A malformed record never changes the status result."""
    record_path = host.directory / "last-failure.json"
    for content in ("{not json", json.dumps({"run_id": 1, "recorded_at": "x", "message": "y"}), "[]"):
        record_path.write_text(content)
        capsys.readouterr()
        assert host.status() == 0
        assert "Last watcher failure" not in capsys.readouterr().out


def test_status_shows_failure_while_armed(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """The failure line is printed below the armed status as well."""
    host.watching()
    supervision._record_failure(host.env, "earlier-run", ["earlier trouble"], lambda: 0.0)
    capsys.readouterr()
    assert host.status() == 0
    out = capsys.readouterr().out
    assert "Supervisor: armed (phase watching)" in out
    assert "Last watcher failure (1970-01-01T00:00:00+00:00): earlier trouble" in out
    assert host.status(as_json=True) == 0
    assert "Last watcher failure" not in capsys.readouterr().out


def test_watch_failed_identity_probe_aborts_grace(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """An inconclusive final identity probe leaves no dispatch permission."""
    host = watch_host

    def cancel_after_failure() -> None:
        assert host.state()["phase"] == "observation-failed"
        assert "watcher pane" in host.state()["error"]
        host.broken.clear()
        assert host.cancel() == 0

    host.clock.events.extend((lambda: None, lambda: host.broken.add("list"), cancel_after_failure))
    assert run_watch(host, monkeypatch) == 0
    assert supervision.SUSPEND_COMMAND not in host.calls


def test_supervision_main_rejects_bad_durations_before_any_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """An invalid duration exits 2 on both launch verbs without reaching the host runner."""
    run = FakeRun()
    monkeypatch.setattr(supervision, "_run", run)
    assert supervision.main(["arm", "--quiet-minutes", "nan"]) == 2
    assert supervision.main(["arm", "--dry-run", "--quiet-minutes", "nan"]) == 2
    assert supervision.main(["watch", "--quiet-minutes", "nan", "--grace-seconds", "120"]) == 2
    assert run.calls == []


def test_supervision_has_no_suspend_gate() -> None:
    """The always-open gate is gone and the JSON writer is public (issue:55dd4a3ca03e)."""
    from parrot.sdd.scripts import worker_notification

    assert not hasattr(supervision, "_HOST_SUSPEND_ENABLED")
    assert not hasattr(supervision, "_DRY_RUN_REQUIRED")
    assert callable(worker_notification.write_json)
    assert not hasattr(worker_notification, "_write")


@pytest.mark.parametrize("route", ["dispatch", "run", "arm"])
def test_host_guard_refuses_real_processes(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, host_processes: list[tuple[str, ...]], route: str
) -> None:
    """The enabled dispatch, the run helper and an unpatched arm are all stopped before a process starts."""
    # Check the guard first: without it, the calls below would reach the real host.
    assert subprocess.Popen.__name__ == "RefusedProcess"
    with pytest.raises(pytest.fail.Exception, match="real host process"):
        if route == "dispatch":
            run_watch(watch_host, monkeypatch, cli=True)
        elif route == "run":
            supervision._run(supervision.SUSPEND_COMMAND)
        else:
            for marker in supervision.WORKER_MARKERS:
                monkeypatch.delenv(marker, raising=False)
            monkeypatch.setattr(supervision.shutil, "which", lambda tool, path=None: f"/usr/bin/{tool}")
            supervision.main(["arm"])
    expected = supervision._CAN_SUSPEND if route == "arm" else supervision.SUSPEND_COMMAND
    assert host_processes == [expected]
    host_processes.clear()


@pytest.mark.parametrize("argv", [[], ["arm"], ["watch"], ["status"], ["cancel"]])
def test_supervision_main_help(argv: list[str]) -> None:
    """Every verb answers help without touching the host."""
    with pytest.raises(SystemExit) as exc:
        supervision.main([*argv, "--help"])
    assert exc.value.code == 0
