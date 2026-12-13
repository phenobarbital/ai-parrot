"""Application-level turn bus: Redis Streams + durable outbox + dead letters (FEAT-886 M10).

Builds the dedicated bus that carries ``conversation.turn.completed`` to ``ChatStorage``,
subscribes the storage handlers and tears everything down. Mirrors ``observability/fanout.py``
but is a SEPARATE bus and is not publish-only: it consumes.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from navconfig.logging import logging
from navigator_eventbus import DLQHandler, EventBus, EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend
from navigator_eventbus.outbox import OutboxLockedError, SqliteOutbox

from parrot import conf
from parrot.memory.persistence import CONVERSATION_DELETED_TOPIC, TURN_COMPLETED_TOPIC, BusTurnPublisher
from parrot.storage.chat import ChatStorage

logger = logging.getLogger("parrot.storage.turn_bus")


@dataclass
class TurnPersistence:
    """Handle returned by :func:`setup_turn_persistence`.

    Attributes:
        bus: The turn ``EventBus``.
        publisher: The ``BusTurnPublisher`` bots publish through.
        subscription_ids: ``bus.core`` subscription ids (turn + deletion handlers).
        dlq: A ``DLQHandler`` (Postgres) or a ``SqliteDeadLetterStore``; ``None`` for an injected bus.
    """

    bus: Any
    publisher: BusTurnPublisher
    subscription_ids: List[str]
    dlq: Optional[Any] = None


class TurnPersistenceNotConfigured(RuntimeError):
    """Neither ``PARROT_TURN_BUS_REDIS_URL`` nor ``PARROT_TURN_BUS_OUTBOX_DIR`` is set: turn persistence is disabled."""


def _setting(name: str) -> Optional[str]:
    """Read a ``parrot.conf`` setting at call time (tests monkeypatch the module attribute)."""
    value = getattr(conf, name, None)
    return str(value) if value not in (None, "") else None


def turn_persistence_configured() -> bool:
    """Return whether either turn-persistence setting is configured."""
    return bool(_setting("PARROT_TURN_BUS_REDIS_URL") or _setting("PARROT_TURN_BUS_OUTBOX_DIR"))


def _resolve_outbox_dir() -> Path:
    """Return the validated writable outbox directory.

    Raises:
        RuntimeError: ``PARROT_TURN_BUS_OUTBOX_DIR`` is unset, not a directory or not writable.
    """
    configured = _setting("PARROT_TURN_BUS_OUTBOX_DIR")
    if not configured:
        raise RuntimeError("PARROT_TURN_BUS_OUTBOX_DIR is required when turn persistence is enabled")
    directory = Path(configured).expanduser()
    if not directory.is_dir() or not os.access(directory, os.W_OK):
        raise RuntimeError(f"PARROT_TURN_BUS_OUTBOX_DIR is not a writable directory: {directory}")
    return directory


class SqliteDeadLetterStore:
    """Local, durable dead-letter store for retry-exhausted envelopes (spec §8 Q15).

    ``SqliteOutbox`` keeps no dead letters, and ``DLQHandler`` without a DSN persists nothing, so
    envelopes whose handler exhausted its retries are kept here until replayed. One file per host.
    """

    _DDL = (
        "CREATE TABLE IF NOT EXISTS turn_dead_letters ("
        " event_id TEXT PRIMARY KEY, topic TEXT NOT NULL, envelope TEXT NOT NULL, attempts INTEGER NOT NULL,"
        " error TEXT NOT NULL, subscriber_id TEXT, failed_at REAL NOT NULL, replayed_at REAL)"
    )

    def __init__(self, path: Path) -> None:
        self._path = path
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(self._DDL)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self._path), timeout=10)

    def _add_sync(self, envelope: EventEnvelope, attempts: int, error: BaseException, subscriber_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO turn_dead_letters (event_id, topic, envelope, attempts, error, subscriber_id, failed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(event_id) DO UPDATE SET attempts=excluded.attempts, error=excluded.error,"
                " failed_at=excluded.failed_at, replayed_at=NULL",
                (envelope.event_id, envelope.topic, json.dumps(envelope.to_dict(), default=str), attempts,
                 f"{type(error).__name__}: {error}", subscriber_id, time.time()),
            )

    async def add(self, envelope: EventEnvelope, *, attempts: int, error: BaseException, subscriber_id: str) -> None:
        """Persist (or re-open) a dead letter; a replayed envelope that fails again becomes pending again."""
        await asyncio.to_thread(self._add_sync, envelope, attempts, error, subscriber_id)

    def _pending_sync(self, since: Optional[datetime]) -> List[EventEnvelope]:
        sql = "SELECT event_id, envelope FROM turn_dead_letters WHERE replayed_at IS NULL"
        params: tuple = ()
        if since is not None:
            sql += " AND failed_at >= ?"
            params = (since.timestamp(),)
        with self._connect() as conn:
            rows = conn.execute(sql + " ORDER BY failed_at", params).fetchall()
        envelopes: List[EventEnvelope] = []
        for event_id, raw in rows:
            try:
                envelopes.append(EventEnvelope.from_dict(json.loads(raw)))
            except Exception:  # noqa: BLE001 - never log the payload
                logger.error("dead letter %s could not be rebuilt; left pending", event_id)
        return envelopes

    async def pending(self, since: Optional[datetime] = None) -> List[EventEnvelope]:
        """Un-replayed envelopes (optionally ``failed_at >= since``), oldest first."""
        return await asyncio.to_thread(self._pending_sync, since)

    def _mark_sync(self, event_id: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE turn_dead_letters SET replayed_at=? WHERE event_id=?", (time.time(), event_id))

    async def mark_replayed(self, event_id: str) -> None:
        """Mark a dead letter as replayed (kept for audit, not deleted)."""
        await asyncio.to_thread(self._mark_sync, event_id)

    async def close(self) -> None:
        """No persistent connection is held; present for handle symmetry."""


def _make_dlq_callback(holder: Dict[str, Any]) -> Callable[..., Any]:
    """Late-bound ``on_dlq`` for ``BusCore``: the DLQ object only exists after the bus does."""

    async def _on_dlq(envelope: EventEnvelope, *, attempts: int, error: BaseException, subscriber_id: str) -> None:
        logger.error("turn bus dead letter: event_id=%s topic=%s attempts=%s", envelope.event_id, envelope.topic, attempts)
        dlq = holder.get("dlq")
        if dlq is None:
            logger.error("dead letter %s arrived before the DLQ was bound", envelope.event_id)
            return
        if isinstance(dlq, DLQHandler):
            await dlq.on_dlq(envelope, attempts=attempts, error=error, subscriber_id=subscriber_id)
        else:
            await dlq.add(envelope, attempts=attempts, error=error, subscriber_id=subscriber_id)

    return _on_dlq


def turn_dedup_prefix(stream_prefix: str) -> str:
    """Return the dedup key prefix for *stream_prefix*, outside the ``<stream_prefix>*`` namespace.

    ``RedisStreamsBackend`` discovers its streams with ``SCAN <stream_prefix>*`` and runs ``XGROUP CREATE`` on every
    match, so a dedup key (a plain string) stored under the stream prefix fails the consumer with ``WRONGTYPE``.

    Args:
        stream_prefix: The stream key prefix, e.g. ``"parrot:turns:"``.

    Returns:
        A sibling prefix that no ``<stream_prefix>*`` pattern matches, e.g. ``"parrot:turns-dedup:"``.
    """
    return f"{stream_prefix.rstrip(':')}-dedup:"


def _build_bus(holder: Dict[str, Any]) -> EventBus:
    """Build the consuming Streams bus with its durable outbox (explicit backend: ``channel_prefix`` is ignored)."""
    if not turn_persistence_configured():
        raise TurnPersistenceNotConfigured(
            "turn persistence is not configured (PARROT_TURN_BUS_REDIS_URL and PARROT_TURN_BUS_OUTBOX_DIR are unset)"
        )
    redis_url = _setting("PARROT_TURN_BUS_REDIS_URL")
    if not redis_url:
        raise RuntimeError("PARROT_TURN_BUS_REDIS_URL is required when turn persistence is enabled")
    outbox = _resolve_outbox_dir() / f"{socket.gethostname()}-{os.getpid()}.db"
    prefix = _setting("PARROT_TURN_BUS_CHANNEL_PREFIX") or "parrot:turns:"
    backend = RedisStreamsBackend(
        redis_url, stream_prefix=prefix, dedup_prefix=turn_dedup_prefix(prefix), group="parrot-turns"
    )
    return EventBus(
        backend=backend,
        outbox=str(outbox),
        default_backpressure="block",
        on_dlq=_make_dlq_callback(holder),
    )


async def _attach_dlq(bus: Any, holder: Dict[str, Any]) -> Any:
    """Choose Postgres ``DLQHandler`` (DSN set) or the local ``SqliteDeadLetterStore`` and bind it to the callback."""
    dsn = _setting("PARROT_TURN_BUS_DLQ_DSN")
    if dsn:
        dlq: Any = DLQHandler(bus, dsn=dsn)
        await dlq.ensure_table()
    else:
        dlq = SqliteDeadLetterStore(_resolve_outbox_dir() / f"{socket.gethostname()}-dead-letters.db")
        logger.info("PARROT_TURN_BUS_DLQ_DSN is unset: exhausted envelopes are retained in a local SQLite dead-letter store")
    holder["dlq"] = dlq
    return dlq


#: Rows loaded into memory at once while draining an abandoned outbox (the file may hold a million rows).
RECOVERY_BATCH_SIZE = 200


def _read_outbox_rows(path: Path, after_rowid: int = 0, limit: int = RECOVERY_BATCH_SIZE) -> List[Tuple[int, str, str]]:
    """The next ``limit`` pending ``(rowid, event_id, envelope_json)`` after ``after_rowid`` (insertion order),
    whatever their retry deadline. Keyset-paginated: a row that stays (failed publish) never repeats."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        return conn.execute(
            "SELECT rowid, event_id, envelope FROM evb_outbox WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (after_rowid, limit),
        ).fetchall()
    finally:
        conn.close()


