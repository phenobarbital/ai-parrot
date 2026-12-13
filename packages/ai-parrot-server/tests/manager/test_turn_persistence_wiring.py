"""FEAT-886 M17 — BotManager turn-persistence lifecycle and durable-memory attachment (real manager, real bus)."""

from __future__ import annotations

import inspect
import uuid
from typing import Any, Callable, Dict, Optional

import pytest
from aiohttp import web
from navigator_eventbus import EventBus

from parrot.bots.base import BaseBot
from parrot.clients.base import AbstractClient
from parrot.manager.manager import BotManager
from parrot.memory import InMemoryConversation
from parrot.storage import ChatStorage
from parrot.storage.backends.sqlite import ConversationSQLiteBackend
from parrot.storage.hydration import ChatStorageHydrationSource
from parrot.storage.turn_bus import TurnPersistenceNotConfigured, setup_turn_persistence, shutdown_turn_persistence

pytestmark = pytest.mark.skipif(
    "transport" not in inspect.signature(EventBus.__init__).parameters,
    reason="navigator-eventbus >= 0.4.0 required (EventBus(transport=...))",
)


class _HotTier(InMemoryConversation):
    """Stand-in for the Redis hot tier (the one external service): same upsert contract."""

    async def upsert_turn(self, user_id, session_id, turn, chatbot_id=None, *, create=True, keep_seed_suffix=False):
        history = await self.get_history(user_id, session_id, chatbot_id)
        if history is None and not create:  # same contract as RedisConversation.upsert_turn(create=False)
            return False
        if keep_seed_suffix and history and (history.metadata.get("cold_seed") or {}).get("validation_pending"):
            return False
        history = history or await self.create_history(user_id, session_id, chatbot_id=chatbot_id)
        history.turns = [t for t in history.turns if t.turn_id != turn.turn_id] + [turn]
        await self.update_history(history)
        return True

    async def merge_metadata(
        self,
        user_id: str,
        session_id: str,
        chatbot_id: Optional[str] = None,
        *,
        mutate: Callable[[Dict[str, Any]], Dict[str, Any]],
        ttl: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Apply the production hot tier's metadata mutation contract to the in-memory stand-in."""
        history = await self.get_history(user_id, session_id, chatbot_id)
        history.metadata = mutate(dict(history.metadata))
        await self.update_history(history)
        return history.metadata


class _Client(AbstractClient):
    client_type = "stub"
    supported_models = ["stub"]

    def __init__(self, **kwargs):
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)

    async def get_client(self):
        return self

    async def _ensure_client(self):
        return self

    async def ask(self, *a, **kw):
        raise NotImplementedError

    async def ask_stream(self, *a, **kw):
        yield ""

    async def resume(self, *a, **kw):
        raise NotImplementedError

    async def invoke(self, *a, **kw):
        raise NotImplementedError


def _manager() -> BotManager:
    return BotManager(
        enable_database_bots=False, enable_crews=False, enable_registry_bots=True, enable_swagger_api=False
    )


def _bot(name: str = "alpha", **kw) -> BaseBot:
    return BaseBot(name=name, llm=_Client(), memory_type="memory", injection_detection=False, **kw)


@pytest.fixture
async def storage(tmp_path):
    backend = ConversationSQLiteBackend(path=str(tmp_path / "conv.db"))
    await backend.initialize()
    return ChatStorage(redis_conversation=_HotTier(), dynamodb=backend)


@pytest.fixture
def wired(monkeypatch, storage, tmp_path):
    """Real manager seams: the ChatStorage factory and the bus (the external service) are injected."""
    calls = {"shutdown": [], "order": []}
    bus = EventBus(transport="memory", outbox=str(tmp_path / "outbox.db"))

    async def _setup(cs, **kw):
        return await setup_turn_persistence(cs, bus=bus)

    async def _shutdown(handle):
        calls["shutdown"].append(handle)
        calls["order"].append("bus")
        await shutdown_turn_persistence(handle)

    original_close = storage.close

    async def _close():
        calls["order"].append("storage")
        await original_close()

    monkeypatch.setattr(storage, "close", _close)
    monkeypatch.setattr("parrot.manager.manager.ChatStorage", lambda: storage)
    monkeypatch.setattr("parrot.manager.manager.setup_turn_persistence", _setup)
    monkeypatch.setattr("parrot.manager.manager.shutdown_turn_persistence", _shutdown)
    return calls


