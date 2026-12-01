"""FEAT-886 AC "Outbox durability", end to end over a real Redis Stream (issue:0bfb807bbed0).

Worker A is a real child process. It publishes one turn through ``BusTurnPublisher`` on the production bus
(``turn_bus._build_bus``: ``RedisStreamsBackend`` plus a ``SqliteOutbox`` named ``<hostname>-<pid>.db``) while its
Redis is unreachable, so the relay never succeeds, and then it dies by SIGKILL. Worker B is
``setup_turn_persistence`` owning its bus against the real Redis. Its startup recovery must put A's turn on the
Redis Stream and into ``ChatStorage`` exactly once, and remove A's files.

Needs ``TEST_REDIS_URL`` naming a dedicated database (> 3). Without it, or when nothing answers, the test SKIPS:
that is an environmental skip, not a pass. Every key under the per-test stream prefix is deleted afterwards.
"""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import sqlite3
import sys
import textwrap
import uuid
from pathlib import Path
from typing import AsyncIterator, List
from urllib.parse import urlparse

import navigator_eventbus
import pytest

from parrot import conf
from parrot.memory.persistence import turn_event_id
from parrot.storage.backends.sqlite import ConversationSQLiteBackend
from parrot.storage.chat import ChatStorage
from parrot.storage.turn_bus import recover_abandoned_outboxes, setup_turn_persistence, shutdown_turn_persistence

REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
USER, AGENT, SESSION, TURN_ID = "u1", "agent-a", "s1", "restart-1"

pytestmark = pytest.mark.skipif(
    not hasattr(navigator_eventbus, "SqliteOutbox"),
    reason="navigator-eventbus >= 0.4.0 required (stale environment: run `uv sync`)",
)

#: Worker A. It never closes its bus or outbox: only SIGKILL ends it, so the WAL is left behind.
WORKER_A = textwrap.dedent("""
    import asyncio
    import sys
    from datetime import datetime, timezone


    async def main(dead_url: str, outbox_dir: str, prefix: str, user: str, agent: str, session: str, turn_id: str):
        from parrot import conf
        from parrot.core.events.lifecycle import TraceContext
        from parrot.core.events.lifecycle.events.memory import TurnCompletedEvent
        from parrot.memory import ConversationTurn
        from parrot.memory.persistence import BusTurnPublisher, TurnPresentation
        from parrot.storage import turn_bus

        conf.PARROT_TURN_BUS_REDIS_URL = dead_url
        conf.PARROT_TURN_BUS_OUTBOX_DIR = outbox_dir
        conf.PARROT_TURN_BUS_CHANNEL_PREFIX = prefix
        bus = turn_bus._build_bus({})
        turn = ConversationTurn(turn_id=turn_id, user_id=user, user_message="hi", assistant_response="hello",
                                timestamp=datetime(2026, 11, 1, tzinfo=timezone.utc), sequence=1, chatbot_id="bot")
        event = TurnCompletedEvent(trace_context=TraceContext.new_root(), agent_name=agent, chatbot_id="bot",
                                   user_id=user, session_id=session, turn=turn.to_dict(),
                                   presentation=TurnPresentation(output="hello").model_dump())
        await BusTurnPublisher(bus).publish(event)  # returns once the outbox row is written
        print("ready", flush=True)
        await asyncio.sleep(300)


    asyncio.run(main(*sys.argv[1:8]))
    """)


def _redis_db(url: str) -> int:
    path = urlparse(url).path.strip("/")
    return int(path) if path.isdigit() else 0


async def _redis_answers(url: str) -> bool:
    from redis.asyncio import Redis

    client = Redis.from_url(url, socket_connect_timeout=2)
    try:
        return bool(await asyncio.wait_for(client.ping(), timeout=2))
    except Exception:  # noqa: BLE001 - unreachable for any reason is a skip
        return False
    finally:
        await client.aclose()


