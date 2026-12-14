"""FEAT-944: publication intent survives storage failures and process restarts."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from parrot.memory.dream import BrainService, BrainStore, DistilledKnowledge, DreamCycleRunner, DreamState
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore


@pytest.fixture
async def backend(tmp_path: Path) -> AsyncIterator[SQLiteEpisodeBackend]:
    """Use a real SQLite backend with durable metadata writes."""
    backend = SQLiteEpisodeBackend(tmp_path / "episodes.sqlite3")
    await backend.configure()
    try:
        yield backend
    finally:
        await backend.close()


def _episode(**overrides: Any) -> EpisodicMemory:
    """Build an eligible episode in the test scope."""
    values: dict[str, Any] = dict(
        tenant_id="acme",
        agent_id="agent-a",
        situation="Routine operation",
        action_taken="Verified procedure",
        outcome=EpisodeOutcome.SUCCESS,
        category=EpisodeCategory.TOOL_EXECUTION,
        importance=8,
        lesson_learned="Retry with a smaller batch",
    )
    values.update(overrides)
    return EpisodicMemory(**values)


def _service(backend: SQLiteEpisodeBackend, tmp_path: Path) -> BrainService:
    """Build a service without starting its scheduler."""
    return BrainService("agent-a", EpisodicMemoryStore(backend=backend), brain_root=tmp_path / "brain")


def _runner(service: BrainService, store: EpisodicMemoryStore) -> DreamCycleRunner:
    """Build a runner with the service's scoped brain."""
    return DreamCycleRunner(store, service.registry.get("acme"), MemoryNamespace(tenant_id="acme", agent_id="agent-a"))


