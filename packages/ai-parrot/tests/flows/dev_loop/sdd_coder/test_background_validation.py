"""Regression scenarios for FEAT-584; use isolated fixtures, never live providers.

`ValidationSupervisor.start()` is spec-mandatory in its use of
`worktree_environment.protected_argv` (bwrap sandboxing) -- never an
unsandboxed fallback. This module's dev/CI shell already runs nested inside
its own Bubblewrap sandbox, where a SECOND, nested `bwrap` cannot create the
namespaces it needs (`No permissions to create new namespace`), independent
of anything under test here. Every scenario below therefore monkeypatches
`background_module.protected_argv` to an identity pass-through so the
*synthetic* child processes (real `python -c ...` subprocesses with
precisely controlled exit codes/signals/timing) run directly -- while
`test_idempotent_launch_and_scope` still asserts `protected_argv` is
actually CALLED with the selector's own argv, proving production code never
bypasses it. The sandbox's own namespace behavior is `worktree_environment.py`'s
existing test responsibility, not this task's.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
import uuid
from pathlib import Path
from typing import Tuple

import pytest

from parrot.flows.dev_loop.sdd_coder import background as background_module
from parrot.flows.dev_loop.sdd_coder.background import (
    BackgroundConflictError,
    BackgroundRegistry,
    ValidationSupervisor,
)
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore
from parrot.flows.dev_loop.sdd_coder.optimization_models import BackgroundRegistration, BackgroundStatus
from parrot.flows.dev_loop.test_scope.datatypes import Invocation, RunReport, ScopePlan


def _make_supervisor(
    tmp_path: Path, *, owner_instance_id: str = "owner-A"
) -> Tuple[ValidationSupervisor, BackgroundRegistry, ExecutionEvidenceStore, Path]:
    """Build one supervisor over its own isolated evidence root and worktree."""
    store = ExecutionEvidenceStore(root=tmp_path / "evidence")
    worktree = tmp_path / "worktree"
    worktree.mkdir(exist_ok=True)
    registry = BackgroundRegistry(store=store, owner_instance_id=owner_instance_id)
    supervisor = ValidationSupervisor(registry=registry, store=store)
    return supervisor, registry, store, worktree


def _single_invocation_plan(argv: tuple[str, ...], *, tier: str = "merge") -> ScopePlan:
    """A `ScopePlan` carrying exactly one controlled, synthetic pytest-shaped invocation."""
    invocation = Invocation(distribution="root", argv=argv, targets=())
    return ScopePlan(tier=tier, invocations=(invocation,), escalated=(), core_hits=(), skipped_escalations=(), notes=())


def _two_pytest_invocation_plan(*, tier: str = "feature") -> ScopePlan:
    """Return a plan that exercises both the initial and chained pytest launch paths."""
    invocations = (
        Invocation(distribution="first", argv=("pytest", "--version"), targets=()),
        Invocation(distribution="second", argv=("pytest", "--version"), targets=()),
    )
    return ScopePlan(tier=tier, invocations=invocations, escalated=(), core_hits=(), skipped_escalations=(), notes=())


def _write_pytest_stub(bin_dir: Path, body: str) -> Path:
    """Create one executable ``pytest`` stub in *bin_dir*."""
    bin_dir.mkdir()
    stub = bin_dir / "pytest"
    stub.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    stub.chmod(0o755)
    return stub


async def _settle(supervisor: ValidationSupervisor, execution_id: str, handle: str) -> None:
    """Await the background settlement task this supervisor keeps for *handle*.

    Test-only seam (`_background_tasks` is a private attribute): lets a test
    observe the terminal receipt deterministically instead of polling
    `coder_bg_status` in a loop.
    """
    task = supervisor._background_tasks[(execution_id, handle)]
    await asyncio.wait_for(task, timeout=15)


async def test_idempotent_launch_and_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Same request and payload launch once; conflict and foreign task ids fail."""
    supervisor, registry, _store, worktree = _make_supervisor(tmp_path)
    execution_id = str(uuid.uuid4())

    plan_calls: list[str] = []

    def _fake_plan_tests(
        *, worktree: Path, changed_files: list[str], tier: str, declared=(), contract=None, policy=None, registry=None
    ) -> ScopePlan:
        plan_calls.append(tier)
        return _single_invocation_plan((sys.executable, "-c", "import sys; sys.exit(0)"), tier=tier)

    protected_calls: list[tuple[Path, tuple[str, ...]]] = []

    def _fake_protected_argv(cwd: Path, argv: list[str]) -> list[str]:
        protected_calls.append((cwd, tuple(argv)))
        return list(argv)

    monkeypatch.setattr(background_module, "plan_tests", _fake_plan_tests)
    monkeypatch.setattr(background_module, "protected_argv", _fake_protected_argv)

    kwargs = dict(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="merge",
        timeout_seconds=5,
    )
    first = await supervisor.start(request_id="req-1", **kwargs)
    second = await supervisor.start(request_id="req-1", **kwargs)

    assert first.handle == "req-1"
    assert second.handle == "req-1"
    assert first.launch_id == second.launch_id
    # The idempotent replay never re-built a plan or spawned a second process.
    assert plan_calls == ["merge"]
    assert len(protected_calls) == 1
    assert protected_calls[0][1][:3] == (sys.executable, "-c", "import sys; sys.exit(0)")
    assert protected_calls[0][1][-1].startswith("--junitxml=")

    await _settle(supervisor, execution_id, "req-1")
    settled: BackgroundStatus = await registry.status(execution_id, "req-1")
    assert settled.state == "finished"
    assert settled.outcome == "completed"
    assert settled.exit_code == 0

    # Same request_id, a DIFFERENT payload (task_ids changed) -- rejected,
    # never a silent second process.
    with pytest.raises(BackgroundConflictError):
        await supervisor.start(request_id="req-1", **{**kwargs, "task_ids": ["TASK-2"]})

    # A malformed ("foreign") task id is rejected before anything is admitted.
    with pytest.raises(ValueError):
        await supervisor.start(request_id="req-2", **{**kwargs, "task_ids": ["not-a-task-id"]})

    # An invalid tier/timeout is rejected the same way (AC21).
    with pytest.raises(ValueError):
        await supervisor.start(request_id="req-3", **{**kwargs, "tier": "task"})
    with pytest.raises(ValueError):
        await supervisor.start(request_id="req-4", **{**kwargs, "timeout_seconds": 0})
    with pytest.raises(ValueError):
        await supervisor.start(request_id="req-5", **{**kwargs, "timeout_seconds": 7201})
    with pytest.raises(ValueError):
        await supervisor.start(request_id="req-6", **{**kwargs, "task_ids": []})
    with pytest.raises(ValueError):
        await supervisor.start(request_id="", **{**kwargs, "task_ids": ["TASK-1"]})

    # Real (unmocked) selector integration: an empty, non-git worktree yields
    # no applicable invocations, and the request settles immediately as
    # completed -- exercising the actual `plan_tests`/`changed_files` wiring
    # (spec R8: "construye argv desde índice/contrato"), not the monkeypatch
    # used above, and covering the `tier="feature"` path.
    monkeypatch.undo()
    empty_registration = await supervisor.start(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-9"],
        tier="feature",
        timeout_seconds=5,
        request_id="req-empty",
    )
    assert (execution_id, empty_registration.handle) not in supervisor._background_tasks
    empty_status = await registry.status(execution_id, empty_registration.handle)
    assert empty_status.state == "finished"
    assert empty_status.outcome == "completed"
    assert empty_status.exit_code == 0


