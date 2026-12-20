"""``WorkerHandle`` tests for FEAT-380 Module 3 (deadline SIGKILL, AC2/AC3/AC11).

These tests spawn REAL worker subprocesses (`PythonREPLTool` imports
pandas/numpy/matplotlib), so they need a generous `RLIMIT_AS` to boot — see
`real_worker_config` in `test_worker.py`'s reasoning, mirrored here.
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import importlib
import io
import os
import pickle
import signal
import subprocess
import sys
import threading
import time

import pytest

from parrot.tools.repl_worker.handle import (
    NamespaceTimeoutError,
    WorkerBootstrapError,
    WorkerHandle,
)
from parrot.tools.repl_worker.protocol import (
    ReadyResponse,
    SnapshotResponse,
    ValueResponse,
    WorkerConfig,
)


def _guard_refused_payload() -> dict:
    """An encoded value the insecure-deserialization guard refuses.

    ``_io.StringIO`` is not on any allowlist tier, so this stands in for
    whatever untransportable object a namespace happens to hold — without
    tying the test to a library whose allow status may change.
    """
    return {"__repl_worker_pickle_b64__": base64.b64encode(pickle.dumps(io.StringIO("x"))).decode("ascii")}


abstract_module = importlib.import_module("parrot.tools.abstract")

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="rlimits are POSIX-only")

#: Delays the WORKER's own bootstrap deterministically (FEAT-500 tests):
#: `setup_code` is mirrored into the child via `repl_kwargs` and executed by
#: the worker's own `PythonREPLTool._bootstrap()`. No test hook in production
#: code is needed to reproduce a slow cold start.
SLOW_BOOTSTRAP = {"setup_code": "import time\ntime.sleep(3)"}


@pytest.fixture
def report_dir(tmp_path, monkeypatch):
    """A per-test report dir that passes `AbstractTool`'s output_dir guard.

    Both halves are needed: `abstract_module.STATIC_DIR` is patched for THIS
    (parent/test) process, and the `STATIC_DIR` env var is set for any
    spawned WORKER subprocess (which re-imports `parrot.conf` fresh and
    inherits the parent's environment), so its own `AbstractTool.__init__`
    guard check passes too (FEAT-521 TASK-2781 finding — see completion note).
    """
    monkeypatch.setattr(abstract_module, "STATIC_DIR", tmp_path)
    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    return str(tmp_path)


@pytest.fixture
def real_worker_config():
    """Generous AS (spec default ~4 GiB) so the real worker can actually boot."""
    return WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=5, prewarm_pool_size=0)


@pytest.fixture
def fast_deadline_config():
    """Same generous AS, but a short deadline so timeout tests stay quick.

    FEAT-521: `interrupt_before_kill=False` — these deadline tests use a
    plain `while True: pass` specifically to exercise the deterministic
    SIGKILL path (AC2/AC4 from FEAT-380/500); interrupt-before-kill
    behavior now has its own dedicated coverage in `test_interrupt.py`.
    """
    return WorkerConfig(
        deadline_ms=1_500,
        interrupt_grace_ms=500,  # unused when interrupt_before_kill=False, but still validated
        interrupt_before_kill=False,
        max_workers=2,
        idle_ttl_seconds=5,
        prewarm_pool_size=0,
    )


@pytest.fixture
def tiny_as_config():
    """AS too small for `PythonREPLTool` to even finish importing pandas/numpy.

    Verified empirically in this environment: importing `numpy.random`'s
    compiled extensions fails to `mmap` under a 512 MiB (and even 1 GiB)
    `RLIMIT_AS` — the worker process dies with an `ImportError: ... failed
    to map segment from shared object` traceback on stderr *before* it ever
    reads a frame. This reliably reproduces "memory pressure kills the
    worker, not the test runner" (AC3) without relying on a runtime
    allocation racing against CPython's own clean `MemoryError` handling
    (which frequently does NOT crash the process — see this task's
    Completion Note for the full reasoning).

    FEAT-521: `memory_soft/hard_limit_bytes=0` — this test is specifically
    about the pre-existing `RLIMIT_AS` crash-at-import mechanism, not the
    new host-side RSS guardrails (whose default `memory_hard_limit_bytes`
    would otherwise exceed this deliberately tiny `rlimit_as_bytes` and
    fail `WorkerConfig`'s own `hard <= rlimit_as_bytes` validator).
    """
    return WorkerConfig(
        rlimit_as_bytes=512 * 1024**2,
        memory_soft_limit_bytes=0,
        memory_hard_limit_bytes=0,
        deadline_ms=5_000,
        max_workers=2,
        idle_ttl_seconds=5,
        prewarm_pool_size=0,
    )


class TestDeadline:
    async def test_deadline_sigkill(self, fast_deadline_config, report_dir):
        """Infinite loop -> killed at deadline; handle reports not alive (AC2)."""
        handle = WorkerHandle(fast_deadline_config, output_dir=report_dir)
        await handle.start()
        try:
            result = await handle.execute("while True:\n    pass")
            assert isinstance(result, dict)
            assert result["status"] == "error"
            assert "timeout" in result["result"].lower()
            assert handle.is_alive is False
        finally:
            await handle.kill()

    async def test_namespace_loss_error_shape(self, real_worker_config, report_dir):
        """After a kill: {status, result, error} dict, cause differentiated,
        previously-created variable names listed, instruction to recreate state (AC11)."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        ok = await handle.execute("y = 42")
        assert isinstance(ok, str)

        await handle.kill()
        result = await handle.execute("z = 1")

        assert isinstance(result, dict)
        assert result["status"] == "error"
        assert result["result"] == result["error"]
        assert "y" in result["result"]
        assert "recreate" in result["result"].lower()
        # cause differentiated: killed deliberately (not via deadline timeout)
        assert "crash" in result["result"].lower() or "cause" not in result["result"].lower()

    @posix_only
    async def test_memory_limit_kills_worker(self, tiny_as_config, report_dir):
        """A too-small RLIMIT_AS kills the worker only; cause != timeout (AC3).

        Reported cause is "memory" (stderr shows the mmap failure) — see
        `tiny_as_config` for why this uses an import-time crash rather than
        a runtime allocation.
        """
        handle = WorkerHandle(tiny_as_config, output_dir=report_dir)
        await handle.start()
        result = await handle.execute("x = 1")

        assert isinstance(result, dict)
        assert result["status"] == "error"
        assert "timeout" not in result["result"].lower()
        assert "memory" in result["result"].lower()
        assert handle.is_alive is False
        # The test runner itself is unaffected — reaching this line proves it.


class TestPing:
    async def test_ping_true_when_alive(self, real_worker_config, report_dir):
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            assert await handle.ping() is True
        finally:
            await handle.kill()

    async def test_ping_false_after_kill(self, real_worker_config, report_dir):
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        await handle.kill()
        assert await handle.ping() is False


class TestNamespaceAPI:
    async def test_execute_contract_invariant(self, real_worker_config, report_dir):
        """G5: str-shaped success / dict-shaped error, matching the in-process REPL."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            ok = await handle.execute("x = 1 + 1")
            assert isinstance(ok, str)

            err = await handle.execute("raise ValueError('boom')")
            assert isinstance(err, dict)
            assert err["status"] in ("error", "done_with_errors")
        finally:
            await handle.kill()

    async def test_get_set_var_round_trip(self, real_worker_config, report_dir):
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            await handle.set_var("answer", 42)
            value = await handle.get_var("answer")
            assert value == 42
            assert "answer" in handle.known_vars
        finally:
            await handle.kill()

    async def test_list_vars_and_snapshot(self, real_worker_config, report_dir):
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            await handle.execute("greeting = 'hi'")
            names = await handle.list_vars()
            assert "greeting" in names
            assert "pd" in names

            data = await handle.snapshot()
            assert data.get("greeting") == "hi"
        finally:
            await handle.kill()

    async def test_snapshot_survives_unpicklable_value(self, real_worker_config, report_dir, monkeypatch):
        """An untransportable value no longer costs the whole snapshot (FEAT-751).

        The example used to be an altair ``Chart``, which the guard now
        allows on purpose (altair is one of the libraries the sandbox can
        import, so its values must be able to come back — see
        `test_snapshot_keeps_an_altair_chart`). The sandbox's import gate
        will not let worker code build a still-refused value either, so the
        refusal is injected at the transport instead: what is under test
        here is the per-variable tolerance, not which modules are allowed.
        """
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)

        async def fake_send(request, timeout):
            return SnapshotResponse(data={"greeting": "hi", "buffer": _guard_refused_payload()})

        monkeypatch.setattr(handle, "_send", fake_send)
        data = await handle.snapshot()
        assert data["greeting"] == "hi"
        assert data["buffer"] == "<buffer: refused by insecure-deserialization guard (not transportable)>"

    async def test_snapshot_keeps_an_altair_chart(self, real_worker_config, report_dir):
        """A chart is data the agent legitimately produces — it must survive
        the round trip now that altair's schema modules are allowlisted."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            await handle.execute(
                "chart = altair.Chart(pd.DataFrame({'a': [1, 2]}).reset_index())"
                ".mark_line().encode(x='index', y='a')"
            )
            data = await handle.snapshot()
            assert type(data["chart"]).__name__ == "Chart"
        finally:
            await handle.kill()

    async def test_get_var_degrades_instead_of_raising(self, real_worker_config, report_dir, monkeypatch):
        """`PandasAgent` reads result variables through `get_var()`; a value
        the guard refuses must come back as a placeholder, not raise — a
        raise there surfaces to the end user as a failed answer."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)

        async def fake_send(request, timeout):
            return ValueResponse(name="buffer", value=_guard_refused_payload())

        monkeypatch.setattr(handle, "_send", fake_send)
        assert await handle.get_var("buffer") == (
            "<buffer: refused by insecure-deserialization guard (not transportable)>"
        )

    async def test_get_var_returns_a_string_index(self, real_worker_config, report_dir):
        """The reported PandasAgent failure, end to end: under pandas 3 a
        string Index is pyarrow-backed and used to raise out of `get_var()`."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            await handle.execute("frame = pd.DataFrame({'s': ['a', 'b'], 'n': [1, 2]})\ncols = frame.columns")
            assert list(await handle.get_var("cols")) == ["s", "n"]
        finally:
            await handle.kill()

    async def test_reset_clears_known_vars(self, real_worker_config, report_dir):
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            await handle.execute("temp = 1")
            assert "temp" in handle.known_vars
            await handle.reset()
            assert handle.known_vars == []
        finally:
            await handle.kill()

    async def test_inject_dataframe(self, real_worker_config, report_dir):
        """Arrow IPC/shm transport (TASK-1945) — see test_transport.py for
        full roundtrip/fallback/shm-leak coverage; this is a handle-level
        smoke test that the API works end-to-end."""
        import pandas as pd

        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            df = pd.DataFrame({"a": [1, 2, 3]})
            await handle.inject_dataframe("df", df)
            value = await handle.get_var("df")
            pd.testing.assert_frame_equal(value, df)
        finally:
            await handle.kill()


class TestReadiness:
    """FEAT-500 G1/AC1-AC2: the readiness handshake."""

    async def test_handle_wait_ready_success(self, real_worker_config, report_dir):
        """After `start()`, the handle resolves the worker's ReadyResponse."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        try:
            ready = await handle.wait_ready()
            assert isinstance(ready, ReadyResponse)
            assert ready.pid == handle._proc.pid
            assert handle.is_ready is True
            # Idempotent: a second waiter gets the same outcome.
            assert await handle.wait_ready() is ready
        finally:
            await handle.kill()

    async def test_handle_bootstrap_timeout_kills_and_reports(self, report_dir):
        """AC2: budget expiry kills the worker and reports pid + budget."""
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=5,
            prewarm_pool_size=0,
            bootstrap_timeout_ms=500,
        )
        handle = WorkerHandle(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP)
        await handle.start()
        pid = handle._proc.pid
        try:
            with pytest.raises(WorkerBootstrapError, match="500") as excinfo:
                await handle.wait_ready()
            assert str(pid) in str(excinfo.value)
            assert "stderr tail" in str(excinfo.value)
            assert handle.is_alive is False
            assert handle.is_ready is False
        finally:
            await handle.kill()

    async def test_handle_send_waits_for_ready(self, real_worker_config, report_dir):
        """AC1/AC6: seeding a still-booting worker no longer times out at 5 s.

        This is the exact call that used to kill the worker: `set_var()` on a
        worker whose bootstrap outlasts the old hard-coded 5 s budget.
        """
        handle = WorkerHandle(real_worker_config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP)
        await handle.start()
        try:
            await handle.set_var("x", 1)
            assert await handle.get_var("x") == 1
            assert handle.is_alive is True
        finally:
            await handle.kill()

    async def test_fresh_spawn_bootstrap_failure_returns_loss_dict(self, report_dir):
        """AC2/AC11: on the execute path a bootstrap failure is a G5 dict, never a raise."""
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=5,
            prewarm_pool_size=0,
            bootstrap_timeout_ms=500,
        )
        handle = WorkerHandle(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP)
        await handle.start()
        try:
            result = await handle.execute("x = 1")
            assert isinstance(result, dict)
            assert result["status"] == "error"
            assert result["error"]  # AC5: never blank
            assert "ready" in result["result"].lower()
        finally:
            await handle.kill()


class TestNonLethalTimeouts:
    """FEAT-500 G2/U2/AC3: only the execute deadline kills."""

    async def test_namespace_timeout_is_non_lethal(self, report_dir, monkeypatch):
        """A namespace-request timeout is messaged, keeps the worker, and drains."""
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=5,
            prewarm_pool_size=0,
            namespace_timeout_ms=200,
        )
        handle = WorkerHandle(config, output_dir=report_dir)
        await handle.start()
        await handle.wait_ready()
        real_roundtrip = handle._roundtrip

        def slow_roundtrip(request):
            time.sleep(1.0)
            return real_roundtrip(request)

        monkeypatch.setattr(handle, "_roundtrip", slow_roundtrip)
        try:
            with pytest.raises(NamespaceTimeoutError) as excinfo:
                await handle.list_vars()
            # AC5: the old bare TimeoutError had str() == ""
            assert str(excinfo.value)
            assert "still alive" in str(excinfo.value)
            # AC3: the worker — and its namespace — survived.
            assert handle.is_alive is True

            monkeypatch.setattr(handle, "_roundtrip", real_roundtrip)
            await asyncio.sleep(1.2)  # let the parked reply land
            names = await handle.list_vars()
            assert isinstance(names, list)
            assert "pd" in names  # the drained frame was not mis-attributed
        finally:
            await handle.kill()

    async def test_namespace_api_after_soft_timeout_keeps_state(self, report_dir, monkeypatch):
        """AC3: state set before a non-lethal timeout is still there afterwards."""
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=5,
            prewarm_pool_size=0,
            namespace_timeout_ms=200,
        )
        handle = WorkerHandle(config, output_dir=report_dir)
        await handle.start()
        await handle.wait_ready()
        try:
            await handle.execute("x = 1")
            real_roundtrip = handle._roundtrip

            def slow_roundtrip(request):
                time.sleep(1.0)
                return real_roundtrip(request)

            monkeypatch.setattr(handle, "_roundtrip", slow_roundtrip)
            with pytest.raises(NamespaceTimeoutError):
                await handle.list_vars()
            monkeypatch.setattr(handle, "_roundtrip", real_roundtrip)
            await asyncio.sleep(1.2)

            assert await handle.get_var("x") == 1
        finally:
            await handle.kill()

    async def test_execute_deadline_is_still_lethal(self, fast_deadline_config, report_dir):
        """AC4: the execute deadline remains the one lethal budget."""
        handle = WorkerHandle(fast_deadline_config, output_dir=report_dir)
        await handle.start()
        try:
            result = await handle.execute("while True:\n    pass")
            assert isinstance(result, dict)
            assert result["status"] == "error"
            assert "timeout" in result["result"].lower()
            assert handle.is_alive is False
        finally:
            await handle.kill()

    async def test_kill_leaves_no_ready_task_or_pending_reply(self, real_worker_config, report_dir):
        """AC12: `kill()` tears down the readiness task and any parked reply."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        await handle.wait_ready()
        await handle.kill()
        assert handle._ready_task is None
        assert handle._pending_reply is None
        assert handle.is_alive is False

    async def test_wait_ready_after_kill_reports_a_message(self, real_worker_config, report_dir):
        """AC5: a handle killed before readiness never leaves `wait_ready()` hanging."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        await handle.kill()
        with pytest.raises(WorkerBootstrapError) as excinfo:
            await asyncio.wait_for(handle.wait_ready(), timeout=5)
        assert str(excinfo.value)


class TestConcurrencyRegressions:
    """Code-review findings (FEAT-500): cancellation and drain edge cases."""

    async def test_cancelled_send_parks_the_reply(self, real_worker_config, report_dir, monkeypatch):
        """A cancelled caller must not leave the pipe owned by an untracked thread.

        `_send()` shields its executor round-trip, so cancelling the awaiting
        task does NOT stop the thread that is mid-`read_frame()`. If that
        future were not parked, the next `_send()` would write while the old
        thread is still reading — two readers on one pipe, and every later
        reply shifted by a frame.
        """
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        await handle.wait_ready()
        real_roundtrip = handle._roundtrip

        def slow_roundtrip(request):
            time.sleep(1.0)
            return real_roundtrip(request)

        monkeypatch.setattr(handle, "_roundtrip", slow_roundtrip)
        try:
            task = asyncio.create_task(handle.list_vars())
            await asyncio.sleep(0.2)  # let it write the request and block
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            # The straggler is tracked, and the worker was NOT killed.
            assert handle._pending_reply is not None
            assert handle.is_alive is True

            monkeypatch.setattr(handle, "_roundtrip", real_roundtrip)
            await asyncio.sleep(1.2)  # let the parked reply land
            names = await handle.list_vars()
            # Correct frame, not the parked one mis-attributed.
            assert isinstance(names, list)
            assert "pd" in names
            assert handle._pending_reply is None
        finally:
            await handle.kill()

    async def test_execute_after_undrained_timeout_is_not_reported_as_loss(self, report_dir, monkeypatch):
        """A drain timeout inside `execute()` must not claim the namespace was lost.

        `NamespaceTimeoutError` subclasses `TimeoutError` (== `asyncio.
        TimeoutError` on 3.11+), so without an explicit branch `execute()`
        would report "execution exceeded deadline_ms" and "ALL variables were
        lost" for a worker that is alive with its namespace intact.
        """
        # `execute()` drains with ITS OWN budget (deadline_ms + 250 ms grace),
        # so the deadline must be SHORTER than the straggler, or execute()
        # simply waits it out and succeeds (itself correct behaviour — this
        # test needs the drain to actually expire).
        config = WorkerConfig(
            deadline_ms=1_000,
            interrupt_grace_ms=500,
            max_workers=2,
            idle_ttl_seconds=5,
            prewarm_pool_size=0,
            namespace_timeout_ms=200,
        )
        handle = WorkerHandle(config, output_dir=report_dir)
        await handle.start()
        await handle.wait_ready()
        try:
            await handle.execute("x = 1")
            real_roundtrip = handle._roundtrip

            def slow_roundtrip(request):
                time.sleep(3.0)
                return real_roundtrip(request)

            monkeypatch.setattr(handle, "_roundtrip", slow_roundtrip)
            with pytest.raises(NamespaceTimeoutError):
                await handle.list_vars()

            # Straggler still in flight -> execute()'s drain step times out.
            result = await handle.execute("y = 2")
            assert isinstance(result, dict)
            assert result["status"] == "error"
            assert result["error"]
            assert "lost" not in result["result"].lower()
            assert handle.is_alive is True

            # And the namespace really did survive.
            monkeypatch.setattr(handle, "_roundtrip", real_roundtrip)
            await asyncio.sleep(3.2)
            assert await handle.get_var("x") == 1
        finally:
            await handle.kill()

    async def test_deadline_kill_survives_a_saturated_executor(self, report_dir):
        """AC4/AC12: the SIGKILL path must not queue behind the reads it interrupts.

        `_kill_process()` runs on a dedicated `_lifecycle_executor`. If it
        shared `self._executor` with `_roundtrip()`/`_await_ready()`, then once
        every thread there is parked on a blocking `read_frame()` the timed-out
        `execute()` could never get a thread to run the kill — while freeing a
        thread required that kill. Reproduced as a hard hang (execute() never
        returning and `kill()` hanging too) with the one-thread executor below.

        FEAT-521: `interrupt_before_kill=False` — this test is specifically
        about the deterministic SIGKILL path, not interrupt-before-kill
        (covered separately in `test_interrupt.py`).
        """
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="saturated")
        config = WorkerConfig(
            deadline_ms=1_000,
            interrupt_grace_ms=500,  # unused when interrupt_before_kill=False, but still validated
            interrupt_before_kill=False,
            max_workers=2,
            idle_ttl_seconds=5,
            prewarm_pool_size=0,
        )
        handle = WorkerHandle(config, output_dir=report_dir, executor=executor)
        await handle.start()
        await handle.wait_ready()
        try:
            # Generous ceiling: the point is that it returns AT ALL.
            result = await asyncio.wait_for(handle.execute("while True:\n    pass"), timeout=20.0)
            assert isinstance(result, dict)
            assert result["status"] == "error"
            assert "timeout" in result["result"].lower()
            assert handle.is_alive is False
        finally:
            await asyncio.wait_for(handle.kill(), timeout=10.0)
            executor.shutdown(wait=False, cancel_futures=True)

    async def test_death_summary_reports_exit_code_and_stderr(self, real_worker_config, report_dir):
        """The public accessor the pool uses instead of reading private attrs."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        exit_code, stderr_tail = handle.death_summary()
        assert exit_code is None  # never spawned
        assert stderr_tail == ""

        await handle.start()
        await handle.wait_ready()
        await handle.kill()

        exit_code, stderr_tail = handle.death_summary()
        assert exit_code is not None  # reaped by kill()
        assert isinstance(stderr_tail, str)

    async def test_concurrent_kills_are_serialized(self, real_worker_config, report_dir):
        """`_kill_process()`'s poll() guard is not atomic — a lock serializes it.

        Several independent paths can race to tear the process down (a lethal
        deadline, the bootstrap-timeout branch, `_classify_death()`, an explicit
        `kill()`), and `Popen.kill()`/`.wait()` are not documented as safe to
        call concurrently from multiple threads.
        """
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        await handle.start()
        await handle.wait_ready()
        try:
            results = await asyncio.gather(*(handle._kill_process() for _ in range(5)), return_exceptions=True)
            assert all(not isinstance(r, BaseException) for r in results), results
            assert handle.is_alive is False
        finally:
            await handle.kill()


class TestStartResourceOwnership:
    """FEAT-1046 M2/AC6: failed or cancelled ``start()`` leaks no fd and no child."""

    @staticmethod
    def _fd_count() -> int:
        return len(os.listdir("/proc/self/fd"))

    async def test_popen_failure_closes_all_pipe_fds(self, real_worker_config, report_dir, monkeypatch):
        """A failing Popen leaves the descriptor count unchanged and re-raises the OSError."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)

        def boom(*args, **kwargs):
            raise OSError("spawn refused by test")

        monkeypatch.setattr(subprocess, "Popen", boom)
        before = self._fd_count()
        with pytest.raises(OSError, match="spawn refused by test"):
            await handle.start()
        assert self._fd_count() == before
        await handle.kill()

    async def test_second_pipe_failure_closes_first_pair(self, real_worker_config, report_dir, monkeypatch):
        """os.pipe() failing on its second call closes the first pair."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        real_pipe = os.pipe
        calls = 0

        def flaky_pipe():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("second pipe refused by test")
            return real_pipe()

        monkeypatch.setattr(os, "pipe", flaky_pipe)
        before = self._fd_count()
        with pytest.raises(OSError, match="second pipe refused by test"):
            await handle.start()
        assert calls == 2
        assert self._fd_count() == before
        await handle.kill()

    async def test_cancelled_start_reaps_late_child(self, real_worker_config, report_dir, monkeypatch):
        """Cancelling start() mid-spawn never leaves a live child after kill()."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        entered = threading.Event()
        release = threading.Event()
        spawned: dict = {}
        real_popen = subprocess.Popen

        def gated_popen(*args, **kwargs):
            entered.set()
            assert release.wait(timeout=30)
            proc = real_popen(*args, **kwargs)
            spawned["proc"] = proc
            return proc

        monkeypatch.setattr(subprocess, "Popen", gated_popen)
        task = asyncio.create_task(handle.start())
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, entered.wait, 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await asyncio.wait_for(handle.kill(), timeout=30)
        assert "proc" in spawned, "the gated spawn never ran"
        assert spawned["proc"].poll() is not None, "the late child was never reaped"
        assert spawned["proc"].stdout.closed and spawned["proc"].stderr.closed

    async def test_cancelled_start_keeps_child_fds_until_spawn_finishes(
        self, real_worker_config, report_dir, monkeypatch
    ):
        """The child's pipe ends stay open while the executor's Popen may still use them."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        entered = threading.Event()
        release = threading.Event()
        still_open: list[bool] = []
        real_popen = subprocess.Popen

        def gated_popen(*args, **kwargs):
            entered.set()
            assert release.wait(timeout=30)
            still_open.extend(os.path.exists(f"/proc/self/fd/{fd}") for fd in kwargs["pass_fds"])
            return real_popen(*args, **kwargs)

        monkeypatch.setattr(subprocess, "Popen", gated_popen)
        before = self._fd_count()
        task = asyncio.create_task(handle.start())
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, entered.wait, 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await asyncio.wait_for(handle.kill(), timeout=30)
        assert still_open == [True, True]
        assert self._fd_count() == before

    async def test_kill_propagates_caller_cancellation(self, real_worker_config, report_dir):
        """Cancelling kill() while it joins the reaper cancels the caller, not the reaper."""
        handle = WorkerHandle(real_worker_config, output_dir=report_dir)
        release = asyncio.Event()
        reaper = asyncio.create_task(release.wait())
        handle._late_spawn_task = reaper
        killer = asyncio.create_task(handle.kill())
        await asyncio.sleep(0)
        killer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await killer
        assert not reaper.done()
        release.set()
        await handle.kill()
        assert reaper.done()


#: Worker-side hooks mirrored through `repl_kwargs`: a child that receives EOF,
#: leaves its service loop and then stalls (or also ignores SIGTERM) at exit.
STALL_AT_EXIT = {"setup_code": "import atexit, time\natexit.register(time.sleep, 60)"}
IGNORE_SIGTERM = {
    "setup_code": (
        "import atexit, signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "atexit.register(time.sleep, 60)"
    )
}


async def _ready_handle(config: WorkerConfig, report_dir: str, **kwargs) -> WorkerHandle:
    """Spawn a real worker and wait for its readiness frame."""
    handle = WorkerHandle(config, output_dir=report_dir, **kwargs)
    await handle.start()
    await handle.wait_ready()
    return handle


def _assert_torn_down(handle: WorkerHandle) -> None:
    """The child is reaped and no pipe, task or parked reply is left behind."""
    assert handle._proc.returncode is not None
    assert handle._to_worker is None and handle._from_worker is None
    assert handle._ready_task is None
    assert handle._stdio_task is None
    assert handle._observer_task is None
    assert handle._pending_reply is None


class TestGracefulRetirement:
    """FEAT-1046 M5a: EOF first, SIGTERM at 80% of the budget, kill at the deadline."""

    async def test_idle_child_exits_on_eof_without_signal(self, real_worker_config, report_dir):
        handle = await _ready_handle(real_worker_config, report_dir)
        try:
            await handle.retire(deadline=time.monotonic() + 10)

            assert handle._retirement_outcome == "graceful"
            assert handle._proc.returncode == 0
            assert handle._retirement_elapsed < 8
            _assert_torn_down(handle)
            with pytest.raises(RuntimeError, match="retiring"):
                await handle.list_vars()
        finally:
            await handle.kill()

    @posix_only
    async def test_stalled_child_escalates_within_deadline(self, real_worker_config, report_dir):
        handle = await _ready_handle(real_worker_config, report_dir, repl_kwargs=STALL_AT_EXIT)
        try:
            started = time.monotonic()
            await handle.retire(deadline=started + 3)

            assert handle._retirement_outcome == "terminated"
            assert handle._proc.returncode == -signal.SIGTERM
            assert 2.3 <= time.monotonic() - started < 4
            _assert_torn_down(handle)
        finally:
            await handle.kill()

    async def test_active_work_is_terminated_without_eof(self, real_worker_config, report_dir):
        handle = await _ready_handle(real_worker_config, report_dir)
        try:
            running = asyncio.create_task(handle.execute("while True:\n    pass"))
            await asyncio.sleep(0.3)
            await handle.retire(deadline=time.monotonic() + 2)

            assert handle._retirement_outcome == "terminated"
            result = await asyncio.wait_for(running, timeout=5)
            assert result["status"] == "error"
            _assert_torn_down(handle)
        finally:
            await handle.kill()

    async def test_admitted_work_completes_before_eof(self, real_worker_config, report_dir):
        handle = await _ready_handle(real_worker_config, report_dir)
        try:
            running = asyncio.create_task(handle.execute("import time\ntime.sleep(1)\nprint('done')"))
            await asyncio.sleep(0.2)
            await handle.retire(deadline=time.monotonic() + 10)

            assert "done" in await running
            assert handle._retirement_outcome == "graceful"
        finally:
            await handle.kill()

    @posix_only
    async def test_sigterm_ignoring_child_is_killed_at_deadline(self, real_worker_config, report_dir):
        handle = await _ready_handle(real_worker_config, report_dir, repl_kwargs=IGNORE_SIGTERM)
        try:
            started = time.monotonic()
            await handle.retire(deadline=started + 2)

            assert handle._retirement_outcome == "killed"
            assert handle._proc.returncode == -signal.SIGKILL
            assert 2 <= time.monotonic() - started < 4
            _assert_torn_down(handle)
        finally:
            await handle.kill()

    async def test_concurrent_retire_reaps_once(self, real_worker_config, report_dir, monkeypatch):
        handle = await _ready_handle(real_worker_config, report_dir)
        teardowns = 0
        real_kill = handle.kill

        async def counting_kill():
            nonlocal teardowns
            teardowns += 1
            await real_kill()

        monkeypatch.setattr(handle, "kill", counting_kill)
        try:
            deadline = time.monotonic() + 10
            cancelled = asyncio.create_task(handle.retire(deadline=deadline))
            await asyncio.sleep(0)
            cancelled.cancel()
            with pytest.raises(asyncio.CancelledError):
                await cancelled
            await asyncio.gather(*(handle.retire(deadline=deadline) for _ in range(3)))

            assert teardowns == 1
            _assert_torn_down(handle)
        finally:
            await real_kill()

    @posix_only
    async def test_kill_preempts_retire(self, real_worker_config, report_dir):
        handle = await _ready_handle(real_worker_config, report_dir, repl_kwargs=IGNORE_SIGTERM)
        try:
            started = time.monotonic()
            retiring = asyncio.create_task(handle.retire(deadline=started + 60))
            await asyncio.sleep(0.5)
            await handle.kill()
            await asyncio.wait_for(retiring, timeout=5)

            assert time.monotonic() - started < 5
            assert handle._retirement_outcome == "killed"
            _assert_torn_down(handle)
        finally:
            await handle.kill()


def _start_on_a_closed_loop(config: WorkerConfig, report_dir: str, *, ready: bool, **kwargs) -> WorkerHandle:
    """Start a real worker on a throwaway ``asyncio.run()`` loop and return it once that loop is closed.

    ``ready=False`` boots with ``SLOW_BOOTSTRAP``, so the readiness future is still pending when the loop closes.
    """
    if ready:
        return asyncio.run(_ready_handle(config, report_dir, **kwargs))
    handle = WorkerHandle(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP, **kwargs)
    asyncio.run(handle.start())
    return handle


class TestClosedLoopTeardown:
    """FEAT-1060 M1: a handle whose start loop closed is torn down from another loop, or without one.

    Sync tests on purpose: each ``asyncio.run()`` owns one loop (same pattern as test_pool.py's moved-pool test).
    """

    def test_fail_ready_leaves_a_closed_loops_future_alone(self, real_worker_config):
        """``_fail_ready()`` neither raises nor resolves a readiness future of a closed loop."""
        handle = WorkerHandle(real_worker_config)
        try:
            loop = asyncio.new_event_loop()
            handle._ready = loop.create_future()
            loop.close()
            handle._fail_ready("x")
            assert not handle._ready.done()
        finally:
            handle.close_now()

    @pytest.mark.parametrize("ready", [False, True], ids=["booting", "ready"])
    def test_kill_from_a_second_loop_after_the_first_closed(self, real_worker_config, report_dir, ready):
        """``kill()`` on loop B raises nothing and leaves no child for a handle started on closed loop A."""
        handle = _start_on_a_closed_loop(real_worker_config, report_dir, ready=ready)
        proc = handle._proc
        try:
            if not ready:
                assert not handle._ready.done()
            asyncio.run(handle.kill())
            assert proc.returncode is not None
            _assert_torn_down(handle)
            if not ready:
                assert not handle._ready.done()
                assert handle.is_ready is False
        finally:
            handle.kill_now()

    @pytest.mark.parametrize("ready", [False, True], ids=["booting", "ready"])
    def test_retire_from_a_second_loop_after_the_first_closed(self, real_worker_config, report_dir, ready):
        """``retire()`` on loop B raises nothing, records an outcome and tears the handle down."""
        handle = _start_on_a_closed_loop(real_worker_config, report_dir, ready=ready)
        proc = handle._proc
        try:
            asyncio.run(handle.retire(deadline=time.monotonic() + 5))
            assert proc.returncode is not None
            _assert_torn_down(handle)
            if ready:
                assert handle._retirement_outcome == "graceful"
            else:
                # EOF or SIGTERM, timing-dependent on a still-booting worker.
                assert handle._retirement_outcome is not None
        finally:
            handle.kill_now()

    def test_close_now_closes_both_pipes_and_is_idempotent(self, real_worker_config, report_dir):
        """``close_now()`` reaps the child, closes both pipes and the owned executors; a second call is a no-op."""
        injected = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        handle = _start_on_a_closed_loop(real_worker_config, report_dir, ready=True, executor=injected)
        proc = handle._proc
        to_worker = handle._to_worker
        from_worker = handle._from_worker
        try:
            assert handle.close_now() is True
            assert to_worker.closed and from_worker.closed
            assert handle._to_worker is None and handle._from_worker is None
            assert proc.returncode is not None
            with pytest.raises(RuntimeError):
                handle._lifecycle_executor.submit(int)
            with pytest.raises(RuntimeError):
                handle._stdio_executor.submit(int)
            # An injected executor belongs to its owner — never shut down.
            assert injected.submit(int, "1").result(timeout=5) == 1
            assert handle.close_now() is True
            assert handle._to_worker is None and handle._from_worker is None
        finally:
            handle.kill_now()
            injected.shutdown(wait=False)