def _count_outbox_rows(path: Path) -> int:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM evb_outbox").fetchone()[0])
    finally:
        conn.close()


async def _drain_one_outbox(bus: Any, old: SqliteOutbox, path: Path) -> Tuple[int, bool]:
    """Re-publish every pending row of ``old``; returns ``(republished, fully_drained)``. Never raises."""
    recovered = 0
    try:
        cursor = 0
        stop = False
        while not stop:
            rows = await asyncio.to_thread(_read_outbox_rows, path, cursor, RECOVERY_BATCH_SIZE)
            if not rows:
                break
            for rowid, event_id, raw in rows:
                cursor = rowid
                try:
                    envelope = EventEnvelope.from_dict(json.loads(raw))
                except Exception:  # noqa: BLE001 - never log the payload
                    logger.error("abandoned outbox %s: row %s is undecodable; file kept", path.name, event_id)
                    continue
                try:
                    await bus.core.publish(envelope)
                except Exception as exc:  # noqa: BLE001
                    logger.error("abandoned outbox %s: publishing %s failed (%s); file kept", path.name, event_id,
                                 type(exc).__name__)
                    stop = True  # the row stays pending: it was NOT acked
                    break
                try:
                    await old.ack(event_id)
                except Exception as exc:  # noqa: BLE001
                    logger.error("abandoned outbox %s: ack of %s failed (%s); file kept", path.name, event_id,
                                 type(exc).__name__)
                    stop = True
                    break
                recovered += 1
        remaining = await asyncio.to_thread(_count_outbox_rows, path)
    except Exception as exc:  # noqa: BLE001 - a corrupt file must not abort startup
        logger.error("abandoned outbox %s could not be drained (%s); file kept", path.name, type(exc).__name__)
        return recovered, False
    return recovered, remaining == 0


