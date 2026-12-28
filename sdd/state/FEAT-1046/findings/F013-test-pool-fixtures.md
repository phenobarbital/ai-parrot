---
id: F013
query_id: Q026
type: read
intent: "Read pool tests to learn the fixtures/clock control available for AC1–AC6."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-017]
parent_id: null
depth: 1
---

# F013 — test_pool.py: fixtures, time control and existing lifecycle coverage

## Summary

`test_pool.py` spawns REAL worker subprocesses. Fixtures: `report_dir` (patches `abstract_module.STATIC_DIR` and the `STATIC_DIR` env var so workers accept the tmp dir), `worker_config` (`deadline_ms=5000, max_workers=2, idle_ttl_seconds=5, prewarm_pool_size=0`), constant `SLOW_BOOTSTRAP` (worker `setup_code` sleeping 3 s); conftest adds `repl_output_dir`. There is NO controlled clock: TTL tests really sleep `idle_ttl_seconds + 2`. Memory pressure is simulated by monkeypatching `pool_module._effective_host_available_bytes`. Existing classes: TestWorkerPool (ceiling, TTL eviction, `test_idle_pool_evicts_prewarmed_spares`, `test_spares_survive_while_a_session_is_active`, prewarm, crash restart, orphan reaping), TestReadinessGate, TestRestartLoopVisibility, TestShutdownDuringBootstrap, TestCeilingUnderBootstrap, TestExecutorSizingWarning, TestCgroupV2Availability, TestHostMemoryReserve, TestPressureEviction, TestMemoryTelemetry. Read: outline grep plus lines 27-52, 109-134, 201-221.

## Citations

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 37-39
  symbol: `report_dir fixture`
  excerpt: |
        monkeypatch.setattr(abstract_module, "STATIC_DIR", tmp_path)
        monkeypatch.setenv("STATIC_DIR", str(tmp_path))
        return str(tmp_path)

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 42-46
  symbol: `worker_config fixture`
  excerpt: |
    @pytest.fixture
    def worker_config():
        """Tiny ceiling, short TTL, no prewarm — mirrors the spec's fixture,
        with a real-worker-sized RLIMIT_AS (see module docstring)."""
        return WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=5, prewarm_pool_size=0)

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 52
  symbol: `SLOW_BOOTSTRAP`
  excerpt: |
    SLOW_BOOTSTRAP = {"setup_code": "import time\ntime.sleep(3)"}

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 111-114
  symbol: `TestWorkerPool.test_idle_pool_evicts_prewarmed_spares`
  excerpt: |
            config = WorkerConfig(deadline_ms=5_000, max_workers=2, idle_ttl_seconds=3, prewarm_pool_size=1)
            pool = WorkerPool(config, output_dir=report_dir)
            try:
                bound = await pool.acquire("a")

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 123-128
  symbol: `test_idle_pool_evicts_prewarmed_spares (assertions)`
  excerpt: |
                # Wait past the TTL + one maintenance-sweep interval.
                await asyncio.sleep(config.idle_ttl_seconds + 2)
    
                assert bound.is_alive is False
                assert spare.is_alive is False
                assert pool._prewarmed == []

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 213-220
  symbol: `TestWorkerPool.test_orphan_reaping`
  excerpt: |
            prewarmed_handles = list(pool._prewarmed)
    
            await pool.shutdown()
    
            assert handle_a.is_alive is False
            assert handle_b.is_alive is False
            for handle in prewarmed_handles:
                assert handle.is_alive is False

- path: `packages/ai-parrot/tests/repl_worker/conftest.py`
  lines: 26-31
  symbol: `repl_output_dir fixture`
  excerpt: |
        path = Path(STATIC_DIR).resolve() / ".pytest-repl-worker" / uuid.uuid4().hex
        path.mkdir(parents=True)
        try:
            yield path
        finally:
            shutil.rmtree(path, ignore_errors=True)

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 297
  symbol: `TestShutdownDuringBootstrap.test_shutdown_while_spare_is_booting_kills_it`
  excerpt: |
        async def test_shutdown_while_spare_is_booting_kills_it(self, report_dir):

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 335
  symbol: `TestCeilingUnderBootstrap.test_ceiling_not_exceeded_while_a_spare_is_booting`
  excerpt: |
        async def test_ceiling_not_exceeded_while_a_spare_is_booting(self, report_dir):

## Notes

- AC5/AC1 'pruebas unitarias con reloj controlado' has no precedent: the pool calls `time.monotonic()` and `asyncio.sleep()` directly (pool.py:351-354, 372), so an injectable clock or a monkeypatched `pool_module.time` is new test infrastructure.
- No existing test asserts the number of live asyncio tasks, the maintenance task's context, or a tool-level close; tests reach into `pool._prewarmed` / `pool._ensure_started()` directly.
- `worker_config` uses `prewarm_pool_size=0`, so the '0 is respected' half of AC2 is exercised at pool level, not at `default_worker_config` level.
