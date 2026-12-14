"""Behavioral acceptance for the bounded spawn runtime (FEAT-1021 M6, AC11/AC21).

Real ``spawn`` children, real PIDs, a real A2UI registry and hand-computed
oracles: nothing here mocks the solver or the process layer. Catalog factories
live at module level because a spawned child must re-import them by name.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import signal
import struct
import time
from pathlib import Path
from typing import Dict

import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict

from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools import whatif_runtime
from parrot_tools.whatif import CuratedTransformRegistration, DerivedMetric, WhatIfAction
from parrot_tools.whatif_models import (
    ExecutionLimits,
    PythonTransformRef,
    ScenarioAction,
    ScenarioDefinition,
    TransformProvenance,
)
from parrot_tools.whatif_runtime import ScenarioRuntime
from parrot_tools.whatif_toolkit import WhatIfToolkit

DIGEST = "a" * 64
NAME = "payroll.add_employees"
PIDFILE_ENV = "WHATIF_RUNTIME_TEST_PIDFILE"
DELAY_ENV = "WHATIF_RUNTIME_TEST_DELAY"


class HireParams(BaseModel):
    """Host-validated params of the synthetic hiring transform."""

    model_config = ConfigDict(extra="forbid")

    count: int
    monthly_salary: float


class WiderParams(BaseModel):
    """Same transform, different parameter contract (drives the contract digest)."""

    model_config = ConfigDict(extra="forbid")

    count: int
    monthly_salary: float
    bonus: float = 0.0


def _add_employees(inputs, params):
    """Append ``count`` employees at ``monthly_salary``."""
    frame = inputs["payroll"].copy()
    rows = {
        "employee_id": [f"new_{i}" for i in range(params["count"])],
        "team": ["A"] * params["count"],
        "salary": [params["monthly_salary"]] * params["count"],
    }
    return {"result": pd.concat([frame, pd.DataFrame(rows)], ignore_index=True)}


def _registration(
    version: str = "1", code_digest: str = DIGEST, params_model=HireParams
) -> CuratedTransformRegistration:
    registered = TransformerRegistry().register(
        NAME,
        _add_employees,
        requires_columns={"payroll": ["employee_id", "salary"]},
        description="Add employees to payroll",
    )
    return CuratedTransformRegistration(
        registered=registered,
        version=version,
        code_digest=code_digest,
        params_model=params_model,
        changes_rows=True,
    )


def _probe() -> None:
    """Child-side observation hooks driven by the environment the parent set before spawning."""
    pidfile = os.environ.get(PIDFILE_ENV)
    if pidfile:
        Path(pidfile).write_text(str(os.getpid()))
    delay = float(os.environ.get(DELAY_ENV, "0"))
    if delay:
        time.sleep(delay)


def catalog_factory() -> Dict[str, CuratedTransformRegistration]:
    """Host catalog: the pinned (version 1) registration."""
    _probe()
    return {NAME: _registration()}


def drifted_version_factory() -> Dict[str, CuratedTransformRegistration]:
    """Parent/child disagreement on the version."""
    return {NAME: _registration(version="2")}


def drifted_code_factory() -> Dict[str, CuratedTransformRegistration]:
    """Parent/child disagreement on the code digest."""
    return {NAME: _registration(code_digest="b" * 64)}


def drifted_contract_factory() -> Dict[str, CuratedTransformRegistration]:
    """Parent/child disagreement on the parameter contract."""
    return {NAME: _registration(params_model=WiderParams)}


def empty_factory() -> Dict[str, CuratedTransformRegistration]:
    """A catalog that does not contain the pinned transformer."""
    return {}


def _payroll_df() -> pd.DataFrame:
    """Ten employees at 3.000 monthly salary each."""
    return pd.DataFrame(
        {
            "employee_id": [f"emp_{i}" for i in range(10)],
            "team": ["A"] * 10,
            "salary": [3_000.0] * 10,
        }
    )


def _definition() -> ScenarioDefinition:
    """One fixed curated action: hire two people at 3.000."""
    return ScenarioDefinition(
        entity_key=["employee_id"],
        actions=[
            ScenarioAction(
                id="hire",
                operation="python_transform",
                python=PythonTransformRef(
                    transformer=NAME,
                    version="1",
                    input_alias="payroll",
                    output="result",
                    params={"count": 2, "monthly_salary": 3000},
                ),
            )
        ],
    )


def _pin() -> TransformProvenance:
    """Identity pinned by the host from the PARENT's registration."""
    registration = _registration()
    return TransformProvenance(
        action_id="hire",
        transformer=NAME,
        version=registration.version,
        code_digest=registration.code_digest,
        params={"count": 2, "monthly_salary": 3000.0},
        input_alias="payroll",
        output="result",
        contract_digest=registration.contract_digest,
    )