async def recover_abandoned_outboxes(bus: Any, directory: Path, *, own_pid: Optional[int] = None) -> int:
    """Drain the outboxes of dead workers into ``bus`` (a replacement pod has a new hostname and PID).

    Every ``<any-hostname>-<pid>.db`` in ``directory`` is a candidate, except this process's own file
    (``<own hostname>-<own pid>.db``, skipped by exact name: PIDs repeat across hosts) and dead-letter files.
    Each candidate is opened through ``SqliteOutbox``, which takes the exclusive non-blocking ``flock``: a file
    whose owner is still alive raises ``OutboxLockedError`` and is skipped, so two relays never share one file.
    This relies on ``flock`` working across hosts on the shared volume (Linux NFSv4/EFS emulates it with POSIX
    locks); if it did not, the worst case is a duplicate delivery, which the bus dedup and the
    upsert-by-turn-id handlers already tolerate. EVERY pending row is
    re-published through ``bus.core.publish`` (including rows still in retry backoff; the bus dedups on
    ``event_id`` and the handlers upsert by turn id, so a crash between publish and ack only duplicates a
    delivery that is already idempotent) and acknowledged in the old file only after its publish succeeded.
    A file is removed only when it holds no pending row; a failing or corrupt file is kept, logged, and the
    remaining files are still drained.

    Returns:
        The number of envelopes re-published.
    """
    own_name = f"{socket.gethostname()}-{own_pid if own_pid is not None else os.getpid()}.db"
    pattern = re.compile(r"^.+-\d+\.db$")
    recovered = 0
    for path in sorted(directory.glob("*.db")):
        if not pattern.match(path.name) or path.name == own_name:
            continue
        try:
            old = SqliteOutbox(path)
        except OutboxLockedError:
            continue  # a live worker owns it
        except Exception as exc:  # noqa: BLE001 - a corrupt file must not abort startup
            logger.error("abandoned outbox %s could not be opened (%s); file kept", path.name, type(exc).__name__)
            continue
        try:
            count, drained = await _drain_one_outbox(bus, old, path)
            recovered += count
            if drained:
                # Unlink WHILE the exclusive file lock is still held (``old.close()`` releases it): a worker that
                # reused ``<host>-<pid>.db`` meanwhile could never have its live file removed under it.
                for leftover in (path, Path(f"{path}.lock"), Path(f"{path}-wal"), Path(f"{path}-shm")):
                    leftover.unlink(missing_ok=True)
        finally:
            await old.close()
    if recovered:
        logger.warning("recovered %d turn event(s) from abandoned outboxes", recovered)
    return recovered