def _dead_redis_url() -> str:
    """A Redis URL on a local port nothing listens on: worker A's Redis is down."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"redis://127.0.0.1:{port}/0"


def _pending_event_ids(path: Path) -> List[str]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        return [row[0] for row in conn.execute("SELECT event_id FROM evb_outbox ORDER BY rowid")]
    finally:
        conn.close()


async def _eventually(predicate, timeout: float = 15.0) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if await predicate():
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.fixture
async def redis_prefix() -> AsyncIterator[str]:
    """A per-test stream prefix on ``TEST_REDIS_URL``; every key under it is deleted afterwards."""
    if not REDIS_URL:
        pytest.skip("TEST_REDIS_URL not set: ENVIRONMENTAL SKIP, not a pass")
    if _redis_db(REDIS_URL) <= 3:
        pytest.fail(f"TEST_REDIS_URL must name a dedicated test database (> 3), got {REDIS_URL}")
    if not await _redis_answers(REDIS_URL):
        pytest.skip(f"nothing answers at TEST_REDIS_URL ({REDIS_URL}): ENVIRONMENTAL SKIP, not a pass")
    from redis.asyncio import Redis

    prefix = f"outboxrestart_{uuid.uuid4().hex[:10]}:turns:"
    yield prefix
    client = Redis.from_url(REDIS_URL)
    try:
        keys = [key async for key in client.scan_iter(match=f"{prefix}*")]
        if keys:
            await client.delete(*keys)
    finally:
        await client.aclose()


@pytest.fixture
async def backend(tmp_path) -> AsyncIterator[ConversationSQLiteBackend]:
    b = ConversationSQLiteBackend(path=str(tmp_path / "cold.db"))
    await b.initialize()
    yield b
    await b.close()


async def _start_worker_a(outbox_dir: Path, prefix: str, stderr_path: Path) -> asyncio.subprocess.Process:
    script = outbox_dir.parent / "worker_a.py"
    script.write_text(WORKER_A)
    with stderr_path.open("wb") as stderr:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(script),
            _dead_redis_url(),
            str(outbox_dir),
            prefix,
            USER,
            AGENT,
            SESSION,
            TURN_ID,
            stdout=asyncio.subprocess.PIPE,
            stderr=stderr,
        )

    async def ready() -> None:
        while True:  # navconfig may print a banner first: wait for our own line
            line = await proc.stdout.readline()
            if not line:
                raise AssertionError(f"worker A exited before publishing:\n{stderr_path.read_text()[-4000:]}")
            if line.strip() == b"ready":
                return

    try:
        await asyncio.wait_for(ready(), timeout=120)
    except BaseException:
        proc.kill()
        await proc.wait()
        raise
    return proc


async def test_a_turn_outboxed_by_a_sigkilled_worker_reaches_the_redis_stream_after_restart(
    backend, redis_prefix, tmp_path, monkeypatch
):
    """Redis down at publish time, worker killed before any relay: the replacement delivers the turn exactly once."""
    outbox_dir = tmp_path / "outboxes"
    outbox_dir.mkdir()
    proc = await _start_worker_a(outbox_dir, redis_prefix, tmp_path / "worker_a.stderr")
    event_id = turn_event_id(AGENT, USER, SESSION, TURN_ID)
    dead = outbox_dir / f"{socket.gethostname()}-{proc.pid}.db"
    try:
        assert _pending_event_ids(dead) == [event_id]  # outboxed, never relayed: its Redis is down
    finally:
        proc.send_signal(signal.SIGKILL)
        await proc.wait()
    assert proc.returncode == -signal.SIGKILL
    assert Path(f"{dead}-wal").exists()  # an unclean death: nothing was closed
    assert _pending_event_ids(dead) == [event_id]  # the row survived the kill

    monkeypatch.setattr(conf, "PARROT_TURN_BUS_REDIS_URL", REDIS_URL, raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_OUTBOX_DIR", str(outbox_dir), raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_CHANNEL_PREFIX", redis_prefix, raising=False)
    monkeypatch.setattr(conf, "PARROT_TURN_BUS_DLQ_DSN", None, raising=False)
    storage = ChatStorage(redis_conversation=None, dynamodb=backend)  # hot tier absent: store_turn skips it
    storage._initialized = True
    handle = await setup_turn_persistence(storage)  # worker B: owns its bus, recovers at startup
    try:

        async def stored() -> bool:
            return len(await backend.query_turns(USER, AGENT, SESSION)) == 1

        assert await _eventually(stored)
        assert [t["turn_id"] for t in await backend.query_turns(USER, AGENT, SESSION)] == [TURN_ID]

        from redis.asyncio import Redis

        client = Redis.from_url(REDIS_URL)
        try:
            streams = [key async for key in client.scan_iter(match=f"{redis_prefix}*", _type="STREAM")]
            entries = [entry for key in streams for entry in await client.xrange(key)]
        finally:
            await client.aclose()
        on_stream = [fields for _, fields in entries if any(event_id.encode() in v for v in fields.values())]
        assert len(on_stream) == 1  # it went through the real Redis Stream, once

        for suffix in ("", ".lock", "-wal", "-shm"):
            assert not Path(f"{dead}{suffix}").exists(), suffix  # drained, then removed
        assert await recover_abandoned_outboxes(handle.bus, outbox_dir) == 0
        await asyncio.sleep(0.5)  # room for a (wrong) second delivery through the stream consumer
        assert len(await backend.query_turns(USER, AGENT, SESSION)) == 1
    finally:
        await shutdown_turn_persistence(handle)