async def _run(runtime: ScenarioRuntime, df: pd.DataFrame | None = None):
    """Run the hiring scenario through the runtime."""
    return await runtime.run(
        _payroll_df() if df is None else df,
        _definition(),
        objectives=[],
        constraints=[],
        algorithm="greedy",
        max_actions=1,
        authorized_transforms=(_pin(),),
        mode="simulate",
        name="hire",
    )


def _assert_hired(result) -> None:
    """Independent oracle: 10 x 3.000 plus two hires at 3.000 is 12 rows and 36.000."""
    assert len(result.result_df) == 12
    assert result.result_df["salary"].sum() == pytest.approx(36_000.0)


async def _wait_for_pidfile(path: Path, timeout: float = 40.0) -> int:
    """Wait until the child announced its PID (it is inside the curated factory)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return int(path.read_text())
        await asyncio.sleep(0.05)
    raise AssertionError("worker never reached the catalog factory")


def _process_gone(pid: int) -> bool:
    """True once the PID no longer exists (the parent joined the child)."""
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def probe(tmp_path, monkeypatch) -> Path:
    """PID file the child writes; the delay defaults to none."""
    pidfile = tmp_path / "worker.pid"
    monkeypatch.setenv(PIDFILE_ENV, str(pidfile))
    monkeypatch.setenv(DELAY_ENV, "0")
    return pidfile


# ── real process, responsiveness, cancellation, recovery ──────────────────


@pytest.mark.asyncio
async def test_real_spawn_heartbeat_timeout_cancel_and_recovery(probe, monkeypatch) -> None:
    """The job runs in another PID while the loop keeps ticking; cancel reaps it; capacity recovers."""
    runtime = ScenarioRuntime(ExecutionLimits(timeout_s=30), transform_catalog_factory=catalog_factory)

    # Handshake + heartbeat: the child sleeps in the factory while the parent loop keeps advancing.
    monkeypatch.setenv(DELAY_ENV, "1.0")
    ticks = 0
    stop = False

    async def heartbeat() -> None:
        nonlocal ticks
        while not stop:
            ticks += 1
            await asyncio.sleep(0.02)

    beat = asyncio.create_task(heartbeat())
    started = time.monotonic()
    result = await _run(runtime)
    elapsed = time.monotonic() - started
    stop = True
    await beat
    _assert_hired(result)
    pid = int(probe.read_text())
    assert pid != os.getpid()
    assert _process_gone(pid)
    assert ticks >= 20 and ticks >= int(elapsed / 0.02 * 0.4), (ticks, elapsed)

    # Cancellation really stops the child (a thread future could not).
    probe.unlink()
    monkeypatch.setenv(DELAY_ENV, "120")
    task = asyncio.create_task(_run(runtime))
    victim = await _wait_for_pidfile(probe)
    assert victim != os.getpid()
    os.kill(victim, 0)  # alive while the job runs
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert _process_gone(victim)
    assert multiprocessing.active_children() == []

    # Recovery: the slot is free again and the next job completes normally.
    monkeypatch.setenv(DELAY_ENV, "0")
    _assert_hired(await _run(runtime))


@pytest.mark.asyncio
async def test_deadline_terminates_slow_factory_and_recovers(probe, monkeypatch) -> None:
    """The deadline covers the factory/function too: TIMEOUT, process reaped, capacity restored."""
    runtime = ScenarioRuntime(ExecutionLimits(timeout_s=1.0), transform_catalog_factory=catalog_factory)
    monkeypatch.setenv(DELAY_ENV, "120")
    with pytest.raises(ValueError, match="TIMEOUT"):
        await _run(runtime)
    assert _process_gone(int(probe.read_text()))
    assert multiprocessing.active_children() == []

    monkeypatch.setenv(DELAY_ENV, "0")
    _assert_hired(await _run(runtime))


def _stalling_child(conn, cancel_conn, parent_pid, spec) -> None:
    """Child that announces a 1 MiB answer, sends ten bytes of it and refuses to terminate."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    _probe()
    conn.send(("hello", os.getpid()))
    os.write(conn.fileno(), struct.pack("!i", 1024 * 1024) + b"x" * 10)
    time.sleep(120)


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_child_stalled_mid_message_never_blocks_the_loop(probe, monkeypatch, cancel) -> None:
    """A half-sent answer and a stubborn child leave the loop, the deadline and cancellation working."""
    monkeypatch.setattr(whatif_runtime, "_child_main", _stalling_child)
    runtime = ScenarioRuntime(
        ExecutionLimits(timeout_s=60 if cancel else 0.5), transform_catalog_factory=catalog_factory
    )
    gaps = []

    async def heartbeat() -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            gaps.append(now - last)
            last = now

    beat = asyncio.create_task(heartbeat())
    task = asyncio.create_task(_run(runtime))
    try:
        victim = await _wait_for_pidfile(probe)
        if cancel:
            await asyncio.sleep(0.5)  # the parent is now in the middle of the message
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), timeout=15)
        else:
            with pytest.raises(ValueError, match="TIMEOUT"):
                await asyncio.wait_for(asyncio.shield(task), timeout=15)
    finally:
        beat.cancel()
    assert _process_gone(victim)
    assert multiprocessing.active_children() == []
    # SIGTERM is ignored, so reaping waits out the 2 s grace period: that wait must not be ours.
    assert max(gaps) < 1.0, max(gaps)