async def setup_turn_persistence(chat_storage: ChatStorage, *, bus: Any = None) -> TurnPersistence:
    """Build (or accept) the turn bus and subscribe ``ChatStorage``.

    Args:
        chat_storage: The initialised ``ChatStorage``.
        bus: An existing ``EventBus`` (tests / hosts that own their bus); its DLQ is then the caller's.

    Returns:
        A :class:`TurnPersistence` handle.

    Raises:
        TurnPersistenceNotConfigured: Neither turn-persistence setting is configured.
        RuntimeError: Redis URL or outbox directory is unset / unusable (bus not built).
    """
    holder: Dict[str, Any] = {}
    owns_bus = bus is None
    bus = bus if bus is not None else _build_bus(holder)
    dlq = await _attach_dlq(bus, holder) if owns_bus else None
    ids = [
        bus.core.subscribe(TURN_COMPLETED_TOPIC, chat_storage.handle_turn_completed),
        bus.core.subscribe(CONVERSATION_DELETED_TOPIC, chat_storage.handle_conversation_deleted),
    ]

    async def _publish_deletion(topic: str, payload: Dict[str, Any]) -> None:
        await bus.core.publish(EventEnvelope(topic=topic, payload=payload, source="chat-storage"))

    chat_storage.attach_deletion_publisher(_publish_deletion)
    await bus.connect()
    if owns_bus:
        try:
            await recover_abandoned_outboxes(bus, _resolve_outbox_dir())
        except Exception as exc:  # noqa: BLE001 - recovery must never block startup
            logger.error("outbox recovery failed (%s); the server continues without it", type(exc).__name__)
    return TurnPersistence(bus=bus, publisher=BusTurnPublisher(bus), subscription_ids=ids, dlq=dlq)


async def shutdown_turn_persistence(handle: TurnPersistence) -> None:
    """Unsubscribe and close the bus, preserving the outbox. Safe to call twice."""
    for sub_id in list(handle.subscription_ids):
        try:
            handle.bus.core.unsubscribe(sub_id)
        except Exception as exc:  # noqa: BLE001
            logger.debug("turn bus unsubscribe failed: %s", exc)
    handle.subscription_ids.clear()
    try:
        await handle.bus.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("turn bus close failed: %s", exc)
    close = getattr(handle.dlq, "close", None)
    if close is not None:
        try:
            await close()
        except Exception as exc:  # noqa: BLE001
            logger.debug("turn bus DLQ close failed: %s", exc)


async def replay_dead_letters(handle: TurnPersistence, *, since: Optional[datetime] = None) -> int:
    """Replay dead letters through the same handlers; ``store_turn`` re-checks tombstones.

    Returns:
        Number of envelopes re-published.

    Raises:
        RuntimeError: The handle has no DLQ (an injected bus).
    """
    dlq = handle.dlq
    if dlq is None:
        raise RuntimeError("this turn bus has no dead-letter store (injected bus)")
    if isinstance(dlq, DLQHandler):
        return int(await dlq.replay(since=since or datetime.fromtimestamp(0, timezone.utc)))
    count = 0
    for envelope in await dlq.pending(since):
        await handle.bus.core.publish(envelope)
        await dlq.mark_replayed(envelope.event_id)
        count += 1
    return count
