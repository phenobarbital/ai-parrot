"""FEAT-886 M10 — turn bus setup: validation, wiring, dead letters, replay (real memory bus, real SQLite)."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path

import navigator_eventbus
import pytest
from navigator_eventbus import EventBus, EventEnvelope

from parrot import conf
from parrot.core.events.lifecycle import TraceContext
from parrot.core.events.lifecycle.events.memory import TurnCompletedEvent
from parrot.memory import ConversationTurn
from parrot.memory.persistence import TURN_COMPLETED_TOPIC, TurnPresentation
from parrot.storage.backends.sqlite import ConversationSQLiteBackend
from parrot.storage.chat import ChatStorage
from parrot.storage.errors import StorageUnavailableError
from parrot.storage.turn_bus import (
    SqliteDeadLetterStore,
    TurnPersistence,
    TurnPersistenceNotConfigured,
    _make_dlq_callback,
    replay_dead_letters,
    setup_turn_persistence,
    shutdown_turn_persistence,
    turn_persistence_configured,
)

pytestmark = pytest.mark.skipif(
    not hasattr(navigator_eventbus, "SqliteOutbox"),
    reason="navigator-eventbus >= 0.4.0 required (stale environment: run `uv sync`)")

USER, AGENT = "u1", "agent-a"


@pytest.fixture
async def backend(tmp_path):
    b = ConversationSQLiteBackend(path=str(tmp_path / "cold.db"))
    await b.initialize()
    yield b
    await b.close()


@pytest.fixture
def chat_storage(backend):
    storage = ChatStorage(redis_conversation=None, dynamodb=backend)  # hot tier absent: store_turn skips it
    storage._initialized = True
    return storage


def _event(turn_id: str = "t1", session: str = "s1") -> TurnCompletedEvent:
    turn = ConversationTurn(turn_id=turn_id, user_id=USER, user_message="hi", assistant_response="hello",
                            timestamp=datetime(2026, 11, 1, tzinfo=timezone.utc), sequence=1, chatbot_id="bot")
    return TurnCompletedEvent(trace_context=TraceContext.new_root(), agent_name=AGENT, chatbot_id="bot",
                              user_id=USER, session_id=session, turn=turn.to_dict(),
                              presentation=TurnPresentation(output="hello").model_dump())


async def _eventually(predicate, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if await predicate():
            return True
        await asyncio.sleep(0.02)
    return False


def _memory_bus(tmp_path, holder=None) -> EventBus:
    kwargs = dict(transport="memory", outbox=str(tmp_path / "outbox.db"), retry_attempts=3, retry_base_delay=0.0)
    if holder is not None:
        kwargs["on_dlq"] = _make_dlq_callback(holder)
    return EventBus(**kwargs)


def test_setup_requires_writable_outbox(monkeypatch, tmp_path):
    from parrot.storage import turn_bus

    monkeypatch.setattr(conf, "PARROT_TURN_BUS_REDIS_URL", "redis://localhost:6399/0", raising=False)
    for bad in (None, str(tmp_path / "missing"), str(tmp_path / "a-file")):
        if bad and bad.endswith("a-file"):
            (tmp_path / "a-file").write_text("x")
        monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", bad, raising=False)
        with pytest.raises(RuntimeError, match="PARROT_TURN_BUS_OUTBOX_DIR"):
            turn_bus._build_bus({})
    if os.geteuid() != 0:
        ro = tmp_path / "ro"
        ro.mkdir()
        ro.chmod(0o500)
        monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", str(ro), raising=False)
        try:
            with pytest.raises(RuntimeError, match="PARROT_TURN_BUS_OUTBOX_DIR"):
                turn_bus._build_bus({})
        finally:
            ro.chmod(0o700)


def test_setup_requires_redis_url(monkeypatch, tmp_path):
    from parrot.storage import turn_bus

    monkeypatch.setattr(conf, "PARROT_TURN_BUS_REDIS_URL", None, raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", str(tmp_path), raising=False)
    with pytest.raises(RuntimeError, match="PARROT_TURN_BUS_REDIS_URL"):
        turn_bus._build_bus({})


def test_unconfigured_bus_raises_not_configured(monkeypatch):
    from parrot.storage import turn_bus

    monkeypatch.setattr(conf, "PARROT_TURN_BUS_REDIS_URL", None, raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", None, raising=False)

    assert turn_persistence_configured() is False
    with pytest.raises(TurnPersistenceNotConfigured) as exc_info:
        turn_bus._build_bus({})
    assert isinstance(exc_info.value, RuntimeError)


@pytest.mark.parametrize("redis_configured,outbox_configured", [(True, False), (False, True)])
def test_partial_config_is_not_reported_as_unconfigured(monkeypatch, tmp_path, redis_configured, outbox_configured):
    from parrot.storage import turn_bus

    monkeypatch.setattr(
        conf,
        "PARROT_TURN_BUS_REDIS_URL",
        "redis://localhost:6399/0" if redis_configured else None,
        raising=False,
    )
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", str(tmp_path) if outbox_configured else None, raising=False)

    assert turn_persistence_configured() is True
    expected_message = "PARROT_TURN_BUS_OUTBOX_DIR" if redis_configured else "PARROT_TURN_BUS_REDIS_URL"
    with pytest.raises(RuntimeError, match=expected_message) as exc_info:
        turn_bus._build_bus({})
    assert not isinstance(exc_info.value, TurnPersistenceNotConfigured)


async def test_setup_unconfigured_attaches_nothing(monkeypatch, chat_storage):
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_REDIS_URL", None, raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", None, raising=False)

    with pytest.raises(TurnPersistenceNotConfigured):
        await setup_turn_persistence(chat_storage)
    assert chat_storage._deletion_publisher is None


async def test_bus_uses_isolated_stream_prefix(monkeypatch, tmp_path):
    from parrot.storage import turn_bus

    monkeypatch.setattr(conf, "PARROT_TURN_BUS_REDIS_URL", "redis://localhost:6399/0", raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_CHANNEL_PREFIX", "test:turns:", raising=False)
    bus = turn_bus._build_bus({})
    try:
        backend = bus.core._backend
        assert type(backend).__name__ == "RedisStreamsBackend"
        assert backend.stream_prefix == "test:turns:"  # NOT the library default "evb:stream:"
        # dedup keys are plain strings: under the stream prefix, SCAN-based stream discovery hits WRONGTYPE
        assert backend.dedup_prefix == "test:turns-dedup:"
        assert not backend.dedup_prefix.startswith(backend.stream_prefix)
        outbox_path = Path(str(bus.core._outbox._path))
        assert outbox_path.parent == Path(tmp_path) and outbox_path.name.endswith(f"-{os.getpid()}.db")
        assert bus.core._publish_only is False if hasattr(bus.core, "_publish_only") else True
    finally:
        await bus.close()


async def test_wiring_stores_published_turn(chat_storage, backend, tmp_path):
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert len(handle.subscription_ids) == 2
        await handle.publisher.publish(_event())

        async def stored():
            return bool(await backend.query_turns(USER, AGENT, "s1"))

        assert await _eventually(stored)
        assert [t["turn_id"] for t in await backend.query_turn_window(USER, AGENT, "s1", 5)] == ["t1"]
    finally:
        await shutdown_turn_persistence(handle)


async def test_deletion_event_reaches_cleanup_handler(chat_storage, backend, tmp_path):
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    cleaned = []

    async def cleaner(user, agent, session):
        cleaned.append((user, agent, session))

    chat_storage.register_memory_cleaner(cleaner)
    try:
        await chat_storage.delete_conversation(USER, "s1", AGENT)
        # once by the delete itself, once more by the handler that consumed the published deletion event

        async def twice():
            return len(cleaned) >= 2

        assert await _eventually(twice)
    finally:
        await shutdown_turn_persistence(handle)


async def test_retry_exhaustion_lands_in_dead_letters(backend, tmp_path):
    class _Down(ConversationSQLiteBackend):
        async def put_turn(self, *a, **kw):
            raise StorageUnavailableError("down")

    down = _Down(path=str(tmp_path / "down.db"))
    await down.initialize()
    storage = ChatStorage(redis_conversation=None, dynamodb=down)
    storage._initialized = True
    holder: dict = {}
    store = SqliteDeadLetterStore(tmp_path / "dead.db")
    holder["dlq"] = store
    handle = await setup_turn_persistence(storage, bus=_memory_bus(tmp_path, holder))
    handle.dlq = store
    try:
        await handle.publisher.publish(_event("dead-1"))

        async def dead():
            return bool(await store.pending())

        assert await _eventually(dead)
        [env] = await store.pending()
        assert env.payload["turn"]["turn_id"] == "dead-1"
    finally:
        await shutdown_turn_persistence(handle)
        await down.close()


async def test_replay_republishes_once_and_never_resurrects_a_deleted_session(chat_storage, backend, tmp_path):
    store = SqliteDeadLetterStore(tmp_path / "dead.db")
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    handle.dlq = store
    try:
        live = EventEnvelope(topic=TURN_COMPLETED_TOPIC, event_id="t-live",
                             payload=_event("t-live", "s-live").to_dict())
        dead = EventEnvelope(topic=TURN_COMPLETED_TOPIC, event_id="t-dead",
                             payload=_event("t-dead", "s-dead").to_dict())
        await store.add(live, attempts=3, error=RuntimeError("x"), subscriber_id="sub")
        await store.add(dead, attempts=3, error=RuntimeError("x"), subscriber_id="sub")
        await backend.put_tombstone(USER, AGENT, "s-dead")
        assert await replay_dead_letters(handle) == 2
        assert await replay_dead_letters(handle) == 0  # exactly once

        async def live_stored():
            return bool(await backend.query_turns(USER, AGENT, "s-live"))

        assert await _eventually(live_stored)
        await asyncio.sleep(0.2)
        assert await backend.query_turns(USER, AGENT, "s-dead") == []
    finally:
        await shutdown_turn_persistence(handle)


async def test_replay_requires_a_dead_letter_store(chat_storage, tmp_path):
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        with pytest.raises(RuntimeError):
            await replay_dead_letters(handle)
    finally:
        await shutdown_turn_persistence(handle)


async def test_shutdown_is_idempotent_and_keeps_files(chat_storage, tmp_path):
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    await shutdown_turn_persistence(handle)
    await shutdown_turn_persistence(handle)
    assert handle.subscription_ids == [] and (tmp_path / "outbox.db").exists()
    assert isinstance(handle, TurnPersistence)


async def test_replacement_worker_delivers_the_turn_a_dead_worker_outboxed(backend, chat_storage, tmp_path):
    """Process A outboxes a turn and dies before relay; process B (other PID) delivers it exactly once."""
    import socket
    from navigator_eventbus.outbox import SqliteOutbox
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    dead_file = tmp_path / f"{socket.gethostname()}-424242.db"
    dead = SqliteOutbox(dead_file)
    envelope = EventEnvelope(topic=TURN_COMPLETED_TOPIC, event_id="orphan-1", payload=_event("orphan-1").to_dict())
    await dead.append(envelope)
    await dead.close()  # the owner "died": its lock is released, the row is still pending

    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 1

        async def stored():
            return bool(await backend.query_turns(USER, AGENT, "s1"))

        assert await _eventually(stored)
        assert len(await backend.query_turns(USER, AGENT, "s1")) == 1
        assert not dead_file.exists()  # drained and removed
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 0
    finally:
        await shutdown_turn_persistence(handle)


async def test_live_workers_outbox_is_never_drained(chat_storage, tmp_path):
    import socket
    from navigator_eventbus.outbox import SqliteOutbox
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    live_file = tmp_path / f"{socket.gethostname()}-777777.db"
    live = SqliteOutbox(live_file)  # holds the exclusive lock, like a running worker
    await live.append(EventEnvelope(topic=TURN_COMPLETED_TOPIC, event_id="mine", payload=_event("mine").to_dict()))
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 0
        assert live_file.exists()
    finally:
        await shutdown_turn_persistence(handle)
        await live.close()


def _host_file(tmp_path, pid: int):
    import socket

    return tmp_path / f"{socket.gethostname()}-{pid}.db"


async def _dead_outbox(tmp_path, pid, ids, *, nack_future=False):
    import time
    from navigator_eventbus.outbox import SqliteOutbox

    path = _host_file(tmp_path, pid)
    outbox = SqliteOutbox(path)
    for tid in ids:
        env = EventEnvelope(topic=TURN_COMPLETED_TOPIC, event_id=tid, payload=_event(tid).to_dict())
        await outbox.append(env)
        if nack_future:  # the relay had failed: the row sits in retry backoff
            await outbox.nack(tid, error="relay failed", next_try_at=time.time() + 3600)
    await outbox.close()
    return path


async def _outbox_file(path, ids):
    from navigator_eventbus.outbox import SqliteOutbox

    outbox = SqliteOutbox(path)
    for tid in ids:
        await outbox.append(EventEnvelope(topic=TURN_COMPLETED_TOPIC, event_id=tid, payload=_event(tid).to_dict()))
    return outbox


async def test_another_hostnames_outbox_is_drained_and_removed(backend, chat_storage, tmp_path):
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    path = tmp_path / "replaced-pod-abc-4242.db"
    await (await _outbox_file(path, ["h1", "h2"])).close()
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 2

        async def stored():
            return len(await backend.query_turns(USER, AGENT, "s1")) == 2

        assert await _eventually(stored)
        assert not path.exists()
    finally:
        await shutdown_turn_persistence(handle)


async def test_a_live_owners_outbox_under_another_hostname_is_skipped(chat_storage, tmp_path):
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    path = tmp_path / "other-host-5555.db"
    live = await _outbox_file(path, ["live1"])  # holds the exclusive flock
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 0
        assert path.exists()
    finally:
        await shutdown_turn_persistence(handle)
        await live.close()
    from parrot.storage.turn_bus import _count_outbox_rows

    assert _count_outbox_rows(path) == 1  # untouched


async def test_own_exact_file_is_skipped_but_same_pid_other_hostname_is_drained(backend, chat_storage, tmp_path):
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    own = _host_file(tmp_path, 31337)
    foreign = tmp_path / "another-host-31337.db"  # same pid, different hostname
    own_box = await _outbox_file(own, ["mine"])
    await own_box.close()  # unlocked, so only the exact-name rule can protect it
    await (await _outbox_file(foreign, ["theirs"])).close()
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=31337) == 1
        assert own.exists()
        assert not foreign.exists()
    finally:
        await shutdown_turn_persistence(handle)


async def test_rows_in_retry_backoff_are_delivered_and_the_file_removed(backend, chat_storage, tmp_path):
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    path = await _dead_outbox(tmp_path, 515151, ["b1", "b2", "b3"], nack_future=True)
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 3

        async def stored():
            return len(await backend.query_turns(USER, AGENT, "s1")) == 3

        assert await _eventually(stored)
        assert not path.exists()
    finally:
        await shutdown_turn_persistence(handle)


async def test_a_failing_publish_keeps_the_file_and_the_rows(chat_storage, tmp_path):
    import sqlite3
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    path = await _dead_outbox(tmp_path, 525252, ["f1", "f2"], nack_future=True)
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))

    async def boom(envelope):
        raise RuntimeError("bus down")

    real = handle.bus.core.publish
    handle.bus.core.publish = boom
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 0
    finally:
        handle.bus.core.publish = real
        await shutdown_turn_persistence(handle)
    assert path.exists()
    assert sqlite3.connect(str(path)).execute("SELECT COUNT(*) FROM evb_outbox").fetchone()[0] == 2  # nothing acked


async def test_a_corrupt_file_and_a_partial_failure_do_not_abort_recovery(backend, chat_storage, tmp_path):
    import sqlite3
    from parrot.storage.turn_bus import recover_abandoned_outboxes

    corrupt = _host_file(tmp_path, 535353)
    corrupt.write_bytes(b"this is not a sqlite database at all" * 40)
    partial = await _dead_outbox(tmp_path, 545454, ["p1", "p2"])
    good = await _dead_outbox(tmp_path, 555555, ["ok1"])
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    real = handle.bus.core.publish

    async def flaky(envelope):
        if envelope.event_id == "p2":
            raise RuntimeError("only this one fails")
        await real(envelope)

    handle.bus.core.publish = flaky
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 2  # p1 + ok1
    finally:
        handle.bus.core.publish = real
    try:
        async def stored():
            return len(await backend.query_turns(USER, AGENT, "s1")) == 2

        assert await _eventually(stored)
    finally:
        await shutdown_turn_persistence(handle)
    assert corrupt.exists() and partial.exists() and not good.exists()
    left = [r[0] for r in sqlite3.connect(str(partial)).execute("SELECT event_id FROM evb_outbox").fetchall()]
    assert left == ["p2"]  # the envelope whose publish raised was never acked


@pytest.fixture(scope="module")
def redis_url_module(tmp_path_factory):
    import shutil
    import socket
    import subprocess
    import time

    binary = shutil.which("redis-server")
    if not binary:
        pytest.skip("redis-server not installed")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([binary, "--port", str(port), "--save", "", "--appendonly", "no",
                             "--dir", str(tmp_path_factory.mktemp("redis"))],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.skip("redis-server did not start")
    yield f"redis://127.0.0.1:{port}/0"
    proc.terminate()
    proc.wait(timeout=5)


async def test_setup_turn_persistence_itself_drains_abandoned_outboxes(
        backend, chat_storage, tmp_path, monkeypatch, redis_url_module):
    """Goes through setup_turn_persistence (owning the bus): removing its recovery call must fail this test."""
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_REDIS_URL", redis_url_module, raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_CHANNEL_PREFIX", "wiring:turns:", raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_DLQ_DSN", None, raising=False)
    path = await _dead_outbox(tmp_path, 565656, ["w1"], nack_future=True)
    handle = await setup_turn_persistence(chat_storage)
    try:
        async def stored():
            return len(await backend.query_turns(USER, AGENT, "s1")) == 1

        assert await _eventually(stored, timeout=8.0)
        assert not path.exists()
    finally:
        await shutdown_turn_persistence(handle)


async def test_recovery_loads_bounded_batches_not_the_whole_file(chat_storage, tmp_path, monkeypatch):
    import parrot.storage.turn_bus as tb

    path = await _dead_outbox(tmp_path, 535353, [f"k{i}" for i in range(5)], nack_future=True)
    monkeypatch.setattr(tb, "RECOVERY_BATCH_SIZE", 2)
    sizes = []
    real = tb._read_outbox_rows

    def spy(*a, **kw):
        rows = real(*a, **kw)
        sizes.append(len(rows))
        return rows

    monkeypatch.setattr(tb, "_read_outbox_rows", spy)
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await tb.recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 5
    finally:
        await shutdown_turn_persistence(handle)
    assert max(sizes) <= 2 and sum(sizes) == 5  # never more than a batch in memory
    assert not path.exists()


async def test_a_failing_row_does_not_loop_forever_across_batches(chat_storage, tmp_path, monkeypatch):
    import parrot.storage.turn_bus as tb

    path = await _dead_outbox(tmp_path, 545454, [f"x{i}" for i in range(4)], nack_future=True)
    monkeypatch.setattr(tb, "RECOVERY_BATCH_SIZE", 1)
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))

    async def boom(envelope):
        raise RuntimeError("bus down")

    real = handle.bus.core.publish
    handle.bus.core.publish = boom
    try:
        assert await asyncio.wait_for(tb.recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()), 10) == 0
    finally:
        handle.bus.core.publish = real
        await shutdown_turn_persistence(handle)
    assert path.exists()


async def test_the_files_are_removed_while_the_outbox_lock_is_still_held(chat_storage, tmp_path, monkeypatch):
    from navigator_eventbus.outbox import SqliteOutbox
    import parrot.storage.turn_bus as tb

    path = await _dead_outbox(tmp_path, 555555, ["l1"])
    existed_at_close = []
    real_close = SqliteOutbox.close

    async def close(self):
        if self._path == path:
            existed_at_close.append(path.exists())  # the lock is released by THIS call
        return await real_close(self)

    monkeypatch.setattr(SqliteOutbox, "close", close)
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await tb.recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 1
    finally:
        await shutdown_turn_persistence(handle)
    assert existed_at_close == [False]


async def test_an_outbox_left_by_a_worker_killed_with_sigkill_is_drained(backend, chat_storage, tmp_path):
    """A real second process appends rows (WAL + SHM + lock present) and is SIGKILLed: nothing was closed cleanly."""
    import json
    import signal
    import socket
    import subprocess
    import sys
    import textwrap

    from parrot.storage.turn_bus import recover_abandoned_outboxes

    envelopes = [EventEnvelope(topic=TURN_COMPLETED_TOPIC, event_id=f"kill-{i}",
                               payload=_event(f"kill-{i}").to_dict()).to_dict() for i in range(3)]
    payload = tmp_path / "envelopes.json"
    payload.write_text(json.dumps(envelopes))
    script = tmp_path / "worker.py"
    script.write_text(textwrap.dedent("""
        import asyncio, json, os, socket, sys
        from navigator_eventbus import EventEnvelope
        from navigator_eventbus.outbox import SqliteOutbox

        async def main():
            outbox = SqliteOutbox(os.path.join(sys.argv[1], f"{socket.gethostname()}-{os.getpid()}.db"))
            for raw in json.load(open(sys.argv[2])):
                await outbox.append(EventEnvelope.from_dict(raw))
            print("ready", flush=True)
            await asyncio.sleep(120)  # never closes the outbox

        asyncio.run(main())
    """))
    proc = subprocess.Popen([sys.executable, str(script), str(tmp_path), str(payload)], stdout=subprocess.PIPE,
                            text=True)
    try:
        assert proc.stdout.readline().strip() == "ready"
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    dead = tmp_path / f"{socket.gethostname()}-{proc.pid}.db"
    assert dead.exists() and Path(f"{dead}-wal").exists()  # an unclean death: WAL left behind
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()) == 3

        async def stored():
            return len(await backend.query_turns(USER, AGENT, "s1")) == 3

        assert await _eventually(stored)
    finally:
        await shutdown_turn_persistence(handle)
    for suffix in ("", ".lock", "-wal", "-shm"):
        assert not Path(f"{dead}{suffix}").exists(), suffix


async def test_an_undecodable_row_is_skipped_across_batches_and_keeps_the_file(chat_storage, tmp_path, monkeypatch):
    import sqlite3
    import parrot.storage.turn_bus as tb

    path = await _dead_outbox(tmp_path, 565656, ["u1", "u2", "u3"], nack_future=True)
    conn = sqlite3.connect(str(path))
    conn.execute("UPDATE evb_outbox SET envelope='{not json' WHERE event_id='u1'")
    conn.commit()
    conn.close()
    monkeypatch.setattr(tb, "RECOVERY_BATCH_SIZE", 1)
    handle = await setup_turn_persistence(chat_storage, bus=_memory_bus(tmp_path))
    try:
        assert await asyncio.wait_for(tb.recover_abandoned_outboxes(handle.bus, tmp_path, own_pid=os.getpid()), 10) == 2
    finally:
        await shutdown_turn_persistence(handle)
    left = sqlite3.connect(str(path)).execute("SELECT event_id FROM evb_outbox").fetchall()
    assert left == [("u1",)]  # only the undecodable row stays, and the file with it
