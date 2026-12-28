"""Unit tests for EmbeddingRegistry (TASK-374)."""
import asyncio
import threading
import pytest
from unittest.mock import MagicMock, patch, call


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def clean_registry():
    """Reset singleton between tests to ensure full isolation."""
    from parrot.embeddings.registry import EmbeddingRegistry

    # Reset singleton before the test
    EmbeddingRegistry._instance = None
    yield
    # Tear-down
    if EmbeddingRegistry._instance is not None:
        EmbeddingRegistry._instance.clear()
        EmbeddingRegistry._instance = None


def _make_mock_model(model_name: str = "test-model"):
    """Return a MagicMock that behaves like an EmbeddingModel."""
    m = MagicMock()
    m.free = MagicMock()
    m.model_name = model_name
    m.encode.return_value = [[0.1] * 384]
    return m


# ---------------------------------------------------------------------------
# Singleton tests
# ---------------------------------------------------------------------------

class TestEmbeddingRegistrySingleton:
    def test_instance_returns_same_object(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        r1 = EmbeddingRegistry.instance()
        r2 = EmbeddingRegistry.instance()
        assert r1 is r2

    def test_instance_respects_max_models_on_first_call(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        r = EmbeddingRegistry.instance(max_models=3)
        assert r._max_models == 3

    def test_subsequent_instance_calls_ignore_max_models(self):
        """Once created, max_models is fixed."""
        from parrot.embeddings.registry import EmbeddingRegistry

        r1 = EmbeddingRegistry.instance(max_models=5)
        r2 = EmbeddingRegistry.instance(max_models=99)
        assert r1 is r2
        assert r2._max_models == 5


# ---------------------------------------------------------------------------
# get_or_create (async)
# ---------------------------------------------------------------------------

class TestGetOrCreate:
    @pytest.mark.asyncio
    async def test_caches_by_key(self):
        """Same (model_name, model_type) returns identical instance."""
        from parrot.embeddings.registry import EmbeddingRegistry

        mock_model = _make_mock_model()
        registry = EmbeddingRegistry.instance(max_models=10)

        with patch.object(registry, "_build_model", return_value=mock_model) as builder:
            m1 = await registry.get_or_create("all-MiniLM-L6-v2", "huggingface")
            m2 = await registry.get_or_create("all-MiniLM-L6-v2", "huggingface")

        assert m1 is m2
        # Builder called only once
        assert builder.call_count == 1

    @pytest.mark.asyncio
    async def test_different_keys_create_different_instances(self):
        """Different model names produce different instances."""
        from parrot.embeddings.registry import EmbeddingRegistry

        mock_a = _make_mock_model("model-a")
        mock_b = _make_mock_model("model-b")
        registry = EmbeddingRegistry.instance(max_models=10)

        def _build(model_name, model_type, **_kw):
            return mock_a if model_name == "model-a" else mock_b

        with patch.object(registry, "_build_model", side_effect=_build):
            ma = await registry.get_or_create("model-a", "huggingface")
            mb = await registry.get_or_create("model-b", "huggingface")

        assert ma is not mb
        assert ma is mock_a
        assert mb is mock_b

    @pytest.mark.asyncio
    async def test_concurrent_first_access_loads_once(self):
        """Multiple concurrent coroutines for the same key load the model once."""
        from parrot.embeddings.registry import EmbeddingRegistry

        call_count = 0
        mock_model = _make_mock_model()

        def _build_slow(model_name, model_type, **_kw):
            nonlocal call_count
            call_count += 1
            return mock_model

        registry = EmbeddingRegistry.instance(max_models=10)

        with patch.object(registry, "_build_model", side_effect=_build_slow):
            results = await asyncio.gather(
                registry.get_or_create("shared-model", "huggingface"),
                registry.get_or_create("shared-model", "huggingface"),
                registry.get_or_create("shared-model", "huggingface"),
            )

        assert call_count == 1, f"Expected 1 build, got {call_count}"
        assert all(r is mock_model for r in results)

    @pytest.mark.asyncio
    async def test_cache_hit_increments_stats(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)

        with patch.object(registry, "_build_model", return_value=_make_mock_model()):
            await registry.get_or_create("m", "huggingface")  # miss
            await registry.get_or_create("m", "huggingface")  # hit

        stats = registry.stats()
        assert stats.cache_misses == 1
        assert stats.cache_hits == 1


# ---------------------------------------------------------------------------
# LRU Eviction
# ---------------------------------------------------------------------------

class TestLRUEviction:
    @pytest.mark.asyncio
    async def test_evicts_oldest_when_full(self):
        """After max_models+1 distinct models, the oldest is evicted."""
        from parrot.embeddings.registry import EmbeddingRegistry

        max_m = 3
        registry = EmbeddingRegistry.instance(max_models=max_m)
        models = {f"model-{i}": _make_mock_model(f"model-{i}") for i in range(max_m + 1)}

        def _build(model_name, model_type, **_kw):
            return models[model_name]

        with patch.object(registry, "_build_model", side_effect=_build):
            for i in range(max_m + 1):
                await registry.get_or_create(f"model-{i}", "huggingface")

        # model-0 should have been evicted
        loaded = registry.loaded_models()
        assert ("model-0", "huggingface", None, None, None, None) not in loaded
        assert len(loaded) == max_m

    @pytest.mark.asyncio
    async def test_eviction_calls_free(self):
        """Evicted model's free() is called."""
        from parrot.embeddings.registry import EmbeddingRegistry

        max_m = 2
        registry = EmbeddingRegistry.instance(max_models=max_m)
        first_model = _make_mock_model("model-0")
        models = {"model-0": first_model}
        for i in range(1, max_m + 1):
            models[f"model-{i}"] = _make_mock_model(f"model-{i}")

        def _build(model_name, model_type, **_kw):
            return models[model_name]

        with patch.object(registry, "_build_model", side_effect=_build):
            for i in range(max_m + 1):
                await registry.get_or_create(f"model-{i}", "huggingface")

        first_model.free.assert_called_once()

    @pytest.mark.asyncio
    async def test_eviction_logs_warning(self):
        """Eviction emits a warning log."""
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=1)

        def _build(model_name, model_type, **_kw):
            return _make_mock_model(model_name)

        with patch.object(registry, "_build_model", side_effect=_build), \
             patch.object(registry.logger, "warning") as mock_warn:
            await registry.get_or_create("model-a", "huggingface")
            await registry.get_or_create("model-b", "huggingface")  # triggers eviction

        assert mock_warn.called, "Expected a warning log on eviction"

    @pytest.mark.asyncio
    async def test_access_refreshes_lru(self):
        """Accessing a cached model moves it to MRU position (not evicted next)."""
        from parrot.embeddings.registry import EmbeddingRegistry

        max_m = 2
        registry = EmbeddingRegistry.instance(max_models=max_m)
        models = {f"model-{i}": _make_mock_model(f"model-{i}") for i in range(3)}

        def _build(model_name, model_type, **_kw):
            return models[model_name]

        with patch.object(registry, "_build_model", side_effect=_build):
            await registry.get_or_create("model-0", "huggingface")
            await registry.get_or_create("model-1", "huggingface")
            # Access model-0 again to refresh its LRU position
            await registry.get_or_create("model-0", "huggingface")
            # Adding model-2 should evict model-1 (LRU), not model-0
            await registry.get_or_create("model-2", "huggingface")

        loaded = registry.loaded_models()
        assert ("model-1", "huggingface", None, None, None, None) not in loaded
        assert ("model-0", "huggingface", None, None, None, None) in loaded


# ---------------------------------------------------------------------------
# Preload / Unload
# ---------------------------------------------------------------------------

class TestPreloadUnload:
    @pytest.mark.asyncio
    async def test_preload_populates_cache(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)

        def _build(model_name, model_type, **_kw):
            return _make_mock_model(model_name)

        with patch.object(registry, "_build_model", side_effect=_build):
            await registry.preload([
                {"model_name": "model-a", "model_type": "huggingface"},
                {"model_name": "model-b", "model_type": "huggingface"},
            ])

        loaded = registry.loaded_models()
        assert ("model-a", "huggingface", None, None, None, None) in loaded
        assert ("model-b", "huggingface", None, None, None, None) in loaded

    @pytest.mark.asyncio
    async def test_unload_removes_and_calls_free(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)
        mock_model = _make_mock_model()

        with patch.object(registry, "_build_model", return_value=mock_model):
            await registry.get_or_create("model-x", "huggingface")

        result = await registry.unload("model-x", "huggingface")

        assert result is True
        assert registry.loaded_models() == []
        mock_model.free.assert_called_once()

    @pytest.mark.asyncio
    async def test_unload_nonexistent_returns_false(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)
        result = await registry.unload("does-not-exist", "huggingface")
        assert result is False

    @pytest.mark.asyncio
    async def test_preload_skips_empty_model_name(self):
        """preload() silently skips entries with no model_name."""
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)

        with patch.object(registry, "_build_model") as builder:
            await registry.preload([{"model_type": "huggingface"}])  # no model_name

        builder.assert_not_called()


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

