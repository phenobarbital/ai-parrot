"""FEAT-889 M5 — BrainService facade and two-tenant integration coverage."""

import logging
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from parrot.memory.agent_memory import AgentMemoryMixin
from parrot.memory.dream import BrainService, DreamConfig
from parrot.memory.dream.lease import SchedulerLease
from parrot.memory.dream.scope import LOCK_FILENAME, TENANTS_DIRNAME
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.models import EpisodeOutcome, EpisodicMemory
from parrot.memory.episodic.store import EpisodicMemoryStore


@pytest.fixture
def brain_root(tmp_path: Path) -> Path:
    """Return an empty per-agent brain root."""
    return tmp_path / "brains" / "agent-a"


@pytest.fixture
def fake_episodic_store() -> EpisodicMemoryStore:
    """Return an in-memory episodic store supporting collection and metadata updates."""
    return EpisodicMemoryStore(backend=FAISSBackend(dimension=4))


@pytest.fixture
async def service(
    brain_root: Path,
    fake_episodic_store: EpisodicMemoryStore,
) -> AsyncIterator[BrainService]:
    """Return a service with deterministic scheduler startup."""
    brain_service = BrainService(
        "agent-a",
        fake_episodic_store,
        brain_root=brain_root,
        config=DreamConfig(startup_jitter_seconds=0),
    )
    try:
        yield brain_service
    finally:
        await brain_service.scheduler.stop()


def _episode(tenant_id: str, lesson: str, **overrides: Any) -> EpisodicMemory:
    """Build a verified successful tool episode suitable for offline distillation."""
    values: dict[str, Any] = {
        "tenant_id": tenant_id,
        "agent_id": "agent-a",
        "situation": f"Operational situation for {tenant_id}",
        "action_taken": "Applied the verified tool procedure",
        "outcome": EpisodeOutcome.SUCCESS,
        "importance": 8,
        "lesson_learned": lesson,
    }
    values.update(overrides)
    return EpisodicMemory(**values)


async def _store_episode(store: EpisodicMemoryStore, episode: EpisodicMemory) -> None:
    """Store one episode in the fixture's verified FAISS backend."""
    await store._backend.store(episode)


async def test_service_search_scoped(service: BrainService, brain_root: Path) -> None:
    """Return only the tenant's pages and degrade invalid tenants without creating paths."""
    await service.registry.get("acme").remember("acme tungsten procedure", title="Acme procedure")
    await service.registry.get("globex").remember("globex cobalt procedure", title="Globex procedure")

    assert "acme tungsten procedure" in await service.search("tungsten", "acme")
    assert await service.search("tungsten", "globex") == ""
    tenants_before = sorted(path.name for path in (brain_root / TENANTS_DIRNAME).iterdir())

    assert await service.search("anything", "../escape") == ""
    assert sorted(path.name for path in (brain_root / TENANTS_DIRNAME).iterdir()) == tenants_before
    assert not (brain_root.parent / "escape").exists()


async def test_service_start_stop_idempotent(service: BrainService, brain_root: Path) -> None:
    """Repeated lifecycle calls keep one loop and release the lease exactly once."""
    await service.start()
    scheduler_task = service.scheduler._task
    assert scheduler_task is not None
    assert service.scheduler.lease_held

    await service.start()
    assert service.scheduler._task is scheduler_task

    await service.stop()
    await service.stop()
    assert not service.scheduler.lease_held

    replacement = SchedulerLease(brain_root / LOCK_FILENAME)
    assert replacement.try_acquire()
    replacement.release()


async def test_forget_derived_deletes_pages(
    service: BrainService,
    fake_episodic_store: EpisodicMemoryStore,
) -> None:
    """Delete pages named by source episodes and reject invalid write scopes."""
    lesson = "Use the acme tungsten rollback procedure"
    await _store_episode(fake_episodic_store, _episode("acme", lesson))

    reports = await service.run_now("acme")
    assert len(reports) == 1
    assert reports[0].tenant_id == "acme"
    assert len(reports[0].pages_written) == 1
    page_id = reports[0].pages_written[0]

    episodes = await fake_episodic_store._backend.get_recent(
        {"tenant_id": "acme", "agent_id": "agent-a"},
        limit=10,
    )
    assert episodes[0].metadata["consolidated_into"] == page_id
    assert lesson in await service.search("tungsten rollback", "acme")

    assert await service.forget_derived("acme", [episodes[0], episodes[0]]) == [page_id]
    assert await service.search("tungsten rollback", "acme") == ""
    with pytest.raises(ValueError):
        await service.forget_derived("../escape", [episodes[0]])
    with pytest.raises(ValueError):
        await service.run_now("../escape")


