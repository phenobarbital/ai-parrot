"""FEAT-889 M3 — runner eligibility, privacy and redaction."""

import json
from pathlib import Path
from typing import Any

import pytest

from parrot.memory.dream import BrainStore, DreamConfig, DreamCycleRunner, DreamState
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.models import (
    EpisodeCategory,
    EpisodeOutcome,
    EpisodicMemory,
    MemoryNamespace,
)
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.security.redaction import REDACTION_MARKER


def _episode(**overrides: Any) -> EpisodicMemory:
    """Build a scoped, eligible tool-execution episode."""
    defaults: dict[str, Any] = {
        "tenant_id": "acme",
        "agent_id": "test-agent",
        "situation": "completed a routine operation",
        "action_taken": "used the documented procedure",
        "outcome": EpisodeOutcome.SUCCESS,
        "category": EpisodeCategory.TOOL_EXECUTION,
        "importance": 8,
    }
    defaults.update(overrides)
    return EpisodicMemory(**defaults)


class _FakeAIMessage:
    """Minimal response shape accepted by the dream runner."""

    def __init__(self, text: str) -> None:
        self.response = text
        self.to_text = text


class StubLLMClient:
    """Return a fixed JSON distillation response."""

    def __init__(self, response: dict[str, Any]) -> None:
        self._response = json.dumps(response)

    async def ask(self, **kwargs: Any) -> _FakeAIMessage:
        """Return the configured response without making an LLM request."""
        return _FakeAIMessage(self._response)


@pytest.fixture
def backend() -> FAISSBackend:
    """Return an in-memory episodic backend."""
    return FAISSBackend(dimension=4)


@pytest.fixture
def episodic_store(backend: FAISSBackend) -> EpisodicMemoryStore:
    """Return a store backed by the local FAISS fixture."""
    return EpisodicMemoryStore(backend=backend)


@pytest.fixture
def brain(tmp_path: Path) -> BrainStore:
    """Return a temporary brain store."""
    return BrainStore(tmp_path / "brain", wiki_name="brain-test-agent")


@pytest.fixture
def namespace() -> MemoryNamespace:
    """Return the runner's tenant and agent scope."""
    return MemoryNamespace(tenant_id="acme", agent_id="test-agent")


