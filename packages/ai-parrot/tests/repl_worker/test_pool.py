"""``WorkerPool`` lifecycle tests for FEAT-380 Module 4 (AC10/AC12).

Real worker subprocesses are spawned throughout, so every fixture uses a
generous `RLIMIT_AS` (spec default ~4 GiB) — see `test_worker.py`'s
`real_worker_config` reasoning: `PythonREPLTool` imports pandas/numpy/
matplotlib, which fail to `mmap` their compiled extensions under the spec's
illustrative 512 MiB "fast tests" fixture.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import gc
import importlib
import logging
import os
import time
import weakref

import pandas as pd
import pytest
from pydantic import ValidationError

from parrot import conf
from parrot.tools.repl_worker import pool as pool_module
from parrot.tools.repl_worker import registry as registry_module
from parrot.tools.repl_worker.fs_isolation import landlock_abi
from parrot.tools.repl_worker.pool import WorkerPool, WorkerPoolExhaustedError
from parrot.tools.repl_worker.protocol import WorkerConfig
from parrot.tools.repl_worker.registry import ReplPoolRegistry, ReplSessionKey, ReplWorkerBudget

abstract_module = importlib.import_module("parrot.tools.abstract")

#: FEAT-1060: ReplPoolRegistry.register() refuses agent scope without Linux Landlock.
needs_landlock = pytest.mark.skipif(
    landlock_abi() < 1, reason="Linux Landlock unavailable: ReplPoolRegistry refuses agent scope (FEAT-1060)"
)


@pytest.fixture
def report_dir(tmp_path, monkeypatch):
    """A per-test report dir that passes `AbstractTool`'s output_dir guard.

    Both halves are needed: `abstract_module.STATIC_DIR` is patched for THIS
    (parent/test) process, and the `STATIC_DIR` env var is set for any
    spawned WORKER subprocess (which re-imports `parrot.conf` fresh and
    inherits the parent's environment) — see `test_interrupt.py`'s
    `report_dir` fixture docstring for the full finding (FEAT-521 TASK-2781).
    """
    monkeypatch.setattr(abstract_module, "STATIC_DIR", tmp_path)
    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    return str(tmp_path)


@pytest.fixture(autouse=True)
def process_budget(monkeypatch):
    """A fresh process budget with a roomy cap, independent of the host's CPU count."""
    budget = ReplWorkerBudget()
    monkeypatch.setattr(registry_module, "_PROCESS_BUDGET", budget)
    monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 16)
    return budget


@pytest.fixture
def worker_config():
    """Tiny ceiling, short TTL, no prewarm — mirrors the spec's fixture,
    with a real-worker-sized RLIMIT_AS (see module docstring)."""
    return WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=5, prewarm_pool_size=0)


#: Delays the WORKER's own bootstrap deterministically (FEAT-500): mirrored
#: into the child via `repl_kwargs` and run by its own
#: `PythonREPLTool._bootstrap()`. No test hook in production code.
SLOW_BOOTSTRAP = {"setup_code": "import time\ntime.sleep(3)"}


class TestWorkerPool:
    async def test_pool_ceiling_rejects(self, worker_config, report_dir):
        """3rd concurrent session with max_workers=2 -> WorkerPoolExhaustedError immediately (AC12)."""
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            await pool.acquire("a")
            await pool.acquire("b")

            start = time.monotonic()
            with pytest.raises(WorkerPoolExhaustedError):
                await pool.acquire("c")
            elapsed = time.monotonic() - start
            # Rejected immediately — no queueing/waiting on a free slot.
            assert elapsed < 1.0
        finally:
            await pool.shutdown()

    async def test_two_sessions_get_distinct_workers(self, worker_config, report_dir):
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            handle_a = await pool.acquire("a")
            handle_b = await pool.acquire("b")
            assert handle_a is not handle_b
        finally:
            await pool.shutdown()

    async def test_acquire_same_session_returns_same_handle(self, worker_config, report_dir):
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            first = await pool.acquire("a")
            second = await pool.acquire("a")
            assert first is second
        finally:
            await pool.shutdown()

    async def test_pool_ttl_eviction(self, report_dir):
        """Worker idle > TTL is evicted; re-acquire spawns a fresh one (AC12)."""
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=3, prewarm_pool_size=0)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            handle1 = await pool.acquire("a")
            assert handle1.is_alive
            await pool.release("a")  # only an idle worker is evicted

            # Wait past the TTL + one maintenance-sweep interval.
            await asyncio.sleep(config.idle_ttl_seconds + 2)

            assert handle1.is_alive is False

            handle2 = await pool.acquire("a")
            assert handle2 is not handle1
            assert handle2.is_alive
        finally:
            await pool.shutdown()

    async def test_idle_pool_evicts_prewarmed_spares(self, report_dir):
        """Once the last session goes idle, its spares are stopped with it."""
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=3, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            bound = await pool.acquire("a")
            for _ in range(300):
                if pool._prewarmed:
                    break
                await pool.release("a")  # keep the session active while the spare boots
                await asyncio.sleep(0.1)
            assert pool._prewarmed, "prewarmed worker did not spawn in time"
            spare = pool._prewarmed[0]

            # Wait past the TTL + one maintenance-sweep interval.
            await asyncio.sleep(config.idle_ttl_seconds + 2)

            assert bound.is_alive is False
            assert spare.is_alive is False
            assert pool._prewarmed == []

            # The pool stays usable afterwards.
            again = await pool.acquire("a")
            assert again.is_alive
        finally:
            await pool.shutdown()

    async def test_spares_survive_while_a_session_is_active(self, report_dir):
        """Evicting one idle session leaves the spares of a pool still in use."""
        config = WorkerConfig(deadline_ms=5_000, max_workers=3, idle_ttl_seconds=60, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            idle = await pool.acquire("idle")
            active = await pool.acquire("active")
            for _ in range(300):
                if pool._prewarmed:
                    break
                await asyncio.sleep(0.1)
            assert pool._prewarmed, "prewarmed worker did not spawn in time"
            spare = pool._prewarmed[0]

            await pool.release("idle")  # only an idle worker is evicted
            pool._last_active["idle"] -= config.idle_ttl_seconds + 1
            await pool._evict_idle()

            assert idle.is_alive is False
            assert active.is_alive
            assert spare.is_alive
            assert pool._prewarmed == [spare]
        finally:
            await pool.shutdown()

    async def test_pool_prewarm(self, report_dir):
        """A prewarmed worker is assigned without paying the pandas import (AC10)."""
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            await pool._ensure_started()
            # Give the background prewarm task time to finish booting
            # (pandas/numpy/matplotlib import).
            for _ in range(100):
                if pool._prewarmed:
                    break
                await asyncio.sleep(0.1)
            assert pool._prewarmed, "prewarmed worker did not spawn in time"

            start = time.monotonic()
            handle = await pool.acquire("a")
            elapsed = time.monotonic() - start

            # No import cost paid on this call — assignment only.
            assert elapsed < 0.5
            result = await handle.execute("x = 1")
            assert isinstance(result, str)
        finally:
            await pool.shutdown()

    async def test_crash_restart(self, worker_config, report_dir):
        """Externally-killed worker -> next acquire yields a live replacement."""
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            handle1 = await pool.acquire("a")
            await handle1.kill()
            assert handle1.is_alive is False

            handle2 = await pool.acquire("a")
            assert handle2 is not handle1
            assert handle2.is_alive
            result = await handle2.execute("x = 1")
            assert isinstance(result, str)
        finally:
            await pool.shutdown()

    async def test_orphan_reaping(self, worker_config, report_dir):
        """shutdown() leaves zero live workers, including prewarmed spares (AC12)."""
        config = WorkerConfig(deadline_ms=5_000, max_workers=4, idle_ttl_seconds=30, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir)
        handle_a = await pool.acquire("a")
        handle_b = await pool.acquire("b")

        await pool._ensure_started()
        for _ in range(50):
            if pool._prewarmed:
                break
            await asyncio.sleep(0.1)
        prewarmed_handles = list(pool._prewarmed)

        await pool.shutdown()

        assert handle_a.is_alive is False
        assert handle_b.is_alive is False
        for handle in prewarmed_handles:
            assert handle.is_alive is False


class TestReadinessGate:
    """FEAT-500 G1/AC1: a spare only counts as prewarmed once it is READY."""

    async def test_pool_spare_not_ready_until_ready_frame(self, report_dir, caplog):
        """`_prewarmed` stays empty while the worker boots, and the log follows the frame."""
        caplog.set_level(logging.DEBUG, logger="parrot.tools.repl_worker.pool")
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP)
        try:
            await pool._ensure_started()
            await asyncio.sleep(0.5)
            # The old code appended (and logged "ready") in the same
            # millisecond as the spawn — this is the regression guard.
            assert pool._prewarmed == []
            assert "prewarmed worker ready" not in caplog.text

            for _ in range(80):  # <= 8 s
                await asyncio.sleep(0.1)
                if pool._prewarmed:
                    break
            assert len(pool._prewarmed) == 1
            assert pool._prewarmed[0].is_ready is True
            assert "prewarmed worker ready" in caplog.text
        finally:
            await pool.shutdown()

    async def test_pool_spare_failing_bootstrap_is_never_appended(self, report_dir):
        """A spare that misses its bootstrap budget is dropped, not pooled."""
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=1,
            bootstrap_timeout_ms=500,
        )
        pool = WorkerPool(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP)
        try:
            await pool._ensure_started()
            await asyncio.sleep(3.0)  # past the 500 ms budget and the 3 s sleep
            assert pool._prewarmed == []
        finally:
            await pool.shutdown()


class TestRestartLoopVisibility:
    """FEAT-500 G5/AC8: a session that keeps burning workers says so."""

    async def test_pool_restart_loop_warning(self, worker_config, report_dir, caplog):
        caplog.set_level(logging.WARNING, logger="parrot.tools.repl_worker.pool")
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            for _ in range(3):
                handle = await pool.acquire("s1")
                await handle.wait_ready()
                await handle.kill()  # external death
                await pool.acquire("s1")  # observes the death -> one restart

            assert pool.restart_count("s1") == 3
            assert caplog.text.count("possible restart loop") == 1
            assert "'s1'" not in caplog.text
        finally:
            await pool.shutdown()

    async def test_restart_count_unknown_session_is_zero(self, worker_config, report_dir):
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            assert pool.restart_count("never-seen") == 0
        finally:
            await pool.shutdown()