# ── bounded queue, input limits, idempotent close ─────────────────────────


@pytest.mark.asyncio
async def test_bounded_queue_and_idempotent_close(probe, monkeypatch) -> None:
    """One active + one queued job fit; a third is rejected; close cancels both and is repeatable."""
    runtime = ScenarioRuntime(
        ExecutionLimits(timeout_s=60, max_workers=1, queue_size=1), transform_catalog_factory=catalog_factory
    )
    monkeypatch.setenv(DELAY_ENV, "120")
    active = asyncio.create_task(_run(runtime))
    victim = await _wait_for_pidfile(probe)
    queued = asyncio.create_task(_run(runtime))
    await asyncio.sleep(0.2)  # the second job is admitted and waits for the only slot

    with pytest.raises(ValueError, match="RESOURCE_LIMIT"):
        await _run(runtime)

    await runtime.close()
    outcomes = await asyncio.gather(active, queued, return_exceptions=True)
    assert all(isinstance(o, ValueError) and "CANCELLED" in str(o) for o in outcomes), outcomes
    assert _process_gone(victim)
    assert multiprocessing.active_children() == []

    started = time.monotonic()
    await runtime.close()
    await runtime.close()
    assert time.monotonic() - started < 1.0

    # The runtime stays usable after a close (the toolkit can be re-opened).
    monkeypatch.setenv(DELAY_ENV, "0")
    _assert_hired(await _run(runtime))


@pytest.mark.asyncio
async def test_input_limits_reject_before_any_process_starts() -> None:
    """Rows and bytes are checked before serialization; nothing is spawned."""
    by_rows = ScenarioRuntime(ExecutionLimits(max_rows=5), transform_catalog_factory=catalog_factory)
    with pytest.raises(ValueError, match="RESOURCE_LIMIT"):
        await _run(by_rows)
    by_bytes = ScenarioRuntime(ExecutionLimits(max_input_bytes=100), transform_catalog_factory=catalog_factory)
    with pytest.raises(ValueError, match="RESOURCE_LIMIT"):
        await _run(by_bytes)
    assert multiprocessing.active_children() == []


# ── curated catalog rebuilt and verified inside the child ─────────────────