class TestStats:
    @pytest.mark.asyncio
    async def test_stats_tracks_hits_and_misses(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)

        with patch.object(registry, "_build_model", return_value=_make_mock_model()):
            await registry.get_or_create("m", "huggingface")  # miss
            await registry.get_or_create("m", "huggingface")  # hit
            await registry.get_or_create("m", "huggingface")  # hit

        stats = registry.stats()
        assert stats.cache_misses == 1
        assert stats.cache_hits == 2
        assert stats.loaded_models == 1

    @pytest.mark.asyncio
    async def test_stats_tracks_evictions(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=1)

        def _build(model_name, model_type, **_kw):
            return _make_mock_model(model_name)

        with patch.object(registry, "_build_model", side_effect=_build):
            await registry.get_or_create("m-a", "huggingface")
            await registry.get_or_create("m-b", "huggingface")

        stats = registry.stats()
        assert stats.evictions == 1

    def test_loaded_models_returns_keys(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)
        assert registry.loaded_models() == []

    @pytest.mark.asyncio
    async def test_stats_gpu_memory_none_without_cuda(self):
        """gpu_memory_mb is None when CUDA is not available."""
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)

        with patch("parrot.embeddings.registry.importlib"), \
             patch("torch.cuda.is_available", return_value=False):
            stats = registry.stats()

        assert stats.gpu_memory_mb is None