class TestShutdownDuringBootstrap:
    """Code-review finding (FEAT-500 AC12): no worker may outlive the pool."""

    async def test_shutdown_while_spare_is_booting_kills_it(self, report_dir):
        """A top-up cancelled mid-`wait_ready()` must not leak its worker.

        The handle is not in `_prewarmed` yet, so `shutdown()`'s sweep over
        `_sessions + _prewarmed` cannot see it; the cancelled top-up itself is
        the only thing that can kill it.
        """
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP)

        spawned = []
        real_spawn = pool._spawn_handle

        async def tracking_spawn():
            handle = await real_spawn()
            spawned.append(handle)
            return handle

        pool._spawn_handle = tracking_spawn

        await pool._ensure_started()
        for _ in range(50):  # wait until the spare is spawned but still booting
            await asyncio.sleep(0.1)
            if spawned:
                break
        assert spawned, "no worker was spawned"
        assert pool._prewarmed == [], "spare should still be booting"

        await pool.shutdown()

        assert all(
            not handle.is_alive for handle in spawned
        ), "a worker spawned but not yet prewarmed outlived shutdown()"


class TestCeilingUnderBootstrap:
    """Code-review finding (FEAT-500): the ceiling must hold across the readiness wait."""

    async def test_ceiling_not_exceeded_while_a_spare_is_booting(self, report_dir):
        """A spare that becomes surplus while booting is discarded, not adopted.

        `_top_up_prewarmed()` releases the lock for `_spawn_handle()` +
        `wait_ready()` (up to `bootstrap_timeout_ms`). A concurrent `acquire()`
        spawning off that stale count used to push the pool to
        `max_workers + 1`.
        """
        config = WorkerConfig(deadline_ms=5_000, max_workers=1, idle_ttl_seconds=30, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir, repl_kwargs=SLOW_BOOTSTRAP)
        try:
            await pool._ensure_started()
            await asyncio.sleep(0.3)  # spare is spawned but still bootstrapping
            assert pool._prewarmed == []

            await pool.acquire("session-a")  # spawns fresh off the stale count

            for _ in range(60):  # let the top-up finish and decide
                await asyncio.sleep(0.1)
                if pool._prewarmed:
                    break

            total = len(pool._sessions) + len(pool._prewarmed)
            assert total <= pool._ceiling, f"pool holds {total} workers, ceiling is {pool._ceiling}"
        finally:
            await pool.shutdown()


class TestExecutorSizingWarning:
    """Code-review suggestion (FEAT-500): surface an undersized shared executor."""

    def test_warns_when_executor_cannot_serve_every_worker(self, report_dir, caplog):
        caplog.set_level(logging.WARNING, logger="parrot.tools.repl_worker.pool")
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=2)
            WorkerPool(config, output_dir=report_dir, executor=executor)
            assert "shared executor has 1 thread(s)" in caplog.text
            assert "up to 4 live worker(s)" in caplog.text
        finally:
            executor.shutdown(wait=False)

    def test_no_warning_when_executor_is_large_enough(self, report_dir, caplog):
        caplog.set_level(logging.WARNING, logger="parrot.tools.repl_worker.pool")
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=8)
        try:
            config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=2)
            WorkerPool(config, output_dir=report_dir, executor=executor)
            assert "shared executor has" not in caplog.text
        finally:
            executor.shutdown(wait=False)

    def test_no_warning_without_an_executor(self, report_dir, caplog):
        """The default (no executor passed) must stay silent."""
        caplog.set_level(logging.WARNING, logger="parrot.tools.repl_worker.pool")
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=2)
        WorkerPool(config, output_dir=report_dir)
        assert "shared executor has" not in caplog.text


class TestCgroupV2Availability:
    """FEAT-521 §7 Q3: cgroup v2 memory.max/memory.current, capped by psutil."""

    def test_finite_cgroup_limit(self, tmp_path, monkeypatch):
        max_file = tmp_path / "memory.max"
        current_file = tmp_path / "memory.current"
        max_file.write_text("1000000\n")
        current_file.write_text("400000\n")
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_MAX", max_file)
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_CURRENT", current_file)
        assert pool_module._cgroup_v2_available_bytes() == 600_000

    def test_unlimited_cgroup_falls_back_to_none(self, tmp_path, monkeypatch):
        max_file = tmp_path / "memory.max"
        current_file = tmp_path / "memory.current"
        max_file.write_text("max\n")
        current_file.write_text("400000\n")
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_MAX", max_file)
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_CURRENT", current_file)
        assert pool_module._cgroup_v2_available_bytes() is None

    def test_missing_cgroup_files_fall_back_to_none(self, tmp_path, monkeypatch):
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_MAX", tmp_path / "does-not-exist")
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_CURRENT", tmp_path / "also-missing")
        assert pool_module._cgroup_v2_available_bytes() is None

    def test_malformed_cgroup_value_falls_back_to_none(self, tmp_path, monkeypatch):
        max_file = tmp_path / "memory.max"
        current_file = tmp_path / "memory.current"
        max_file.write_text("not-a-number\n")
        current_file.write_text("400000\n")
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_MAX", max_file)
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_CURRENT", current_file)
        assert pool_module._cgroup_v2_available_bytes() is None

    def test_effective_available_bytes_uses_the_tighter_of_the_two(self, tmp_path, monkeypatch):
        max_file = tmp_path / "memory.max"
        current_file = tmp_path / "memory.current"
        max_file.write_text("1000\n")
        current_file.write_text("0\n")  # cgroup available = 1000
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_MAX", max_file)
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_CURRENT", current_file)
        fake_vm = type("VM", (), {"available": 999_999_999})()
        monkeypatch.setattr(pool_module.psutil, "virtual_memory", lambda: fake_vm)
        assert pool_module._effective_host_available_bytes() == 1000

    def test_effective_available_bytes_ignores_unlimited_cgroup(self, tmp_path, monkeypatch):
        max_file = tmp_path / "memory.max"
        current_file = tmp_path / "memory.current"
        max_file.write_text("max\n")
        current_file.write_text("0\n")
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_MAX", max_file)
        monkeypatch.setattr(pool_module, "_CGROUP_MEMORY_CURRENT", current_file)
        fake_vm = type("VM", (), {"available": 555})()
        monkeypatch.setattr(pool_module.psutil, "virtual_memory", lambda: fake_vm)
        assert pool_module._effective_host_available_bytes() == 555


class TestHostMemoryReserve:
    """FEAT-521 G5: the pool refuses to spawn/prewarm below the host reserve."""

    async def test_acquire_respects_host_reserve(self, report_dir, monkeypatch):
        """AC: `acquire()` raises a memory-pressure `WorkerPoolExhaustedError`
        only when it would SPAWN — no worker is created."""
        monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: 0)
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=5,
            prewarm_pool_size=0,
            host_memory_reserve_bytes=2 * 1024**3,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            with pytest.raises(WorkerPoolExhaustedError, match="memory"):
                await pool.acquire("a")
            assert pool._sessions == {}
        finally:
            await pool.shutdown()

    async def test_prewarm_skipped_under_pressure(self, report_dir, monkeypatch, caplog):
        """AC: `_top_up_prewarmed()` returns without spawning, DEBUG log."""
        caplog.set_level(logging.DEBUG, logger="parrot.tools.repl_worker.pool")
        monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: 0)
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=1,
            host_memory_reserve_bytes=2 * 1024**3,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            pool._started = True  # _top_up_prewarmed() no-ops before start() otherwise
            await pool._top_up_prewarmed()
            assert pool._prewarmed == []
            assert "skipping prewarm top-up" in caplog.text
        finally:
            await pool.shutdown()

    async def test_reserve_does_not_block_an_existing_session(self, report_dir, monkeypatch):
        """A live session's worker keeps working even while the host is under pressure."""
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=0,
            host_memory_reserve_bytes=2 * 1024**3,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            handle = await pool.acquire("a")
            monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: 0)
            again = await pool.acquire("a")
            assert again is handle
            assert again.is_alive is True
        finally:
            await pool.shutdown()

    async def test_reserve_does_not_block_consuming_a_prewarmed_spare(self, report_dir, monkeypatch):
        """Consuming a spare converts it into a session slot — spawns nothing —
        so it must never be blocked by the reserve check."""
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=1,
            host_memory_reserve_bytes=2 * 1024**3,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            await pool._ensure_started()
            for _ in range(100):
                if pool._prewarmed:
                    break
                await asyncio.sleep(0.1)
            assert pool._prewarmed, "prewarmed worker did not spawn in time"

            monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: 0)
            handle = await pool.acquire("a")
            assert handle.is_alive is True
        finally:
            await pool.shutdown()


class TestPressureEviction:
    """FEAT-521 G5: pressure eviction kills prewarmed spares, never bound sessions."""

    async def test_pressure_evicts_spares_not_sessions(self, worker_config, report_dir, monkeypatch):
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=3,
            idle_ttl_seconds=30,
            prewarm_pool_size=1,
            host_memory_reserve_bytes=1,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            handle = await pool.acquire("a")
            await pool._ensure_started()
            for _ in range(100):
                if pool._prewarmed:
                    break
                await asyncio.sleep(0.1)
            assert pool._prewarmed, "prewarmed spare did not spawn in time"
            spare = pool._prewarmed[0]

            monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: 0)
            await pool._evict_under_pressure()

            assert pool._prewarmed == []
            assert spare.is_alive is False
            assert handle.is_alive is True
            assert "a" in pool._sessions
        finally:
            await pool.shutdown()

    async def test_no_eviction_when_above_reserve(self, report_dir, monkeypatch):
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=1,
            host_memory_reserve_bytes=2 * 1024**3,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            await pool._ensure_started()
            for _ in range(100):
                if pool._prewarmed:
                    break
                await asyncio.sleep(0.1)
            assert pool._prewarmed

            monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: 999_999_999_999)
            await pool._evict_under_pressure()
            assert len(pool._prewarmed) == 1
        finally:
            await pool.shutdown()