async def test_pytest_falls_back_to_engine_interpreter_for_initial_and_chained_invocations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A broken PATH pytest selects the engine interpreter for every pytest invocation (AC-1)."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    execution_id = str(uuid.uuid4())
    bin_dir = tmp_path / "bin"
    _write_pytest_stub(bin_dir, 'echo "PATH pytest is broken" >&2\nexit 1')
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(background_module, "plan_tests", lambda **_: _two_pytest_invocation_plan())

    protected_calls: list[tuple[str, ...]] = []

    def _recording_protected_argv(_cwd: Path, argv: list[str]) -> list[str]:
        protected_calls.append(tuple(argv))
        return list(argv)

    monkeypatch.setattr(background_module, "protected_argv", _recording_protected_argv)
    registration = await supervisor.start(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="feature",
        timeout_seconds=15,
        request_id="fallback-launcher",
    )
    await _settle(supervisor, execution_id, registration.handle)

    assert len(protected_calls) == 2
    assert all(call[:3] == (sys.executable, "-m", "pytest") for call in protected_calls)


async def test_healthy_path_pytest_preserves_executed_and_recorded_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A healthy PATH pytest remains bare for initial and chained invocations (AC-2)."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    execution_id = str(uuid.uuid4())
    bin_dir = tmp_path / "bin"
    _write_pytest_stub(bin_dir, 'echo "pytest 1.0"\nexit 0')
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(background_module, "plan_tests", lambda **_: _two_pytest_invocation_plan())

    protected_calls: list[tuple[str, ...]] = []
    recorded_argv: list[tuple[str, ...]] = []
    original_parse = supervisor._parse_invocation_report

    def _recording_protected_argv(_cwd: Path, argv: list[str]) -> list[str]:
        protected_calls.append(tuple(argv))
        return list(argv)

    async def _recording_parse(**kwargs: object) -> RunReport:
        invocation = kwargs["invocation"]
        assert isinstance(invocation, Invocation)
        recorded_argv.append(invocation.argv)
        return await original_parse(**kwargs)

    monkeypatch.setattr(background_module, "protected_argv", _recording_protected_argv)
    monkeypatch.setattr(supervisor, "_parse_invocation_report", _recording_parse)
    registration = await supervisor.start(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="feature",
        timeout_seconds=15,
        request_id="path-launcher",
    )
    await _settle(supervisor, execution_id, registration.handle)

    assert len(protected_calls) == 2
    assert all(call[0] == "pytest" for call in protected_calls)
    assert len(recorded_argv) == 2
    assert all(argv[0] == "pytest" for argv in recorded_argv)


