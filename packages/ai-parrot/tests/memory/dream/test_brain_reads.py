"""Brain reads never return a page derived from a forgotten episode, even before the drain deletes it."""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from parrot.memory.dream import BrainService
from parrot.memory.dream.models import brain_admin_grant
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodeOutcome, EpisodicMemory
from parrot.memory.episodic.store import EpisodicMemoryStore


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[BrainService]:
    """Return a brain on the SQLite episode backend, the only one that lists forgotten episodes."""
    backend = SQLiteEpisodeBackend(tmp_path / "episodes.sqlite3")
    await backend.configure()
    try:
        yield BrainService("agent-a", EpisodicMemoryStore(backend=backend), brain_root=tmp_path / "brains")
    finally:
        await backend.close()


@pytest.fixture
def granted() -> Iterator[None]:
    """Run the test as an authorised administrator request."""
    token = brain_admin_grant.set(True)
    yield
    brain_admin_grant.reset(token)


async def _page(service: BrainService, lesson: str, *, forgotten: bool, interrupted: bool = False) -> str:
    """Write one page of tenant acme from one episode; return the page id.

    ``interrupted`` leaves only the publication intent on the episode, as a cycle that died before it
    marked the episode consolidated does.
    """
    store = service._episodic_store
    episode = EpisodicMemory(
        tenant_id="acme",
        agent_id="agent-a",
        situation="Routing incident",
        action_taken="Applied the procedure",
        outcome=EpisodeOutcome.SUCCESS,
        lesson_learned=lesson,
    )
    await store._backend.store(episode)
    page_id = (await service.registry.get("acme").remember(lesson, title=lesson))["page_id"]
    if interrupted:
        await store._backend.update_metadata([episode.episode_id], {"consolidation_pending": [page_id]})
    else:
        await store.mark_consolidated([episode.episode_id], page_id)
    if forgotten:
        await store.mark_forgotten([episode.episode_id])
    return page_id


@pytest.mark.parametrize("interrupted", [False, True])
async def test_a_forgotten_page_is_hidden_from_every_read(
    service: BrainService, granted: None, interrupted: bool
) -> None:
    """Before any drain, neither the agent nor an administrator reads the page; another page stays readable."""
    hidden = await _page(service, "Saffron routing procedure", forgotten=True, interrupted=interrupted)
    kept = await _page(service, "Cobalt routing procedure", forgotten=False)
    toolkit = service.admin_toolkit()

    for text in (await service.search("routing procedure", "acme"), await toolkit.search("routing procedure", "acme")):
        assert "Cobalt" in text
        assert "Saffron" not in text
    assert [page["concept_id"] for page in await toolkit.list_pages("acme")] == [kept]
    assert await toolkit.read_page(hidden, "acme") is None
    assert (await toolkit.read_page(kept, "acme"))["concept_id"] == kept
    assert (await toolkit.cycle_status())["pending_forgotten_pages"] == {"acme": 1}

    assert await service.drain_forgotten() == [hidden]
    assert (await toolkit.cycle_status())["pending_forgotten_pages"] == {"acme": 0}


async def test_hidden_pages_do_not_use_up_the_result_limit(service: BrainService) -> None:
    """Hidden pages that rank first never push a readable page out of the results."""
    kept = await _page(
        service, "Cobalt note that mentions routing once among many other unrelated words", forgotten=False
    )
    for number in range(6):
        await _page(service, f"Routing routing routing {number}", forgotten=True)

    assert "Cobalt" in await service.search("routing", "acme")
    store = service.registry.get("acme")
    hidden = await service.pending_forgotten_pages("acme")
    assert len(hidden) == 6
    assert [page["concept_id"] for page in await store.list_pages(limit=1, exclude=hidden)] == [kept]


async def test_reads_fail_closed_when_forgotten_episodes_cannot_be_listed(
    service: BrainService, granted: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the list of forgotten pages the agent reads nothing and an administrator read raises."""
    page_id = await _page(service, "Cobalt routing procedure", forgotten=False)
    toolkit = service.admin_toolkit()

    async def _unavailable(*_args: object) -> list[EpisodicMemory]:
        raise OSError("episode database is locked")

    monkeypatch.setattr(service._episodic_store, "get_forgotten_derivations", _unavailable)

    assert await service.search("cobalt", "acme") == ""
    with pytest.raises(OSError, match="locked"):
        await toolkit.list_pages("acme")
    with pytest.raises(OSError, match="locked"):
        await toolkit.read_page(page_id, "acme")
    status = await toolkit.cycle_status()
    assert set(status["tenants"]) == {"acme"}
    assert status["pending_forgotten_pages"] == {"acme": None}
