"""Idempotent PostgreSQL subscriber for the durable HITL stream."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID

from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend
from redis.asyncio import Redis

from .events import HitlLifecycleEvent

_GROUP = "hitl-audit"
_DEDUP_PREFIX = "hitl:audit:dedup:hitl-audit:"

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS hitl_audit_events (
        event_id uuid PRIMARY KEY,
        schema_version integer NOT NULL,
        event_name text NOT NULL,
        occurred_at timestamptz NOT NULL,
        recorded_at timestamptz NOT NULL DEFAULT now(),
        correlation_id text NOT NULL,
        interaction_id text NULL,
        sequence bigint NOT NULL,
        policy_id text NULL,
        tier_level integer NULL,
        actor_kind text NOT NULL,
        actor_id text NULL,
        channel text NULL,
        payload jsonb NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS hitl_audit_events_interaction_idx ON hitl_audit_events (interaction_id, sequence)",
    "CREATE INDEX IF NOT EXISTS hitl_audit_events_correlation_idx "
    "ON hitl_audit_events (correlation_id, occurred_at, event_id)",
    "CREATE INDEX IF NOT EXISTS hitl_audit_events_policy_idx ON hitl_audit_events (policy_id, occurred_at)",
)

_INSERT = """
    INSERT INTO hitl_audit_events (
        event_id, schema_version, event_name, occurred_at, correlation_id, interaction_id,
        sequence, policy_id, tier_level, actor_kind, actor_id, channel, payload
    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13::jsonb)
    ON CONFLICT (event_id) DO NOTHING
    RETURNING event_id
"""


class _HitlAuditRedisBackend(RedisStreamsBackend):
    """Retain malformed audit stream entries for recovery without acknowledging them."""

    async def _decode_or_ack(
        self,
        stream: str,
        msg_id: Any,
        fields: dict[str, Any],
        *,
        context: str,
        ack: bool = True,
    ) -> EventEnvelope | None:
        """Leave undecodable audit entries pending through the version-sensitive private decode seam."""
        return await super()._decode_or_ack(stream, msg_id, fields, context=context, ack=False)


class PostgresHitlAuditSubscriber:
    """Commit audit rows before returning to the Redis transport callback."""

    def __init__(self, dsn: str) -> None:
        """Receive a DSN from deployment configuration; it is never logged.

        Args:
            dsn: PostgreSQL connection string.
        """
        self._dsn = dsn
        self._pool: Any = None
        self._backend: RedisStreamsBackend | None = None
        self._init_lock = asyncio.Lock()

    async def initialize(self) -> None:
        """Open a bounded asyncpg pool and apply additive, replica-safe DDL.

        Safe to call repeatedly and concurrently. A failed attempt releases its
        pool, so a later delivery retries from scratch.
        """
        if self._pool is not None:
            return
        async with self._init_lock:
            if self._pool is not None:
                return
            import asyncpg

            pool = await asyncpg.create_pool(self._dsn, min_size=1, max_size=4, command_timeout=30)
            try:
                async with pool.acquire() as connection, connection.transaction():
                    # Concurrent "IF NOT EXISTS" DDL can still collide; replicas take turns.
                    await connection.execute("SELECT pg_advisory_xact_lock(hashtext('hitl_audit_events'))")
                    for statement in _SCHEMA:
                        await connection.execute(statement)
            except BaseException:
                pool.terminate()
                raise
            self._pool = pool

    async def start(self, redis: Redis, *, stream: str = "parrot:hitl:events") -> None:
        """Start the dedicated audit-group consumer without requiring PostgreSQL.

        Args:
            redis: Externally owned Redis client; never closed by this subscriber.
            stream: Dedicated HITL event stream.

        Raises:
            RuntimeError: If this subscriber is already consuming.
        """
        if self._backend is not None:
            raise RuntimeError("the HITL audit subscriber is already started")
        backend = _HitlAuditRedisBackend(
            client=redis,
            streams=[stream],
            stream_key_fn=lambda _topic: stream,
            group=_GROUP,
            dedup_prefix=_DEDUP_PREFIX,
            retention=None,
            max_deliveries=None,
        )
        self._backend = backend
        try:
            # Direct transport consumption: BusCore dispatch would swallow SQL failures.
            await backend.start_consumer(self)
        except BaseException:
            self._backend = None
            await backend.close()
            raise

    async def __call__(self, envelope: EventEnvelope) -> None:
        """Validate, insert or equality-check, and commit before returning.

        Args:
            envelope: Delivered stream envelope.

        Raises:
            ValueError: If the payload is invalid, disagrees with its envelope, or
                reuses an ``event_id`` for different content.
        """
        event = self._validate(envelope)
        await self.initialize()
        payload = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
        event_id = UUID(event.event_id)
        async with self._pool.acquire() as connection, connection.transaction():
            inserted = await connection.fetchval(
                _INSERT,
                event_id,
                event.schema_version,
                event.event_name,
                event.occurred_at,
                event.correlation_id,
                event.interaction_id,
                event.sequence,
                event.policy_id,
                event.tier_level,
                event.actor_kind,
                event.actor_id,
                event.channel,
                payload,
            )
            if inserted is None:
                identical = await connection.fetchval(
                    "SELECT payload = $2::jsonb FROM hitl_audit_events WHERE event_id = $1", event_id, payload
                )
                if not identical:
                    raise ValueError(f"event_id {event.event_id} already identifies different audit content")

    async def history(
        self, *, interaction_id: str, after_sequence: int = 0, limit: int = 100
    ) -> list[HitlLifecycleEvent]:
        """Return an interaction's audit events in ascending sequence order.

        This is a trusted application API, not an HTTP endpoint.

        Args:
            interaction_id: Interaction whose history is requested.
            after_sequence: Return only events with a greater sequence.
            limit: Maximum number of events, from 1 to 1000.

        Raises:
            ValueError: If ``limit`` is out of bounds.
        """
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        await self.initialize()
        async with self._pool.acquire() as connection:
            rows = await connection.fetch(
                "SELECT payload FROM hitl_audit_events WHERE interaction_id = $1 AND sequence > $2 "
                "ORDER BY sequence LIMIT $3",
                interaction_id,
                after_sequence,
                limit,
            )
        return [HitlLifecycleEvent.model_validate(json.loads(row["payload"])) for row in rows]

    async def close(self) -> None:
        """Stop the owned consumer, then close the owned pool."""
        backend, self._backend = self._backend, None
        try:
            if backend is not None:
                await backend.close()
        finally:
            pool, self._pool = self._pool, None
            if pool is not None:
                await pool.close()

    @staticmethod
    def _validate(envelope: EventEnvelope) -> HitlLifecycleEvent:
        """Validate the payload schema and its agreement with the envelope."""
        event = HitlLifecycleEvent.model_validate(envelope.payload)
        expected = (event.event_name, event.event_id, event.occurred_at, event.correlation_id, event.schema_version)
        actual = (
            envelope.topic,
            envelope.event_id,
            envelope.timestamp,
            envelope.correlation_id,
            envelope.schema_version,
        )
        if actual != expected:
            raise ValueError(f"envelope identity does not match HITL payload {event.event_id}")
        return event


__all__ = ["PostgresHitlAuditSubscriber"]