async def test_unavailable_pytest_launchers_settle_blocked_without_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two broken launchers produce a blocked environment verdict without spawning tests (AC-3)."""
    supervisor, registry, _store, worktree = _make_supervisor(tmp_path)
    execution_id = str(uuid.uuid4())
    bin_dir = tmp_path / "bin"
    _write_pytest_stub(bin_dir, 'echo "PATH launcher broken" >&2\nexit 31')
    broken_interpreter = tmp_path / "broken-python"
    broken_interpreter.write_text('#!/bin/sh\necho "module launcher broken" >&2\nexit 32\n', encoding="utf-8")
    broken_interpreter.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(background_module.sys, "executable", str(broken_interpreter))
    monkeypatch.setattr(background_module, "plan_tests", lambda **_: _single_invocation_plan(("pytest", "tests")))
    monkeypatch.setattr(
        background_module.asyncio,
        "create_subprocess_exec",
        lambda *_args, **_kwargs: pytest.fail("test process must not be spawned"),
    )

    registration = await supervisor.start(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="feature",
        timeout_seconds=5,
        request_id="no-launcher",
    )
    verdict = await supervisor.wait_verdict(execution_id, registration.handle, timeout_s=2)
    status = await registry.status(execution_id, registration.handle)

    assert status.state == "finished"
    assert status.outcome == "failed"
    assert status.exit_code == 127
    assert verdict.status == "blocked"
    assert len(verdict.runners) == 1
    assert verdict.runners[0].runner == "pytest"
    assert verdict.runners[0].status == "environment_error"
    notes = "\n".join(verdict.notes)
    assert "pytest: exit 31: PATH launcher broken" in notes
    assert f"{broken_interpreter} -m pytest: exit 32: module launcher broken" in notes


def test_pytest_probe_ignores_modules_planted_in_the_shared_temp_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unsandboxed ``-m pytest`` probe never imports from the shared temp directory."""
    bin_dir = tmp_path / "bin"
    _write_pytest_stub(bin_dir, "exit 1")
    shared_tmp = tmp_path / "shared-tmp"
    shared_tmp.mkdir()
    marker = tmp_path / "planted-ran.txt"
    (shared_tmp / "pytest.py").write_text(f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(background_module.tempfile, "tempdir", str(shared_tmp))

    launcher, diagnostic = background_module._probe_pytest_launchers()

    assert not marker.exists()
    assert launcher == (sys.executable, "-m", "pytest"), diagnostic


@pytest.mark.parametrize(
    "command",
    [["PYTHONPATH=src", "pytest", "tests"], ["python", "-m", "pytest", "tests"], ["uv", "run", "pytest"]],
)
def test_declares_pytest_recognizes_prefixed_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    """Every declared pytest form reaches the launcher preflight, not only a bare ``pytest``."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    monkeypatch.setattr(supervisor, "_load_declared_commands", lambda *_args: [command])

    assert supervisor.declares_pytest(tmp_path / "index.json", worktree, ["TASK-1"])


async def test_non_pytest_plan_does_not_probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A plan without pytest bypasses launcher resolution entirely (AC-4)."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    execution_id = str(uuid.uuid4())
    invocation = Invocation(
        distribution="root",
        argv=(sys.executable, "-c", "pass"),
        targets=(),
        runner="cargo",
        report_format="",
    )
    plan = ScopePlan(
        tier="feature",
        invocations=(invocation,),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    monkeypatch.setattr(background_module, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(background_module, "protected_argv", lambda _cwd, argv: list(argv))
    monkeypatch.setattr(
        background_module,
        "_probe_pytest_launchers",
        lambda: pytest.fail("a non-pytest plan must not probe pytest launchers"),
    )

    registration = await supervisor.start(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="feature",
        timeout_seconds=5,
        request_id="non-pytest",
    )
    await _settle(supervisor, execution_id, registration.handle)


async def test_pytest_probe_runs_outside_worktree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A hostile worktree conftest cannot affect the launcher probe (AC-5)."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    (worktree / "conftest.py").write_text('raise RuntimeError("must not be imported")\n', encoding="utf-8")
    probe_cwd = tmp_path / "probe-cwd.txt"
    bin_dir = tmp_path / "bin"
    _write_pytest_stub(bin_dir, f'pwd > "{probe_cwd}"\necho "pytest 1.0"\nexit 0')
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    launcher, diagnostic = await supervisor.resolve_pytest_launcher()

    assert launcher == ("pytest",)
    assert diagnostic == ""
    used = Path(probe_cwd.read_text(encoding="utf-8").strip())
    assert used.parent == Path(background_module.tempfile.gettempdir())
    assert used.name.startswith("pytest-probe-")
    assert not used.exists()


async def test_exit_signal_and_deadline_receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real process exits, signals and an imposed deadline remain distinct after reap."""
    supervisor, registry, store, worktree = _make_supervisor(tmp_path)
    monkeypatch.setattr(background_module, "protected_argv", lambda cwd, argv: list(argv))

    async def _run(
        request_id: str, argv: tuple[str, ...], *, timeout_seconds: int = 5
    ) -> tuple[BackgroundStatus, BackgroundRegistration, str]:
        monkeypatch.setattr(background_module, "plan_tests", lambda **_: _single_invocation_plan(argv, tier="feature"))
        execution_id = str(uuid.uuid4())
        registration = await supervisor.start(
            feature="demo-feature",
            worktree=worktree,
            execution_id=execution_id,
            task_ids=["TASK-1"],
            tier="feature",
            timeout_seconds=timeout_seconds,
            request_id=request_id,
        )
        await _settle(supervisor, execution_id, registration.handle)
        status = await registry.status(execution_id, registration.handle)
        return status, registration, execution_id

    # Exit 0 -> a clean, accepted-shape completion.
    status, _reg, _exec_id = await _run("exit-0", (sys.executable, "-c", "import sys; sys.exit(0)"))
    assert status.outcome == "completed"
    assert status.exit_code == 0

    # Exit 1 -> failed, verbatim.
    status, _reg, _exec_id = await _run("exit-1", (sys.executable, "-c", "import sys; sys.exit(1)"))
    assert status.outcome == "failed"
    assert status.exit_code == 1

    # Exit 124 chosen by the CHILD itself (not our own deadline) must never
    # be reinterpreted as `timed_out` (spec R8: "un código 124 aislado no
    # demuestra que el supervisor impuso timeout").
    status, _reg, _exec_id = await _run("exit-124", (sys.executable, "-c", "import sys; sys.exit(124)"))
    assert status.outcome == "failed"
    assert status.exit_code == 124

    # A real signal: the child kills itself. The negative returncode (the
    # signal) is preserved verbatim, never converted into success.
    status, _reg, _exec_id = await _run(
        "exit-signal", (sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)")
    )
    assert status.outcome == "failed"
    assert status.exit_code == -signal.SIGTERM

    # "log grande": on-disk growth stays bounded and the child is never
    # stalled -- the drain keeps consuming the pipe past the cap.
    large_log_script = "import sys\nsys.stdout.write('x' * (3 * 1024 * 1024))\nsys.stdout.flush()\nsys.exit(0)\n"
    status, registration, execution_id = await _run("large-log", (sys.executable, "-c", large_log_script))
    assert status.outcome == "completed"
    log_path = supervisor._log_path(execution_id, registration.handle)
    assert log_path.stat().st_size <= background_module._MAX_SUPERVISED_LOG_BYTES + 4096
    assert status.log_ref is not None

    # Deadline + "own child": the child spawns its own grandchild and sleeps
    # well past the imposed timeout; the supervisor must terminate the WHOLE
    # owned process tree (never just the immediate child) and still produce
    # a reaped, terminal receipt.
    marker = tmp_path / "grandchild.pid"
    child_script = (
        "import subprocess, sys\n"
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(marker)!r}, 'w').write(str(p.pid))\n"
        "import time\n"
        "time.sleep(60)\n"
    )
    status, _registration, _execution_id = await _run(
        "deadline", (sys.executable, "-c", child_script), timeout_seconds=1
    )
    assert status.outcome == "timed_out"

    grandchild_pid = int(marker.read_text())
    for _ in range(50):
        try:
            os.kill(grandchild_pid, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.1)
    else:
        pytest.fail("grandchild process was not terminated by the supervisor's deadline")

    # `store` stays referenced only to keep the fixture's evidence root alive
    # for the whole test; nothing further is asserted on it directly here.
    assert store.root.exists()