def test_factory_must_be_importable_not_a_closure() -> None:
    """Lambdas and closures are rejected at configuration time, without starting a worker."""

    def closure() -> dict:
        return {}

    for bad in (lambda: {"unused": None}, closure):
        with pytest.raises(ValueError, match="INVALID_TRANSFORM_CONFIG"):
            ScenarioRuntime(ExecutionLimits(), transform_catalog_factory=bad)
    ScenarioRuntime(ExecutionLimits(), transform_catalog_factory=catalog_factory)
    assert multiprocessing.active_children() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("factory", "code"),
    [
        (drifted_version_factory, "TRANSFORM_VERSION_MISMATCH"),
        (drifted_code_factory, "TRANSFORM_VERSION_MISMATCH"),
        (drifted_contract_factory, "TRANSFORM_VERSION_MISMATCH"),
        (empty_factory, "TRANSFORM_NOT_AVAILABLE"),
        (None, "TRANSFORM_NOT_AVAILABLE"),
    ],
)
async def test_child_reconstructs_and_verifies_curated_catalog(factory, code, probe) -> None:
    """The child rebuilds the registration itself; any identity discrepancy fails the job with a coded error."""
    runtime = ScenarioRuntime(ExecutionLimits(timeout_s=30), transform_catalog_factory=factory)
    with pytest.raises(ValueError, match=code):
        await _run(runtime)
    if factory is drifted_version_factory:
        # Same pin against the matching catalog executes: the failure came from the identity check.
        healthy = ScenarioRuntime(ExecutionLimits(timeout_s=30), transform_catalog_factory=catalog_factory)
        _assert_hired(await _run(healthy))
        assert int(probe.read_text()) != os.getpid()


# ── toolkit wiring ────────────────────────────────────────────────────────


class _Manager:
    """Catalog stub shaped like DatasetManager (sync add/remove)."""

    def __init__(self, frames: dict) -> None:
        self.stored = dict(frames)

    def get_active_dataframes(self) -> dict:
        """Catalog contents."""
        return self.stored

    def _resolve_name(self, identifier: str) -> str:
        """Names only."""
        return identifier

    def add_dataframe(self, name=None, df=None, description=None) -> str:
        """Store a dataset."""
        self.stored[name] = df
        return name

    def remove(self, name: str) -> str:
        """Remove a dataset."""
        self.stored.pop(name, None)
        return name


@pytest.mark.asyncio
async def test_toolkit_simulate_runs_in_worker_and_close_releases_everything() -> None:
    """simulate goes through the spawn runtime; _close reaps jobs, drops scenarios and is idempotent."""
    clients = pd.DataFrame(
        {
            "customer": ["Acme", "Umbrella"],
            "revenue": [1_200_000.0, 2_100_000.0],
            "payroll": [400_000.0, 700_000.0],
            "expenses": [350_000.0, 640_000.0],
        }
    )
    manager = _Manager({"clients": clients})
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "clients",
        "bump",
        [DerivedMetric(name="ebitda", formula="revenue - payroll - expenses")],
        output_format="structured",
    )
    sid = created["scenario_id"]
    added = await toolkit.add_actions(
        sid,
        [
            WhatIfAction(
                type="adjust_metric",
                target="expenses",
                parameters={"min_pct": 15, "max_pct": 15, "group_by": "customer"},
            )
        ],
        output_format="structured",
    )
    assert added["status"] == "ok", added

    seen: set = set()

    async def watch() -> None:
        while True:
            seen.update(child.name for child in multiprocessing.active_children())
            await asyncio.sleep(0.02)

    watcher = asyncio.create_task(watch())
    try:
        out = await toolkit.simulate(sid, max_actions=2, output_format="structured")
    finally:
        watcher.cancel()
    assert out["status"] == "ok", out
    assert "whatif-scenario-worker" in seen
    # Independent oracle: both customers' expenses +15% => 1.138.500.
    assert manager.stored[out["result_dataset"]]["expenses"].sum() == pytest.approx(1_138_500.0)
    assert multiprocessing.active_children() == []

    await toolkit._close()
    await toolkit._close()
    assert toolkit._scenarios == {} and toolkit._snapshots == {}
    assert not any(name.startswith("whatif_") for name in manager.stored)