async def test_two_tenants_one_agent_end_to_end(
    service: BrainService,
    fake_episodic_store: EpisodicMemoryStore,
    brain_root: Path,
) -> None:
    """Consolidate and search two tenant scopes without cross-tenant results."""
    acme_lesson = "Tungsten quasar handling belongs to acme"
    globex_lesson = "Cobalt zephyr handling belongs to globex"
    await _store_episode(fake_episodic_store, _episode("acme", acme_lesson))
    await _store_episode(fake_episodic_store, _episode("globex", globex_lesson))

    acme_reports = await service.run_now("acme")
    globex_reports = await service.run_now("globex")

    assert [report.tenant_id for report in acme_reports] == ["acme"]
    assert [report.tenant_id for report in globex_reports] == ["globex"]
    assert acme_lesson in await service.search("tungsten quasar", "acme")
    assert globex_lesson in await service.search("cobalt zephyr", "globex")
    assert await service.search("tungsten quasar", "globex") == ""
    assert await service.search("cobalt zephyr", "acme") == ""

    wiki_paths = sorted(brain_root.rglob("wiki.db"))
    assert len(wiki_paths) == 2
    assert all(path.relative_to(brain_root).parts[0] == TENANTS_DIRNAME for path in wiki_paths)


async def test_legacy_brain_warning_once(
    brain_root: Path,
    fake_episodic_store: EpisodicMemoryStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Leave a root-level wiki database untouched and name it in one warning."""
    legacy_path = brain_root / "wiki.db"
    legacy_path.parent.mkdir(parents=True)
    legacy_path.write_bytes(b"legacy-brain")
    legacy_mtime = legacy_path.stat().st_mtime_ns
    service = BrainService(
        "agent-a",
        fake_episodic_store,
        brain_root=brain_root,
        config=DreamConfig(startup_jitter_seconds=0),
    )

    try:
        with caplog.at_level(logging.WARNING):
            await service.start()
            await service.start()
    finally:
        await service.stop()

    warnings = [
        record.getMessage() for record in caplog.records if "legacy FEAT-390 brain ignored" in record.getMessage()
    ]
    assert warnings == [f"legacy FEAT-390 brain ignored; move it under tenants/<tenant>/ by hand: {legacy_path}"]
    assert legacy_path.read_bytes() == b"legacy-brain"
    assert legacy_path.stat().st_mtime_ns == legacy_mtime


def test_import_parrot_memory_stays_light() -> None:
    """Importing parrot.memory does not import the wiki plane."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, parrot.memory; assert 'parrot.knowledge.wiki' not in sys.modules",
        ],
        check=True,
        env=os.environ.copy(),
    )


def test_default_root_for_display_name(
    fake_episodic_store: EpisodicMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Map an agent display name to a safe directory under the default root."""
    monkeypatch.setenv("HOME", str(tmp_path))

    service = BrainService("Sales Bot", fake_episodic_store)

    assert service.brain_root == (tmp_path / ".parrot" / "brains" / "Sales-Bot").resolve()


class _MemoryHost:
    """Provide the cooperative lifecycle required by AgentMemoryMixin."""

    async def configure(self, app: Any = None) -> None:
        """Allow memory configuration without external host resources."""
        self.configure_skipped = False

    async def cleanup(self) -> None:
        """Observe cooperative host cleanup."""
        self.host_cleaned = True


class _MockBrainAgent(AgentMemoryMixin, _MemoryHost):
    """Minimal agent that asks the mixin to construct the real brain service."""

    name = "mixin-agent"
    tenant_id = "test-tenant"
    enable_episodic_memory = True

    def __init__(self, storage_path: Path) -> None:
        self.logger = MagicMock()
        self.enable_brain = True
        self.agent_memory_config = {"storage_path": str(storage_path)}


async def test_mixin_constructs_real_service(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Build and start a real service through the FEAT-892 mixin contract."""
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")

    await agent.configure()
    brain_service = agent.brain_service
    try:
        assert isinstance(brain_service, BrainService)
        assert brain_service.scheduler.lease_held
    finally:
        await agent.cleanup()

    assert not brain_service.scheduler.lease_held
    assert agent.host_cleaned is True


class TestBrainDocs:
    """FEAT-889 M7 — documentation pages exist and cover the operational model."""

    _ROOT = Path(__file__).resolve().parents[5]

    def test_agent_brain_page(self) -> None:
        """wiki/memory/agent-brain.md has frontmatter and names the key concepts."""
        page = self._ROOT / "wiki" / "memory" / "agent-brain.md"
        text = page.read_text()

        # Frontmatter check
        assert text.startswith("---")
        assert "title:" in text

        # Key concepts
        assert "tenants/" in text
        assert "dream.lock" in text
        assert "brain_admin_" in text
        assert "superuser" in text
        assert "forget_derived" in text
        assert "excluded_categories" in text

    def test_dream_cycle_page_points_to_scoped_model(self) -> None:
        """dream-cycle.md links agent-brain.md and no longer recommends LongTermMemoryMixin."""
        page = self._ROOT / "wiki" / "memory" / "dream-cycle.md"
        text = page.read_text()

        # Points to scoped model
        assert "./agent-brain.md" in text or "agent-brain.md" in text

        # No longer recommends the removed mixin (should mention it's removed, not show usage)
        # The page should not have code examples using LongTermMemoryMixin
        assert "class MyAgent(LongTermMemoryMixin" not in text