async def test_lost_owner_blocks_settlement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Spawn/persistence failure and unknown ownership never report settled validation."""
    supervisor, registry, store, worktree = _make_supervisor(tmp_path, owner_instance_id="owner-A")
    execution_id = str(uuid.uuid4())

    monkeypatch.setattr(
        background_module,
        "plan_tests",
        lambda **_: _single_invocation_plan((sys.executable, "-c", "import sys; sys.exit(0)"), tier="feature"),
    )

    def _raising_protected_argv(cwd: Path, argv: list[str]) -> list[str]:
        raise RuntimeError("Bubblewrap (bwrap) is required for SDD commands; refusing unsandboxed execution.")

    monkeypatch.setattr(background_module, "protected_argv", _raising_protected_argv)

    # A spawn failure (here: bwrap refusing, exactly as `protected_argv`
    # itself raises when unavailable) must never be swallowed into a
    # fabricated "finished" receipt: it propagates to the caller, and the
    # registry's own durable record stays `pending` -- never settled.
    with pytest.raises(RuntimeError):
        await supervisor.start(
            feature="demo-feature",
            worktree=worktree,
            execution_id=execution_id,
            task_ids=["TASK-1"],
            tier="feature",
            timeout_seconds=5,
            request_id="req-spawn-fail",
        )
    stuck_status = await registry.status(execution_id, "req-spawn-fail")
    assert stuck_status.state == "pending"
    assert stuck_status.outcome is None
    assert stuck_status.exit_code is None
    assert (execution_id, "req-spawn-fail") not in supervisor._background_tasks

    # The in-process claim was released on failure -- a retry under the SAME
    # request_id (same payload) is not permanently locked out once the
    # underlying failure is fixed; it is still the SAME idempotent admission.
    monkeypatch.setattr(background_module, "protected_argv", lambda cwd, argv: list(argv))
    recovered = await supervisor.start(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="feature",
        timeout_seconds=5,
        request_id="req-spawn-fail",
    )
    await _settle(supervisor, execution_id, recovered.handle)
    recovered_status = await registry.status(execution_id, recovered.handle)
    assert recovered_status.state == "finished"
    assert recovered_status.outcome == "completed"

    # A still-running validation, observed through a FRESH `BackgroundRegistry`
    # instance with a DIFFERENT `owner_instance_id` (e.g. the supervising
    # process restarted), is never reported as settled: ownership was lost
    # before any terminal receipt was durably recorded, so it degrades to
    # `unknown`, never a resurrected `running`/`finished`.
    monkeypatch.setattr(
        background_module,
        "plan_tests",
        lambda **_: _single_invocation_plan((sys.executable, "-c", "import time; time.sleep(1)"), tier="feature"),
    )
    running_registration = await supervisor.start(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-2"],
        tier="feature",
        timeout_seconds=5,
        request_id="req-still-running",
    )
    live_status = await registry.status(execution_id, running_registration.handle)
    assert live_status.state == "running"

    fresh_registry = BackgroundRegistry(store=store, owner_instance_id="owner-B")
    unknown_status = await fresh_registry.status(execution_id, running_registration.handle)
    assert unknown_status.state == "unknown"
    assert unknown_status.exit_code is None
    assert unknown_status.outcome is None
    assert unknown_status.stale is True

    # Let the real (still-owned) process settle so no dangling subprocess
    # leaks out of this test session.
    await _settle(supervisor, execution_id, running_registration.handle)


_JUNIT_CHILD = (
    "import sys;"
    "a=[x for x in sys.argv if x.startswith('--junitxml=')][0].split('=',1)[1];"
    'open(a,\'w\').write(\'<testsuites><testsuite tests="3" failures="1" errors="0" skipped="0"/></testsuites>\');'
    "sys.exit(1)"
)


def _patch_recording(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, argv: tuple[str, ...]) -> None:
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(
        background_module,
        "plan_tests",
        lambda *, worktree, changed_files, tier, declared=(), contract=None, policy=None, registry=None: _single_invocation_plan(
            argv, tier=tier
        ),
    )
    monkeypatch.setattr(background_module, "protected_argv", lambda cwd, argv: list(argv))


async def test_supervisor_records_per_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two task ids produce two coder_run_validation records with parsed counts."""
    from parrot.flows.dev_loop.test_scope import report as test_report

    supervisor, registry, _store, worktree = _make_supervisor(tmp_path)
    _patch_recording(monkeypatch, tmp_path, (sys.executable, "-c", _JUNIT_CHILD))
    execution_id = str(uuid.uuid4())
    await supervisor.start(
        feature="FEAT-900",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1", "TASK-2"],
        tier="merge",
        timeout_seconds=15,
        request_id="rec-1",
    )
    await _settle(supervisor, execution_id, "rec-1")
    records, _notes = test_report.load_records("FEAT-900")
    assert sorted(records) == ["TASK-1", "TASK-2"]
    for record in records.values():
        assert record.source == "coder_run_validation"
        suite = record.suites[0]
        assert (suite.tests, suite.failed, suite.status) == (3, 1, "failed")
    assert (await registry.status(execution_id, "rec-1")).exit_code == 1