# ---------------------------------------------------------------------------
# Clear
# ---------------------------------------------------------------------------

class TestClear:
    @pytest.mark.asyncio
    async def test_clear_empties_cache(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)

        with patch.object(registry, "_build_model", return_value=_make_mock_model()):
            await registry.get_or_create("m", "huggingface")

        registry.clear()
        assert registry.loaded_models() == []

    @pytest.mark.asyncio
    async def test_clear_calls_free_on_all(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)
        models = []

        def _build(model_name, model_type, **_kw):
            m = _make_mock_model(model_name)
            models.append(m)
            return m

        with patch.object(registry, "_build_model", side_effect=_build):
            await registry.get_or_create("m-1", "huggingface")
            await registry.get_or_create("m-2", "huggingface")

        registry.clear()
        for m in models:
            m.free.assert_called_once()

    @pytest.mark.asyncio
    async def test_clear_resets_stats(self):
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)

        with patch.object(registry, "_build_model", return_value=_make_mock_model()):
            await registry.get_or_create("m", "huggingface")

        registry.clear()
        stats = registry.stats()
        assert stats.cache_hits == 0
        assert stats.cache_misses == 0
        assert stats.evictions == 0


# ---------------------------------------------------------------------------
# Sync access
# ---------------------------------------------------------------------------

class TestSyncAccess:
    def test_get_or_create_sync_works(self):
        """Sync variant works in non-async context."""
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)
        mock_model = _make_mock_model()

        with patch.object(registry, "_build_model", return_value=mock_model):
            m1 = registry.get_or_create_sync("sync-model", "huggingface")
            m2 = registry.get_or_create_sync("sync-model", "huggingface")

        assert m1 is mock_model
        assert m2 is mock_model

    def test_get_or_create_sync_caches(self):
        """Sync variant caches by key."""
        from parrot.embeddings.registry import EmbeddingRegistry

        registry = EmbeddingRegistry.instance(max_models=10)
        call_count = 0

        def _build(model_name, model_type, **_kw):
            nonlocal call_count
            call_count += 1
            return _make_mock_model(model_name)

        with patch.object(registry, "_build_model", side_effect=_build):
            registry.get_or_create_sync("sync-model", "huggingface")
            registry.get_or_create_sync("sync-model", "huggingface")

        assert call_count == 1


# ---------------------------------------------------------------------------
# Shared raw skill-encoder leases (FEAT-1035 / TASK-6517)
# ---------------------------------------------------------------------------


