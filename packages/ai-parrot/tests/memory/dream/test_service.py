"""FEAT-889 M5 — BrainService facade and two-tenant integration coverage."""

import logging
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from parrot.memory.agent_memory import AgentMemoryMixin
from parrot.memory.agent_memory.attribution import (
    bind_tool_event_capture,
    capture_tool_attempt,
    flush_tool_events,
    reset_tool_event_capture,
)
from parrot.memory.agent_memory.factory import create_memory_manager
from parrot.memory.agent_memory.models import AgentMemoryConfig, MemoryEvent, MemoryRequestScope, response_episode_id
from parrot.memory.agent_memory.toolkit import AgentMemoryToolkit
from parrot.memory.agent_memory.runtime import bind_memory_scope, reset_memory_scope
from parrot.memory.dream import BrainService, DistilledKnowledge, DreamConfig
from parrot.memory.dream.eligibility import is_eligible
from parrot.memory.dream.lease import SchedulerLease
from parrot.memory.dream.scope import LOCK_FILENAME, TENANTS_DIRNAME
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.memory.episodic.tools import EpisodicMemoryToolkit
from parrot.memory.unified.manager import UnifiedMemoryManager
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import ForgetPrincipal
from parrot.tools.abstract import ToolResult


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
    """Map a display name to a safe directory that never collides with its sanitised twin (issue:ec3e783f15ec)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    brains = (tmp_path / ".parrot" / "brains").resolve()

    spaced = BrainService("Sales Bot", fake_episodic_store)
    dashed = BrainService("Sales-Bot", fake_episodic_store)

    assert dashed.brain_root == brains / "Sales-Bot"
    assert spaced.brain_root.parent == brains
    assert spaced.brain_root.name.startswith("Sales-Bot-")
    assert spaced.brain_root != dashed.brain_root
    assert BrainService("Sales Bot", fake_episodic_store).brain_root == spaced.brain_root
    # A safe name spelled like a hashed one is hashed too, so it never takes the "Sales Bot" brain.
    lookalike = BrainService(spaced.brain_root.name, fake_episodic_store)
    assert lookalike.brain_root.parent == brains
    assert lookalike.brain_root != spaced.brain_root


def test_default_root_for_name_without_safe_characters(
    fake_episodic_store: EpisodicMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A name with no ASCII alphanumerics gets a hashed directory instead of failing; a blank one fails."""
    monkeypatch.setenv("HOME", str(tmp_path))
    brains = (tmp_path / ".parrot" / "brains").resolve()

    japanese = BrainService("営業ボット", fake_episodic_store)
    chinese = BrainService("销售机器人", fake_episodic_store)

    assert japanese.brain_root.parent == brains
    assert japanese.brain_root.name.startswith("agent-")
    assert japanese.brain_root != chinese.brain_root
    with pytest.raises(ValueError, match="cannot name a brain directory"):
        BrainService("   ", fake_episodic_store)