class TestMemoryTelemetry:
    """FEAT-521 §3 Module 5: memory_summary() and aggregate/restart logging."""

    async def test_memory_summary_reflects_observer_samples(self, worker_config, report_dir):
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            await pool.acquire("a")
            handle = pool._sessions["a"]
            await handle.execute("x = 1")
            for _ in range(50):
                if handle.observer is not None and handle.observer.last() is not None:
                    break
                await asyncio.sleep(0.1)

            summary = pool.memory_summary()
            assert summary["workers"] == 1
            assert summary["rss_total"] > 0
            assert summary["host_available"] > 0
        finally:
            await pool.shutdown()

    async def test_aggregate_rss_logged_at_info_when_soft_breached(self, report_dir, caplog):
        caplog.set_level(logging.INFO, logger="parrot.tools.repl_worker.pool")
        config = WorkerConfig(
            deadline_ms=20_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=0,
            observer_poll_ms=100,
            memory_soft_limit_bytes=320 * 1024 * 1024,
            memory_hard_limit_bytes=0,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            handle = await pool.acquire("a")
            await handle.execute("x = bytearray(150 * 1024 * 1024)")
            for _ in range(50):
                if handle.observer is not None and handle.observer.memory_pressure is not None:
                    break
                await asyncio.sleep(0.1)
            pool._log_aggregate_rss_if_pressured()
            assert "aggregate RSS" in caplog.text
        finally:
            await pool.shutdown()

    async def test_no_aggregate_log_when_nothing_pressured(self, worker_config, report_dir, caplog):
        caplog.set_level(logging.INFO, logger="parrot.tools.repl_worker.pool")
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            await pool.acquire("a")
            pool._log_aggregate_rss_if_pressured()
            assert "aggregate RSS" not in caplog.text
        finally:
            await pool.shutdown()

    async def test_restart_log_includes_memory_cause(self, report_dir, caplog):
        """FEAT-521: `_record_restart()`'s WARNING names the observer's memory cause."""
        caplog.set_level(logging.WARNING, logger="parrot.tools.repl_worker.pool")
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=0,
            observer_poll_ms=100,
            memory_soft_limit_bytes=0,
            memory_hard_limit_bytes=300 * 1024 * 1024,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            for _ in range(3):
                handle = await pool.acquire("s1")
                await handle.wait_ready()
                await handle.execute("x = bytearray(350 * 1024 * 1024)")
                for _ in range(50):
                    if not handle.is_alive:
                        break
                    await asyncio.sleep(0.1)
                assert handle.is_alive is False
            await pool.acquire("s1")  # observes the 3rd death -> logs the loop warning

            assert pool.restart_count("s1") == 3
            assert "possible restart loop" in caplog.text
            assert "memory cause" in caplog.text
        finally:
            await pool.shutdown()


class TestSupervisedShutdown:
    """FEAT-1046 M2: fenced, coalesced, bounded pool shutdown (AC1/AC6)."""

    async def test_concurrent_shutdown_runs_one_cleanup(self, worker_config, report_dir):
        """Concurrent and repeated shutdown() calls share one retained cleanup task."""
        pool = WorkerPool(worker_config, output_dir=report_dir)
        handle = await pool.acquire("a")
        await handle.wait_ready()

        calls = 0
        real_shutdown_once = pool._shutdown_once

        async def counting_shutdown_once(deadline=None):
            nonlocal calls
            calls += 1
            await real_shutdown_once(deadline)

        pool._shutdown_once = counting_shutdown_once
        try:
            await asyncio.gather(pool.shutdown(), pool.shutdown(), pool.shutdown())
            await pool.shutdown()

            assert calls == 1
            assert handle.is_alive is False
            assert pool._sessions == {}
            assert pool._prewarmed == []
        finally:
            await pool.shutdown()

    async def test_cancelled_shutdown_caller_still_reaps(self, worker_config, report_dir):
        """Cancelling the awaiting caller never interrupts the shielded cleanup."""
        pool = WorkerPool(worker_config, output_dir=report_dir)
        handle = await pool.acquire("a")
        await handle.wait_ready()

        kill_started = asyncio.Event()
        allow_kill = asyncio.Event()
        real_retire = handle.retire

        async def gated_retire(*, deadline: float):
            kill_started.set()
            await allow_kill.wait()
            await real_retire(deadline=deadline)

        handle.retire = gated_retire
        try:
            caller = asyncio.create_task(pool.shutdown())
            await kill_started.wait()
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller

            # The caller is gone but the retained cleanup task is still alive.
            assert handle.is_alive is True
            assert pool._shutdown_task is not None
            assert pool._shutdown_task.done() is False

            allow_kill.set()
            await pool.shutdown()  # joins the SAME retained task

            assert handle.is_alive is False
            assert pool._sessions == {}
        finally:
            allow_kill.set()
            await pool.shutdown()

    async def test_acquire_after_shutdown_raises_and_spawns_nothing(self, worker_config, report_dir):
        """A shut-down pool is fenced: acquire() raises and nothing is spawned."""
        pool = WorkerPool(worker_config, output_dir=report_dir)
        await pool.shutdown()  # closes before any acquire() ever started it

        async def forbidden_spawn():
            raise AssertionError("acquire() on a shut-down pool must not spawn a worker")

        pool._spawn_handle = forbidden_spawn
        with pytest.raises(RuntimeError, match="shut down"):
            await pool.acquire("a")

        assert pool._sessions == {}
        assert pool._prewarmed == []
        assert pool._started is False
        assert pool._maintenance_task is None

    async def test_maintenance_task_has_empty_context(self, worker_config, report_dir):
        """Pool background tasks run in an empty context: request ContextVars are absent."""
        request_var: contextvars.ContextVar[object] = contextvars.ContextVar("request_var", default=None)
        sentinel = object()
        token = request_var.set(sentinel)
        seen: dict[str, object] = {}
        try:
            pool = WorkerPool(worker_config, output_dir=report_dir)

            async def probe_maintenance_loop():
                seen["maintenance"] = request_var.get()
                await asyncio.sleep(3600)

            pool._maintenance_loop = probe_maintenance_loop
            await pool._ensure_started()

            async def probe_background():
                seen["background"] = request_var.get()

            await pool._track_background(probe_background())
            for _ in range(100):
                if "maintenance" in seen:
                    break
                await asyncio.sleep(0.01)
            await pool.shutdown()
            caller_value = request_var.get()
        finally:
            request_var.reset(token)

        assert caller_value is sentinel  # the caller's context did hold the value the tasks must not see
        assert seen["maintenance"] is None
        assert seen["background"] is None

    def test_drain_timeout_must_be_positive(self):
        """The drain budget is one positive value; 0/negative are rejected."""
        assert WorkerConfig().drain_timeout_seconds == 10.0
        with pytest.raises(ValidationError):
            WorkerConfig(drain_timeout_seconds=0)
        with pytest.raises(ValidationError):
            WorkerConfig(drain_timeout_seconds=-1)

    async def test_overdue_cleanup_warns_and_still_reaps(self, report_dir, caplog):
        """Past the drain budget: WARNING, then keep awaiting every reap."""
        caplog.set_level(logging.WARNING, logger="parrot.tools.repl_worker.pool")
        config = WorkerConfig(
            deadline_ms=5_000,
            max_workers=2,
            idle_ttl_seconds=30,
            prewarm_pool_size=0,
            drain_timeout_seconds=0.01,
        )
        pool = WorkerPool(config, output_dir=report_dir)
        reaped: list[str] = []

        class SlowHandle:
            def __init__(self, name: str) -> None:
                self._name = name

            async def retire(self, *, deadline: float) -> None:
                await asyncio.sleep(0.05)
                reaped.append(self._name)

        pool._sessions["a"] = SlowHandle("a")
        pool._sessions["b"] = SlowHandle("b")
        await pool.shutdown()

        assert sorted(reaped) == ["a", "b"]
        assert "overdue cleanup" in caplog.text

    async def test_shutdown_raises_first_failure_after_all_reaped(self, report_dir):
        """A failing reap is raised only once every handle was processed."""
        pool = WorkerPool(WorkerConfig(max_workers=2, prewarm_pool_size=0), output_dir=report_dir)
        reaped: list[str] = []

        class FlakyHandle:
            def __init__(self, name: str, fail: bool) -> None:
                self._name = name
                self._fail = fail

            async def retire(self, *, deadline: float) -> None:
                reaped.append(self._name)
                if self._fail:
                    raise OSError(f"{self._name} would not die")

        pool._sessions["bad"] = FlakyHandle("bad", fail=True)
        pool._sessions["good"] = FlakyHandle("good", fail=False)
        with pytest.raises(OSError, match="bad would not die"):
            await pool.shutdown()

        assert sorted(reaped) == ["bad", "good"]


def _private_worker_config(**overrides) -> WorkerConfig:
    """Small real-worker config for clone-ownership tests."""
    values = {"deadline_ms": 5_000, "max_workers": 2, "idle_ttl_seconds": 30, "prewarm_pool_size": 0}
    values.update(overrides)
    return WorkerConfig(**values)


def _manager_with_frame(frame: pd.DataFrame):
    """A real DatasetManager holding exactly one synthetic frame."""
    from parrot.tools.dataset_manager.tool import DatasetManager

    manager = DatasetManager()
    manager.add_dataframe("sales", frame)
    return manager


class TestReplTurnOwnership:
    """FEAT-1046 M1: one turn owns exactly one clone and its exact hooks."""

    async def test_turn_closes_private_pool_and_children(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool, ReplTurn

        frame = pd.DataFrame({"a": [1, 2, 3]})
        source = PythonPandasTool(
            dataframes={"sales": frame}, report_dir=report_dir, worker_config=_private_worker_config()
        )
        manager = _manager_with_frame(frame)
        turn = ReplTurn(source, manager)
        try:
            async with turn as clone:
                assert clone._worker_pool is None, "entering a turn must not acquire a worker"
                await clone.set_var("answer", 42)
                pool = clone._worker_pool
                handle = pool._sessions[clone._session_id]
                pid = handle._proc.pid
                assert handle.is_alive

                callback = lambda: None  # noqa: E731 - exact identity is what matters
                turn._install_hooks(callback)
                assert manager._on_change_callback is callback
                assert manager._repl_locals_getter.__self__ is clone

            # The private pool is shut down, hooks detached, and the borrowed
            # executor stays alive for the root tool.
            assert clone._repl_closed is True
            assert clone._worker_pool is None
            assert pool._closed is True
            assert pool._sessions == {}
            assert handle.is_alive is False
            assert not pool_module.psutil.pid_exists(pid), "the worker process must be gone"
            assert manager._on_change_callback is None
            assert manager._repl_locals_getter is None
            assert clone._repl_executor._shutdown is False
        finally:
            await source.aclose()

    async def test_unused_clone_spawns_nothing(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool, ReplTurn

        source = PythonPandasTool(dataframes={}, report_dir=report_dir, worker_config=_private_worker_config())
        manager = _manager_with_frame(pd.DataFrame({"a": [1]}))
        try:
            async with ReplTurn(source, manager) as clone:
                assert clone._worker_pool is None
                assert clone._inprocess_handle is None
            assert clone._worker_pool is None
            assert clone._repl_closed is True
            with pytest.raises(RuntimeError, match="closed"):
                await clone._get_worker_handle()
        finally:
            await source.aclose()

    async def test_newer_hooks_are_preserved(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool, ReplTurn

        source = PythonPandasTool(dataframes={}, report_dir=report_dir, worker_config=_private_worker_config())
        manager = _manager_with_frame(pd.DataFrame({"a": [1]}))
        first = ReplTurn(source, manager)
        second = ReplTurn(source, manager)
        try:
            first_clone = await first.__aenter__()
            first_callback = lambda: None  # noqa: E731
            first._install_hooks(first_callback)

            second_clone = await second.__aenter__()
            second_callback = lambda: None  # noqa: E731
            second._install_hooks(second_callback)
            second_getter = manager._repl_locals_getter
            assert second_getter.__self__ is second_clone

            await first.__aexit__(None, None, None)
            # The older turn cleared only its own exact objects.
            assert manager._on_change_callback is second_callback
            assert manager._repl_locals_getter is second_getter

            await second.__aexit__(None, None, None)
            assert manager._on_change_callback is None
            assert manager._repl_locals_getter is None
            assert first_clone._repl_closed is True
            assert second_clone._repl_closed is True
        finally:
            await source.aclose()

    async def test_partial_setup_failure_installs_nothing(self, report_dir):
        from parrot.tools.dataset_manager.tool import DatasetManager
        from parrot.tools.pythonpandas import PythonPandasTool, ReplTurn

        class GetterRefusingManager(DatasetManager):
            def set_repl_locals_getter(self, getter) -> None:
                raise RuntimeError("partial hook installation")

        source = PythonPandasTool(dataframes={}, report_dir=report_dir, worker_config=_private_worker_config())
        manager = GetterRefusingManager()
        manager.add_dataframe("sales", pd.DataFrame({"a": [1]}))
        turn = ReplTurn(source, manager)
        clone = None
        try:
            with pytest.raises(RuntimeError, match="partial hook installation"):
                async with turn as clone:
                    turn._install_hooks(lambda: None)
            assert clone._repl_closed is True
            assert manager._on_change_callback is None
            assert manager._repl_locals_getter is None
        finally:
            await source.aclose()

    async def test_clone_config_has_zero_spares_and_source_untouched(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool

        explicit = _private_worker_config(max_workers=4, prewarm_pool_size=3)
        source = PythonPandasTool(dataframes={}, report_dir=report_dir, worker_config=explicit)
        implicit = PythonPandasTool(dataframes={}, report_dir=report_dir)
        try:
            assert source._worker_config is explicit
            clone = source.create_session_clone()
            assert clone._worker_config is not explicit
            assert clone._worker_config.prewarm_pool_size == 0
            assert clone._worker_config.max_workers == 4
            assert explicit.prewarm_pool_size == 3

            implicit_source = implicit._worker_config
            implicit_before = implicit_source.prewarm_pool_size
            implicit_clone = implicit.create_session_clone()
            assert implicit_clone._worker_config is not implicit_source
            assert implicit_clone._worker_config.prewarm_pool_size == 0
            assert implicit_clone._worker_config.max_workers == implicit_source.max_workers
            assert implicit._worker_config is implicit_source
            assert implicit_source.prewarm_pool_size == implicit_before
        finally:
            await source.aclose()
            await implicit.aclose()

    async def test_manager_and_frames_weakrefs_expire_after_gc(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool, ReplTurn

        source = PythonPandasTool(dataframes={}, report_dir=report_dir, worker_config=_private_worker_config())
        try:

            async def run_turn():
                manager = _manager_with_frame(pd.DataFrame({"a": [1, 2, 3]}))
                frame = manager.get_active_dataframes()["sales"]
                manager_ref = weakref.ref(manager)
                frame_ref = weakref.ref(frame)
                turn = ReplTurn(source, manager)
                async with turn as clone:
                    clone.locals["turn_only"] = object()
                    turn_ref = weakref.ref(turn)
                    clone_ref = weakref.ref(clone)
                return manager_ref, frame_ref, turn_ref, clone_ref

            manager_ref, frame_ref, turn_ref, clone_ref = await run_turn()
            gc.collect()
            assert turn_ref() is None
            assert clone_ref() is None
            assert manager_ref() is None
            assert frame_ref() is None
        finally:
            await source.aclose()

    async def test_original_error_is_not_masked_by_close_failure(self, report_dir, monkeypatch):
        from parrot.tools.pythonpandas import PythonPandasTool, ReplTurn

        source = PythonPandasTool(dataframes={}, report_dir=report_dir, worker_config=_private_worker_config())
        turn = ReplTurn(source, None)
        try:
            with pytest.raises(LookupError, match="body failed"):
                async with turn as clone:

                    async def failing_close():
                        raise RuntimeError("close failed")

                    monkeypatch.setattr(clone, "aclose", failing_close)
                    raise LookupError("body failed")
            assert clone._repl_closed is False, "the replacement close failed before closing"
        finally:
            await source.aclose()


class TestRetireSession:
    """FEAT-1046 M5a: retire idle, schedule borrowed, never detach a replacement."""

    async def test_idle_retired_active_scheduled_unknown_no_worker(self, worker_config, report_dir):
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            assert await pool.retire_session("unknown") == "no_worker"

            handle = await pool.acquire("a")
            await handle.wait_ready()
            await pool.release("a")
            assert await pool.retire_session("a") == "retired"
            assert handle._retirement_outcome == "graceful"
            assert handle.is_alive is False
            assert pool._sessions == {} and pool._retiring == {}

            borrowed = await pool.acquire("a")
            await borrowed.wait_ready()
            assert await pool.retire_session("a") == "scheduled"
            assert borrowed.is_alive is True
            assert await borrowed.list_vars()  # the current borrower finishes its work
            await pool.release("a")
            assert borrowed.is_alive is False
            assert pool._sessions == {}
            assert pool._borrows == {} and pool._retire_on_release == {}
        finally:
            await pool.shutdown()

    async def test_delayed_cleanup_never_detaches_replacement(self, worker_config, report_dir):
        pool = WorkerPool(worker_config, output_dir=report_dir)
        try:
            old = await pool.acquire("a")
            await old.wait_ready()
            assert await pool.retire_session("a") == "scheduled"

            replacement = await pool.acquire("a")  # a new borrower of a marked generation
            assert replacement.generation != old.generation
            assert old.is_alive is True  # its borrower is still working

            await pool.release("a")
            assert old.is_alive is True
            await pool.release("a")
            assert old.is_alive is False
            assert pool._sessions["a"] is replacement
            assert replacement.is_alive is True
            assert pool._superseded == {}
        finally:
            await pool.shutdown()

    async def test_retiring_worker_keeps_its_slot_until_exit(self, report_dir):
        config = WorkerConfig(deadline_ms=5_000, max_workers=1, idle_ttl_seconds=30, prewarm_pool_size=0)
        pool = WorkerPool(config, output_dir=report_dir)
        started = asyncio.Event()
        proceed = asyncio.Event()
        try:
            handle = await pool.acquire("a")
            await handle.wait_ready()
            await pool.release("a")
            real_retire = handle.retire

            async def gated_retire(*, deadline: float):
                started.set()
                await proceed.wait()
                await real_retire(deadline=deadline)

            handle.retire = gated_retire
            retiring = asyncio.create_task(pool.retire_session("a"))
            await started.wait()
            with pytest.raises(WorkerPoolExhaustedError):
                await pool.acquire("b")

            proceed.set()
            assert await retiring == "retired"
            await pool.acquire("b")
        finally:
            proceed.set()
            await pool.shutdown()

    async def test_shutdown_shares_one_drain_budget(self, report_dir):
        config = WorkerConfig(
            deadline_ms=5_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=0, drain_timeout_seconds=2
        )
        stall = {"setup_code": "import atexit, time\natexit.register(time.sleep, 60)"}
        pool = WorkerPool(config, output_dir=report_dir, repl_kwargs=stall)
        try:
            handles = [await pool.acquire("a"), await pool.acquire("b")]
            for handle in handles:
                await handle.wait_ready()

            started = time.monotonic()
            await pool.shutdown()

            assert time.monotonic() - started < 3.5
            assert all(handle.is_alive is False for handle in handles)
            assert pool._retiring == {}
        finally:
            await pool.shutdown()

    async def test_end_session_unused_tool_creates_nothing(self, report_dir):
        from parrot.tools.pythonrepl import PythonREPLTool

        tool = PythonREPLTool(report_dir=report_dir, worker_config=_private_worker_config())
        try:
            assert await tool.end_session() == "no_worker"
            assert tool._worker_pool is None
        finally:
            await tool.aclose()

    async def test_end_session_reseeds_a_fresh_worker(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool

        frame = pd.DataFrame({"a": [1, 2, 3]})
        tool = PythonPandasTool(
            dataframes={"sales": frame}, report_dir=report_dir, worker_config=_private_worker_config()
        )
        try:
            await tool.set_var("temporary", 1)
            first = tool._worker_pool._sessions[tool._session_id]

            assert await tool.end_session() == "retired"

            names = await tool.list_vars()
            assert "sales" in names and "temporary" not in names
            assert tool._seeded_worker_handle_id != first.generation
            assert tool._worker_pool._borrows == {}
        finally:
            await tool.aclose()

    async def test_turn_clone_keeps_host_reads_and_refuses_execution(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool, ReplTurn

        source = PythonPandasTool(dataframes={}, report_dir=report_dir, worker_config=_private_worker_config())
        try:
            async with ReplTurn(source, None) as clone:
                await clone.set_var("answer", 42)
                handle = clone._worker_pool._sessions[clone._session_id]

                assert await clone.end_session() == "scheduled"
                assert await clone.end_session() == "scheduled"
                result = await clone._execute("answer = 0")

                assert result["status"] == "error"
                assert "ended" in result["error"]
                assert await clone.get_var("answer") == 42
                assert handle.is_alive is True
            assert handle.is_alive is False
            assert handle._retirement_outcome == "graceful"
        finally:
            await source.aclose()

    async def test_failed_seeding_returns_its_borrow(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool

        tool = PythonPandasTool(
            dataframes={"sales": pd.DataFrame({"a": [1]})},
            report_dir=report_dir,
            worker_config=_private_worker_config(),
        )
        try:
            pool = await tool._acquire_worker_pool()
            handle = await pool.acquire(tool._session_id)
            await handle.wait_ready()
            await pool.release(tool._session_id)

            async def broken_inject(*args, **kwargs):
                raise OSError("seeding failed")

            handle.inject_dataframe = broken_inject
            handle.set_var = broken_inject
            with pytest.raises(OSError, match="seeding failed"):
                await tool.list_vars()
            assert pool._borrows == {}
        finally:
            await tool.aclose()


async def _wait_until(predicate, timeout_s: float = 30.0) -> None:
    """Poll ``predicate`` until true, failing after ``timeout_s``."""
    deadline = time.monotonic() + timeout_s
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached in time"
        await asyncio.sleep(0.02)


def _gate_spawn(pool):
    """Hold every spawn of ``pool`` behind a barrier; returns ``(entered, gate, spawned)``."""
    real_spawn = pool._spawn_handle
    entered, gate, spawned = asyncio.Event(), asyncio.Event(), []

    async def gated_spawn():
        entered.set()
        await gate.wait()
        spawned.append(await real_spawn())
        return spawned[-1]

    pool._spawn_handle = gated_spawn
    return entered, gate, spawned


class TestAdmissionAccounting:
    """FEAT-1046 M3: two-cap reservations held from before spawn until confirmed exit."""

    def test_budget_reserve_release_and_immediate_rejection(self, caplog):
        budget = ReplWorkerBudget()
        budget.reserve(2)
        budget.reserve(2)
        with pytest.raises(WorkerPoolExhaustedError):
            budget.reserve(2)
        assert budget.in_use == 2
        budget.release()
        budget.release()
        assert budget.in_use == 0
        with caplog.at_level(logging.ERROR, logger="parrot.tools.repl_worker.registry"):
            budget.release()
        assert budget.in_use == 0
        assert "release without a reservation" in caplog.text

    def test_session_key_is_redacted_and_nonempty(self):
        values = {"agent": "a1", "tenant": "t1", "principal": "p1", "login": "l1", "conversation": "c1"}
        key = ReplSessionKey(**values)
        assert str(key) == repr(key) == "ReplSessionKey(<redacted>)"
        assert key == ReplSessionKey(**values) and hash(key) == hash(ReplSessionKey(**values))
        with pytest.raises(ValidationError):
            ReplSessionKey(**{**values, "tenant": ""})

    async def test_two_pools_share_the_process_cap(self, report_dir, monkeypatch, process_budget):
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 2)
        config = _private_worker_config(max_workers=8)  # an agent override never raises the process cap
        first = WorkerPool(config, output_dir=report_dir)
        second = WorkerPool(config, output_dir=report_dir)
        try:
            await first.acquire("a")
            await second.acquire("b")
            assert process_budget.in_use == 2
            with pytest.raises(WorkerPoolExhaustedError, match="Process-wide"):
                await second.acquire("c")
            assert (process_budget.in_use, second._local_budget.in_use) == (2, 1)

            await first.shutdown()
            assert process_budget.in_use == 1
            await second.acquire("c")
            assert process_budget.in_use == 2
        finally:
            await first.shutdown()
            await second.shutdown()
        assert process_budget.in_use == 0

    async def test_virgin_spares_replenish_up_to_the_cap(self, report_dir, process_budget):
        """AC3: cap six, sequential identities consume replenished spares, six assigned leave none."""
        config = _private_worker_config(max_workers=6, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            await pool._ensure_started()
            used = []
            for index in range(5):
                await _wait_until(lambda: len(pool._prewarmed) == 1)
                spare = pool._prewarmed[0]
                handle = await pool.acquire(f"s{index}")
                assert handle is spare and handle not in used
                used.append(handle)
                await pool.release(f"s{index}")
            await _wait_until(lambda: len(pool._prewarmed) == 1)
            assert process_budget.in_use == 6  # five assigned + one virgin, no double charge
            await pool.acquire("s5")
            await asyncio.sleep(0.2)
            assert pool._prewarmed == [] and process_budget.in_use == 6
            with pytest.raises(WorkerPoolExhaustedError):
                await pool.acquire("s6")
            assert process_budget.in_use == 6
        finally:
            await pool.shutdown()
        assert process_budget.in_use == 0

    async def test_cancel_during_spawn_returns_the_slot(self, report_dir, process_budget):
        pool = WorkerPool(_private_worker_config(max_workers=1), output_dir=report_dir)
        entered, gate, spawned = _gate_spawn(pool)
        try:
            owner = asyncio.create_task(pool.acquire("a"))
            await entered.wait()
            assert process_budget.in_use == 1  # charged while starting
            with pytest.raises(WorkerPoolExhaustedError):
                await pool.acquire("b")
            waiter = asyncio.create_task(pool.acquire("a"))
            await asyncio.sleep(0.05)
            assert not waiter.done()
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert process_budget.in_use == 1  # cancelling a waiter frees nothing

            async with pool._lock:  # hold adoption, then cancel the owner of a spawned worker
                gate.set()
                await _wait_until(lambda: bool(spawned))
                await asyncio.sleep(0.05)
                owner.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await owner
            assert not spawned[0].is_alive
            assert (process_budget.in_use, pool._local_budget.in_use) == (0, 0)
            assert pool._sessions == {} and pool._spawning == {} and pool._borrows == {}
        finally:
            gate.set()
            await pool.shutdown()

    async def test_failed_or_cancelled_start_returns_the_slot(self, report_dir, process_budget, monkeypatch):
        pool = WorkerPool(_private_worker_config(max_workers=1), output_dir=report_dir)
        started = asyncio.Event()

        async def hanging_start(self):
            started.set()
            await asyncio.sleep(3600)

        async def failing_start(self):
            raise OSError("Popen failed")

        try:
            monkeypatch.setattr(pool_module.WorkerHandle, "start", hanging_start)
            owner = asyncio.create_task(pool.acquire("a"))
            await started.wait()
            assert process_budget.in_use == 1
            owner.cancel()
            with pytest.raises(asyncio.CancelledError):
                await owner
            assert (process_budget.in_use, pool._local_budget.in_use) == (0, 0)

            monkeypatch.setattr(pool_module.WorkerHandle, "start", failing_start)
            with pytest.raises(OSError, match="Popen failed"):
                await pool.acquire("a")
            assert (process_budget.in_use, pool._local_budget.in_use) == (0, 0)
            assert pool._spawning == {} and pool._borrows == {}
        finally:
            await pool.shutdown()

    async def test_late_refill_and_shutdown_race_lose_no_slot(self, report_dir, process_budget):
        """A demand claims a refill whose spawn has not returned; shutdown then races a demand spawn."""
        config = _private_worker_config(max_workers=1, prewarm_pool_size=1)
        pool = WorkerPool(config, output_dir=report_dir)
        entered, gate, spawned = _gate_spawn(pool)
        try:
            await pool._ensure_started()
            await entered.wait()
            claimer = asyncio.create_task(pool.acquire("a"))
            await asyncio.sleep(0.05)
            assert not claimer.done() and process_budget.in_use == 1
            gate.set()
            handle = await claimer
            assert spawned == [handle] and process_budget.in_use == 1
            assert pool._prewarmed == [] and pool._borrows == {"a": 1}

            await pool.release("a")
            assert await pool.retire_session("a") == "retired"
            gate.clear()
            entered.clear()
            owner = asyncio.create_task(pool.acquire("b"))
            await entered.wait()
            closing = asyncio.create_task(pool.shutdown())
            await asyncio.sleep(0.05)
            gate.set()
            await closing
            with pytest.raises(RuntimeError, match="shut down"):
                await owner
        finally:
            gate.set()
            await pool.shutdown()
        assert all(not handle.is_alive for handle in spawned)
        assert (process_budget.in_use, pool._local_budget.in_use) == (0, 0)

    async def test_pressure_evicts_spares_then_idle_sessions_never_borrowed(
        self, report_dir, monkeypatch, process_budget
    ):
        config = _private_worker_config(max_workers=3, prewarm_pool_size=1, host_memory_reserve_bytes=1)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            idle = await pool.acquire("idle")
            borrowed = await pool.acquire("busy")
            await pool.release("idle")
            await _wait_until(lambda: len(pool._prewarmed) == 1)
            spare = pool._prewarmed[0]
            assert process_budget.in_use == 3

            # The sweep runs the same eviction every few seconds; stop it so it cannot consume a reading.
            pool._maintenance_task.cancel()
            readings = iter([0, 10])  # short before the spares go, fine afterwards
            monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: next(readings))
            await pool._evict_under_pressure()
            assert not spare.is_alive and idle.is_alive
            assert process_budget.in_use == 2

            monkeypatch.setattr(pool_module, "_effective_host_available_bytes", lambda: 0)
            await pool._evict_under_pressure()
            assert not idle.is_alive and borrowed.is_alive
            assert list(pool._sessions) == ["busy"]
            assert process_budget.in_use == 1
        finally:
            await pool.shutdown()
        assert process_budget.in_use == 0

    async def test_fake_clock_drives_ttl_and_restart_window(self, report_dir, process_budget):
        now = [1000.0]
        pool = WorkerPool(_private_worker_config(idle_ttl_seconds=600), output_dir=report_dir, clock=lambda: now[0])
        try:
            first = await pool.acquire("a")
            await pool.acquire("a")
            now[0] += 601
            await pool._evict_idle()
            assert first.is_alive  # borrowed twice
            await pool.release("a")
            now[0] += 601
            await pool._evict_idle()
            assert first.is_alive  # still one borrow: idle time is not running
            await pool.release("a")
            now[0] += 599
            await pool._evict_idle()
            assert first.is_alive  # stamped at the final release
            now[0] += 2
            await pool._evict_idle()
            assert not first.is_alive and process_budget.in_use == 0

            second = await pool.acquire("a")
            await second.kill()
            await pool.acquire("a")
            assert pool.restart_count("a") == 1
            assert process_budget.in_use == 1  # the dead worker's slot was returned
            now[0] += 61
            assert pool.restart_count("a") == 0
        finally:
            await pool.shutdown()
        assert process_budget.in_use == 0


def _session_key(**overrides) -> ReplSessionKey:
    values = {"agent": "analyst", "tenant": "t1", "principal": "u1", "login": "l1", "conversation": "c1"}
    values.update(overrides)
    return ReplSessionKey(**values)


async def _registry(clock=time.monotonic, **overrides) -> ReplPoolRegistry:
    values = {"max_workers": 6, "prewarm_pool_size": 0, "idle_ttl_seconds": 600}
    values.update(overrides)
    registry = ReplPoolRegistry(clock=clock)
    await registry.register("analyst", _private_worker_config(**values))
    return registry


@needs_landlock
class TestReplPoolRegistry:
    async def test_register_rejects_conflicts_and_clamps_spares(self, report_dir):
        registry = await _registry(prewarm_pool_size=3)
        try:
            assert registry._is_registered("analyst") and not registry._is_registered("other")
            same = _private_worker_config(max_workers=6, prewarm_pool_size=1, idle_ttl_seconds=600)
            await registry.register("analyst", same)
            with pytest.raises(ValueError, match="different"):
                await registry.register("analyst", _private_worker_config(max_workers=5))
        finally:
            await registry.shutdown()
        assert not registry._is_registered("analyst")

    async def test_five_identities_consume_replenished_spares_cap_six(self, report_dir, process_budget):
        registry = await _registry(prewarm_pool_size=1)
        pool = registry._pools["analyst"]
        try:
            used = []
            for index in range(5):
                await _wait_until(lambda: len(pool._prewarmed) == 1)
                spare = pool._prewarmed[0]
                async with registry.lease(_session_key(principal=f"u{index}"), "r1") as handle:
                    assert handle is spare
                    used.append(handle)
            assert len({handle.generation for handle in used}) == 5
            await _wait_until(lambda: len(pool._prewarmed) == 1)
            assert process_budget.in_use == 6
            async with registry.lease(_session_key(principal="u5"), "r1"):
                assert pool._prewarmed == [] and process_budget.in_use == 6
                start = time.monotonic()
                with pytest.raises(WorkerPoolExhaustedError):
                    async with registry.lease(_session_key(principal="burst"), "r1"):
                        pass
                assert time.monotonic() - start < 1.0
        finally:
            await registry.shutdown()
        assert process_budget.in_use == 0

    async def test_same_identity_reuses_pid_other_identities_never_do(self, report_dir):
        registry = await _registry()
        keys = [_session_key(), _session_key(tenant="t2"), _session_key(principal="u2"), _session_key(login="l2")]
        try:
            pids, outputs = [], []
            for index, key in enumerate(keys):
                async with registry.lease(key, "r1") as handle:
                    await handle.inject_dataframe("sales", pd.DataFrame({"a": [index, 10]}))
                    assert (await handle.get_var("sales"))["a"].sum() == index + 10
                    pids.append(handle._proc.pid)
                    outputs.append(handle._output_dir)
            assert len(set(pids)) == len(set(outputs)) == 4
            async with registry.lease(keys[0], "r1") as handle:
                assert handle._proc.pid == pids[0]
                assert "sales" not in await handle.list_vars()
            async with registry.lease(keys[0], "r1") as handle:  # listing names does not block reuse
                assert handle._proc.pid == pids[0]
            async with registry.lease(keys[0], "r2") as handle:  # access changed
                assert handle._proc.pid not in pids
                changed = handle._proc.pid
            async with registry.lease(keys[0], "r2") as handle:
                assert handle._proc.pid == changed
                await handle.execute("secret = 1")  # reset safety after user code is not provable
                output_dir = handle._output_dir
            assert not handle.is_alive
            await _wait_until(lambda: not os.path.exists(output_dir))
            async with registry.lease(keys[0], "r2") as handle:
                assert handle._proc.pid != changed
                result = await handle.execute("print(secret)")
                assert result["status"] == "done_with_errors"
        finally:
            await registry.shutdown()

    async def test_failed_turn_retires_the_worker(self, report_dir):
        registry = await _registry()
        try:
            with pytest.raises(KeyError):
                async with registry.lease(_session_key(), "r1") as handle:
                    raise KeyError("boom")
            assert not handle.is_alive and registry._assignments == {}
        finally:
            await registry.shutdown()

    async def test_concurrent_same_identity_turns_never_interleave(self, report_dir):
        registry = await _registry()
        events: list[str] = []

        async def turn(name: str) -> None:
            async with registry.lease(_session_key(), "r1") as handle:
                events.append(f"{name}-in")
                await handle.set_var("who", name)
                await asyncio.sleep(0.1)
                assert await handle.get_var("who") == name
                events.append(f"{name}-out")

        try:
            await asyncio.gather(turn("a"), turn("b"))
            assert events == ["a-in", "a-out", "b-in", "b-out"]
        finally:
            await registry.shutdown()

    async def test_revocation_kills_child_and_blocks_queued(self, report_dir, process_budget):
        registry = await _registry()
        entered, finish = asyncio.Event(), asyncio.Event()
        held = []

        async def turn() -> None:
            async with registry.lease(_session_key(), "r1") as handle:
                held.append(handle)
                entered.set()
                await finish.wait()

        try:
            owner = asyncio.create_task(turn())
            await asyncio.wait_for(entered.wait(), 20)
            queued = asyncio.create_task(turn())
            await asyncio.sleep(0.05)
            await registry.invalidate("t1", "u1", "l1")
            assert not held[0].is_alive
            finish.set()
            await owner
            with pytest.raises(RuntimeError, match="revoked"):
                await queued
            assert len(held) == 1
            assert registry._assignments == {} and registry._turn_locks == {}
            assert process_budget.in_use == 0
        finally:
            finish.set()
            await registry.shutdown()

    async def test_ttl_expiry_drops_mappings_restarts_and_locks(self, report_dir, process_budget):
        now = [1000.0]
        registry = await _registry(clock=lambda: now[0], prewarm_pool_size=1)
        pool = registry._pools["analyst"]
        try:
            async with registry.lease(_session_key(), "r1") as handle:
                now[0] += 601
                await pool._evict_idle()
                assert handle.is_alive  # borrowed
            await _wait_until(lambda: len(pool._prewarmed) == 1)
            assert registry._assignments
            now[0] += 601
            await pool._evict_idle()
            assert not handle.is_alive and process_budget.in_use == 0
            assert pool._sessions == {} and pool._prewarmed == [] and pool._restarts == {}
            assert registry._assignments == {} and registry._turn_locks == {}
            assert registry._users == {} and registry._epochs == {}
        finally:
            await registry.shutdown()

    async def test_retire_drains_generation_without_touching_replacement(self, report_dir):
        registry = await _registry()
        entered, finish = asyncio.Event(), asyncio.Event()

        async def turn() -> None:
            async with registry.lease(_session_key(), "r1") as handle:
                entered.set()
                await finish.wait()
                await handle.set_var("late", 1)  # in-flight work is preserved

        try:
            owner = asyncio.create_task(turn())
            await asyncio.wait_for(entered.wait(), 20)
            old = registry._pools["analyst"]
            retiring = asyncio.create_task(registry.retire("analyst"))
            await asyncio.sleep(0.05)
            await registry.register("analyst", _private_worker_config())
            assert not retiring.done()
            finish.set()
            await owner
            await retiring
            assert registry._pools["analyst"] is not old and registry._is_registered("analyst")
            assert not old.root.exists()
        finally:
            finish.set()
            await registry.shutdown()

    async def test_shutdown_after_partial_startup(self, report_dir, process_budget):
        registry = await _registry(prewarm_pool_size=1)
        pool = registry._pools["analyst"]
        await registry.shutdown()  # the spare is still spawning or booting
        await registry.shutdown()
        assert process_budget.in_use == 0 and not pool.root.exists()
        with pytest.raises(RuntimeError, match="shut down"):
            async with registry.lease(_session_key(), "r1"):
                pass

    async def test_clone_enters_one_lease_and_returns_it_from_aclose(self, report_dir):
        from parrot.tools.pythonpandas import PythonPandasTool

        registry = await _registry()
        source = PythonPandasTool(dataframes={"sales": pd.DataFrame({"a": [1, 2]})}, report_dir=report_dir)
        entries = []

        def provider():
            entries.append(True)
            return registry.lease(_session_key(), "r1")

        try:
            clone = source.create_session_clone()
            clone._repl_lease_provider = provider
            first, _ = await asyncio.gather(clone.get_var("sales"), clone.get_var("sales"))
            assert first["a"].sum() == 3
            assert len(entries) == 1 and clone._worker_pool is None
            handle = await clone._get_worker_handle()
            await clone.aclose()
            assert handle.is_alive  # no code ran: kept for the same identity

            again = source.create_session_clone()
            again._repl_lease_provider = provider
            assert (await again._execute("print(sales['a'].sum())")).startswith("3")
            assert await again._get_worker_handle() is handle
            await again.aclose()
            assert not handle.is_alive and len(entries) == 2

            unused = source.create_session_clone()
            unused._repl_lease_provider = provider
            await unused.aclose()
            assert len(entries) == 2
        finally:
            await source.aclose()
            await registry.shutdown()


class TestRegistryHardening:
    """FEAT-1046 ledger fixes: warm reuse, private cwd, revocation, expiry, settings and capacity."""

    @needs_landlock
    async def test_shared_workers_run_in_their_private_directory(self, report_dir):
        registry = await _registry()
        try:
            async with registry.lease(_session_key(), "r1") as handle:
                assert os.readlink(f"/proc/{handle._proc.pid}/cwd") == os.path.realpath(handle._output_dir)
        finally:
            await registry.shutdown()

    @needs_landlock
    async def test_logout_refuses_a_turn_that_has_not_leased_yet(self, report_dir):
        registry = await _registry()
        key = _session_key()
        try:
            ticket = registry.ticket()
            await registry.invalidate(key.tenant, key.principal, key.login)
            with pytest.raises(RuntimeError, match="revoked"):
                async with registry.lease(key, "r1", ticket):
                    pytest.fail("a revoked turn must not get a worker")
            async with registry.lease(key, "r1", registry.ticket()) as handle:  # authenticated afterwards
                assert handle.is_alive
        finally:
            await registry.shutdown()

    @needs_landlock
    async def test_known_expiry_invalidates_and_renewal_replaces_it(self, report_dir):
        registry = await _registry()
        key = _session_key()
        try:
            async with registry.lease(key, "r1") as handle:
                pass
            registry.schedule_expiry(key, time.time() + 600)
            registry.schedule_expiry(key, time.time() + 0.2)
            assert len(registry._expiries) == 1
            await _wait_until(lambda: not handle.is_alive)
            assert registry._assignments == {} and registry._expiries == {}
        finally:
            await registry.shutdown()

    @needs_landlock
    async def test_setup_code_reaches_shared_workers_and_must_match(self, report_dir):
        registry = ReplPoolRegistry()
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)
        kwargs = {"setup_code": "marker_value = 41"}
        try:
            await registry.register("analyst", config, kwargs)
            for _ in range(2):
                async with registry.lease(_session_key(), "r1") as handle:
                    assert await handle.get_var("marker_value") == 41
            assert registry._accepts("analyst", config, kwargs)
            assert not registry._accepts("analyst", config, {"setup_code": "marker_value = 1"})
            assert not registry._accepts("analyst", config.model_copy(update={"max_workers": 2}), kwargs)
            with pytest.raises(ValueError, match="different REPL configuration"):
                await registry.register("analyst", config)
        finally:
            await registry.shutdown()

    @needs_landlock
    async def test_drain_uses_one_budget(self, report_dir):
        registry = await _registry(drain_timeout_seconds=5.0)
        pool = registry._pools["analyst"]
        deadlines = []
        real_shutdown = pool.shutdown

        async def recording_shutdown(*, deadline=None):
            deadlines.append(deadline)
            await real_shutdown(deadline=deadline)

        pool.shutdown = recording_shutdown
        started = time.monotonic()
        await registry.shutdown()
        assert deadlines and deadlines[0] <= started + 5.5

    def test_a_pool_that_moved_to_another_loop_is_not_reclaimed(self, report_dir, monkeypatch, process_budget):
        from parrot import conf

        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 1)
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)
        moved = WorkerPool(config=config, output_dir=str(report_dir))

        async def take_and_return():
            await moved.acquire("s")
            await moved.release("s")

        first = asyncio.new_event_loop()
        first.run_until_complete(take_and_return())
        for task in asyncio.all_tasks(first):
            task.cancel()
        first.run_until_complete(asyncio.sleep(0.1))
        first.close()

        async def borrow_while_another_pool_asks():
            handle = await moved.acquire("s")
            other = WorkerPool(config=config, output_dir=str(report_dir))
            try:
                with pytest.raises(WorkerPoolExhaustedError):
                    await other.acquire("t")
                assert handle.is_alive
            finally:
                await moved.release("s")
                await other.shutdown()
                # Started on the closed first loop: shutdown() on this loop must retire it (issue:06a7086360d5).
                await moved.shutdown()
            return handle

        handle = asyncio.run(borrow_while_another_pool_asks())
        assert not handle.is_alive
        assert process_budget.in_use == 0

    def test_pool_of_a_closed_loop_gives_its_slot_back(self, report_dir, monkeypatch):
        from parrot import conf

        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 1)
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)

        async def take(pool):
            handle = await pool.acquire("s")
            await pool.release("s")
            return handle

        abandoned = WorkerPool(config=config, output_dir=str(report_dir))
        loop = asyncio.new_event_loop()
        orphan = loop.run_until_complete(take(abandoned))
        for task in asyncio.all_tasks(loop):
            task.cancel()
        loop.run_until_complete(asyncio.sleep(0.1))
        loop.close()
        assert orphan.is_alive

        async def replacement():
            pool = WorkerPool(config=config, output_dir=str(report_dir))
            try:
                assert (await take(pool)).is_alive
            finally:
                await pool.shutdown()

        asyncio.run(replacement())
        assert not orphan.is_alive

    def test_a_spawn_in_flight_when_its_loop_closed_returns_its_slot_once(
        self, report_dir, monkeypatch, process_budget, caplog
    ):
        """A slot reserved by a spawn in flight when its loop closed comes back at the next ceiling check, once."""
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 1)
        monkeypatch.setattr(pool_module, "_slot_owners", set())
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)
        abandoned = WorkerPool(config=config, output_dir=str(report_dir))
        entered, _gate, _spawned = _gate_spawn(abandoned)
        loop = asyncio.new_event_loop()
        owner = loop.create_task(abandoned.acquire("s"))
        loop.run_until_complete(entered.wait())
        assert process_budget.in_use == 1 and len(abandoned._pending_slots) == 1
        stranded = list(asyncio.all_tasks(loop))  # keep the frames alive: their cleanup runs later, by hand
        loop.close()  # no cancel: the spawn stays in flight

        async def replacement():
            pool = WorkerPool(config=config, output_dir=str(report_dir))
            third = WorkerPool(config=config, output_dir=str(report_dir))
            try:
                assert (await pool.acquire("t")).is_alive  # the ceiling check returns the stranded slot
                assert process_budget.in_use == 1
                assert abandoned._pending_slots == set() and abandoned._local_budget.in_use == 0
                owner.get_coro().close()  # the abandoned spawn's own failure path runs late ...
                assert process_budget.in_use == 1  # ... and returns nothing a second time
                with pytest.raises(WorkerPoolExhaustedError):
                    await third.acquire("u")
                await pool.release("t")
            finally:
                await third.shutdown()
                await pool.shutdown()

        asyncio.run(replacement())
        del stranded
        gc.collect()
        assert process_budget.in_use == 0
        assert "release without a reservation" not in caplog.text

    def test_a_reclaimed_worker_has_its_control_pipes_closed(self, report_dir, monkeypatch, process_budget):
        """The reclaim tears a worker down with close_now(): no child and no open control pipe."""
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 1)
        monkeypatch.setattr(pool_module, "_slot_owners", set())
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)

        async def take(pool):
            handle = await pool.acquire("s")
            await pool.release("s")
            return handle

        abandoned = WorkerPool(config=config, output_dir=str(report_dir))
        loop = asyncio.new_event_loop()
        orphan = loop.run_until_complete(take(abandoned))
        for task in asyncio.all_tasks(loop):
            task.cancel()
        loop.run_until_complete(asyncio.sleep(0.1))
        loop.close()
        assert orphan.is_alive
        # Capture BEFORE the reclaim: close_now() closes both pipes, then sets the attributes to None (as kill() does).
        pipes = (orphan._to_worker, orphan._from_worker)
        assert all(pipe is not None and not pipe.closed for pipe in pipes)

        async def replacement():
            pool = WorkerPool(config=config, output_dir=str(report_dir))
            try:
                assert (await take(pool)).is_alive  # a replacement pool's acquire() at the ceiling reclaims the orphan
            finally:
                await pool.shutdown()

        asyncio.run(replacement())
        assert not orphan.is_alive
        assert all(pipe.closed for pipe in pipes)  # the captured objects, never orphan._to_worker
        assert process_budget.in_use == 0

    async def test_a_pool_on_a_live_loop_keeps_its_pending_reservation(self, report_dir, monkeypatch, process_budget):
        """A ceiling check never takes the pending reservation of a pool whose loop is alive."""
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 1)
        config = WorkerConfig(max_workers=1, prewarm_pool_size=0)
        busy = WorkerPool(config=config, output_dir=str(report_dir))
        other = WorkerPool(config=config, output_dir=str(report_dir))
        entered, _gate, spawned = _gate_spawn(busy)
        owner = asyncio.create_task(busy.acquire("s"))
        try:
            await entered.wait()
            with pytest.raises(WorkerPoolExhaustedError):
                await other.acquire("t")
            assert process_budget.in_use == 1 and len(busy._pending_slots) == 1
        finally:
            owner.cancel()
            with pytest.raises(asyncio.CancelledError):
                await owner
            await other.shutdown()
            await busy.shutdown()
        assert spawned == [] and busy._pending_slots == set() and process_budget.in_use == 0

    def test_a_borrowed_pool_keeps_its_pending_reservation_until_its_shutdown(
        self, report_dir, monkeypatch, process_budget
    ):
        """A borrowed pool of a closed loop is not reclaimed; its shutdown() on a new loop cleans everything up."""
        monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 2)
        monkeypatch.setattr(pool_module, "_slot_owners", set())
        config = WorkerConfig(max_workers=2, prewarm_pool_size=0)
        borrowed = WorkerPool(config=config, output_dir=str(report_dir))
        loop = asyncio.new_event_loop()
        handle = loop.run_until_complete(borrowed.acquire("s"))  # real worker; the borrow is never released
        entered, _gate, _spawned = _gate_spawn(borrowed)
        loop.create_task(borrowed.acquire("t"))
        loop.run_until_complete(entered.wait())
        stranded = list(asyncio.all_tasks(loop))  # maintenance task and the gated spawn stay pending
        loop.close()

        async def ask_then_shut_down():
            other = WorkerPool(config=config, output_dir=str(report_dir))
            try:
                with pytest.raises(WorkerPoolExhaustedError):
                    await other.acquire("u")
                assert process_budget.in_use == 2 and len(borrowed._pending_slots) == 1 and handle.is_alive
            finally:
                await other.shutdown()
                await borrowed.shutdown()  # closed-loop tasks dropped, pending slot returned, worker retired

        asyncio.run(asyncio.wait_for(ask_then_shut_down(), 60))
        del stranded
        assert not handle.is_alive
        assert borrowed._pending_slots == set() and process_budget.in_use == 0