class _FakeEncoder:
    """Offline fake raw encoder with a counting free()."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.free_count = 0

    def free(self) -> None:
        self.free_count += 1


class _CountingLoader:
    """Blocking counting loader: waits on a barrier event inside the worker thread."""

    def __init__(self) -> None:
        self.calls: list = []
        self.models: list = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.block = False

    def __call__(self, name: str) -> _FakeEncoder:
        self.calls.append(name)
        if self.block:
            self.started.set()
            if not self.release.wait(timeout=10):
                raise RuntimeError("test loader barrier timed out")
        model = _FakeEncoder(name)
        self.models.append(model)
        return model


@pytest.mark.asyncio
async def test_one_cold_load() -> None:
    """Race 32 acquisitions across two keys, including one cancelled waiter."""
    from parrot.embeddings.registry import EmbeddingRegistry

    registry = EmbeddingRegistry.instance(max_models=10)
    loaders = {"model-a": _CountingLoader(), "model-b": _CountingLoader()}
    for loader in loaders.values():
        loader.block = True

    async def acquire(name: str):
        return await registry.acquire_skill_encoder(name, loader=loaders[name])

    # 16 acquisitions per key; the loaders block until every task waits.
    tasks_a = [asyncio.ensure_future(acquire("model-a")) for _ in range(16)]
    tasks_b = [asyncio.ensure_future(acquire("model-b")) for _ in range(16)]

    # Both cold loads start independently (different keys make progress).
    assert await asyncio.wait_for(asyncio.to_thread(loaders["model-a"].started.wait, 5), 5)
    assert await asyncio.wait_for(asyncio.to_thread(loaders["model-b"].started.wait, 5), 5)

    # Cancel one joiner per key; the initiator and other joiners stay intact.
    # tasks[0] is the cold initiator (reused=False); cancelling it would
    # strand the initiator's owner reference, so cancel joiners instead.
    tasks_a[1].cancel()
    tasks_b[1].cancel()
    for t in (tasks_a[1], tasks_b[1]):
        with pytest.raises(asyncio.CancelledError):
            await t

    # The loop stays responsive while the workers remain blocked.
    await asyncio.sleep(0.01)

    loaders["model-a"].release.set()
    loaders["model-b"].release.set()
    leases_a = await asyncio.gather(tasks_a[0], *tasks_a[2:])
    leases_b = await asyncio.gather(tasks_b[0], *tasks_b[2:])

    # Exactly one construction per key.
    assert loaders["model-a"].calls == ["model-a"]
    assert loaders["model-b"].calls == ["model-b"]

    # Object identity per key; the cold initiator sees reused=False.
    model_a = loaders["model-a"].models[0]
    model_b = loaders["model-b"].models[0]
    assert all(lease.model is model_a for lease in leases_a)
    assert all(lease.model is model_b for lease in leases_b)
    assert model_a is not model_b
    assert leases_a[0].reused is False
    assert leases_b[0].reused is False
    assert all(lease.reused for lease in leases_a[1:])
    assert all(lease.reused for lease in leases_b[1:])

    # The cancelled waiters left no stranded state behind.
    assert len(registry._skill_entries) == 2

    for lease in leases_a + leases_b:
        await lease.release()
    assert len(registry._skill_entries) == 0
    assert model_a.free_count == 1
    assert model_b.free_count == 1


@pytest.mark.asyncio
async def test_retry_and_retire() -> None:
    """Exercise failed and abandoned cold loads, capacity, clear, fork reset and double release."""
    import os
    from parrot.embeddings.registry import EmbeddingRegistry

    registry = EmbeddingRegistry.instance(max_models=10)

    # -- Invalid input ------------------------------------------------------
    with pytest.raises(ValueError):
        await registry.acquire_skill_encoder("", loader=lambda name: None)
    with pytest.raises(ValueError):
        await registry.acquire_skill_encoder("   ", loader=lambda name: None)

    # -- Failure fan-out, no retained traceback, working retry --------------
    attempts = {"count": 0}
    first_load_started = threading.Event()
    first_load_release = threading.Event()

    def flaky_loader(name: str) -> _FakeEncoder:
        attempts["count"] += 1
        if attempts["count"] == 1:
            # Block so both acquisitions join the same in-flight load
            # before it fails; otherwise a late acquisition could become a
            # fresh initiator after the failed entry is forgotten.
            first_load_started.set()
            if not first_load_release.wait(timeout=10):
                raise RuntimeError("test loader barrier timed out")
            raise RuntimeError("boom")
        return _FakeEncoder(name)

    waiter_1 = asyncio.ensure_future(registry.acquire_skill_encoder("flaky", loader=flaky_loader))
    assert await asyncio.wait_for(asyncio.to_thread(first_load_started.wait, 5), 5)
    waiter_2 = asyncio.ensure_future(registry.acquire_skill_encoder("flaky", loader=flaky_loader))
    await asyncio.sleep(0)  # let the joiner attach to the pending load
    first_load_release.set()
    results = await asyncio.gather(waiter_1, waiter_2, return_exceptions=True)
    assert len(results) == 2
    # All waiters of the same load receive the same failure.
    assert all(isinstance(r, RuntimeError) and str(r) == "boom" for r in results), results
    # The failed entry is forgotten: nothing retained, retry reloads.
    assert len(registry._skill_entries) == 0

    lease = await registry.acquire_skill_encoder("flaky", loader=flaky_loader)
    assert attempts["count"] == 2
    assert lease.reused is False
    await lease.release()
    assert len(registry._skill_entries) == 0

    # -- All waiters cancelling: the orphan load drains without stranding ---
    orphan_loader = _CountingLoader()
    orphan_loader.block = True
    waiters = [asyncio.ensure_future(registry.acquire_skill_encoder("orphan", loader=orphan_loader)) for _ in range(3)]
    assert await asyncio.wait_for(asyncio.to_thread(orphan_loader.started.wait, 5), 5)
    for task in waiters:
        task.cancel()
    for task in waiters:
        with pytest.raises(asyncio.CancelledError):
            await task
    orphan_loader.release.set()
    # Wait until the worker completes and drains the unreferenced entry.
    for _ in range(200):
        if not registry._skill_entries:
            break
        await asyncio.sleep(0.01)
    assert len(registry._skill_entries) == 0
    # The abandoned model was disposed, not retained.
    assert orphan_loader.models[0].free_count == 1

    # -- Capacity: raw count is independent of the wrapper cache ------------
    # Reset the singleton so max_models=1 is honored on first creation.
    EmbeddingRegistry._instance = None
    small = EmbeddingRegistry.instance(max_models=1)
    first = await small.acquire_skill_encoder("only-slot", loader=lambda name: _FakeEncoder(name))
    # A compatible existing key remains available at capacity.
    second = await small.acquire_skill_encoder("only-slot", loader=lambda name: _FakeEncoder(name))
    assert second.reused is True
    assert second.model is first.model
    # A new key signals busy capacity.
    with pytest.raises(RuntimeError, match="^skill_encoder_busy$"):
        await small.acquire_skill_encoder("other", loader=lambda name: _FakeEncoder(name))
    # The wrapper cache has its own limit and still works.
    with patch.object(small, "_build_model", return_value=_make_mock_model()):
        wrapper = await small.get_or_create("wrapper-model", "huggingface")
    assert wrapper is not None

    # -- clear() retires the active key; owners may finish ------------------
    small.clear()
    with pytest.raises(RuntimeError, match="^skill_encoder_busy$"):
        await small.acquire_skill_encoder("only-slot", loader=lambda name: _FakeEncoder(name))
    # Existing owners can still use the model after clear.
    with first.use() as model:
        assert model is first.model
    # Releases are idempotent.
    await first.release()
    await first.release()
    await second.release()
    assert len(small._skill_entries) == 0
    assert first.model.free_count == 1
    # A released lease refuses new use.
    with pytest.raises(RuntimeError):
        first.use()

    # -- Fork reset: the child starts with fresh raw state ------------------
    EmbeddingRegistry._instance = None
    parent = EmbeddingRegistry.instance(max_models=4)
    parent_lease = await parent.acquire_skill_encoder("shared", loader=lambda name: _FakeEncoder(name))
    if hasattr(os, "fork"):
        rfd, wfd = os.pipe()
        pid = os.fork()
        if pid == 0:  # child
            try:
                os.close(rfd)
                ok = len(parent._skill_entries) == 0 and parent._skill_lock.acquire(blocking=False)
                os.write(wfd, b"1" if ok else b"0")
            finally:
                os._exit(0)
        os.close(wfd)
        assert os.read(rfd, 1) == b"1"
        os.close(rfd)
        os.waitpid(pid, 0)  # noqa: ASYNC222 - child exits at once
    # The parent is unaffected by the child reset.
    assert len(parent._skill_entries) == 1
    await parent_lease.release()
    assert len(parent._skill_entries) == 0


@pytest.mark.asyncio
async def test_inference_survives_cleanup() -> None:
    """Cancel the awaiter while the worker remains blocked and retire every owner."""
    from parrot.embeddings.registry import EmbeddingRegistry

    registry = EmbeddingRegistry.instance(max_models=10)
    loader = _CountingLoader()  # fast loader: construction completes at once
    lease = await registry.acquire_skill_encoder("busy-model", loader=loader)
    assert lease.reused is False

    # Start an inference whose worker blocks inside the pinned use.
    encode_started = threading.Event()
    encode_release = threading.Event()

    def _encode() -> str:
        with lease.use() as model:
            encode_started.set()
            if not encode_release.wait(timeout=10):
                raise RuntimeError("encode barrier timed out")
            return model.name

    worker = asyncio.ensure_future(asyncio.to_thread(_encode))
    assert await asyncio.wait_for(asyncio.to_thread(encode_started.wait, 5), 5)

    # Administrative cleanup retires the entry while inference runs.
    registry.clear()
    with pytest.raises(RuntimeError, match="^skill_encoder_busy$"):
        await registry.acquire_skill_encoder("busy-model", loader=lambda name: _FakeEncoder(name))
    # The slot stays occupied and the model is not freed mid-inference.
    assert len(registry._skill_entries) == 1
    assert lease.model.free_count == 0

    # Cancel the awaiter: the worker thread keeps the pin regardless.
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker
    assert len(registry._skill_entries) == 1
    assert lease.model.free_count == 0

    # Release every owner: still pinned by the running worker.
    await lease.release()
    await lease.release()  # idempotent
    assert len(registry._skill_entries) == 1
    assert lease.model.free_count == 0

    # The final use exit disposes the model and frees the slot.
    encode_release.set()
    for _ in range(200):
        if not registry._skill_entries:
            break
        await asyncio.sleep(0.01)
    assert len(registry._skill_entries) == 0
    assert lease.model.free_count == 1

    # The key is available again after draining.
    fresh = await registry.acquire_skill_encoder("busy-model", loader=lambda name: _FakeEncoder(name))
    assert fresh.reused is False
    await fresh.release()
    assert len(registry._skill_entries) == 0


# ---------------------------------------------------------------------------
# Module 1: SkillEncoderPin, fork hook, dispose outside the lock, output_dim
# (FEAT-1053 / TASK-6653)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pin_claim_release_state_machine() -> None:
    """claim/release_if_unclaimed/release move the pin through its states and unpin exactly once."""
    from parrot.embeddings.registry import EmbeddingRegistry

    registry = EmbeddingRegistry.instance(max_models=10)
    lease = await registry.acquire_skill_encoder("pin-model", loader=lambda name: _FakeEncoder(name))
    entry = lease._entry

    # claim() then release_if_unclaimed() -> False; release() unpins once.
    pin = lease.use()
    baseline = entry.pins
    assert pin.claim() is True
    assert pin.claim() is False
    assert pin.release_if_unclaimed() is False
    pin.release()
    assert entry.pins == baseline - 1
    pin.release()  # idempotent: no second unpin
    assert entry.pins == baseline - 1

    # release_if_unclaimed() then claim() -> False.
    pin2 = lease.use()
    baseline2 = entry.pins
    assert pin2.release_if_unclaimed() is True
    assert entry.pins == baseline2 - 1
    assert pin2.claim() is False
    pin2.release()  # already released: no second unpin
    assert entry.pins == baseline2 - 1

    # release() twice unpins once (entry.pins back to the baseline).
    pin3 = lease.use()
    baseline3 = entry.pins
    pin3.release()
    pin3.release()
    assert entry.pins == baseline3 - 1

    await lease.release()
    assert len(registry._skill_entries) == 0


@pytest.mark.asyncio
async def test_pin_context_manager_compat() -> None:
    """with lease.use() as model: yields the model and unpins on exit; use() after release() raises."""
    from parrot.embeddings.registry import EmbeddingRegistry

    registry = EmbeddingRegistry.instance(max_models=10)
    lease = await registry.acquire_skill_encoder("ctx-model", loader=lambda name: _FakeEncoder(name))
    entry = lease._entry

    baseline = entry.pins
    with lease.use() as model:
        assert model is lease.model
        assert entry.pins == baseline + 1
    assert entry.pins == baseline

    await lease.release()
    with pytest.raises(RuntimeError, match="SkillEncoderLease.use\\(\\) called after release\\(\\)"):
        lease.use()


def test_fork_hook_registered_once_and_weak(monkeypatch: pytest.MonkeyPatch) -> None:
    """Building registries registers no fork callback; the module hook resets live registries; dropped ones die."""
    import gc
    import os
    import weakref

    from parrot.embeddings import registry as registry_module
    from parrot.embeddings.registry import EmbeddingRegistry

    recorded = []
    monkeypatch.setattr(os, "register_at_fork", lambda **kwargs: recorded.append(kwargs))

    registries = [EmbeddingRegistry(max_models=4) for _ in range(3)]
    assert recorded == [], "constructing a registry must not register a fork callback"

    # A dropped registry is collected: the WeakSet holds no strong reference.
    dropped = registries.pop()
    dropped_ref = weakref.ref(dropped)
    del dropped
    gc.collect()
    assert dropped_ref() is None

    # The module hook gives every live registry a fresh lock and empty entries.
    live = registries[0]
    old_lock = live._skill_lock
    live._skill_entries["stale"] = object()
    registry_module._reset_skill_state_in_children()
    assert live._skill_lock is not old_lock
    assert live._skill_entries == {}


@pytest.mark.asyncio
async def test_dispose_runs_outside_skill_lock() -> None:
    """free() never runs while _skill_lock is held — on the last release and on clear()."""
    from parrot.embeddings.registry import EmbeddingRegistry

    registry = EmbeddingRegistry.instance(max_models=10)
    lock_free_during_free: list = []

    class _LockProbingEncoder(_FakeEncoder):
        def free(self) -> None:
            acquired = registry._skill_lock.acquire(blocking=False)
            lock_free_during_free.append(acquired)
            if acquired:
                registry._skill_lock.release()
            super().free()

    # Last owner release disposes the model outside the lock.
    lease = await registry.acquire_skill_encoder("probe-model", loader=lambda name: _LockProbingEncoder(name))
    await lease.release()
    assert lock_free_during_free == [True]
    assert len(registry._skill_entries) == 0

    # clear() with no remaining owners also disposes outside the lock.
    lease2 = await registry.acquire_skill_encoder("probe-model-2", loader=lambda name: _LockProbingEncoder(name))
    await lease2.release()
    assert lock_free_during_free == [True, True]

    # clear() with a live owner retires; the final release disposes outside the lock.
    lease3 = await registry.acquire_skill_encoder("probe-model-3", loader=lambda name: _LockProbingEncoder(name))
    registry.clear()
    assert len(lock_free_during_free) == 2  # pinned by the live owner: not freed yet
    await lease3.release()
    assert lock_free_during_free == [True, True, True]


@pytest.mark.asyncio
async def test_cache_key_separates_provider_dimensions() -> None:
    """Different output_dimensionality/dimensions values get different instances; key index 5 holds the value."""
    from parrot.embeddings.registry import EmbeddingRegistry

    registry = EmbeddingRegistry.instance(max_models=10)

    def _build(model_name, model_type, **kwargs):
        return _make_mock_model(model_name)

    with patch.object(registry, "_build_model", side_effect=_build) as builder:
        a = await registry.get_or_create("dim-model", "google", output_dimensionality=768)
        b = await registry.get_or_create("dim-model", "google", output_dimensionality=1536)
        assert a is not b
        assert builder.call_count == 2
        # The same value is a cache hit.
        a2 = await registry.get_or_create("dim-model", "google", output_dimensionality=768)
        assert a2 is a
        assert builder.call_count == 2
        # The OpenAI-style kwarg separates instances likewise.
        c = await registry.get_or_create("dim-model", "openai", dimensions=768)
        d = await registry.get_or_create("dim-model", "openai", dimensions=1536)
        assert c is not d
        assert builder.call_count == 4
        c2 = await registry.get_or_create("dim-model", "openai", dimensions=768)
        assert c2 is c
        assert builder.call_count == 4

    keys = registry.loaded_models()
    assert ("dim-model", "google", None, None, None, 768) in keys
    assert ("dim-model", "google", None, None, None, 1536) in keys
    assert ("dim-model", "openai", None, None, None, 768) in keys
    assert ("dim-model", "openai", None, None, None, 1536) in keys
    for key in keys:
        assert key[5] in (768, 1536)
