"""FEAT-707 — per-tenant DB-like store (TASK-4504)."""

import asyncio
import gc
import threading
import weakref
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from parrot.embeddings.registry import EmbeddingRegistry
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.store import _SYNC_EMBEDDING_CONCURRENCY, SkillRegistry


class FakeRegistry:
    """Async registry fake that records tenant-store interactions."""

    def __init__(self, namespace: str, persistence_path: Path | None) -> None:
        self.namespace = namespace
        self.persistence_path = persistence_path
        self._embedding_model = object()
        self._borrowed_encoder_lease = None
        self._borrowed_from = None
        self.configure = AsyncMock()
        self.search_skills = AsyncMock(return_value=[])
        self.get_relevant_skills = AsyncMock(return_value="")
        self.upload_skill = AsyncMock(return_value=(SimpleNamespace(skill_id="id"), SimpleNamespace()))
        self.extract_skill_from_conversation = AsyncMock(return_value=None)
        self.cleanup = AsyncMock()

    def borrow_encoder_from(self, parent: object) -> None:
        """Mirror SkillRegistry.borrow_encoder_from for the mixin call site."""
        self._borrowed_encoder_lease = getattr(parent, "_encoder_lease", None)
        self._borrowed_from = getattr(parent, "namespace", None) if self._borrowed_encoder_lease is not None else None


def _result(name: str, score: float, content: str | None = None) -> SimpleNamespace:
    """Build a store-shaped search result."""
    return SimpleNamespace(
        skill=SimpleNamespace(skill_id=f"{name}-id", metadata=SimpleNamespace(name=name, description=f"{name} desc")),
        content=content or f"{name} content",
        relevance_score=score,
    )


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[SkillRegistryMixin, list[FakeRegistry]]:
    """Build a tenant-enabled mixin host with registry factory fakes."""
    registries: list[FakeRegistry] = []

    def factory(namespace: str, persistence_path: Path | None = None, **_: object) -> FakeRegistry:
        registry = FakeRegistry(namespace, persistence_path)
        registries.append(registry)
        return registry

    monkeypatch.setattr("parrot.skills.mixin.create_skill_registry", factory)

    class Host(SkillRegistryMixin):
        name = "agent"
        org_id = "org"

    instance = Host(tenant_based=True)
    instance._agents_dir = tmp_path
    for tenant in ("acme", "beta"):
        (tmp_path / "agent" / "tenants" / tenant / "skills").mkdir(parents=True)
    return instance, registries


