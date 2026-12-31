"""Prove support behavior without a server."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import HealthCheck, settings

_CHILD_MARKER = "PARROT_STATEFUL_CHILD"
_REPO_ROOT = Path(__file__).resolve().parents[1]


def _assert_settings(chosen: settings, *, derandomize: bool, examples: int, steps: int) -> None:
    """Check every field the support module promises, except health checks."""
    assert chosen.derandomize is derandomize
    assert chosen.database is None
    assert chosen.deadline is None
    assert chosen.max_examples == examples
    assert chosen.stateful_step_count == steps


def test_machine_settings_gate_default(stateful_support: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check all gate fields with the profile unset."""
    default = settings.default
    for profile in (None, "ci", "NIGHTLY"):
        if profile is None:
            monkeypatch.delenv(stateful_support.PROFILE_ENV, raising=False)
        else:
            monkeypatch.setenv(stateful_support.PROFILE_ENV, profile)
        for wire in (False, True):
            _assert_settings(
                stateful_support.machine_settings(wire=wire), derandomize=True, examples=100, steps=30
            )
    assert settings.default is default


def test_machine_settings_nightly(stateful_support: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check the randomized nightly budget."""
    default = settings.default
    monkeypatch.setenv(stateful_support.PROFILE_ENV, "nightly")
    for wire in (False, True):
        _assert_settings(stateful_support.machine_settings(wire=wire), derandomize=False, examples=500, steps=50)
    assert settings.default is default


def test_machine_settings_wire_suppresses_only_too_slow(
    stateful_support: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check exact suppression for both profiles and transports."""
    for profile in ("gate", "nightly"):
        monkeypatch.setenv(stateful_support.PROFILE_ENV, profile)
        assert tuple(stateful_support.machine_settings().suppress_health_check) == ()
        wired = stateful_support.machine_settings(wire=True).suppress_health_check
        assert tuple(wired) == (HealthCheck.too_slow,)

    if os.environ.get(_CHILD_MARKER):
        # Without an inherited suppression the child would prove nothing.
        assert HealthCheck.too_slow in settings.default.suppress_health_check
        return

    node = f"{Path(__file__).resolve()}::test_machine_settings_wire_suppresses_only_too_slow"
    with tempfile.TemporaryDirectory() as storage:
        env = dict(os.environ, CI="true", HYPOTHESIS_STORAGE_DIRECTORY=storage, **{_CHILD_MARKER: "1"})
        child = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", node],
            cwd=_REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    assert child.returncode == 0, child.stdout + child.stderr
    assert "1 passed" in child.stdout


def test_support_module_load_does_not_import_hypothesis(stateful_support: ModuleType) -> None:
    """Loading the helper and its fixture definition leaves Hypothesis unimported."""
    probe = (
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('parrot_stateful_support', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "sys.modules[spec.name] = module\n"
        "spec.loader.exec_module(module)\n"
        "assert 'hypothesis' not in sys.modules\n"
    )
    child = subprocess.run(
        [sys.executable, "-c", probe, stateful_support.__file__],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert child.returncode == 0, child.stderr


def test_own_loop_runner_returns_and_times_out(stateful_support: ModuleType) -> None:
    """Check result, timeout and closure."""

    async def current_loop() -> asyncio.AbstractEventLoop:
        return asyncio.get_running_loop()

    with stateful_support.own_loop_runner(timeout=0.05) as run:
        loop = run(current_loop())
        assert run(current_loop()) is loop
        with pytest.raises(TimeoutError):
            run(asyncio.sleep(5))
        assert not loop.is_closed()
    assert loop.is_closed()

    with pytest.raises(RuntimeError, match="boom"):
        with stateful_support.own_loop_runner() as run:
            loop = run(current_loop())
            raise RuntimeError("boom")
    assert loop.is_closed()


@pytest.mark.asyncio
async def test_thread_runner_returns_and_times_out(stateful_support: ModuleType) -> None:
    """Call the bridge off the running loop and check cancellation."""
    loop = asyncio.get_running_loop()
    cancelled = asyncio.Event()
    before = asyncio.all_tasks()

    async def answer() -> int:
        return 42

    async def hang() -> None:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    run = stateful_support.thread_runner(loop)
    assert await asyncio.to_thread(run, answer()) == 42

    short = stateful_support.thread_runner(loop, timeout=0.05)
    with pytest.raises(TimeoutError):
        await asyncio.to_thread(short, hang())
    await asyncio.wait_for(cancelled.wait(), 2)
    await asyncio.sleep(0)
    assert asyncio.all_tasks() - before == set()