@needs_landlock
class TestLeaseRetirement:
    """FEAT-1046 M5b: leased session retirement stays scoped and graceful."""

    async def test_end_session_on_unused_leased_clone_creates_nothing(self, report_dir):
        """An unused lease provider is not entered by an end-session request."""
        from parrot.tools.pythonpandas import PythonPandasTool

        registry = await _registry()
        source = PythonPandasTool(dataframes={}, report_dir=report_dir)
        entered: list[bool] = []

        def provider():
            entered.append(True)
            return registry.lease(_session_key(), "r1")

        try:
            clone = source.create_session_clone()
            clone._repl_lease_provider = provider
            assert await clone.end_session() == "no_worker"
            assert entered == [] and clone._worker_pool is None
            await clone.aclose()
        finally:
            await source.aclose()
            await registry.shutdown()

    async def test_scheduled_retirement_runs_after_materialization(self, report_dir):
        """Final host reads remain available until the leased clone closes."""
        from parrot.tools.pythonpandas import PythonPandasTool

        registry = await _registry()
        source = PythonPandasTool(dataframes={"sales": pd.DataFrame({"a": [1, 2]})}, report_dir=report_dir)

        def provider():
            return registry.lease(_session_key(), "r1")

        try:
            clone = source.create_session_clone()
            clone._repl_lease_provider = provider
            assert (await clone.get_var("sales"))["a"].sum() == 3
            handle = await clone._get_worker_handle()
            assert await clone.end_session() == "scheduled"
            assert await clone.end_session() == "scheduled"
            assert (await clone.get_var("sales"))["a"].sum() == 3
            assert (await clone._execute("answer = 42"))["status"] == "error"
            await clone.aclose()
            assert not handle.is_alive
        finally:
            await source.aclose()
            await registry.shutdown()

    async def test_retirement_keeps_agent_pool_and_other_sessions(self, report_dir):
        """Retiring one leased assignment leaves its sibling assignment alive."""
        from parrot.tools.pythonpandas import PythonPandasTool

        registry = await _registry()
        source = PythonPandasTool(dataframes={"sales": pd.DataFrame({"a": [1]})}, report_dir=report_dir)
        first_key, second_key = _session_key(), _session_key(principal="other")

        def first_provider():
            return registry.lease(first_key, "r1")

        def second_provider():
            return registry.lease(second_key, "r1")

        try:
            first = source.create_session_clone()
            first._repl_lease_provider = first_provider
            second = source.create_session_clone()
            second._repl_lease_provider = second_provider
            await first.get_var("sales")
            await second.get_var("sales")
            other_handle = await second._get_worker_handle()
            assert await first.end_session() == "scheduled"
            await first.aclose()
            assert registry._is_registered("analyst") and other_handle.is_alive
            assert (await second.get_var("sales"))["a"].sum() == 1
            await second.aclose()
        finally:
            await source.aclose()
            await registry.shutdown()

    async def test_next_turn_gets_fresh_namespace(self, report_dir):
        """The next turn for a retired lease obtains a new worker generation."""
        from parrot.tools.pythonpandas import PythonPandasTool

        registry = await _registry()
        source = PythonPandasTool(dataframes={"sales": pd.DataFrame({"a": [1]})}, report_dir=report_dir)
        key = _session_key()

        def provider():
            return registry.lease(key, "r1")

        try:
            first = source.create_session_clone()
            first._repl_lease_provider = provider
            await first.get_var("sales")
            original = await first._get_worker_handle()
            assert await first.end_session() == "scheduled"
            await first.aclose()

            second = source.create_session_clone()
            second._repl_lease_provider = provider
            await second.get_var("sales")
            replacement = await second._get_worker_handle()
            assert replacement is not original and replacement.generation != original.generation
            await second.aclose()
        finally:
            await source.aclose()
            await registry.shutdown()

    async def test_retire_racing_ttl_shutdown_and_cancel_reaps_once(self, report_dir, process_budget):
        """Cancellation, an idle sweep, and shutdown retain one cleanup and release one slot."""
        registry = await _registry(idle_ttl_seconds=1, drain_timeout_seconds=1)
        pool = registry._pools["analyst"]
        entered, finish = asyncio.Event(), asyncio.Event()

        async def turn() -> None:
            async with registry.lease(_session_key(), "r1"):
                entered.set()
                await finish.wait()

        owner = asyncio.create_task(turn())
        try:
            await asyncio.wait_for(entered.wait(), 20)
            retiring = asyncio.create_task(registry.retire("analyst"))
            await pool._evict_idle()
            retiring.cancel()
            with pytest.raises(asyncio.CancelledError):
                await retiring
            finish.set()
            await owner
            await registry.shutdown()
            assert process_budget.in_use == 0
        finally:
            finish.set()
            if not owner.done():
                await owner
            await registry.shutdown()

    async def test_delayed_cleanup_never_detaches_replacement(self, report_dir):
        """A stale generation cannot remove an assignment refreshed by a later turn."""
        registry = await _registry()
        key = _session_key()
        try:
            async with registry.lease(key, "r1"):
                pass
            assignment = registry._assignments[key]
            generation = assignment.generation
            assignment.generation = "replacement"
            await registry._discard(key, assignment, generation)
            assert registry._assignments[key] is assignment and assignment.pool.holds(assignment.token)
            assignment.generation = generation
        finally:
            await registry.shutdown()

    async def test_revocation_during_spawn_leaves_no_worker(self, report_dir):
        """A login revoked while its first worker spawns keeps no worker and no slot."""
        registry = ReplPoolRegistry()
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=60, prewarm_pool_size=0)
        await registry.register("analyst", config)
        pool = registry._pools["analyst"]
        real_spawn, spawning, proceed = pool._spawn_handle, asyncio.Event(), asyncio.Event()

        async def gated_spawn():
            spawning.set()
            await proceed.wait()
            return await real_spawn()

        pool._spawn_handle = gated_spawn
        key = registry_module.ReplSessionKey(agent="analyst", tenant="t", principal="p", login="l", conversation="c")

        async def turn() -> None:
            async with registry.lease(key, "revision"):
                pass

        try:
            task = asyncio.create_task(turn())
            await asyncio.wait_for(spawning.wait(), 5)
            await registry.invalidate("t", "p", "l")
            proceed.set()
            with pytest.raises(RuntimeError, match="revoked"):
                await task
            assert not pool._sessions
            assert pool._local_budget.in_use == 0
        finally:
            await registry.shutdown()

    async def test_invalidate_still_kills_immediately(self, report_dir):
        """Revocation remains the forced-kill path, never a graceful lease exit."""
        registry = await _registry()
        key = _session_key()
        entered, finish = asyncio.Event(), asyncio.Event()
        held = []

        async def turn() -> None:
            async with registry.lease(key, "r1") as handle:
                held.append(handle)
                entered.set()
                await finish.wait()

        owner = asyncio.create_task(turn())
        try:
            await asyncio.wait_for(entered.wait(), 20)
            await registry.invalidate(key.tenant, key.principal, key.login)
            assert not held[0].is_alive and held[0]._retirement_outcome is None
            finish.set()
            await owner
        finally:
            finish.set()
            if not owner.done():
                await owner
            await registry.shutdown()