async def test_registry_only_turn_persistence(wired):
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        assert app["turn_persistence"].subscription_ids
    finally:
        await runner.cleanup()
    assert len(wired["shutdown"]) == 1
    assert wired["order"] == ["bus", "storage"]  # the bus stops before ChatStorage closes


async def test_flag_off_touches_nothing(wired):
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        assert "turn_persistence" not in app and "chat_storage" not in app
    finally:
        await runner.cleanup()
    assert wired["shutdown"] == []


async def test_add_bot_attaches_durable_memory(wired):
    app, mgr = web.Application(), _manager()
    early = _bot("early")
    mgr.add_bot(early)  # registered before the bus exists
    assert early.turn_publisher is None
    own = object.__new__(type("_Pub", (), {"publish": lambda self, e: None}))
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        handle = app["turn_persistence"]
        assert early.turn_publisher is handle.publisher  # attached by the post-start sweep
        late = _bot("late")
        mgr.add_bot(late)
        assert late.turn_publisher is handle.publisher
        assert isinstance(late.hydration_source, ChatStorageHydrationSource)
        assert late.sequence_allocator is not None
        keeps = _bot("keeps", turn_publisher=own)
        mgr.add_bot(keeps)
        assert keeps.turn_publisher is own  # an injected collaborator wins
        mgr.add_bot(late)  # idempotent: no second cleaner
        assert len(app["chat_storage"]._memory_cleaners) == 1  # one cleaner for the manager, not one per bot
    finally:
        await runner.cleanup()


async def test_no_persistence_means_no_attachment(wired):
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app)
    bot = _bot()
    mgr.add_bot(bot)
    assert bot.turn_publisher is None and bot.hydration_source is None and bot.sequence_allocator is None


async def test_conversation_delete_clears_bot_working_memory(wired, storage):
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        bot = _bot("alpha", chatbot_id="uuid-9")
        bot.conversation_memory = InMemoryConversation()
        mgr.add_bot(bot)
        await bot.conversation_memory.create_history("u", "s", chatbot_id=bot.memory_key_id)
        await storage.delete_conversation("u", "s", agent_id=bot.name)
        assert await bot.conversation_memory.get_history("u", "s", chatbot_id=bot.memory_key_id) is None
    finally:
        await runner.cleanup()


async def test_bus_start_failure_does_not_block_startup(monkeypatch, caplog, storage):
    async def _boom(cs, **kw):
        raise RuntimeError("outbox unset")

    monkeypatch.setattr("parrot.manager.manager.ChatStorage", lambda: storage)
    monkeypatch.setattr("parrot.manager.manager.setup_turn_persistence", _boom)
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()  # startup finishes
    try:
        assert "turn_persistence" not in app
        assert any(r.levelname == "ERROR" and "Turn persistence not started" in r.getMessage() for r in caplog.records)
        bot = _bot()
        mgr.add_bot(bot)
        assert bot.turn_publisher is None and bot.hydration_source is None
    finally:
        await runner.cleanup()


async def test_unconfigured_bus_on_standard_startup_logs_one_warning(monkeypatch, caplog, storage):
    async def _not_configured(cs, **kw):
        raise TurnPersistenceNotConfigured("turn persistence is not configured")

    monkeypatch.setattr("parrot.manager.manager.setup_turn_persistence", _not_configured)
    caplog.set_level("WARNING")
    app, mgr = web.Application(), _manager()

    await mgr._start_turn_persistence(app, storage)

    records = [record for record in caplog.records if "Turn persistence" in record.getMessage()]
    assert len(records) == 1
    assert records[0].levelname == "WARNING"
    assert "Turn persistence disabled" in records[0].getMessage()
    assert records[0].exc_info is None
    assert "turn_persistence" not in app
    bot = _bot()
    mgr.add_bot(bot)
    assert bot.turn_publisher is None and bot.hydration_source is None