async def test_supervisor_timeout_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A deadline overrun is recorded as timed_out."""
    from parrot.flows.dev_loop.test_scope import report as test_report

    supervisor, registry, _store, worktree = _make_supervisor(tmp_path)
    _patch_recording(monkeypatch, tmp_path, (sys.executable, "-c", "import time; time.sleep(60)"))
    execution_id = str(uuid.uuid4())
    await supervisor.start(
        feature="FEAT-901",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="merge",
        timeout_seconds=1,
        request_id="rec-2",
    )
    await _settle(supervisor, execution_id, "rec-2")
    records, _notes = test_report.load_records("FEAT-901")
    assert records["TASK-1"].suites[0].status == "timed_out"
    assert (await registry.status(execution_id, "rec-2")).outcome == "timed_out"


async def test_supervisor_unwritable_report_root_keeps_outcome(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unusable report root never alters the validation outcome or exit code."""
    supervisor, registry, _store, worktree = _make_supervisor(tmp_path)
    _patch_recording(monkeypatch, tmp_path, (sys.executable, "-c", "import sys; sys.exit(0)"))
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(blocker / "sub"))
    execution_id = str(uuid.uuid4())
    await supervisor.start(
        feature="FEAT-902",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="merge",
        timeout_seconds=15,
        request_id="rec-3",
    )
    await _settle(supervisor, execution_id, "rec-3")
    status = await registry.status(execution_id, "rec-3")
    assert (status.outcome, status.exit_code) == ("completed", 0)


