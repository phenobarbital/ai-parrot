"""Focused FEAT-951 regression coverage for the PostgreSQL audit subscriber."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest
from navigator_eventbus import EventEnvelope
from navigator_eventbus.envelope import UnsupportedSchemaVersion
from redis.asyncio import Redis

from parrot.human.audit import PostgresHitlAuditSubscriber, _HitlAuditRedisBackend
from parrot.human.events import HitlLifecycleEvent
from parrot.human.journal import HitlEventJournal

TIMESTAMP = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
UNREACHABLE_DSN = "postgresql://nobody@127.0.0.1:1/unreachable"
DEDUP_PREFIX = "hitl:audit:dedup:hitl-audit:"


def _event(number: int = 1, **overrides: object) -> HitlLifecycleEvent:
    """Create fixed, valid lifecycle evidence for audit tests."""
    values: dict[str, object] = {
        "event_id": f"00000000-0000-4000-8000-{number:012d}",
        "event_name": "hitl.response.rejected",
        "occurred_at": TIMESTAMP,
        "correlation_id": "correlation-1",
        "interaction_id": "interaction-1",
        "sequence": number,
        "policy_id": "policy-1",
        "tier_level": 1,
        "tier_name": "support",
        "actor_kind": "human",
        "actor_id": "human:ada",
        "value": False,
    }
    values.update(overrides)
    return HitlLifecycleEvent(**values)


def _envelope(event: HitlLifecycleEvent, **overrides: object) -> EventEnvelope:
    """Wrap evidence exactly as the journal publishes it."""
    values: dict[str, object] = {
        "topic": event.event_name,
        "payload": event.model_dump(mode="json"),
        "event_id": event.event_id,
        "timestamp": event.occurred_at,
        "correlation_id": event.correlation_id,
        "schema_version": event.schema_version,
    }
    values.update(overrides)
    return EventEnvelope(**values)


async def _eventually(check: Callable[[], Awaitable[bool]]) -> None:
    """Poll an asynchronous condition for a bounded time."""
    for _ in range(200):
        if await check():
            return
        await asyncio.sleep(0.05)
    pytest.fail("condition was not reached in time")


async def _rows(dsn: str) -> list[asyncpg.Record]:
    """Read the stored audit rows directly."""
    connection = await asyncpg.connect(dsn)
    try:
        return await connection.fetch("SELECT * FROM hitl_audit_events ORDER BY sequence")
    finally:
        await connection.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("decode_error", [ValueError("malformed"), UnsupportedSchemaVersion("schema 99")])
async def test_undecodable_transport_entries_remain_pending(decode_error: Exception) -> None:
    """Leave malformed and unsupported-schema entries available for reclaim."""
    redis = AsyncMock()
    codec = MagicMock()
    codec.decode.side_effect = decode_error
    callback = AsyncMock()
    backend = _HitlAuditRedisBackend(client=redis, group="hitl-audit", codec=codec)
    backend._redis = redis
    backend._on_envelope = callback

    await backend._handle_message("audit-stream", "1-0", {"envelope": "invalid"})
    await backend._handle_message("audit-stream", "1-0", {"envelope": "invalid"})

    assert codec.decode.call_count == 2
    callback.assert_not_awaited()
    redis.get.assert_not_awaited()
    redis.set.assert_not_awaited()
    redis.xack.assert_not_awaited()


@pytest.mark.asyncio
async def test_valid_transport_entry_is_acknowledged_after_persistence() -> None:
    """Deduplicate and acknowledge a valid entry only after its callback succeeds."""
    envelope = _envelope(_event())
    redis = AsyncMock()
    redis.get.return_value = None
    codec = MagicMock()
    codec.decode.return_value = envelope

    async def persist(received: EventEnvelope) -> None:
        assert received == envelope
        redis.set.assert_not_awaited()
        redis.xack.assert_not_awaited()

    callback = AsyncMock(side_effect=persist)
    backend = _HitlAuditRedisBackend(client=redis, group="hitl-audit", dedup_prefix=DEDUP_PREFIX, codec=codec)
    backend._redis = redis
    backend._on_envelope = callback

    await backend._handle_message("audit-stream", "1-0", {"envelope": "valid"})

    callback.assert_awaited_once_with(envelope)
    redis.get.assert_awaited_once_with(f"{DEDUP_PREFIX}{envelope.event_id}")
    redis.set.assert_awaited_once_with(f"{DEDUP_PREFIX}{envelope.event_id}", "1", ex=86400)
    redis.xack.assert_awaited_once_with("audit-stream", "hitl-audit", "1-0")


@pytest.mark.asyncio
async def test_transport_callback_failure_remains_pending_without_deduplication() -> None:
    """Keep valid entries pending when durable audit persistence fails."""
    envelope = _envelope(_event())
    redis = AsyncMock()
    redis.get.return_value = None
    codec = MagicMock()
    codec.decode.return_value = envelope
    callback = AsyncMock(side_effect=RuntimeError("database unavailable"))
    backend = _HitlAuditRedisBackend(client=redis, group="hitl-audit", codec=codec)
    backend._redis = redis
    backend._on_envelope = callback

    await backend._handle_message("audit-stream", "1-0", {"envelope": "valid"})
    await backend._handle_message("audit-stream", "1-0", {"envelope": "valid"})

    assert callback.await_count == 2
    assert redis.get.await_count == 2
    redis.set.assert_not_awaited()
    redis.xack.assert_not_awaited()


@pytest.mark.asyncio
async def test_start_uses_recovery_backend_without_owning_redis() -> None:
    """Pin the private decode seam and audit subscriber transport configuration."""
    redis = AsyncMock()
    subscriber = PostgresHitlAuditSubscriber(UNREACHABLE_DSN)
    start_consumer = AsyncMock()
    close_backend = AsyncMock()

    with (
        patch.object(_HitlAuditRedisBackend, "start_consumer", start_consumer),
        patch.object(_HitlAuditRedisBackend, "close", close_backend),
    ):
        await subscriber.start(redis, stream="audit-stream")
        backend = subscriber._backend
        assert isinstance(backend, _HitlAuditRedisBackend)
        assert backend._client is redis
        assert (backend._group, backend._retention, backend._max_deliveries) == ("hitl-audit", None, None)
        start_consumer.assert_awaited_once_with(subscriber)
        await subscriber.close()

    close_backend.assert_awaited_once_with()
    redis.close.assert_not_awaited()


class TestAuditSubscriber:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_audit_projection_and_bounded_history(self, hitl_postgres_dsn: str) -> None:
        """Verify exact projection, ordering and bounded reads."""
        subscriber = PostgresHitlAuditSubscriber(hitl_postgres_dsn)
        value = {"empty_list": [], "empty_map": {}, "text": "", "big": 12345678901234567}
        events = [_event(1), _event(2, event_name="hitl.response.received", value=value), _event(3)]
        try:
            for event in reversed(events):
                await subscriber(_envelope(event))

            assert await subscriber.history(interaction_id="interaction-1") == events
            assert await subscriber.history(interaction_id="interaction-1", after_sequence=1, limit=1) == events[1:2]
            for limit in (0, 1001):
                with pytest.raises(ValueError, match="limit must be between"):
                    await subscriber.history(interaction_id="interaction-1", limit=limit)
        finally:
            await subscriber.close()

    @pytest.mark.asyncio
    async def test_envelope_mismatch_and_divergent_duplicate(self, hitl_postgres_dsn: str) -> None:
        """Verify equal retries are no-ops while mismatched content fails visibly."""
        first = PostgresHitlAuditSubscriber(hitl_postgres_dsn)
        second = PostgresHitlAuditSubscriber(hitl_postgres_dsn)
        event = _event()
        try:
            await asyncio.gather(first(_envelope(event)), second(_envelope(event)))
            before = await _rows(hitl_postgres_dsn)
            await first(_envelope(event))

            with pytest.raises(ValueError, match="different audit content"):
                await first(_envelope(_event(actor_id="human:grace")))
            with pytest.raises(ValueError, match="does not match"):
                await first(_envelope(_event(2), topic="hitl.response.approved"))

            assert len(before) == 1
            assert await _rows(hitl_postgres_dsn) == before
        finally:
            await first.close()
            await second.close()

    @pytest.mark.asyncio
    async def test_audit_failure_propagates(self, hitl_postgres_dsn: str) -> None:
        """Verify database failures escape and initialization is retried."""
        subscriber = PostgresHitlAuditSubscriber(UNREACHABLE_DSN)
        try:
            with pytest.raises(OSError):
                await subscriber(_envelope(_event()))
            subscriber._dsn = hitl_postgres_dsn
            await subscriber(_envelope(_event()))
            assert len(await _rows(hitl_postgres_dsn)) == 1
        finally:
            await subscriber.close()

    @pytest.mark.asyncio
    async def test_start_without_postgres_and_resource_ownership(
        self, hitl_redis: Redis, hitl_postgres_dsn: str
    ) -> None:
        """Verify an outage leaves entries pending until a reclaim commits them."""
        journal = HitlEventJournal(hitl_redis)
        stored = await journal.append(_event(sequence=0))
        subscriber = PostgresHitlAuditSubscriber(UNREACHABLE_DSN)
        try:
            await subscriber.start(hitl_redis, stream=journal.stream)
            backend = subscriber._backend
            assert backend is not None
            # Shorten reclaim timing; the sweeper task has not run yet.
            backend._min_idle_time_ms = 100
            backend._autoclaim_interval = 0.1
            assert (backend._group, backend._retention, backend._max_deliveries) == ("hitl-audit", None, None)

            async def _pending(expected: int) -> bool:
                summary = await hitl_redis.xpending(journal.stream, "hitl-audit")
                return summary["pending"] == expected

            await _eventually(lambda: _pending(1))
            await asyncio.sleep(0.3)
            assert await _pending(1)

            subscriber._dsn = hitl_postgres_dsn
            await _eventually(lambda: _pending(0))
            assert await subscriber.history(interaction_id="interaction-1") == [stored]
        finally:
            await subscriber.close()

        assert await hitl_redis.ping()
        assert await hitl_redis.xlen(journal.stream) == 1