async def test_unconfigured_bus_with_explicit_opt_in_stays_error(monkeypatch, caplog, storage):
    async def _not_configured(cs, **kw):
        raise TurnPersistenceNotConfigured("turn persistence is not configured")

    monkeypatch.setattr("parrot.manager.manager.ChatStorage", lambda: storage)
    monkeypatch.setattr("parrot.manager.manager.setup_turn_persistence", _not_configured)
    caplog.set_level("WARNING")
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        records = [record for record in caplog.records if "Turn persistence" in record.getMessage()]
        assert len(records) == 1
        assert records[0].levelname == "ERROR"
        assert "Turn persistence not started" in records[0].getMessage()
        assert records[0].exc_info is not None
        assert "turn_persistence" not in app
    finally:
        await runner.cleanup()


async def test_on_shutdown_stops_bus_before_closing_storage(wired, storage):
    mgr = _manager()
    app = {}
    handle = await setup_turn_persistence(storage, bus=EventBus(transport="memory"))
    app["turn_persistence"] = handle
    app["chat_storage"] = storage

    await mgr.on_shutdown(app)
    assert wired["order"][:2] == ["bus", "storage"]


async def test_per_user_bots_are_attached_on_build_and_on_retrieval(wired, monkeypatch):
    """Per-user bots (built per session, cached on it) must publish too: AgentTalk no longer writes."""
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        handle = app["turn_persistence"]
        built = _bot("user-bot")
        calls = {"n": 0}

        class _Basic:
            def __new__(cls, **kw):
                calls["n"] += 1
                return built

        monkeypatch.setattr("parrot.manager.manager.BasicBot", _Basic)

        class _Model:
            chatbot_id = "ub-1"
            prompt_config = {}

            def to_bot_kwargs(self):
                return {}

        async def _fetch(user_id, cid):
            return _Model()

        monkeypatch.setattr(mgr, "_fetch_user_bot_model", _fetch)
        monkeypatch.setattr(mgr, "_apply_prompt_config", lambda bot, cfg: None)

        async def _configure(app=None):
            return None

        monkeypatch.setattr(built, "configure", _configure)
        session = {"user_id": "u1"}
        request = type("R", (), {"session": session})()
        import sys
        import types as _t

        fake = _t.ModuleType("navigator_session")

        async def _get_session(req):
            return session

        fake.get_session = _get_session
        monkeypatch.setitem(sys.modules, "navigator_session", fake)

        bot = await mgr.get_user_bot(request, "ub-1")
        assert bot is built and bot.turn_publisher is handle.publisher  # attached on build
        assert isinstance(bot.hydration_source, ChatStorageHydrationSource)
        # a bot cached on the session BEFORE the bus existed is attached on retrieval
        bot.turn_publisher = None
        bot._durable_memory_attached = False
        again = await mgr.get_user_bot(request, "ub-1")
        assert again is built and calls["n"] == 1 and again.turn_publisher is handle.publisher
    finally:
        await runner.cleanup()


async def test_one_cleaner_serves_many_bots_and_clears_the_right_memory(wired, storage):
    import gc
    import weakref

    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        bots = []
        for i in range(25):  # per-user / temporary bots
            b = _bot("alpha", chatbot_id=f"uuid-{i}")
            b.conversation_memory = InMemoryConversation()
            mgr._attach_durable_memory(b)
            await b.conversation_memory.create_history("u", "s", chatbot_id=b.memory_key_id)
            bots.append(b)
        other = _bot("beta", chatbot_id="uuid-beta")
        other.conversation_memory = InMemoryConversation()
        mgr._attach_durable_memory(other)
        await other.conversation_memory.create_history("u", "s", chatbot_id=other.memory_key_id)
        assert len(storage._memory_cleaners) == 1  # attaching N bots registers nothing new
        await storage.delete_conversation("u", "s", agent_id="alpha")
        for b in bots:
            assert await b.conversation_memory.get_history("u", "s", chatbot_id=b.memory_key_id) is None
        assert await other.conversation_memory.get_history("u", "s", chatbot_id=other.memory_key_id) is not None
        # an evicted bot is not kept alive by the manager
        ref = weakref.ref(bots[0])
        bots.clear()
        gc.collect()
        assert ref() is None
    finally:
        await runner.cleanup()