async def test_legacy_brain_under_raw_agent_id_is_reported(
    fake_episodic_store: EpisodicMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A FEAT-390 brain under the raw, unsanitised agent id is named in the warning and left untouched."""
    monkeypatch.setenv("HOME", str(tmp_path))
    legacy_path = (tmp_path / ".parrot" / "brains").resolve() / "Sales Bot" / "wiki.db"
    legacy_path.parent.mkdir(parents=True)
    legacy_path.write_bytes(b"legacy-brain")
    service = BrainService("Sales Bot", fake_episodic_store, config=DreamConfig(startup_jitter_seconds=0))

    try:
        with caplog.at_level(logging.WARNING):
            await service.start()
    finally:
        await service.stop()

    warnings = [
        record.getMessage() for record in caplog.records if "legacy FEAT-390 brain ignored" in record.getMessage()
    ]
    assert warnings == [f"legacy FEAT-390 brain ignored; move it under tenants/<tenant>/ by hand: {legacy_path}"]
    assert legacy_path.read_bytes() == b"legacy-brain"
    assert service.brain_root != legacy_path.parent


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


class _ToolRecorder:
    """Keep the tools the mixin registers, the way a bot's ToolManager does."""

    def __init__(self) -> None:
        self.tools: dict[str, Any] = {}

    def register_tool(self, tool: Any) -> None:
        """Keep one registered tool by name."""
        self.tools[tool.name] = tool

    def unregister_tool(self, name: str) -> bool:
        """Drop one registered tool."""
        return self.tools.pop(name, None) is not None


class _MockToolBrainAgent(_MockBrainAgent):
    """Brain agent that owns a tool manager, so the mixin registers the episodic tools."""

    def __init__(self, storage_path: Path) -> None:
        super().__init__(storage_path)
        self.tool_manager = _ToolRecorder()


async def _record_lesson(agent: _MockToolBrainAgent, tenant_id: str, lesson: str) -> str:
    """Call the mixin-registered ``record_lesson`` tool inside one request of ``tenant_id``."""
    tool = next(tool for name, tool in agent.tool_manager.tools.items() if name.endswith("record_lesson"))
    scope = MemoryRequestScope(
        tenant_id=tenant_id,
        agent_id="mixin-agent",
        user_id="user-1",
        session_id="session-1",
        turn_id="turn-1",
        identity_provenance="server_resolved",
    )
    token = bind_memory_scope(scope)
    try:
        result = await tool.execute(situation=f"Handling a request for {tenant_id}", lesson=lesson, importance=8)
    finally:
        reset_memory_scope(token)
    return str(result.result)


async def test_record_lesson_follows_the_request_tenant_through_the_mixin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A foreign tenant's lesson never reaches the agent's static-tenant brain (issue:eb779cdc4439).

    The mixin binds the toolkit to the agent's static tenant. A request of another tenant on the same
    agent is refused instead of being written under the static tenant, and the static tenant's own
    lesson stays agent-level and is consolidated into its own brain only.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockToolBrainAgent(tmp_path / "memory.sqlite3")
    # The mixin's brain distills only with its own client; without one it consolidates nothing.
    agent.memory_extraction_client_factory = _DistillClient
    await agent.configure()
    try:
        foreign = await _record_lesson(agent, "other-tenant", "Cobalt zephyr handling belongs to other-tenant")
        own = await _record_lesson(agent, "test-tenant", "Tungsten quasar handling belongs to test-tenant")

        assert foreign.startswith("Error recording lesson")
        assert "test-tenant" not in foreign
        assert own.startswith("Lesson recorded")
        backend = agent._memory_manager.episodic._backend
        stored = await backend.get_recent({"agent_id": "mixin-agent"}, limit=10)
        assert [(ep.tenant_id, ep.user_id, ep.session_id) for ep in stored] == [("test-tenant", None, None)]
    finally:
        await agent.cleanup()


async def test_forget_derived_reports_undeleted_pages(
    service: BrainService,
    fake_episodic_store: EpisodicMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One failed deletion names its page, does not stop the others, and a second call finishes the work."""
    for lesson in ("Use the tungsten rollback procedure", "Use the cobalt restart procedure"):
        await _store_episode(fake_episodic_store, _episode("acme", lesson))
        await service.run_now("acme")  # one cycle per lesson: in one cycle they would share a page
    episodes = await fake_episodic_store._backend.get_recent({"tenant_id": "acme", "agent_id": "agent-a"}, limit=10)
    pages = {episode.metadata["consolidated_into"] for episode in episodes}
    assert len(pages) == 2
    stuck = episodes[0].metadata["consolidated_into"]
    wiki = service.registry.get("acme")._store
    delete_page = wiki.delete_page

    async def flaky(page_id: str) -> bool:
        if page_id == stuck:
            raise OSError("disk I/O error")
        return await delete_page(page_id)

    monkeypatch.setattr(wiki, "delete_page", flaky)
    with pytest.raises(RuntimeError, match=stuck):
        await service.forget_derived("acme", episodes)
    assert [page["concept_id"] for page in await service.registry.get("acme").list_pages()] == [stuck]

    monkeypatch.setattr(wiki, "delete_page", delete_page)
    assert set(await service.forget_derived("acme", episodes)) == pages
    assert await service.registry.get("acme").list_pages() == []


class _DistillClient:
    """Independent stub client: distills the group's lessons and records its model and close."""

    def __init__(self) -> None:
        self.model = "stub-distill-model"
        self.asked_models: list[str] = []
        self.closed = False

    async def ask(self, **kwargs: Any) -> DistilledKnowledge:
        """Return the prompt's lessons as one page that reports no personal data."""
        self.asked_models.append(kwargs["model"])
        lessons = [line.split("Lesson: ", 1)[1] for line in kwargs["prompt"].splitlines() if "  Lesson: " in line]
        return DistilledKnowledge(
            title="Distilled lessons", body="\n".join(lessons), confidence=0.9, personal_data=False
        )

    async def close(self) -> None:
        """Record that the owner released the client."""
        self.closed = True


async def _store_mixin_lesson(agent: _MockBrainAgent, lesson: str) -> None:
    """Store a lesson-bearing episode in the episodic store the mixin's manager owns."""
    store = agent._memory_manager.episodic
    await _store_episode(store, _episode("test-tenant", lesson, agent_id="mixin-agent"))


async def test_mixin_brain_without_client_fails_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A mixin-built brain with no independent client warns and never copies a lesson into a page."""
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")

    await agent.configure()
    try:
        service = agent.brain_service
        assert service._llm_client is None
        assert service._config.heuristic_distill is False
        warnings = [str(call.args[0]) for call in agent.logger.warning.call_args_list]
        assert any("brain consolidation disabled" in message for message in warnings)

        await _store_mixin_lesson(agent, "Call Jane Doe on 555-0100 before retrying the export")
        reports = await service.run_now("test-tenant")

        assert [report.aborted for report in reports] == [False]
        assert reports[0].pages_written == []
        assert await service.search("Jane Doe export", "test-tenant") == ""
    finally:
        await agent.cleanup()


async def test_record_lesson_takes_its_narrowing_dimensions_from_the_request(
    fake_episodic_store: EpisodicMemoryStore,
) -> None:
    """Inside a request the lesson carries the request's room, stays agent-level, and outside one keeps the
    configured namespace."""
    toolkit = EpisodicMemoryToolkit(
        store=fake_episodic_store, namespace=MemoryNamespace(tenant_id="acme", agent_id="agent-a")
    )
    scope = MemoryRequestScope(
        tenant_id="acme",
        agent_id="agent-a",
        user_id="user-1",
        session_id="session-1",
        room_id="room-7",
        turn_id="turn-1",
        identity_provenance="server_resolved",
    )
    token = bind_memory_scope(scope)
    try:
        assert (await toolkit.record_lesson("inside a room", "Roomed lesson")).startswith("Lesson recorded")
    finally:
        reset_memory_scope(token)
    assert (await toolkit.record_lesson("no request", "Unscoped lesson")).startswith("Lesson recorded")

    stored = await fake_episodic_store._backend.get_recent({"tenant_id": "acme", "agent_id": "agent-a"}, limit=10)
    by_lesson = {ep.lesson_learned: (ep.user_id, ep.session_id, ep.room_id) for ep in stored}
    assert by_lesson == {"Roomed lesson": (None, None, "room-7"), "Unscoped lesson": (None, None, None)}


async def test_mixin_brain_rejects_the_response_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A factory that hands back the live response client is not used for background distillation."""
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")
    response_client = _DistillClient()
    agent._llm = response_client
    agent.memory_extraction_client_factory = lambda: response_client

    await agent.configure()
    try:
        assert agent.brain_service._llm_client is None
    finally:
        await agent.cleanup()

    assert response_client.closed is False


async def test_mixin_brain_uses_independent_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The mixin passes its own client and model to the brain, and closes that client on cleanup."""
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")
    client = _DistillClient()
    agent.memory_extraction_client_factory = lambda: client

    await agent.configure()
    try:
        service = agent.brain_service
        assert service._llm_client is client
        assert service._config.distill_model == "stub-distill-model"

        await _store_mixin_lesson(agent, "Roll back the newest batch first")
        reports = await service.run_now("test-tenant")

        assert len(reports[0].pages_written) == 1
        assert client.asked_models == ["stub-distill-model"]
    finally:
        await agent.cleanup()

    assert client.closed is True
    assert agent.brain_service is None


async def test_mixin_rebuilds_owned_brain_after_cleanup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """After cleanup, configure() builds a new brain on the new episodic store; an injected one is kept."""
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")

    await agent.configure()
    first = agent.brain_service
    await agent.cleanup()
    assert agent.brain_service is None

    await agent.configure()
    try:
        second = agent.brain_service
        assert second is not first
        assert second._episodic_store is agent._memory_manager.episodic
        assert second.scheduler.lease_held
    finally:
        await agent.cleanup()

    injected_agent = _MockBrainAgent(tmp_path / "injected.sqlite3")
    injected = BrainService("mixin-agent", EpisodicMemoryStore(backend=FAISSBackend(dimension=4)))
    injected_agent.brain_service = injected
    await injected_agent.configure()
    await injected_agent.cleanup()

    assert injected_agent.brain_service is injected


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


def _user_scope(turn_id: str, user_id: str = "user-1") -> MemoryRequestScope:
    """Return the server-resolved scope of one user turn on the mixin agent."""
    return MemoryRequestScope(
        tenant_id="test-tenant",
        agent_id="mixin-agent",
        user_id=user_id,
        session_id=f"session-{user_id}",
        turn_id=turn_id,
        identity_provenance="server_resolved",
    )


async def _run_tool_turn(agent: _MockBrainAgent, turn_id: str, user_id: str = "user-1") -> None:
    """Capture one turn's tool attempts the way ToolManager does, then flush them after the response."""
    token = bind_tool_event_capture(_user_scope(turn_id, user_id), agent._memory_manager)
    try:
        await capture_tool_attempt(
            "lookup_order",
            terminal="returned",
            returned=ToolResult(success=True, status="success", result="order 42 shipped"),
        )
        await capture_tool_attempt("charge_card", terminal="raised", exception=TimeoutError("gateway timed out"))
        await capture_tool_attempt("slow_report", terminal="cancelled")
        await flush_tool_events()
    finally:
        reset_tool_event_capture(token)


async def test_tool_attempts_become_tool_episodes_through_the_mixin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Executed tool attempts are recorded as tool episodes on the unified path (R8, issue:7fcd5d52f2be).

    A returned and a raised attempt each become one TOOL_EXECUTION episode under the request's scope, with
    the tool's name — never the user's question — as the situation; a cancelled attempt has no outcome and is
    skipped. The failure is
    eligible for the brain, and a retried turn writes nothing new, while another user reusing the turn id gets
    episodes of their own.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")
    await agent.configure()
    try:
        await _run_tool_turn(agent, "turn-7")
        backend = agent._memory_manager.episodic._backend
        stored = await backend.get_recent({"agent_id": "mixin-agent"}, limit=10)
        by_tool = {episode.related_tools[0]: episode for episode in stored}

        assert sorted(by_tool) == ["charge_card", "lookup_order"]
        for episode in by_tool.values():
            assert episode.category == EpisodeCategory.TOOL_EXECUTION
            assert (episode.tenant_id, episode.user_id, episode.session_id) == (
                "test-tenant",
                "user-1",
                "session-user-1",
            )
            assert episode.situation == f"Tool execution: {episode.related_tools[0]}"
        assert by_tool["lookup_order"].outcome == EpisodeOutcome.SUCCESS
        assert by_tool["lookup_order"].outcome_details is None
        failed = by_tool["charge_card"]
        assert failed.outcome == EpisodeOutcome.FAILURE
        assert failed.error_message == "TimeoutError (timeout)"
        assert "gateway timed out" not in failed.model_dump_json()
        assert is_eligible(failed, DreamConfig())

        await _run_tool_turn(agent, "turn-7")
        assert len(await backend.get_recent({"agent_id": "mixin-agent"}, limit=10)) == 2

        await _run_tool_turn(agent, "turn-7", user_id="user-2")
        other = await backend.get_recent({"agent_id": "mixin-agent", "user_id": "user-2"}, limit=10)
        assert sorted(episode.related_tools[0] for episode in other) == ["charge_card", "lookup_order"]
    finally:
        await agent.cleanup()


async def test_forget_marks_the_users_sources_and_the_brain_drains_their_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A user forget reaches the brain knowledge derived from the episodes its fact cites (R7, issue:7fcd5d52f2be).

    The fact cites one of the user's episodes already consolidated into a page, one not consolidated yet, and
    (as extraction does) the ``event:`` of the turn it came from. The forget marks all three ``forgotten`` and
    clears their queue entries; the agent's own brain removes the page on its next drain and never consolidates
    the pending episode. An episode of another user, cited by the forget command itself, is not touched and
    its queue entry is left alone.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    storage = tmp_path / "memory.sqlite3"
    agent = _MockBrainAgent(storage)
    agent.memory_extraction_client_factory = _DistillClient
    await agent.configure()
    toolkit = AgentMemoryToolkit(
        config={"storage_path": str(storage), "enable_user_memory": True, "enable_brain": True},
        namespace={"tenant_id": "test-tenant", "agent_id": "mixin-agent", "user_id": "user-1"},
    )
    try:
        store = agent._memory_manager.episodic
        brain = agent.brain_service
        consolidated = _episode(
            "test-tenant", "Saffron nebula routing suits user-1", agent_id="mixin-agent", user_id="user-1"
        )
        other_user = _episode(
            "test-tenant", "Basalt comet routing suits user-2", agent_id="mixin-agent", user_id="user-2"
        )
        await _store_episode(store, consolidated)
        await _store_episode(store, other_user)
        await brain.run_now("test-tenant")
        assert "Saffron nebula" in await brain.search("saffron nebula", "test-tenant")
        pending = _episode(
            "test-tenant", "Quartz meteor routing suits user-1", agent_id="mixin-agent", user_id="user-1"
        )
        await _store_episode(store, pending)
        turn = MemoryEvent(
            event_id="resp-turn-9",
            kind="response",
            scope=_user_scope("turn-9"),
            observed_at=datetime.now(UTC),
            payload={"query": "I prefer saffron nebula routing", "response": "Noted."},
        )
        await agent._memory_manager.record_event(turn)

        manager = await toolkit._opened_manager()
        fact = await manager.user_memory_store.upsert(
            UserKnowledgeCommand(
                event_id="fact-1",
                candidate=UserKnowledgeCandidate(
                    kind="preference",
                    value="Prefers saffron nebula routing",
                    provenance="explicit",
                    evidence_refs=(
                        f"episode:{consolidated.episode_id}",
                        f"episode:{pending.episode_id}",
                        f"event:{turn.event_id}",
                    ),
                ),
            ),
            scope=toolkit._request_scope(),
        )
        receipt = await toolkit.memory_forget(
            {
                "event_id": "forget-1",
                "operation": "forget",
                "knowledge_id": fact.knowledge_id,
                "expected_revision": fact.revision,
                "evidence_refs": [f"episode:{other_user.episode_id}"],
            }
        )

        assert receipt["status"] == "applied"
        response_id = response_episode_id(turn.event_id)
        reread = {
            episode.episode_id: episode
            for episode in await store._backend.get_by_ids(
                [consolidated.episode_id, pending.episode_id, other_user.episode_id, response_id],
                {"agent_id": "mixin-agent"},
            )
        }
        for forgotten_id in (consolidated.episode_id, pending.episode_id, response_id):
            assert reread[forgotten_id].metadata.get("forgotten") is True
        assert "forgotten" not in reread[other_user.episode_id].metadata
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == ()

        await brain.run_now("test-tenant")
        assert await brain.search("saffron nebula", "test-tenant") == ""
        assert await brain.search("quartz meteor", "test-tenant") == ""
    finally:
        await toolkit._close()
        await agent.cleanup()


async def test_drain_retries_a_failed_deletion_and_removes_pages_written_after_the_forget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The brain's drain removes a page a cycle wrote from an already-forgotten episode, and retries failures (R7).

    The episode is marked ``forgotten`` first, then a page is written from it — what a cycle that collected it
    before the forget does. A drain whose deletion fails leaves the page pending; the next drain removes it and
    records the removal, after which nothing is pending.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")
    await agent.configure()
    try:
        store = agent._memory_manager.episodic
        brain = agent.brain_service
        episode = _episode(
            "test-tenant", "Cinder aurora routing suits user-1", agent_id="mixin-agent", user_id="user-1"
        )
        await _store_episode(store, episode)
        await store.mark_forgotten([episode.episode_id])
        tenant_brain = brain.registry.get("test-tenant")
        page = await tenant_brain.remember("Cinder aurora routing suits user-1", title="Cinder aurora routing")
        await store.mark_consolidated([episode.episode_id], page["page_id"])
        assert await brain.search("cinder aurora", "test-tenant") == ""

        async def _refuse(_page_id: str) -> bool:
            raise RuntimeError("wiki store unavailable")

        with monkeypatch.context() as patched:
            patched.setattr(tenant_brain._store, "delete_page", _refuse)
            assert await brain.drain_forgotten() == []
        assert await tenant_brain.get_page(page["page_id"]) is not None
        assert await brain.search("cinder aurora", "test-tenant") == ""

        assert await brain.drain_forgotten() == [page["page_id"]]
        assert await brain.search("cinder aurora", "test-tenant") == ""
        [reread] = await store._backend.get_by_ids([episode.episode_id], {"agent_id": "mixin-agent"})
        assert reread.metadata.get("forgotten_page_removed") is True
        assert await brain.drain_forgotten() == []
    finally:
        await agent.cleanup()


async def test_drain_does_not_let_a_failing_tenant_starve_another(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Each tenant scope is drained on its own: a scope whose deletions keep failing never blocks another (R7)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    agent = _MockBrainAgent(tmp_path / "memory.sqlite3")
    await agent.configure()
    try:
        store = agent._memory_manager.episodic
        brain = agent.brain_service
        pages: dict[str, str] = {}
        for tenant_id, lesson in (("acme", "Ember lattice routing"), ("test-tenant", "Frost lattice routing")):
            episode = _episode(tenant_id, lesson, agent_id="mixin-agent", user_id="user-1")
            await _store_episode(store, episode)
            await store.mark_forgotten([episode.episode_id])
            page = await brain.registry.get(tenant_id).remember(lesson, title=lesson)
            await store.mark_consolidated([episode.episode_id], page["page_id"])
            pages[tenant_id] = page["page_id"]

        async def _refuse(_page_id: str) -> bool:
            raise RuntimeError("acme wiki store unavailable")

        monkeypatch.setattr(brain.registry.get("acme")._store, "delete_page", _refuse)

        assert await brain.drain_forgotten(limit=1) == [pages["test-tenant"]]
        assert await brain.search("frost lattice", "test-tenant") == ""
        assert await brain.registry.get("acme").get_page(pages["acme"]) is not None
        assert await brain.search("ember lattice", "acme") == ""
    finally:
        await agent.cleanup()


def _principal(user_id: str) -> ForgetPrincipal:
    """Return the forget principal of one user of the mixin agent."""
    return ForgetPrincipal("test-tenant", "mixin-agent", user_id)


async def _forget_manager(storage: Path) -> UnifiedMemoryManager:
    """Open the manager the memory toolkit builds: user memory and SQLite episodes on one file, no brain."""
    return await create_memory_manager(
        AgentMemoryConfig(storage_path=str(storage), enable_episodic_memory=True, enable_user_memory=True),
        namespace=MemoryNamespace(tenant_id="test-tenant", agent_id="mixin-agent"),
    )


async def _forget_fact(
    manager: UnifiedMemoryManager,
    user_id: str,
    event_id: str,
    *cited_episodes: EpisodicMemory,
    command_episodes: tuple[EpisodicMemory, ...] = (),
) -> str:
    """Store one explicit fact citing ``cited_episodes``, then forget it under ``event_id``; return the status."""
    scope = _user_scope(f"turn-{event_id}", user_id)
    fact = await manager.user_memory_store.upsert(
        UserKnowledgeCommand(
            event_id=f"fact-{event_id}",
            candidate=UserKnowledgeCandidate(
                kind="preference",
                value=f"Prefers the {event_id} routing",
                provenance="explicit",
                evidence_refs=(
                    f"message:{event_id}",
                    *(f"episode:{episode.episode_id}" for episode in cited_episodes),
                ),
            ),
        ),
        scope=scope,
    )
    receipt = await manager.forget_user_knowledge(
        UserKnowledgeCommand(
            event_id=event_id,
            operation="forget",
            knowledge_id=fact.knowledge_id,
            expected_revision=fact.revision,
            evidence_refs=tuple(f"episode:{episode.episode_id}" for episode in command_episodes),
        ),
        scope=scope,
    )
    return receipt.status


async def _forgotten(manager: UnifiedMemoryManager, *episodes: EpisodicMemory) -> dict[str, bool]:
    """Return whether each episode is marked ``forgotten``."""
    reread = await manager.episodic._backend.get_by_ids(
        [episode.episode_id for episode in episodes], {"agent_id": "mixin-agent"}
    )
    return {episode.episode_id: episode.metadata.get("forgotten") is True for episode in reread}


def _user_episode(user_id: str, lesson: str) -> EpisodicMemory:
    """Build one episode of a user of the mixin agent."""
    return _episode("test-tenant", lesson, agent_id="mixin-agent", user_id=user_id)


async def test_another_users_forget_never_reaches_an_episode_a_user_queued(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A queue entry is honoured only for the principal that queued it (issue:88963719257b).

    User 1 cites user 2's episode in a forget whose hand-off fails, so the entry stays queued under user 1.
    User 2 then forgets one of their own facts under the same forget event id: user 2's episode is marked,
    the episode user 1 cited is not, and user 1's entry is neither consumed nor honoured by user 2. User 1's
    next forget drops it unmarked, since it is not user 1's episode.
    """
    manager = await _forget_manager(tmp_path / "memory.sqlite3")
    try:
        cited_by_other = _user_episode("user-2", "Basalt comet routing suits user-2")
        own = _user_episode("user-2", "Cobalt comet routing suits user-2")
        for episode in (cited_by_other, own):
            await _store_episode(manager.episodic, episode)

        async def _unavailable(*_args: Any) -> list[EpisodicMemory]:
            raise RuntimeError("episode store unavailable")

        with monkeypatch.context() as patched:
            patched.setattr(manager.episodic, "get_episodes", _unavailable)
            assert await _forget_fact(manager, "user-1", "shared-forget", command_episodes=(cited_by_other,)) == (
                "applied"
            )
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == (cited_by_other.episode_id,)

        assert await _forget_fact(manager, "user-2", "shared-forget", own) == "applied"

        assert await _forgotten(manager, cited_by_other, own) == {
            cited_by_other.episode_id: False,
            own.episode_id: True,
        }
        assert await manager.user_memory_store.derivative_forgets(_principal("user-2")) == ()
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == (cited_by_other.episode_id,)

        assert await _forget_fact(manager, "user-1", "later-forget") == "applied"
        assert await _forgotten(manager, cited_by_other) == {cited_by_other.episode_id: False}
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == ()
    finally:
        await manager.cleanup()


async def test_a_failed_hand_off_is_finished_by_the_users_next_forget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A committed forget whose hand-off failed is finished by the user's next, different forget (issue:2504ff930098).

    The first forget commits but cannot mark its episode; its entry stays queued. A later forget of another fact,
    under another event id, hands over every entry the user has queued, so both episodes end up ``forgotten``.
    """
    manager = await _forget_manager(tmp_path / "memory.sqlite3")
    try:
        first = _user_episode("user-1", "Saffron nebula routing suits user-1")
        second = _user_episode("user-1", "Quartz meteor routing suits user-1")
        for episode in (first, second):
            await _store_episode(manager.episodic, episode)

        async def _refuse(_episode_ids: list[str]) -> int:
            raise RuntimeError("episode store unavailable")

        with monkeypatch.context() as patched:
            patched.setattr(manager.episodic, "mark_forgotten", _refuse)
            assert await _forget_fact(manager, "user-1", "forget-1", first) == "applied"
        assert await _forgotten(manager, first) == {first.episode_id: False}
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == (first.episode_id,)

        assert await _forget_fact(manager, "user-1", "forget-2", second) == "applied"

        assert await _forgotten(manager, first, second) == {first.episode_id: True, second.episode_id: True}
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == ()
    finally:
        await manager.cleanup()


async def test_configure_hands_over_what_a_failed_hand_off_left_queued(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Queued forgets are handed over without the user forgetting again (issue:2504ff930098).

    Two users' hand-offs fail and stay queued. A sweep over every principal finishes user 2's while user 1's
    episode store keeps failing; a manager configured after a restart then finishes user 1's.
    """
    storage = tmp_path / "memory.sqlite3"
    manager = await _forget_manager(storage)
    try:
        episodes = {
            user_id: _user_episode(user_id, f"Saffron nebula routing suits {user_id}")
            for user_id in ("user-1", "user-2")
        }
        for episode in episodes.values():
            await _store_episode(manager.episodic, episode)

        async def _refuse(_episode_ids: list[str]) -> int:
            raise RuntimeError("episode store unavailable")

        with monkeypatch.context() as patched:
            patched.setattr(manager.episodic, "mark_forgotten", _refuse)
            for user_id, episode in episodes.items():
                assert await _forget_fact(manager, user_id, f"forget-{user_id}", episode) == "applied"
        assert await manager.user_memory_store.derivative_forget_principals() == (
            _principal("user-1"),
            _principal("user-2"),
        )

        read_episodes = manager.episodic.get_episodes

        async def _fail_for_user_one(episode_ids: list[str], namespace_filter: dict[str, Any]) -> list[EpisodicMemory]:
            if namespace_filter.get("user_id") == "user-1":
                raise RuntimeError("user-1 episodes unavailable")
            return await read_episodes(episode_ids, namespace_filter)

        with monkeypatch.context() as patched:
            patched.setattr(manager.episodic, "get_episodes", _fail_for_user_one)
            assert await manager.process_pending_forgets() == 1
        assert await _forgotten(manager, *episodes.values()) == {
            episodes["user-1"].episode_id: False,
            episodes["user-2"].episode_id: True,
        }
        assert await manager.user_memory_store.derivative_forget_principals() == (_principal("user-1"),)
    finally:
        await manager.cleanup()

    restarted = await _forget_manager(storage)
    try:
        await restarted.configure()
        assert await _forgotten(restarted, episodes["user-1"]) == {episodes["user-1"].episode_id: True}
        assert await restarted.user_memory_store.derivative_forget_principals() == ()
    finally:
        await restarted.cleanup()


async def test_an_episode_not_found_yet_stays_queued_until_a_later_sweep(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A queued episode that is not written yet is neither marked nor dropped, and never holds up the rest.

    The forget cites three episodes: the user's own, one of another user, and one not written yet (a response
    episode recorded after the forget). With one entry per page, the sweep pages past the waiting entry: it
    marks the user's own, drops the other user's and keeps the missing one. Once that episode is written, the
    next sweep marks it.
    """
    monkeypatch.setattr("parrot.memory.unified.manager._FORGET_SWEEP_BATCH", 1)
    manager = await _forget_manager(tmp_path / "memory.sqlite3")
    try:
        own = _user_episode("user-1", "Saffron nebula routing suits user-1")
        late = _user_episode("user-1", "Quartz meteor routing suits user-1")
        foreign = _user_episode("user-2", "Basalt comet routing suits user-2")
        for episode in (own, foreign):
            await _store_episode(manager.episodic, episode)

        assert await _forget_fact(manager, "user-1", "forget-1", own, late, foreign) == "applied"

        assert await _forgotten(manager, own, foreign) == {own.episode_id: True, foreign.episode_id: False}
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == (late.episode_id,)

        await _store_episode(manager.episodic, late)
        assert await manager.process_pending_forgets() == 1
        assert await _forgotten(manager, late) == {late.episode_id: True}
        assert await manager.user_memory_store.derivative_forget_principals() == ()
    finally:
        await manager.cleanup()


async def test_the_memory_toolkit_hands_over_queued_forgets_when_it_opens(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The toolkit's manager never runs ``configure()``, so opening the toolkit hands over queued forgets."""
    storage = tmp_path / "memory.sqlite3"
    toolkit_config = {"storage_path": str(storage), "enable_user_memory": True, "enable_episodic_memory": True}
    namespace = {"tenant_id": "test-tenant", "agent_id": "mixin-agent", "user_id": "user-1"}
    first = AgentMemoryToolkit(config=toolkit_config, namespace=namespace)
    episode = _user_episode("user-1", "Saffron nebula routing suits user-1")
    try:
        manager = await first._opened_manager()
        await _store_episode(manager.episodic, episode)

        async def _refuse(_episode_ids: list[str]) -> int:
            raise RuntimeError("episode store unavailable")

        with monkeypatch.context() as patched:
            patched.setattr(manager.episodic, "mark_forgotten", _refuse)
            assert await _forget_fact(manager, "user-1", "forget-1", episode) == "applied"
        assert await _forgotten(manager, episode) == {episode.episode_id: False}
    finally:
        await first._close()

    reopened = AgentMemoryToolkit(config=toolkit_config, namespace=namespace)
    try:
        manager = await reopened._opened_manager()
        assert await _forgotten(manager, episode) == {episode.episode_id: True}
        assert await manager.user_memory_store.derivative_forgets(_principal("user-1")) == ()
    finally:
        await reopened._close()