async def test_collect_uses_scope_namespace(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """The backend filter carries the scope's tenant and excludes other tenants."""
    acme_episode = _episode()
    globex_episode = _episode(tenant_id="globex")
    await backend.store(acme_episode)
    await backend.store(globex_episode)
    original_get_recent = backend.get_recent
    filters: list[dict[str, Any]] = []

    async def get_recent_spy(**kwargs: Any) -> list[EpisodicMemory]:
        filters.append(kwargs["namespace_filter"])
        return await original_get_recent(**kwargs)

    backend.get_recent = get_recent_spy
    runner = DreamCycleRunner(episodic_store, brain, namespace)

    collected = await runner._collect(DreamState(agent_id="test-agent"))

    assert filters == [{"tenant_id": "acme", "agent_id": "test-agent"}]
    assert [episode.episode_id for episode in collected] == [acme_episode.episode_id]


async def test_privacy_flag_skips_group(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """personal_data=True writes no page, marks no episode, and increments the counter."""
    episode = _episode()
    await backend.store(episode)
    client = StubLLMClient(
        {
            "title": "User-specific detail",
            "body": "This cannot be generalized.",
            "category": "note",
            "confidence": 0.9,
            "personal_data": True,
        }
    )
    runner = DreamCycleRunner(episodic_store, brain, namespace, llm_client=client)

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    assert report.pages_written == []
    assert report.groups_rejected_privacy == 1
    assert "consolidated_into" not in episode.metadata


async def test_heuristic_never_copies_situation(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """A group without lessons produces no page when no LLM client is configured."""
    episode = _episode(importance=9, lesson_learned=None, situation="SECRET-SITUATION")
    await backend.store(episode)
    runner = DreamCycleRunner(episodic_store, brain, namespace)

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    assert report.pages_written == []
    assert report.groups_skipped == 1
    assert await brain.list_pages() == []


async def test_watermark_holds_for_rejected_groups(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """Rejected groups stay collectable on a later cycle."""
    episode = _episode()
    await backend.store(episode)
    client = StubLLMClient(
        {
            "title": "Private detail",
            "body": "Cannot safely persist.",
            "category": "note",
            "confidence": 0.9,
            "personal_data": True,
        }
    )
    runner = DreamCycleRunner(episodic_store, brain, namespace, llm_client=client)
    state = DreamState(agent_id="test-agent")

    await runner.run_cycle(state)
    collected = await runner._collect(state)

    assert state.last_run is None or state.last_run < episode.created_at
    assert [candidate.episode_id for candidate in collected] == [episode.episode_id]


async def test_distilled_text_is_redacted(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """A token in a lesson is replaced by the redaction marker in the stored page."""
    token = "0123456789abcdef0123456789abcdef01234567"
    await backend.store(_episode(lesson_learned=f"Never disclose {token}."))
    runner = DreamCycleRunner(episodic_store, brain, namespace)

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    page = await brain.get_page(report.pages_written[0])
    assert page is not None
    assert REDACTION_MARKER in page["body"]
    assert token not in page["body"]


async def test_report_stamped_with_tenant(
    episodic_store: EpisodicMemoryStore,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """The report records the runner namespace's tenant."""
    runner = DreamCycleRunner(episodic_store, brain, namespace)

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    assert report.tenant_id == "acme"


async def test_unverified_turn_and_preference_not_consolidated(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """Unverified turns and user preferences produce no page by default."""
    unverified = _episode(
        category=EpisodeCategory.QUERY_RESOLUTION,
        outcome=EpisodeOutcome.PARTIAL,
        lesson_learned="Unverified response",
    )
    preference = _episode(
        category=EpisodeCategory.USER_PREFERENCE,
        lesson_learned="A user preference",
    )
    await backend.store(unverified)
    await backend.store(preference)
    runner = DreamCycleRunner(episodic_store, brain, namespace)

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    assert report.pages_written == []
    assert "consolidated_into" not in unverified.metadata
    assert "consolidated_into" not in preference.metadata


async def test_lessonless_groups_do_not_fill_the_cycle_cap(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """An older lesson-less group does not take the only slot from a group with a lesson."""
    await backend.store(_episode(category=EpisodeCategory.ERROR_RECOVERY))
    await backend.store(_episode(lesson_learned="Retry with a smaller batch"))
    runner = DreamCycleRunner(episodic_store, brain, namespace, config=DreamConfig(max_groups_per_cycle=1))

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    assert len(report.pages_written) == 1
    assert report.groups_skipped == 1


async def test_heuristic_pages_do_not_overwrite_each_other(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """Two groups of the same category with different lessons yield two pages."""
    await backend.store(_episode(lesson_learned="Lesson gamma", related_tools=["alpha"]))
    await backend.store(_episode(lesson_learned="Lesson delta", related_tools=["beta"]))
    runner = DreamCycleRunner(episodic_store, brain, namespace)

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    assert len(set(report.pages_written)) == 2


async def test_disabled_heuristic_consolidates_nothing_without_client(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """With the heuristic disabled and no client, no lesson is copied and the episode stays collectable."""
    episode = _episode(lesson_learned="Call Jane Doe on 555-0100 before retrying")
    await backend.store(episode)
    runner = DreamCycleRunner(episodic_store, brain, namespace, config=DreamConfig(heuristic_distill=False))
    state = DreamState(agent_id="test-agent")

    report = await runner.run_cycle(state)

    assert report.aborted is False
    assert report.pages_written == []
    assert await brain.list_pages() == []
    assert state.last_run is None
    assert [candidate.episode_id for candidate in await runner._collect(state)] == [episode.episode_id]


async def test_disabled_heuristic_keeps_the_llm_path(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
) -> None:
    """Disabling the heuristic does not stop a runner that has a client from distilling."""
    await backend.store(_episode(lesson_learned="Retry with a smaller batch"))
    client = StubLLMClient(
        {
            "title": "Batch size",
            "body": "Retry with a smaller batch.",
            "category": "lesson",
            "confidence": 0.9,
            "personal_data": False,
        }
    )
    runner = DreamCycleRunner(
        episodic_store, brain, namespace, llm_client=client, config=DreamConfig(heuristic_distill=False)
    )

    report = await runner.run_cycle(DreamState(agent_id="test-agent"))

    assert len(report.pages_written) == 1


@pytest.mark.parametrize(
    "flag",
    [{}, {"personal_data": None}, {"personal_data": "false"}, {"personal_data": 0}],
    ids=["missing", "null", "string", "integer"],
)
async def test_unusable_privacy_flag_never_publishes(
    episodic_store: EpisodicMemoryStore,
    backend: FAISSBackend,
    brain: BrainStore,
    namespace: MemoryNamespace,
    caplog: pytest.LogCaptureFixture,
    flag: dict[str, Any],
) -> None:
    """Without an explicit boolean no page is written, the group stays pending, and the reply is not logged."""
    episode = _episode()
    await backend.store(episode)
    client = StubLLMClient(
        {"title": "Contact Zelda", "body": "Zelda's number is 555-0100.", "category": "note", "confidence": 0.9, **flag}
    )
    runner = DreamCycleRunner(episodic_store, brain, namespace, llm_client=client)
    state = DreamState(agent_id="test-agent")

    report = await runner.run_cycle(state)

    assert report.pages_written == []
    assert report.groups_skipped == 1
    assert report.aborted is False
    assert await brain.list_pages() == []
    assert "consolidated_into" not in episode.metadata
    assert [candidate.episode_id for candidate in await runner._collect(state)] == [episode.episode_id]
    assert "Distill failed" in caplog.text
    assert "Zelda" not in caplog.text