class _RecordingAsk(_Client):
    """Answers ``ok`` and remembers the history each call was given."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.histories = []

    async def ask(self, prompt, *a, history=(), **kw):
        from parrot.models import AIMessage
        from parrot.models.responses import CompletionUsage

        self.histories.append([m.content for m in history])
        return AIMessage(
            input=prompt,
            output="ok",
            model="stub",
            provider="stub",
            usage=CompletionUsage(prompt_tokens=1, completion_tokens=1),
        )


async def test_a_deleted_turn_is_not_fed_to_the_llm_by_the_next_ask(wired, storage):
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        client = _RecordingAsk()
        bot = BaseBot(name="alpha", llm=client, memory_type="memory", injection_detection=False, chatbot_id="uuid-1")
        await bot.configure()
        bot.conversation_memory = InMemoryConversation()
        mgr._attach_durable_memory(bot)
        first = await bot.ask("first-question-xyz", user_id="u", session_id="s", use_vector_context=False)
        await bot.ask("second-question", user_id="u", session_id="s", use_vector_context=False)
        assert any("first-question-xyz" in c for c in client.histories[-1])
        assert await storage.delete_turn("s", first.turn_id, user_id="u", agent_id="alpha")
        await bot.ask("third-question", user_id="u", session_id="s", use_vector_context=False)
        assert not any("first-question-xyz" in c for c in client.histories[-1])
        assert any("second-question" in c for c in client.histories[-1])  # the other turns stay
    finally:
        await runner.cleanup()


async def test_one_failing_bot_does_not_stop_the_cleaning_of_the_others(wired, storage):
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        sick, healthy = _bot("alpha", chatbot_id="uuid-sick"), _bot("alpha", chatbot_id="uuid-ok")
        for b in (sick, healthy):
            b.conversation_memory = InMemoryConversation()
            mgr._attach_durable_memory(b)
            await b.conversation_memory.create_history("u", "s", chatbot_id=b.memory_key_id)

        async def boom(*a, **kw):
            raise RuntimeError("redis down")

        sick.conversation_memory.delete_history = boom
        with pytest.raises(RuntimeError):  # the aggregate: ChatStorage must still schedule its retry
            await mgr._clean_working_memory("u", "alpha", "s")
        assert await healthy.conversation_memory.get_history("u", "s", chatbot_id="uuid-ok") is None
        # the turn cleaner is isolated the same way
        sick.conversation_memory.get_history = boom
        with pytest.raises(RuntimeError):
            await mgr._clean_working_memory_turn("u", "alpha", "s", "t1")
        # and the delete as a whole still retries (the failure is surfaced to ChatStorage, not swallowed)
        _, errors = await storage._cleanup_conversation("u", "alpha", "s")
        assert errors
    finally:
        await runner.cleanup()


async def test_the_turn_cleaner_uses_the_memorys_atomic_remove_turn(wired, storage):
    """issue:afbd39c93c94 — the cleaner delegates to ``remove_turn`` (CAS on Redis), never a read-modify-write."""
    app, mgr = web.Application(), _manager()
    mgr.setup_registry_only(app, turn_persistence=True)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        bot = _bot("alpha", chatbot_id="uuid-1")
        bot.conversation_memory = InMemoryConversation()
        mgr._attach_durable_memory(bot)
        calls = []

        async def remove_turn(user_id, session_id, turn_id, chatbot_id=None):
            calls.append((user_id, session_id, turn_id, chatbot_id))
            return True

        async def whole_history_rewrite(*a, **kw):
            raise AssertionError("the turn cleaner must not rewrite the whole history")

        bot.conversation_memory.remove_turn = remove_turn
        bot.conversation_memory.update_history = whole_history_rewrite
        await mgr._clean_working_memory_turn("u", "alpha", "s", "t1")
        assert calls == [("u", "s", "t1", bot.memory_key_id)]
    finally:
        await runner.cleanup()