class TestReplPoolTelemetry:
    """FEAT-1046 M4: bounded telemetry, redacted logs, OTel-optional fallback."""

    async def test_pool_logs_never_contain_session_ids(self, caplog, report_dir):
        """No pool log record carries a session id (spec: remove session keys)."""
        caplog.set_level(logging.DEBUG, logger="parrot.tools.repl_worker.pool")
        config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=3, prewarm_pool_size=0)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            handle = await pool.acquire("secret-session-id")
            await handle.wait_ready()
            await pool.release("secret-session-id")
            # Force the eviction log line.
            pool._last_active["secret-session-id"] -= config.idle_ttl_seconds + 1
            await pool._evict_idle()
            # Force the dead-worker restart log line.
            handle2 = await pool.acquire("secret-session-id")
            await handle2.wait_ready()
            await handle2.kill()
            await pool.acquire("secret-session-id")
        finally:
            await pool.shutdown()
        for record in caplog.records:
            assert "secret-session-id" not in record.getMessage(), f"session id leaked into log: {record.getMessage()}"

    async def test_aggregate_log_when_opentelemetry_is_missing(self, monkeypatch, caplog):
        """Without OTel the aggregates appear in ONE structured INFO line; nothing raises."""
        telemetry = pool_module._ReplPoolTelemetry()
        monkeypatch.setattr(pool_module, "_telemetry", telemetry)
        monkeypatch.setattr(registry_module, "_telemetry", telemetry)
        # Simulate OTel being absent.
        telemetry._otel_checked = True
        telemetry._otel_available = False
        telemetry.count("cold_starts", "unregistered", "turn")
        telemetry.count("spare_hits", "unregistered", "turn", value=3)
        telemetry.observe("readiness", 1.25, "unregistered", "turn")
        with caplog.at_level(logging.INFO, logger="parrot.tools.repl_worker.pool"):
            telemetry.log_aggregates(force=True)
        assert "repl_pool_telemetry" in caplog.text
        assert "cold_starts" in caplog.text
        assert "spare_hits" in caplog.text
        assert "readiness" in caplog.text
        # No ids, no paths — only bounded key=value pairs.
        line = next(r.getMessage() for r in caplog.records if "repl_pool_telemetry" in r.getMessage())
        assert "secret" not in line and "/" not in line.split("repl_pool_telemetry", 1)[1].replace(
            "reason=", ""
        ).replace("state=", "")

    async def test_otel_counters_and_bounded_dimensions(self, report_dir):
        """With OTel the pool exports counts with only agent/scope/process/reason labels."""
        pytest.importorskip("opentelemetry.sdk")
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader

        reader = InMemoryMetricReader()
        provider = MeterProvider(metric_readers=[reader])
        telemetry = pool_module._ReplPoolTelemetry()
        telemetry._otel_checked = True
        telemetry._otel_available = True
        telemetry._meter = provider.get_meter("parrot.repl_worker")

        telemetry.count("cold_starts", "analyst", "agent")
        telemetry.count("closes", "analyst", "agent", reason="graceful")
        telemetry.observe("readiness", 0.5, "analyst", "agent")

        data = reader.get_metrics_data()
        points = [
            dp
            for rm in data.resource_metrics
            for sm in rm.scope_metrics
            for metric in sm.metrics
            for dp in metric.data.data_points
        ]
        assert points, "no metric data points exported"
        allowed = {"agent", "scope", "process", "reason", "state"}
        for dp in points:
            assert set(dict(dp.attributes)) <= allowed, f"unbounded label on {dict(dp.attributes)}"
            attrs = dict(dp.attributes)
            assert attrs["agent"] == "analyst"
            assert attrs["scope"] == "agent"
            assert "process" in attrs

    async def test_capacity_refusal_and_spare_hit_are_counted(self, report_dir, process_budget):
        """A capacity refusal and a spare hit each move their counter."""
        telemetry = pool_module._ReplPoolTelemetry()
        telemetry._otel_checked = True
        telemetry._otel_available = False  # in-memory aggregates only
        original = pool_module._telemetry
        pool_module._telemetry = telemetry
        try:
            config = WorkerConfig(deadline_ms=5_000, max_workers=1, idle_ttl_seconds=30, prewarm_pool_size=1)
            pool = WorkerPool(config, output_dir=report_dir)
            try:
                await pool._ensure_started()
                await _wait_until(lambda: len(pool._prewarmed) == 1)
                await pool.acquire("a")  # consumes the spare -> spare_hits
                with pytest.raises(WorkerPoolExhaustedError):
                    await pool.acquire("b")  # ceiling -> capacity_refusals
            finally:
                await pool.shutdown()
        finally:
            pool_module._telemetry = original
        names = {key[0] for key in telemetry._aggregates}
        assert "spare_hits" in names
        assert "capacity_refusals" in names

    async def test_unknown_reason_maps_to_other(self):
        """A reason outside the bounded frozenset is reported as 'other'."""
        telemetry = pool_module._ReplPoolTelemetry()
        telemetry._otel_checked = True
        telemetry._otel_available = False
        telemetry.count("closes", "unregistered", "turn", reason="some-unbounded-value")
        telemetry.count("children", "unregistered", "turn", value=1, state="weird-state")
        reasons = {key[3] for key in telemetry._aggregates}
        states = {key[4] for key in telemetry._aggregates}
        assert "some-unbounded-value" not in reasons
        assert "other" in reasons
        assert "weird-state" not in states
        assert "other" in states

    async def test_gauges_accept_decrements_with_opentelemetry(self):
        """A gauge first seen going up still records its way back down."""
        pytest.importorskip("opentelemetry.sdk")
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader

        reader = InMemoryMetricReader()
        telemetry = pool_module._ReplPoolTelemetry()
        telemetry._otel_checked = telemetry._otel_available = True
        telemetry._meter = MeterProvider(metric_readers=[reader]).get_meter("parrot.repl_worker")

        telemetry.count("active_leases", "analyst", "agent")
        telemetry.count("active_leases", "analyst", "agent", value=-1)

        metric = reader.get_metrics_data().resource_metrics[0].scope_metrics[0].metrics[0]
        assert [point.value for point in metric.data.data_points] == [0]

    async def test_close_reason_and_gauges_are_balanced_after_shutdown(self, monkeypatch, report_dir):
        """A TTL eviction is counted once by its reason; no gauge or handle outlives the pool."""
        telemetry = pool_module._ReplPoolTelemetry()
        telemetry._otel_checked = True
        monkeypatch.setattr(pool_module, "_telemetry", telemetry)
        config = WorkerConfig(deadline_ms=5_000, max_workers=1, idle_ttl_seconds=3, prewarm_pool_size=0)
        pool = WorkerPool(config, output_dir=report_dir)
        try:
            handle = await pool.acquire("s1")
            await handle.wait_ready()
            await pool.release("s1")
            pool._report_children_by_state()
            pool._last_active["s1"] -= config.idle_ttl_seconds + 1
            await pool._evict_idle()
        finally:
            await pool.shutdown()

        totals: dict[tuple[str, str], float] = {}
        for (name, _agent, _scope, reason, _state), value in telemetry._aggregates.items():
            totals[(name, reason)] = totals.get((name, reason), 0) + value
        assert totals[("closes", "idle_ttl")] == 1
        assert sum(value for (name, _), value in totals.items() if name == "closes") == 1
        for gauge in ("pools", "children", "tasks"):
            assert sum(value for (name, _), value in totals.items() if name == gauge) == 0
        assert not pool._first_release_done and not pool._close_started