# ---------------------------------------------------------------------------
# FEAT-736 / TASK-4674 -- brief task ids (issue:0ea4f0acaefd). A brief's tasks
# carry local, unreserved ids `HOTFIX-<KEY>-<n>`; `BRIEF-<KEY>` is a FEATURE id
# and must stay foreign here.
# ---------------------------------------------------------------------------


async def test_run_validation_accepts_brief_task_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A HOTFIX-<KEY>-<n> id clears the id guard and launches like a TASK-<NNN> one."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)

    def _fake_plan_tests(
        *, worktree: Path, changed_files: list[str], tier: str, declared=(), contract=None, policy=None, registry=None
    ) -> ScopePlan:
        return _single_invocation_plan((sys.executable, "-c", "import sys; sys.exit(0)"), tier=tier)

    monkeypatch.setattr(background_module, "plan_tests", _fake_plan_tests)
    monkeypatch.setattr(background_module, "protected_argv", lambda cwd, argv: list(argv))

    registration = await supervisor.start(
        feature="BRIEF-CS-228",
        worktree=worktree,
        execution_id=str(uuid.uuid4()),
        task_ids=["HOTFIX-CS-228-1"],
        tier="merge",
        timeout_seconds=5,
        request_id="req-brief-1",
    )
    assert registration.handle == "req-brief-1"