@pytest.mark.asyncio
async def test_store_namespace_and_persistence_per_tenant(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """Tenant stores use the tenant namespace and skills directory."""
    instance, registries = host
    await instance._configure_skill_registry()
    assert [registry.namespace for registry in registries] == ["org/agent", "org/agent/acme", "org/agent/beta"]
    assert registries[1].persistence_path == instance._agents_dir / "agent" / "tenants" / "acme" / "skills"


@pytest.mark.asyncio
async def test_store_shares_embedding_model(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """Every tenant configure call receives the already-loaded global model."""
    instance, registries = host
    await instance._configure_skill_registry()
    global_model = registries[0]._embedding_model
    assert registries[1].configure.await_args.kwargs["embedding_model"] is global_model
    assert registries[2].configure.await_args.kwargs["embedding_model"] is global_model


# ---------------------------------------------------------------------------
# FEAT-1035 (TASK-6518) — real SkillRegistry against deterministic fakes
# ---------------------------------------------------------------------------


class FakeEncoder:
    """Deterministic sentence-transformers double with a selectable dimension."""

    def __init__(self, model_name: str, dimension: int = 8) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self.freed = False

    def get_sentence_embedding_dimension(self) -> int:
        return self.dimension

    def encode(self, texts, convert_to_numpy: bool = True, normalize_embeddings: bool = True):
        vectors = []
        for text in texts:
            seed = sum(text.encode("utf-8")) or 1
            vector = np.array([((seed + 7 * (index + 1)) % 97) + 1 for index in range(self.dimension)], dtype=np.float32)
            vectors.append(vector)
        result = np.stack(vectors)
        if normalize_embeddings:
            norms = np.linalg.norm(result, axis=1, keepdims=True)
            result = result / norms
        return result

    def free(self) -> None:
        self.freed = True


def _fake_st_module(dimension: int = 8, counter: dict | None = None) -> SimpleNamespace:
    """Build a fake ``sentence_transformers`` module."""

    def factory(model_name: str, **kwargs) -> FakeEncoder:
        if counter is not None:
            counter["loads"] = counter.get("loads", 0) + 1
        return FakeEncoder(model_name, dimension=dimension)

    return SimpleNamespace(SentenceTransformer=factory)


def _patch_st(monkeypatch: pytest.MonkeyPatch, module: SimpleNamespace) -> None:
    monkeypatch.setattr("parrot._imports.lazy_import", lambda *a, **k: module)


def _registry_namespace(registry: EmbeddingRegistry) -> None:
    """Reset shared raw-encoder state so each test starts from empty slots."""
    with registry._skill_lock:
        registry._skill_entries = {}


@pytest.fixture
def clean_embedding_registry():
    registry = EmbeddingRegistry.instance()
    _registry_namespace(registry)
    yield registry
    _registry_namespace(registry)


@pytest.mark.asyncio
async def test_dimension_and_injection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_embedding_registry: EmbeddingRegistry,
) -> None:
    """Preserve explicit objects, direct defaults and saved data across failed setup."""
    registry = clean_embedding_registry
    _patch_st(monkeypatch, _fake_st_module(dimension=8))

    # Injected objects stay caller-owned and never enter the shared cache.
    injected = FakeEncoder("injected", dimension=8)
    store = SkillRegistry(namespace="t/injected", persistence_path=tmp_path / "injected")
    await store.configure(embedding_model=injected, share_embedding_model=True)
    assert store._embedding_model is injected
    assert store._encoder_lease is None
    assert registry._skill_entries == {}
    await store.cleanup()
    assert not injected.freed  # an injected model is never closed by the store

    # Private default path (sharing off) loads directly and infers dimension.
    private_store = SkillRegistry(namespace="t/private", persistence_path=tmp_path / "private")
    await private_store.configure()
    assert isinstance(private_store._embedding_model, FakeEncoder)
    assert private_store.dimension == 8
    assert private_store._encoder_lease is None
    await private_store.cleanup()

    # Shared path acquires a lease on the same trusted name.
    shared_store = SkillRegistry(namespace="t/shared", persistence_path=tmp_path / "shared")
    await shared_store.configure(share_embedding_model=True)
    assert shared_store._encoder_lease is not None
    assert shared_store.dimension == 8
    await shared_store.cleanup()
    assert shared_store._encoder_lease is None
    assert registry._skill_entries == {}  # drained after the last owner released

    # Missing optional dependency keeps the store usable without a model.
    def _missing(*args, **kwargs):
        raise ImportError("sentence-transformers is required but not installed")

    monkeypatch.setattr("parrot._imports.lazy_import", _missing)
    degraded = SkillRegistry(namespace="t/degraded", persistence_path=tmp_path / "degraded")
    await degraded.configure()
    assert degraded._embedding_model is None
    assert degraded._configured

    # Injected callables keep the constructor-provided dimension contract.
    callable_store = SkillRegistry(
        namespace="t/callable",
        embedding_model=lambda text: np.ones(8, dtype=np.float32),
        dimension=8,
        persistence_path=tmp_path / "callable",
    )
    await callable_store.configure()
    assert callable_store.dimension == 8
    vector = await callable_store.embed_text("hello")
    assert vector.shape == (8,)

    # A persisted dimension mismatch raises ValueError and leaves both files
    # byte-identical after the failed configure and a subsequent cleanup.
    # The records are written through the store's own atomic JSON helpers so
    # the persisted shape matches what a real save produces (including the
    # embedding vector recorded next to each skill).
    import json as _json

    from parrot.skills.store import _write_json_atomic

    mismatch_dir = tmp_path / "mismatch"
    mismatch_dir.mkdir(parents=True)
    vector = FakeEncoder("writer", dimension=8).encode(["alpha"], normalize_embeddings=True)[0]
    skill_record = {
        "skill_id": "skill-alpha",
        "namespace": "t/mismatch",
        "owner_agent_id": "tester",
        "owner_user_id": "",
        "metadata": {
            "name": "alpha",
            "description": "alpha desc",
            "category": "general",
            "tags": [],
            "triggers": [],
            "related_tools": [],
        },
        "status": "active",
        "current_version": 0,
        "version_count": 1,
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
        "access_count": 0,
        "usefulness_score": 0.0,
        "embedding": [float(value) for value in vector],
    }
    version_record = {
        "version_id": "version-alpha-0",
        "skill_id": "skill-alpha",
        "version_number": 0,
        "content_type": "full",
        "content": "alpha content",
        "content_hash": "",
        "created_by": "tester",
        "created_at": "2026-01-01T00:00:00",
        "commit_message": "Initial version",
        "parent_version_id": None,
    }
    _write_json_atomic(mismatch_dir / "skills.json", {"skill-alpha": skill_record})
    _write_json_atomic(mismatch_dir / "versions.json", {"skill-alpha": [version_record]})
    skills_bytes = (mismatch_dir / "skills.json").read_bytes()
    versions_bytes = (mismatch_dir / "versions.json").read_bytes()
    assert _json.loads(skills_bytes)["skill-alpha"]["embedding"]  # non-empty persisted vector

    incompatible = SkillRegistry(namespace="t/mismatch", persistence_path=mismatch_dir)
    with pytest.raises(ValueError, match="dimension mismatch"):
        await incompatible.configure(embedding_model=FakeEncoder("incompatible", dimension=16))
    await incompatible.cleanup()  # not configured: must not overwrite saved data
    assert (mismatch_dir / "skills.json").read_bytes() == skills_bytes
    assert (mismatch_dir / "versions.json").read_bytes() == versions_bytes

    # Retrying with a compatible encoder restores the saved corpus.
    restored = SkillRegistry(namespace="t/mismatch", persistence_path=mismatch_dir)
    await restored.configure(embedding_model=FakeEncoder("restored", dimension=8))
    assert len(restored._skills) == 1
    assert restored._faiss_index.ntotal == 1
    await restored.cleanup()


@pytest.mark.asyncio
async def test_busy_falls_back_private(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_embedding_registry: EmbeddingRegistry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A full or retiring key gives a warning and a usable private model."""
    registry = clean_embedding_registry
    counter: dict = {}
    _patch_st(monkeypatch, _fake_st_module(dimension=8, counter=counter))

    # Saturate every raw slot with unrelated models.
    leases = []
    for slot in range(registry._max_models):
        leases.append(await registry.acquire_skill_encoder(f"other-model-{slot}", loader=lambda name: FakeEncoder(name)))

    with caplog.at_level("WARNING"):
        store = SkillRegistry(namespace="t/busy", persistence_path=tmp_path / "busy")
        await store.configure(share_embedding_model=True)
    assert "Shared skill encoder busy, loading privately" in caplog.text
    assert store._encoder_lease is None
    assert isinstance(store._embedding_model, FakeEncoder)
    assert store._embedding_model.model_name == "sentence-transformers/all-mpnet-base-v2"
    assert await store.embed_text("usable") is not None
    await store.cleanup()
    for lease in leases:
        await lease.release()

    # A retiring key (administrative clear) also falls back privately.
    held = await registry.acquire_skill_encoder("sentence-transformers/all-mpnet-base-v2", loader=lambda name: FakeEncoder(name))
    registry.clear()
    caplog.clear()
    with caplog.at_level("WARNING"):
        retiring = SkillRegistry(namespace="t/retiring", persistence_path=tmp_path / "retiring")
        await retiring.configure(share_embedding_model=True)
    assert "Shared skill encoder busy, loading privately" in caplog.text
    assert retiring._encoder_lease is None
    assert isinstance(retiring._embedding_model, FakeEncoder)
    await retiring.cleanup()
    await held.release()

    # Unrelated runtime failures propagate instead of falling back.
    def _explode(name: str) -> FakeEncoder:
        raise RuntimeError("boom-unrelated")

    with pytest.raises(RuntimeError, match="boom-unrelated"):
        await registry.acquire_skill_encoder("exploding-model", loader=_explode)
    failing = SkillRegistry(
        namespace="t/failing",
        embedding_model=" ",
        persistence_path=tmp_path / "failing",
    )
    with pytest.raises(ValueError, match="non-empty model name"):
        await failing.configure(share_embedding_model=True)
    assert failing._encoder_lease is None
    assert not failing._configured


@pytest.mark.asyncio
async def test_ranking_equivalence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_embedding_registry: EmbeddingRegistry,
) -> None:
    """Compare normalized vectors, top-k IDs and scores on the same deterministic corpus."""
    counter: dict = {}
    _patch_st(monkeypatch, _fake_st_module(dimension=8, counter=counter))

    corpus = [
        ("alpha", "alpha workflow guide"),
        ("beta", "beta troubleshooting steps"),
        ("gamma", "gamma domain reference"),
    ]

    private = SkillRegistry(namespace="t/rank-private", persistence_path=tmp_path / "rank-private")
    await private.configure()
    for name, content in corpus:
        await private.upload_skill(name=name, content=content, agent_id="tester", skill_id=f"skill-{name}")

    shared_a = SkillRegistry(namespace="t/rank-shared-a", persistence_path=tmp_path / "rank-shared-a")
    shared_b = SkillRegistry(namespace="t/rank-shared-b", persistence_path=tmp_path / "rank-shared-b")
    await shared_a.configure(share_embedding_model=True)
    await shared_b.configure(share_embedding_model=True)
    assert shared_a._embedding_model is shared_b._embedding_model  # one shared encoder
    assert counter["loads"] == 2  # one private load + one cold shared load
    for name, content in corpus:
        await shared_a.upload_skill(name=name, content=content, agent_id="tester", skill_id=f"skill-{name}")

    query = "alpha workflow"
    private_vector = await private.embed_text(query)
    shared_vector = await shared_a.embed_text(query)
    np.testing.assert_allclose(private_vector, shared_vector, rtol=1e-6)
    assert abs(float(np.linalg.norm(private_vector)) - 1.0) < 1e-5

    private_results = await private.search_skills(query, max_results=3)
    shared_results = await shared_a.search_skills(query, max_results=3)
    assert [r.skill.skill_id for r in private_results] == [r.skill.skill_id for r in shared_results]
    assert {r.skill.skill_id for r in private_results} == {"skill-alpha", "skill-beta", "skill-gamma"}
    for left, right in zip(private_results, shared_results, strict=True):
        assert left.similarity_score == pytest.approx(right.similarity_score)
        assert left.relevance_score == pytest.approx(right.relevance_score)

    # The second shared store has its own private index and no cross-hits.
    assert await shared_b.search_skills(query, max_results=3) == []

    # A cancelled awaiter of a running call leaves the lease pin held until
    # the worker returns (the worker owns the release, not the awaiter).
    blocker = threading.Event()
    release_worker = threading.Event()

    class BlockingEncoder(FakeEncoder):
        def encode(self, texts, convert_to_numpy: bool = True, normalize_embeddings: bool = True):
            blocker.set()
            release_worker.wait(timeout=10)
            return super().encode(texts, convert_to_numpy=convert_to_numpy, normalize_embeddings=normalize_embeddings)

    blocking_encoder = BlockingEncoder("blocking")
    blocking_lease = await clean_embedding_registry.acquire_skill_encoder(
        "blocking-model", loader=lambda _name: blocking_encoder
    )
    blocking_store = SkillRegistry(namespace="t/blocking", persistence_path=tmp_path / "blocking")
    blocking_store._embedding_model = blocking_lease.model
    blocking_store._encoder_lease = blocking_lease
    entry = next(
        entry
        for entry in clean_embedding_registry._skill_entries.values()
        if entry.future.done() and entry.future.exception() is None and entry.future.result() is blocking_encoder
    )
    baseline_pins = entry.pins
    task = asyncio.create_task(blocking_store.embed_text("slow"))
    await asyncio.to_thread(blocker.wait, 10)
    task.cancel()
    # The cancelled awaiter left the running worker holding its pin: check
    # before awaiting the task so a fast unschedule cannot finish the worker
    # first and make the assertion race.
    assert entry.pins > baseline_pins
    with pytest.raises(asyncio.CancelledError):
        await task
    release_worker.set()
    for _ in range(200):
        if entry.pins == baseline_pins:
            break
        await asyncio.sleep(0.01)
    assert entry.pins == baseline_pins
    await blocking_store.cleanup()

    for store in (private, shared_a, shared_b):
        await store.cleanup()
    assert clean_embedding_registry._skill_entries == {}


@pytest.mark.asyncio
async def test_search_skills_merge_before_limit(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """Tenant search shadows names, is ranked globally, then limited."""
    instance, registries = host
    await instance._configure_skill_registry()
    registries[0].search_skills.return_value = [_result("shared", 0.9, "global shared"), _result("global", 0.7)]
    registries[1].search_skills.return_value = [_result("shared", 0.8, "tenant shared"), _result("tenant", 0.95)]
    results = await instance.search_skills("q", max_results=2, tenant="acme")
    assert [item["name"] for item in results] == ["tenant", "shared"]
    assert results[1]["content"] == "tenant shared"
    assert [item["namespace"] for item in results] == ["org/agent/acme", "org/agent/acme"]


@pytest.mark.asyncio
async def test_get_skill_context_tenant_then_global(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """Tenant context is preferred and falls back only when empty."""
    instance, registries = host
    instance.skill_registry_inject_context = True  # opt-in since FEAT-910
    await instance._configure_skill_registry()
    registries[1].get_relevant_skills.return_value = "tenant"
    assert await instance.get_skill_context("q", tenant="acme") == "tenant"
    registries[1].get_relevant_skills.return_value = "  "
    registries[0].get_relevant_skills.return_value = "global"
    assert await instance.get_skill_context("q", tenant="acme") == "global"


@pytest.mark.asyncio
async def test_document_skill_routes_to_tenant(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """An explicit known tenant writes to its local registry."""
    instance, registries = host
    await instance._configure_skill_registry()
    await instance.document_skill("tenant", "content", tenant="acme")
    registries[1].upload_skill.assert_awaited_once()


@pytest.mark.asyncio
async def test_document_skill_global_without_tenant(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """An unresolved tenant writes to the global registry."""
    instance, registries = host
    await instance._configure_skill_registry()
    await instance.document_skill("global", "content")
    registries[0].upload_skill.assert_awaited_once()


@pytest.mark.asyncio
async def test_extract_skills_stays_global(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """Conversation extraction always remains owned by the global store."""
    instance, registries = host
    await instance._configure_skill_registry()
    instance.skill_registry_auto_extract = True
    await instance.extract_skills_from_conversation("conversation")
    registries[0].extract_skill_from_conversation.assert_awaited_once()
    registries[1].extract_skill_from_conversation.assert_not_awaited()


@pytest.mark.asyncio
async def test_cleanup_closes_tenant_stores(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:
    """Cleanup closes all tenant registries before dropping them."""
    instance, registries = host
    await instance._configure_skill_registry()
    await instance._cleanup_skill_registry()
    assert instance._tenant_store_registries == {}
    registries[1].cleanup.assert_awaited_once()
    registries[2].cleanup.assert_awaited_once()


@pytest.mark.asyncio
async def test_flag_off_no_tenant_stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The disabled flag preserves a global-only registry."""
    factory = MagicMock(
        side_effect=lambda namespace, persistence_path=None, **_: FakeRegistry(namespace, persistence_path)
    )
    monkeypatch.setattr("parrot.skills.mixin.create_skill_registry", factory)

    class Host(SkillRegistryMixin):
        name = "agent"

    instance = Host()
    instance._agents_dir = tmp_path
    await instance._configure_skill_registry()
    assert instance._tenant_store_registries == {}
    assert factory.call_count == 1


@pytest.mark.asyncio
async def test_cancelled_awaiter_keeps_lease_pin_until_worker_exits(
    tmp_path: Path,
    clean_embedding_registry: EmbeddingRegistry,
) -> None:
    """Cancelling the awaiter mid-inference must not unpin a leased encoder."""
    started = threading.Event()
    release_worker = threading.Event()
    freed = threading.Event()

    class LeasedEncoder:
        def encode(self, texts, convert_to_numpy: bool = True, normalize_embeddings: bool = True):
            started.set()
            release_worker.wait(timeout=10)
            return np.ones(4, dtype=np.float32)

        def get_sentence_embedding_dimension(self) -> int:
            return 4

        def free(self) -> None:
            freed.set()

    lease = await clean_embedding_registry.acquire_skill_encoder("leased-model", loader=lambda _name: LeasedEncoder())
    store = SkillRegistry(namespace="t/leased", persistence_path=tmp_path / "leased", dimension=4)
    store._embedding_model = lease.model
    store._encoder_lease = lease

    task = asyncio.create_task(store.embed_text("slow"))
    await asyncio.to_thread(started.wait, 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    # Owner leaves and admin cleanup retires the key while inference still runs.
    await lease.release()
    clean_embedding_registry.clear()
    await asyncio.sleep(0.05)
    assert not freed.is_set(), "encoder freed while a worker was still running"

    release_worker.set()
    for _ in range(200):
        if freed.is_set():
            break
        await asyncio.sleep(0.01)
    assert freed.is_set()


@pytest.mark.asyncio
async def test_shared_path_missing_dependency_warns_and_continues(
    tmp_path: Path,
    clean_embedding_registry: EmbeddingRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing sentence-transformers must not crash configure() on the shared path."""

    def _missing(_name: str):
        raise ImportError("sentence-transformers missing")

    monkeypatch.setattr("parrot.skills.store._load_skill_encoder", _missing)
    store = SkillRegistry(namespace="t/missing", persistence_path=tmp_path / "missing")
    await store.configure(share_embedding_model=True)
    assert store._embedding_model is None
    assert store._encoder_lease is None
    assert clean_embedding_registry._skill_entries == {}


@pytest.mark.asyncio
async def test_cancel_before_start_releases_pin_once(
    tmp_path: Path,
    clean_embedding_registry: EmbeddingRegistry,
) -> None:
    """A call cancelled while queued never runs and its pin is released exactly once."""
    entered = 0
    entered_lock = threading.Lock()
    all_running = threading.Event()
    release_workers = threading.Event()

    class BlockingEncoder:
        def encode(self, texts, convert_to_numpy: bool = True, normalize_embeddings: bool = True):
            nonlocal entered
            with entered_lock:
                entered += 1
                if entered >= _SYNC_EMBEDDING_CONCURRENCY:
                    all_running.set()
            release_workers.wait(timeout=10)
            return np.ones(4, dtype=np.float32)

        def get_sentence_embedding_dimension(self) -> int:
            return 4

    lease = await clean_embedding_registry.acquire_skill_encoder("queued-model", loader=lambda _n: BlockingEncoder())
    store = SkillRegistry(namespace="t/queued", persistence_path=tmp_path / "queued", dimension=4)
    store._embedding_model = lease.model
    store._encoder_lease = lease
    entry = next(iter(clean_embedding_registry._skill_entries.values()))
    baseline_pins = entry.pins

    blockers = [asyncio.create_task(store.embed_text(f"blocker-{i}")) for i in range(_SYNC_EMBEDDING_CONCURRENCY)]
    await asyncio.to_thread(all_running.wait, 10)
    assert entry.pins == baseline_pins + _SYNC_EMBEDDING_CONCURRENCY

    queued = asyncio.create_task(store.embed_text("queued"))
    await asyncio.sleep(0.05)  # let the fifth call reserve its pin and queue behind the full executor
    assert entry.pins == baseline_pins + _SYNC_EMBEDDING_CONCURRENCY + 1
    queued.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queued
    # The queued call never ran and its pin was released by the awaiter.
    assert entered == _SYNC_EMBEDDING_CONCURRENCY
    assert entry.pins == baseline_pins + _SYNC_EMBEDDING_CONCURRENCY

    release_workers.set()
    await asyncio.gather(*blockers)
    assert entry.pins == baseline_pins
    await store.cleanup()
    assert clean_embedding_registry._skill_entries == {}


@pytest.mark.asyncio
async def test_no_module_reference_keeps_encoder_alive(
    tmp_path: Path,
    clean_embedding_registry: EmbeddingRegistry,
) -> None:
    """After cleanup() and del, no store-module structure keeps the encoder alive."""
    import parrot.skills.store as _store_module

    class Enc:
        def encode(self, texts, convert_to_numpy: bool = True, normalize_embeddings: bool = True):
            return np.ones(4, dtype=np.float32)

        def get_sentence_embedding_dimension(self) -> int:
            return 4

    lease = await clean_embedding_registry.acquire_skill_encoder("weak-model", loader=lambda _n: Enc())
    store = SkillRegistry(namespace="t/weak", persistence_path=tmp_path / "weak", dimension=4)
    store._embedding_model = lease.model
    store._encoder_lease = lease
    encoder_ref = weakref.ref(lease.model)
    del lease
    task = asyncio.create_task(store.embed_text("x"))
    await task
    del task  # drop the task object before polling so no frame keeps the encoder
    await store.cleanup()
    del store
    for _ in range(200):
        gc.collect()
        if encoder_ref() is None:
            break
        await asyncio.sleep(0.01)
    assert encoder_ref() is None, "encoder still alive after cleanup(); a module reference keeps it"
    assert not hasattr(_store_module, "_SYNC_EMBEDDING_GATES")
    assert clean_embedding_registry._skill_entries == {}


@pytest.mark.asyncio
async def test_borrowed_lease_after_parent_cleanup_names_both_stores(
    tmp_path: Path,
    clean_embedding_registry: EmbeddingRegistry,
) -> None:
    """Embedding through a released borrowed lease names the child and the parent store."""
    parent = SkillRegistry(namespace="t/parent", persistence_path=tmp_path / "parent", dimension=4)
    parent._encoder_lease = await clean_embedding_registry.acquire_skill_encoder(
        "parent-model", loader=lambda _n: FakeEncoder("parent-model", dimension=4)
    )
    parent._embedding_model = parent._encoder_lease.model

    child = SkillRegistry(namespace="t/parent/child", persistence_path=tmp_path / "child", dimension=4)
    child.borrow_encoder_from(parent)
    child._embedding_model = parent._embedding_model
    assert child._borrowed_from == "t/parent"

    await parent.cleanup()
    with pytest.raises(RuntimeError) as excinfo:
        await child.embed_text("x")
    message = str(excinfo.value)
    assert "t/parent/child" in message
    assert "t/parent" in message
    assert "borrowed" in message
    assert isinstance(excinfo.value.__cause__, RuntimeError)
    await child.cleanup()
