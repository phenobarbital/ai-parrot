"""Semantic recall and offline migration preserve visibility, content and ownership."""

from __future__ import annotations

import asyncio
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.memory.agent_memory.factory import create_memory_manager
from parrot.memory.agent_memory.models import AgentMemoryConfig, MemoryRequestScope
from parrot.memory.episodic.backfill import backfill_embeddings
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.embedding import EpisodeEmbeddingProvider
from parrot.memory.episodic.local_embedding import EpisodicEmbeddingConfig, SharedEpisodeEmbeddingProvider
from parrot.memory.episodic.models import EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.memory.unified.manager import UnifiedMemoryManager


class FixedProvider(EpisodeEmbeddingProvider):
    """Model-free vector space that records inference calls and can simulate failure."""

    identity = "test-space-v1"

    def __init__(self) -> None:
        """Initialize an isolated two-dimensional provider."""
        super().__init__(dimension=2)
        self.queries: list[str] = []
        self.fail = False

    async def embed(self, text: str) -> list[float]:
        """Return the semantic vector or fail as a model worker would."""
        self.queries.append(text)
        await asyncio.sleep(0)
        if self.fail:
            raise RuntimeError("inference unavailable")
        return [1.0, 0.0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Record each requested historical embedding."""
        return [await self.embed(text) for text in texts]


def episode(episode_id: str, **kwargs: Any) -> EpisodicMemory:
    """Build a previous-session memory with no lexical overlap with the query."""
    values = {
        "episode_id": episode_id,
        "tenant_id": "tenant",
        "agent_id": "agent",
        "user_id": "alice",
        "session_id": "old",
        "situation": "Credenciales rechazadas",
        "action_taken": "Renovar contraseña",
        "outcome": EpisodeOutcome.PARTIAL,
        "embedding": [1.0, 0.0],
        "metadata": {"embedding_identity": FixedProvider.identity},
    }
    return EpisodicMemory(**(values | kwargs))


def scope(**kwargs: Any) -> MemoryRequestScope:
    """Build a trusted scope for a later conversation."""
    return MemoryRequestScope(
        **(
            {
                "tenant_id": "tenant",
                "agent_id": "agent",
                "user_id": "alice",
                "session_id": "current",
                "turn_id": "turn",
                "identity_provenance": "runtime_derived",
            }
            | kwargs
        )
    )


@pytest.mark.asyncio
async def test_semantic_cross_session_recall_reuses_query_and_isolates_scopes(tmp_path: Path) -> None:
    """Semantic-only matches reach the prompt; private and current-session memories do not."""
    async with SQLiteEpisodeBackend(tmp_path / "memory.db", vector_ceiling=1) as backend:
        for item in [
            episode("eligible"),
            episode("bob", user_id="bob"),
            episode("other-tenant", tenant_id="other"),
            episode("other-agent", agent_id="other"),
            episode("current", session_id="current"),
            episode(
                "retracted", metadata={"embedding_identity": FixedProvider.identity, "coder_feedback_retracted": True}
            ),
            episode("failure", is_failure=True),
        ]:
            await backend.store(item)
        provider = FixedProvider()
        store = EpisodicMemoryStore(backend, embedding_provider=provider)
        manager = UnifiedMemoryManager(
            namespace=MemoryNamespace(tenant_id="tenant", agent_id="agent"), episodic_store=store
        )
        query = "login authentication"
        context = await manager.prepare_context(query, scope=scope())
        assert "episodic:eligible:v1" in context.delivered_refs
        for excluded in ("bob", "other-tenant", "other-agent", "current", "retracted"):
            assert f"episodic:{excluded}:v1" not in context.delivered_refs
        assert provider.queries == [query]
        await manager.prepare_context(query, scope=scope(turn_id="next"))
        assert provider.queries == [query, query]


@pytest.mark.asyncio
async def test_lexical_memories_survive_missing_vectors_and_inference_failure(tmp_path: Path) -> None:
    """Enabling the model never hides matching pre-migration episodes."""
    async with SQLiteEpisodeBackend(tmp_path / "memory.db") as backend:
        await backend.store(episode("old", embedding=None, metadata={}, situation="login authentication"))
        provider = FixedProvider()
        store = EpisodicMemoryStore(backend, embedding_provider=provider)
        namespace = MemoryNamespace(tenant_id="tenant", agent_id="agent", user_id="alice")
        for failed in (False, True):
            provider.fail = failed
            async with store.recall_context():
                result = await store.recall_interactions("login authentication", namespace)
                assert [item.episode_id for item in result] == ["old"]


@pytest.mark.asyncio
async def test_different_embedding_space_is_not_compared(tmp_path: Path) -> None:
    """Same-dimensional vectors from an unrelated model do not produce semantic matches."""
    async with SQLiteEpisodeBackend(tmp_path / "memory.db") as backend:
        await backend.store(episode("wrong-model", metadata={"embedding_identity": "another-model"}))
        store = EpisodicMemoryStore(backend, embedding_provider=FixedProvider())
        namespace = MemoryNamespace(tenant_id="tenant", agent_id="agent", user_id="alice")
        assert await store.recall_interactions("login authentication", namespace) == []


@pytest.mark.asyncio
async def test_backfill_is_scoped_resumable_and_preserves_content(tmp_path: Path) -> None:
    """Backfill persists vectors once without altering conversation timestamps or content."""
    async with SQLiteEpisodeBackend(tmp_path / "memory.db") as backend:
        original = episode("old", embedding=None, metadata={"keep": "value"})
        await backend.store(original)
        await backend.store(episode("foreign", tenant_id="other", embedding=None))
        provider = FixedProvider()
        ns = {"tenant_id": "tenant", "agent_id": "agent"}
        assert await backfill_embeddings(backend, provider, ns, embedding_identity=provider.identity, batch_size=1) == {
            "updated": 1,
            "skipped": 0,
        }
        assert await backfill_embeddings(backend, provider, ns, embedding_identity=provider.identity) == {
            "updated": 0,
            "skipped": 0,
        }
        stored = (await backend.get_by_ids(["old"], ns))[0]
        assert stored.embedding == [1.0, 0.0]
        assert stored.metadata == {"keep": "value", "embedding_identity": provider.identity}
        assert stored.model_dump(exclude={"metadata"}) == original.model_dump(exclude={"metadata"})
        assert len(provider.queries) == 1
        assert (await backend.get_by_ids(["foreign"], {"tenant_id": "other"}))[0].embedding is None


@pytest.mark.asyncio
async def test_backfill_does_not_overwrite_concurrent_edits_or_resurrect_deletions(tmp_path: Path) -> None:
    """Optimistic vector writes reject changed, deleted and differently scoped episodes."""
    async with SQLiteEpisodeBackend(tmp_path / "memory.db") as backend:
        await backend.store(episode("old", embedding=None))
        ns = {"tenant_id": "tenant", "agent_id": "agent"}
        [(item, payload)] = await backend.embedding_backfill_page(ns, FixedProvider.identity)
        await backend.update_metadata(["old"], {"coder_feedback_retracted": True})
        assert not await backend.update_episode_embedding(
            item.episode_id,
            ns,
            expected_payload=payload,
            embedding=[1.0, 0.0],
            embedding_identity=FixedProvider.identity,
        )
        await backend._require_database().execute("DELETE FROM episodes WHERE episode_id = ?", ("old",))
        assert not await backend.update_episode_embedding(
            item.episode_id,
            ns,
            expected_payload=payload,
            embedding=[1.0, 0.0],
            embedding_identity=FixedProvider.identity,
        )
        assert await backend.count(ns) == 0


@pytest.mark.asyncio
async def test_query_cache_is_invocation_local_under_concurrency(tmp_path: Path) -> None:
    """Separate callers never retain each other's query tasks; scopes within a caller share one."""
    async with SQLiteEpisodeBackend(tmp_path / "memory.db") as backend:
        provider = FixedProvider()
        store = EpisodicMemoryStore(backend, embedding_provider=provider)

        async def invocation() -> None:
            async with store.recall_context():
                assert await asyncio.gather(store._embed_query("same"), store._embed_query("same")) == [[1.0, 0.0]] * 2

        await asyncio.gather(invocation(), invocation())
        assert provider.queries == ["same", "same"]


class FakeExecutor:
    """Observe shared warmup and shutdown without creating a real inference process."""

    def __init__(self, **kwargs: Any) -> None:
        """Initialize deterministic process-pool observations."""
        self.submissions = 0
        self.closed = False

    def submit(self, *args: Any) -> Future[list[list[float]]]:
        """Return a completed fake model result."""
        self.submissions += 1
        result: Future[list[list[float]]] = Future()
        result.set_result([[1.0, 0.0]])
        return result

    def shutdown(self, **kwargs: Any) -> None:
        """Observe last-owner cleanup."""
        self.closed = True


@pytest.mark.asyncio
async def test_shared_provider_preloads_once_and_closes_after_last_agent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two managers share model startup; closing one does not break the other."""
    from parrot.memory.episodic import local_embedding

    monkeypatch.setattr(local_embedding, "ProcessPoolExecutor", FakeExecutor)
    config = AgentMemoryConfig(
        enable_episodic_memory=True, storage_path=str(tmp_path / "memory.db"), episodic_embedding={"dimension": 2}
    )
    namespace = MemoryNamespace(tenant_id="tenant", agent_id="agent")
    first = await create_memory_manager(config, namespace=namespace)
    second = await create_memory_manager(config, namespace=namespace)
    provider = first.episodic._embedding
    assert second.episodic._embedding is provider
    assert provider._executor.submissions == 1
    await first.cleanup()
    assert not provider._executor.closed
    assert await provider.embed("still usable") == [1.0, 0.0]
    await second.cleanup()
    await second.cleanup()
    assert provider._executor.closed
    assert not SharedEpisodeEmbeddingProvider._providers


def test_embedding_config_preserves_default_and_validates_settings() -> None:
    """Existing agents stay lexical and model identities exclude execution-only settings."""
    assert AgentMemoryConfig().episodic_embedding is None
    assert EpisodicEmbeddingConfig().identity == EpisodicEmbeddingConfig(cpu_threads=2).identity
    assert EpisodicEmbeddingConfig().identity != EpisodicEmbeddingConfig(revision="pinned").identity
    with pytest.raises(ValueError):
        EpisodicEmbeddingConfig(cpu_threads=0)


@pytest.mark.parametrize("explicit_cache", [None, "/explicit-hf-cache"])
def test_worker_uses_application_cache_before_loading_libraries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, explicit_cache: str | None
) -> None:
    """Standalone backfill and app workers resolve the same cache, honoring an explicit HF_HOME."""
    import os

    from parrot import conf
    from parrot.memory.episodic import local_embedding

    monkeypatch.setattr(conf, "HUGGINGFACE_EMBEDDING_CACHE_DIR", tmp_path)
    monkeypatch.delenv("HF_HOME", raising=False)
    if explicit_cache is not None:
        monkeypatch.setenv("HF_HOME", explicit_cache)
    expected_cache = explicit_cache or str(tmp_path)
    model = SimpleNamespace(get_sentence_embedding_dimension=lambda: 384)

    def fake_import(name: str, **kwargs: Any) -> Any:
        """Verify cache initialization precedes both torch and sentence-transformers imports."""
        assert os.environ["HF_HOME"] == expected_cache
        if name == "torch":
            return SimpleNamespace(set_num_threads=lambda count: None)
        assert name == "sentence_transformers"
        return SimpleNamespace(SentenceTransformer=lambda *args, **kwargs: model)

    monkeypatch.setattr(local_embedding, "lazy_import", fake_import)
    local_embedding._worker_model.cache_clear()
    try:
        assert local_embedding._worker_model(EpisodicEmbeddingConfig()) is model
    finally:
        local_embedding._worker_model.cache_clear()


@pytest.mark.asyncio
async def test_failed_preload_releases_provider_without_opening_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An invalid model fails at startup and leaves no owned worker or newly created database."""
    from parrot.memory.episodic import local_embedding

    class FailedExecutor(FakeExecutor):
        """Simulate a worker which cannot initialize the selected model."""

        def submit(self, *args: Any) -> Future[list[list[float]]]:
            """Return a failed model load."""
            result: Future[list[list[float]]] = Future()
            result.set_exception(ValueError("invalid model dimension"))
            return result

    monkeypatch.setattr(local_embedding, "ProcessPoolExecutor", FailedExecutor)
    path = tmp_path / "not-created.db"
    with pytest.raises(ValueError, match="invalid model dimension"):
        await create_memory_manager(
            AgentMemoryConfig(enable_episodic_memory=True, storage_path=str(path), episodic_embedding={}),
            namespace=MemoryNamespace(agent_id="agent"),
        )
    assert not path.exists()
    assert not SharedEpisodeEmbeddingProvider._providers


@pytest.mark.asyncio
async def test_cancelled_owner_does_not_cancel_other_owners_warmup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancelling one startup waiter leaves the shared warmup usable by another agent."""
    from parrot.memory.episodic import local_embedding

    pending: Future[list[list[float]]] = Future()

    class PendingExecutor(FakeExecutor):
        """Keep the shared worker's warmup pending until the test releases it."""

        def submit(self, *args: Any) -> Future[list[list[float]]]:
            """Return the same pending concurrent future."""
            self.submissions += 1
            return pending

    monkeypatch.setattr(local_embedding, "ProcessPoolExecutor", PendingExecutor)
    config = EpisodicEmbeddingConfig()
    first = SharedEpisodeEmbeddingProvider.acquire(config)
    second = SharedEpisodeEmbeddingProvider.acquire(config)
    cancelled = asyncio.create_task(first.preload())
    survivor = asyncio.create_task(second.preload())
    await asyncio.sleep(0)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    await first.close()
    assert not pending.cancelled()
    pending.set_result([[1.0, 0.0]])
    await survivor
    assert second._executor.submissions == 1
    await second.close()
    assert second._executor.closed