@pytest.mark.parametrize("bad", ["BRIEF-CS-228", "nope", "HOTFIX-", "hotfix-cs-228-1"])
async def test_run_validation_rejects_foreign_task_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    """A feature id or a malformed id is still refused before anything is admitted."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    monkeypatch.setattr(background_module, "protected_argv", lambda cwd, argv: list(argv))

    with pytest.raises(ValueError, match="invalid task id"):
        await supervisor.start(
            feature="BRIEF-CS-228",
            worktree=worktree,
            execution_id=str(uuid.uuid4()),
            task_ids=[bad],
            tier="merge",
            timeout_seconds=5,
            request_id="req-brief-bad",
        )


async def test_sandbox_runs_each_invocation_from_its_own_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every invocation is sandboxed from its own `cwd`, not the worktree root.

    `protected_argv` turns the path it receives into bwrap's `--chdir`, which overrides the
    subprocess `cwd`. Passing the worktree root ran a vitest invocation (`cwd` = the UI
    package) from the repository root, where corepack resolved the wrong pnpm and vitest was
    never found (no_report). Covers the first launch and the chained launches.
    """
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    (worktree / "packages" / "ui").mkdir(parents=True)
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    succeed = (sys.executable, "-c", "import sys; sys.exit(0)")
    plan = ScopePlan(
        tier="merge",
        invocations=(
            Invocation(distribution="root", argv=succeed, targets=()),
            Invocation(distribution="admin-ui", argv=succeed, targets=(), cwd="packages/ui"),
        ),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    monkeypatch.setattr(background_module, "plan_tests", lambda **_: plan)
    sandbox_cwds: list[Path] = []

    def _recording_protected_argv(cwd: Path, argv: list[str]) -> list[str]:
        sandbox_cwds.append(cwd)
        return list(argv)

    monkeypatch.setattr(background_module, "protected_argv", _recording_protected_argv)
    execution_id = str(uuid.uuid4())
    await supervisor.start(
        feature="FEAT-902",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="merge",
        timeout_seconds=15,
        request_id="cwd-1",
    )
    await _settle(supervisor, execution_id, "cwd-1")
    assert sandbox_cwds == [worktree, worktree / "packages" / "ui"]


async def test_chained_invocation_stdout_excludes_the_log_header(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A runner adapter parses only what its runner printed, never the supervisor's own `# $ ...` line."""
    supervisor, _registry, _store, worktree = _make_supervisor(tmp_path)
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    printing = (sys.executable, "-c", "print('runner output')")
    plan = ScopePlan(
        tier="merge",
        invocations=(
            Invocation(distribution="first", argv=printing, targets=()),
            Invocation(distribution="second", argv=printing, targets=()),
        ),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    monkeypatch.setattr(background_module, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(background_module, "protected_argv", lambda cwd, argv: list(argv))
    captured: list[str] = []
    parse = supervisor._parse_invocation_report

    async def _capturing(**kwargs):
        captured.append(kwargs["stdout"])
        return await parse(**kwargs)

    monkeypatch.setattr(supervisor, "_parse_invocation_report", _capturing)
    execution_id = str(uuid.uuid4())
    await supervisor.start(
        feature="FEAT-903",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="merge",
        timeout_seconds=15,
        request_id="header-1",
    )
    await _settle(supervisor, execution_id, "header-1")
    assert captured == ["runner output\n", "runner output\n"]


async def test_rejected_selector_request_leaves_no_pending_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A request refused before any spawn must not block later checkpoints or burn its request_id."""
    supervisor, registry, _store, worktree = _make_supervisor(tmp_path)
    execution_id = str(uuid.uuid4())

    def _reject(**_kwargs: object) -> ScopePlan:
        raise ValueError("not a test-bearing path")

    monkeypatch.setattr(background_module, "plan_tests", _reject)
    kwargs = dict(
        feature="demo-feature",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-1"],
        tier="merge",
        timeout_seconds=5,
        request_id="req-rejected",
    )
    for _attempt in range(2):
        with pytest.raises(ValueError, match="not a test-bearing path"):
            await supervisor.start(**kwargs)
        with pytest.raises(background_module.BackgroundNotFoundError):
            await registry.status(execution_id, "req-rejected")
