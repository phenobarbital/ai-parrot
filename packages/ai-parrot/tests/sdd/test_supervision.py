"""Isolated tests for SDD worker supervision."""

from collections.abc import Sequence
import json
from pathlib import Path
import shutil
import subprocess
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
) -> str:
    """Build one tmux listing row in the column order the supervisor requests."""
    return "\t".join((session_id, name, path, pane_id, dead, pid, activity))


LIST_ARGV = supervision._LIST_PANES
GOOD_ROW = pane_row("$1", "sdd-feat-a", "%1")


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
    previous = {"$1": supervision.WorkerSample("$1", "sdd-a", tmp_path, {"%1": (100, 1000, 1, 0)}, ())}
    last_active = {"$1": 0.0, "$9": 0.0}
    current = [supervision.WorkerSample("$1", "sdd-a", tmp_path, {}, ("%1",))]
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
    stub_discovery(
        monkeypatch, [worktree_report(tmp_path, flow_type="non-sdd", branch="fix-abc123-add-thing")]
    )

    assert report_for(fake_run, tmp_path)["verdict"] == verdict


def test_worker_report_without_matching_brief_is_unknown(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finished brief of another branch never supplies a verdict; unknown health is not clean."""
    write_brief(tmp_path, "thing", "zzz999", brief_index("thing", "done"))
    other = worktree_report(
        tmp_path, flow_type="non-sdd", branch="fix-abc123-add-thing", dirty_unknown=True
    )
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


def test_worker_report_captures_a_dead_pane(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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


def test_vanished_workers_remain_in_report(
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    fake_run: FakeRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """A failed private report write raises, leaves no file and dispatches nothing."""
    stub_discovery(monkeypatch, [])
    fake_run.expect(git_argv(tmp_path), stdout="/repo/.git\n")

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(supervision.tempfile if step == "mkstemp" else supervision.os, step, fail)

    with pytest.raises(OSError, match="disk full"):
        supervision.write_report(
            {"$1": gone_worker(tmp_path)}, set(), {}, wall_now=0.0, run=fake_run, directory=tmp_path
        )

    assert list(tmp_path.iterdir()) == []
    assert supervision.SUSPEND_COMMAND not in fake_run.calls
