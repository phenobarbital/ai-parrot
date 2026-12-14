"""FEAT-944: persisted attempt ordering prevents dream retry starvation."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from parrot.memory.dream import BrainStore, DistilledKnowledge, DreamConfig, DreamCycleRunner, DreamState
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore


@pytest.fixture
async def backend(tmp_path: Path) -> AsyncIterator[SQLiteEpisodeBackend]:
    """Use durable attempts in a real SQLite backend."""
    backend = SQLiteEpisodeBackend(tmp_path / "episodes.sqlite3")
    await backend.configure()
    try:
        yield backend
    finally:
        await backend.close()


def _episode(label: str, offset: int = 0, **overrides: Any) -> EpisodicMemory:
    """Build deterministic, separately clustered episodes."""
    values: dict[str, Any] = dict(
        tenant_id="acme",
        agent_id="agent-a",
        situation=label,
        action_taken="Verified procedure",
        outcome=EpisodeOutcome.SUCCESS,
        category=EpisodeCategory.TOOL_EXECUTION,
        importance=8,
        lesson_learned=f"Lesson {label}",
        related_tools=[label],
        created_at=datetime.now(UTC) - timedelta(minutes=10) + timedelta(seconds=offset),
    )
    values.update(overrides)
    return EpisodicMemory(**values)


def _runner(backend: SQLiteEpisodeBackend, tmp_path: Path) -> DreamCycleRunner:
    """Create a fresh runner using the persisted episode state."""
    return DreamCycleRunner(
        EpisodicMemoryStore(backend=backend),
        BrainStore(tmp_path / "brain", wiki_name="test-brain"),
        MemoryNamespace(tenant_id="acme", agent_id="agent-a"),
        config=DreamConfig(max_groups_per_cycle=1),
    )


@pytest.mark.parametrize("failure", ["privacy", "distill", "archive"])
async def test_fresh_group_progresses_after_failed_attempt_and_restart(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """Cap one cannot be monopolized by the oldest rejected or failing group after a restart."""
    old, fresh = _episode("old"), _episode("fresh", 1)
    await backend.store(old)
    await backend.store(fresh)
    attempted: list[str] = []

    async def distill(group: list[EpisodicMemory]) -> DistilledKnowledge:
        label = group[0].situation
        attempted.append(label)
        if label == "old" and failure == "distill":
            raise ValueError("Bad distillation")
        return DistilledKnowledge(
            title=label,
            body=f"Lesson {label}",
            category="lesson",
            confidence=0.9,
            personal_data=label == "old" and failure == "privacy",
        )

    async def fail_archive(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("Archive unavailable")

    state = DreamState(agent_id="agent-a")
    runner = _runner(backend, tmp_path)
    monkeypatch.setattr(runner, "_distill", distill)
    with monkeypatch.context() as patched:
        if failure == "archive":
            patched.setattr(runner._brain, "remember", fail_archive)
        await runner.run_cycle(state)
    assert attempted == ["old"]
    await backend.close()
    await backend.configure()
    runner = _runner(backend, tmp_path)
    monkeypatch.setattr(runner, "_distill", distill)

    report = await runner.run_cycle(state)

    assert attempted == ["old", "fresh"]
    assert len(report.pages_written) == 1
    assert state.last_run < old.created_at
    assert [ep.episode_id for ep in await runner._collect(state)] == [old.episode_id]
    # With fresh work exhausted, the older group remains retryable.
    await runner.run_cycle(state)
    assert attempted == ["old", "fresh", "old"]


async def test_failed_groups_rotate_and_every_unprocessed_episode_stays_collectable(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retries rotate by persisted attempt age even when no group ever succeeds."""
    episodes = [_episode(label, index) for index, label in enumerate(("alpha", "beta", "gamma"))]
    for episode in episodes:
        await backend.store(episode)
    attempted: list[str] = []

    async def fail(group: list[EpisodicMemory]) -> DistilledKnowledge:
        attempted.append(group[0].situation)
        raise RuntimeError("Temporary LLM outage")

    state = DreamState(agent_id="agent-a")
    for _ in range(4):
        runner = _runner(backend, tmp_path)
        monkeypatch.setattr(runner, "_distill", fail)
        report = await runner.run_cycle(state)
        assert report.groups_skipped == 1
        assert state.last_run is None
        assert len(await runner._collect(state)) == 3
    assert attempted == ["alpha", "beta", "gamma", "alpha"]


@pytest.mark.parametrize("failure", ["raise", "short"])
async def test_attempt_persistence_failure_prevents_distillation(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """An unrecorded attempt cannot call the LLM or publish a page."""
    await backend.store(_episode("old"))
    runner = _runner(backend, tmp_path)
    calls: list[str] = []

    async def distill(group: list[EpisodicMemory]) -> DistilledKnowledge:
        calls.append(group[0].episode_id)
        return DistilledKnowledge(title="Never", body="Never", category="lesson", confidence=0.9, personal_data=False)

    async def fail(episode_ids: list[str], patch: dict[str, Any]) -> int:
        if failure == "raise":
            raise RuntimeError("Metadata unavailable")
        return 0

    monkeypatch.setattr(runner, "_distill", distill)
    monkeypatch.setattr(backend, "update_metadata", fail)
    state = DreamState(agent_id="agent-a")
    report = await runner.run_cycle(state)
    assert report.aborted
    assert calls == []
    assert await runner._brain.list_pages() == []
    assert state.last_run is None


@pytest.mark.parametrize("metadata", [{}, {"dream_attempted_at": "invalid"}, {"dream_attempted_at": "2026-01-01"}])
async def test_fresh_member_makes_mixed_group_fresh(
    backend: SQLiteEpisodeBackend,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    metadata: dict[str, Any],
) -> None:
    """A new member of an attempted cluster receives a slot, including malformed legacy timestamps."""
    attempted_at = datetime.now(UTC).isoformat()
    prior = _episode("prior", metadata={"dream_attempted_at": attempted_at})
    member = _episode("member", 1, related_tools=["prior"], metadata=metadata)
    retry = _episode("retry", -1, metadata={"dream_attempted_at": attempted_at})
    for episode in (prior, member, retry):
        await backend.store(episode)
    calls: list[list[str]] = []

    async def distill(group: list[EpisodicMemory]) -> DistilledKnowledge:
        calls.append([ep.situation for ep in group])
        return DistilledKnowledge(
            title="Mixed", body="Mixed lesson", category="lesson", confidence=0.9, personal_data=False
        )

    runner = _runner(backend, tmp_path)
    monkeypatch.setattr(runner, "_distill", distill)
    report = await runner.run_cycle(DreamState(agent_id="agent-a"))
    assert len(report.pages_written) == 1
    assert calls == [["prior", "member"]]
    stored = await backend.get_by_ids([prior.episode_id, member.episode_id], {"tenant_id": "acme"})
    assert len({ep.metadata["dream_attempted_at"] for ep in stored}) == 1