@pytest.mark.parametrize("failure", ["raise", "short"])
async def test_intent_failure_prevents_publication(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """An incomplete group intent must never publish even when some sources were updated."""
    episodes = [_episode(), _episode()]
    for episode in episodes:
        await backend.store(episode)
    store = EpisodicMemoryStore(backend=backend)
    service = _service(backend, tmp_path)
    update = backend.update_metadata
    writes = 0

    async def fail_second_intent(episode_ids: list[str], patch: dict[str, Any]) -> int:
        nonlocal writes
        if "consolidation_pending" in patch:
            writes += 1
            if writes == 2:
                if failure == "raise":
                    raise RuntimeError("Intent unavailable")
                return 0
        return await update(episode_ids, patch)

    monkeypatch.setattr(backend, "update_metadata", fail_second_intent)
    state = DreamState(agent_id="agent-a")
    report = await _runner(service, store).run_cycle(state)

    assert report.aborted
    assert await service.registry.get("acme").list_pages() == []
    assert state.last_run is None
    assert state.episodes_consolidated == 0


@pytest.mark.parametrize("failure", ["raise", "short", "interrupt"])
async def test_interrupted_publication_is_forgotten_after_restart(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """A durable intent removes a published page even if final marking never commits."""
    episode = _episode()
    await backend.store(episode)
    store = EpisodicMemoryStore(backend=backend)
    service = _service(backend, tmp_path)

    async def fail_final_mark(episode_ids: list[str], page_id: str) -> int:
        if failure == "interrupt":
            raise KeyboardInterrupt("Process interruption")
        if failure == "raise":
            raise RuntimeError("Final marking unavailable")
        return 0

    monkeypatch.setattr(store, "mark_consolidated", fail_final_mark)
    state = DreamState(agent_id="agent-a")
    if failure == "interrupt":
        with pytest.raises(KeyboardInterrupt, match="Process interruption"):
            await _runner(service, store).run_cycle(state)
    else:
        report = await _runner(service, store).run_cycle(state)
        assert report.aborted
    assert state.last_run is None
    assert state.episodes_consolidated == 0
    assert state.reinforcement_counts == {}
    assert len(await service.registry.get("acme").list_pages()) == 1

    await backend.close()
    await backend.configure()
    restarted_store = EpisodicMemoryStore(backend=backend)
    [reread] = await backend.get_by_ids([episode.episode_id], {"tenant_id": "acme"})
    assert "consolidated_into" not in reread.metadata
    [page_id] = reread.metadata["consolidation_pending"]
    await restarted_store.mark_forgotten([episode.episode_id])
    restarted_service = _service(backend, tmp_path)
    restarted_service.registry.get("acme")

    assert await restarted_service.drain_forgotten() == [page_id]
    assert await restarted_service.registry.get("acme").get_page(page_id) is None
    assert await backend.get_forgotten_derivations({"tenant_id": "acme"}) == []


async def test_retry_retains_all_intents_and_partial_deletion_retries(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Different retry titles remain linked, and one failed deletion keeps the source pending."""
    episode = _episode()
    await backend.store(episode)
    service = _service(backend, tmp_path)
    store = EpisodicMemoryStore(backend=backend)
    runner = _runner(service, store)
    state = DreamState(agent_id="agent-a")
    attempt = 0

    async def distill(group: list[EpisodicMemory]) -> DistilledKnowledge:
        nonlocal attempt
        attempt += 1
        return DistilledKnowledge(
            title=f"Retry title {attempt}",
            body="Bounded batch procedure",
            category="lesson",
            confidence=0.9,
            personal_data=False,
        )

    async def fail_final_mark(episode_ids: list[str], page_id: str) -> int:
        raise RuntimeError("Final marking unavailable")

    monkeypatch.setattr(runner, "_distill", distill)
    with monkeypatch.context() as patched:
        patched.setattr(store, "mark_consolidated", fail_final_mark)
        assert (await runner.run_cycle(state)).aborted
    assert not (await runner.run_cycle(state)).aborted
    [reread] = await backend.get_by_ids([episode.episode_id], {"tenant_id": "acme"})
    first, second = reread.metadata["consolidation_pending"]
    assert reread.metadata["consolidated_into"] == second
    await store.mark_forgotten([episode.episode_id])
    brain = service.registry.get("acme")
    delete = brain._store.delete_page

    async def fail_second_page(page_id: str) -> bool:
        if page_id == second:
            raise RuntimeError("Deletion unavailable")
        return await delete(page_id)

    with monkeypatch.context() as patched:
        patched.setattr(brain._store, "delete_page", fail_second_page)
        assert await service.drain_forgotten() == [first]
    [pending] = await backend.get_forgotten_derivations({"tenant_id": "acme"})
    assert pending.episode_id == episode.episode_id
    assert await brain.get_page(second) is not None
    assert set(await service.drain_forgotten()) == {first, second}
    assert await brain.get_page(second) is None
    assert await service.drain_forgotten() == []


async def test_archive_failure_intent_stays_collectable(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failure before publication retains eligibility; forgetting an absent intended page completes."""
    episode = _episode()
    await backend.store(episode)
    service = _service(backend, tmp_path)
    store = EpisodicMemoryStore(backend=backend)
    runner = _runner(service, store)

    async def fail_archive(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("Archive unavailable")

    monkeypatch.setattr(service.registry.get("acme"), "remember", fail_archive)
    state = DreamState(agent_id="agent-a")
    assert (await runner.run_cycle(state)).aborted
    assert [ep.episode_id for ep in await runner._collect(state)] == [episode.episode_id]
    await store.mark_forgotten([episode.episode_id])
    assert len(await service.drain_forgotten()) == 1
    assert await service.drain_forgotten() == []


@pytest.mark.parametrize("title", [None, "", "  Spaced title  ", "   "])
async def test_page_id_prediction_matches_publication(tmp_path: Path, title: str | None) -> None:
    """Prediction shares remember's exact default/whitespace normalization."""
    brain = BrainStore(tmp_path / "brain", wiki_name="test-brain")
    expected = brain.page_id_for("Body first line\nmore", title=title, category="note")
    result = await brain.remember("Body first line\nmore", title=title, category="note")
    assert result["page_id"] == expected


async def test_direct_forget_includes_pending_pages_and_scope_is_preserved(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
) -> None:
    """The direct helper handles intent-only episodes; SQLite drain filters tenants."""
    service = _service(backend, tmp_path)
    result = await service.registry.get("acme").remember("Batch procedure", title="Batch")
    episode = _episode(metadata={"consolidation_pending": [result["page_id"]], "forgotten": True})
    foreign = _episode(tenant_id="globex", metadata={"consolidation_pending": ["mem-foreign"], "forgotten": True})
    for item in (episode, foreign):
        await backend.store(item)
    assert [ep.episode_id for ep in await backend.get_forgotten_derivations({"tenant_id": "acme"})] == [
        episode.episode_id
    ]
    assert await service.forget_derived("acme", [episode, episode]) == [result["page_id"]]
    assert await service.registry.get("acme").get_page(result["page_id"]) is None


async def test_low_confidence_intent_uses_the_published_note_category(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Category coercion happens before predicting and persisting the publication ID."""
    episode = _episode()
    await backend.store(episode)
    store = EpisodicMemoryStore(backend=backend)
    service = _service(backend, tmp_path)
    runner = _runner(service, store)

    async def distill(group: list[EpisodicMemory]) -> DistilledKnowledge:
        return DistilledKnowledge(
            title="  Uncertain batch  ",
            body="Try a smaller batch",
            category="lesson",
            confidence=0.1,
            personal_data=False,
        )

    monkeypatch.setattr(runner, "_distill", distill)
    report = await runner.run_cycle(DreamState(agent_id="agent-a"))
    expected = BrainStore.page_id_for("Try a smaller batch", title="  Uncertain batch  ", category="note")
    assert report.pages_written == [expected]
    [reread] = await backend.get_by_ids([episode.episode_id], {"tenant_id": "acme"})
    assert reread.metadata["consolidation_pending"] == [expected]
    assert reread.metadata["consolidated_into"] == expected
    assert (await service.registry.get("acme").get_page(expected))["category"] == "note"
