"""FEAT-918 / issue:b00e0323a8f8 — gate transitions are compare-and-set, so concurrent resolvers cannot both win.

Backends: ``SQLiteGateStore`` on a real temp file, ``RedisGateStore`` over an in-process client fake that emulates the
compare-and-set script, the dev-loop ``_SessionGateStore``, and ``RedisGateStore`` on a live Redis named by
``TEST_REDIS_URL`` (a dedicated database; db 0-3 are refused) running the real Lua script. Without ``TEST_REDIS_URL``
(or when nothing answers) the live cases SKIP — an environmental skip, not a pass.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from collections import defaultdict
from pathlib import Path
from typing import AsyncIterator, Literal
from urllib.parse import urlparse

import pytest

from parrot.bots.flows.core.gates import GateError, GateErrorCode, GateEvent, GateHost, GateRecord, GateSpec, GateStore
from parrot.bots.flows.core.gates.models import GateStatusValue
from parrot.bots.flows.core.gates.stores import RedisGateStore, SQLiteGateStore
from parrot.flows.dev_loop.session_state import _SessionGateStore

REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
HOST_LOGGER = "parrot.bots.flows.core.gates.host"


class FakeAsyncRedis:
    """In-process Redis substitute; ``eval`` emulates the store's compare-and-set script with no await inside."""

    def __init__(self) -> None:
        """Initialize empty string and set storage."""
        self.values: dict[str, str] = {}
        self.sets: defaultdict[str, set[bytes]] = defaultdict(set)

    async def set(self, key: str, value: str) -> None:
        """Store one string value."""
        self.values[key] = value

    async def get(self, key: str) -> str | None:
        """Return the stored value, if any."""
        return self.values.get(key)

    async def sadd(self, key: str, member: str) -> None:
        """Add a member to a set."""
        self.sets[key].add(member.encode("utf-8"))

    async def srem(self, key: str, member: str) -> None:
        """Remove a member from a set."""
        self.sets[key].discard(member.encode("utf-8"))

    async def smembers(self, key: str) -> set[bytes]:
        """Return the members of a set."""
        return set(self.sets[key])

    async def eval(self, script: str, numkeys: int, *keys_and_args: str) -> int:
        """Emulate the compare-and-set script: KEYS record/pending/owner-pending, ARGV json/expected/status/id."""
        record_key, pending_key, owner_pending_key = keys_and_args[:numkeys]
        payload, expected_status, new_status, gate_id = keys_and_args[numkeys:]
        current = self.values.get(record_key)
        if current is None or json.loads(current)["status"] != expected_status:
            return 0
        self.values[record_key] = payload
        member = gate_id.encode("utf-8")
        for key in (pending_key, owner_pending_key):
            if new_status == "pending":
                self.sets[key].add(member)
            else:
                self.sets[key].discard(member)
        return 1


class InterleavingStore:
    """Delegate to a real store; ``get`` waits until ``parties`` callers have read before any of them continues.

    This forces the race's read-read-write-write interleaving: every resolver sees the same pending record before
    any of them writes.
    """

    def __init__(self, inner: GateStore, parties: int = 2) -> None:
        """Wrap ``inner`` with a barrier of ``parties`` readers."""
        self.inner = inner
        self._barrier = asyncio.Barrier(parties)

    async def put(self, record: GateRecord) -> None:
        """Delegate a plain write."""
        await self.inner.put(record)

    async def get(self, gate_id: str) -> GateRecord | None:
        """Read, then wait for the other readers."""
        record = await self.inner.get(gate_id)
        await self._barrier.wait()
        return record

    async def pending(self, owner: str | None = None) -> list[GateRecord]:
        """Delegate the pending query."""
        return await self.inner.pending(owner)

    async def compare_and_put(self, record: GateRecord, *, expected_status: GateStatusValue) -> bool:
        """Delegate the conditional write."""
        return await self.inner.compare_and_put(record, expected_status=expected_status)


class ResolvesDuringRecoverStore:
    """Delegate to a real store; a concurrent resolution lands right after ``recover()`` reads the pending list."""

    def __init__(self, inner: GateStore, resolution: GateRecord) -> None:
        """Wrap ``inner``; ``resolution`` is written after the next ``pending()`` read."""
        self.inner = inner
        self.resolution = resolution

    async def put(self, record: GateRecord) -> None:
        """Delegate a plain write."""
        await self.inner.put(record)

    async def get(self, gate_id: str) -> GateRecord | None:
        """Delegate a read."""
        return await self.inner.get(gate_id)

    async def pending(self, owner: str | None = None) -> list[GateRecord]:
        """Return the pending snapshot, then let the concurrent resolver win before the caller writes."""
        snapshot = await self.inner.pending(owner)
        assert await self.inner.compare_and_put(self.resolution, expected_status="pending")
        return snapshot

    async def compare_and_put(self, record: GateRecord, *, expected_status: GateStatusValue) -> bool:
        """Delegate the conditional write."""
        return await self.inner.compare_and_put(record, expected_status=expected_status)


class LegacyThreeMethodStore:
    """A store written against the original contract: ``put``/``get``/``pending`` only."""

    def __init__(self) -> None:
        """Initialize an empty record mapping."""
        self.records: dict[str, GateRecord] = {}

    async def put(self, record: GateRecord) -> None:
        """Persist a record in memory."""
        self.records[record.gate_id] = record

    async def get(self, gate_id: str) -> GateRecord | None:
        """Return one record by identifier."""
        return self.records.get(gate_id)

    async def pending(self, owner: str | None = None) -> list[GateRecord]:
        """Return pending records, optionally restricted to an owner."""
        return [r for r in self.records.values() if r.status == "pending" and (owner is None or r.owner == owner)]


class _ListHandler(logging.Handler):
    """Collect log records emitted on one logger (independent of propagation settings)."""

    def __init__(self) -> None:
        """Initialize the collected record list."""
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        """Keep the record."""
        self.records.append(record)


def make_record(
    gate_id: str = "gate-1",
    owner: str = "run-1:review",
    *,
    expires_at: float | None = None,
    on_expiry: Literal["fail", "approve"] = "fail",
) -> GateRecord:
    """Build a pending gate record."""
    spec = GateSpec(kind="review", title="Review", ttl_seconds=60 if expires_at else None, on_expiry=on_expiry)
    return GateRecord(gate_id=gate_id, kind=spec.kind, owner=owner, spec=spec, opened_at=1.0, expires_at=expires_at)


def _redis_db(url: str) -> int:
    """Return the database number of a Redis URL (0 when absent)."""
    path = urlparse(url).path.strip("/")
    return int(path) if path.isdigit() else 0


@pytest.fixture(params=["sqlite", "redis", "session", "redis-live"])
async def store(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[GateStore]:
    """Yield one independently configured gate store per backend; live Redis keys are deleted afterwards."""
    if request.param == "sqlite":
        yield SQLiteGateStore(tmp_path / "gates.sqlite")
        return
    if request.param == "redis":
        yield RedisGateStore(FakeAsyncRedis(), prefix="test:gates")
        return
    if request.param == "session":
        yield _SessionGateStore()
        return

    if not REDIS_URL:
        pytest.skip("TEST_REDIS_URL not set — ENVIRONMENTAL SKIP, not a pass")
    if _redis_db(REDIS_URL) <= 3:
        pytest.fail(f"TEST_REDIS_URL must name a dedicated test database (> 3), got {REDIS_URL}")
    from redis.asyncio import Redis

    client = Redis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=2)
    try:
        await asyncio.wait_for(client.ping(), timeout=2)
    except Exception:  # noqa: BLE001 — unreachable for any reason is a skip
        await client.aclose()
        pytest.skip(f"no Redis answers at {REDIS_URL} — ENVIRONMENTAL SKIP, not a pass")
    prefix = f"test:gates:{uuid.uuid4().hex}"
    try:
        yield RedisGateStore(client, prefix=prefix)
    finally:
        keys = [key async for key in client.scan_iter(match=f"{prefix}*")]
        if keys:
            await client.delete(*keys)
        await client.aclose()


async def test_compare_and_put_writes_only_from_expected_status(store: GateStore) -> None:
    """The conditional write succeeds once from the expected status and keeps the pending indexes in step."""
    pending = make_record()
    approved = pending.model_copy(update={"status": "approved", "resolved_by": "human:alice", "resolved_at": 2.0})
    rejected = pending.model_copy(update={"status": "rejected", "resolved_by": "human:bob", "resolved_at": 2.0})

    assert isinstance(store, GateStore)
    assert await store.compare_and_put(approved, expected_status="pending") is False  # missing gate
    assert await store.get(pending.gate_id) is None

    await store.put(pending)
    assert await store.compare_and_put(approved, expected_status="pending") is True
    assert await store.compare_and_put(rejected, expected_status="pending") is False
    assert await store.get(pending.gate_id) == approved
    assert await store.pending() == []
    assert await store.pending(pending.owner) == []

    reopened = approved.model_copy(update={"status": "pending", "resolved_by": "", "resolved_at": None})
    assert await store.compare_and_put(reopened, expected_status="approved") is True
    assert await store.pending() == [reopened]
    assert await store.pending(pending.owner) == [reopened]


async def test_concurrent_resolvers_exactly_one_wins(store: GateStore) -> None:
    """Two resolvers that both read the gate as pending: one wins, the other gets NOT_PENDING."""
    pending = make_record()
    await store.put(pending)
    host = GateHost(InterleavingStore(store))
    events: list[GateEvent] = []

    async def record_event(event: GateEvent) -> None:
        events.append(event)

    host.subscribe(record_event)
    results = await asyncio.wait_for(
        asyncio.gather(
            host.resolve(pending.gate_id, "approved", resolved_by="human:alice"),
            host.resolve(pending.gate_id, "rejected", resolved_by="human:bob"),
            return_exceptions=True,
        ),
        timeout=10,
    )

    winners = [result for result in results if isinstance(result, GateRecord)]
    losers = [result for result in results if isinstance(result, GateError)]
    assert len(winners) == 1, results
    assert len(losers) == 1, results
    assert losers[0].code is GateErrorCode.NOT_PENDING
    assert await store.get(pending.gate_id) == winners[0]
    assert [(event.type, event.record) for event in events] == [("resolved", winners[0])]


@pytest.mark.parametrize("on_expiry", ["fail", "approve"])
async def test_recover_never_overwrites_a_concurrent_resolution(
    store: GateStore, on_expiry: Literal["fail", "approve"]
) -> None:
    """A human resolution landing between recover()'s read and its write stands; recover skips the gate."""
    pending = make_record(expires_at=5.0, on_expiry=on_expiry)
    await store.put(pending)
    approved = pending.model_copy(update={"status": "approved", "resolved_by": "human:alice", "resolved_at": 6.0})
    host = GateHost(ResolvesDuringRecoverStore(store, approved))
    events: list[GateEvent] = []

    async def record_event(event: GateEvent) -> None:
        events.append(event)

    host.subscribe(record_event)
    recovered = await host.recover(now=100.0)

    assert recovered == []
    assert events == []
    assert await store.get(pending.gate_id) == approved


async def test_recover_still_expires_an_untouched_gate(store: GateStore) -> None:
    """Without a concurrent resolution, recovery transitions and reports the elapsed gate as before."""
    pending = make_record(expires_at=5.0)
    await store.put(pending)
    host = GateHost(store)

    recovered = await host.recover(now=100.0)

    assert [record.status for record in recovered] == ["expired"]
    assert await store.get(pending.gate_id) == recovered[0]
    assert await store.pending() == []


async def test_legacy_store_without_compare_and_put_falls_back_with_one_warning() -> None:
    """A three-method store still resolves through read-check-write, and the host warns once."""
    store = LegacyThreeMethodStore()
    await store.put(make_record("gate-a"))
    await store.put(make_record("gate-b"))
    host = GateHost(store)  # type: ignore[arg-type]
    handler = _ListHandler()
    host.logger.addHandler(handler)
    try:
        await host.resolve("gate-a", "approved", resolved_by="human:alice")
        await host.resolve("gate-b", "rejected", resolved_by="human:bob")
        with pytest.raises(GateError) as again:
            await host.resolve("gate-a", "rejected", resolved_by="human:bob")
    finally:
        host.logger.removeHandler(handler)

    assert again.value.code is GateErrorCode.NOT_PENDING
    assert store.records["gate-a"].status == "approved"
    assert store.records["gate-b"].status == "rejected"
    warnings = [r for r in handler.records if r.levelno == logging.WARNING and "compare_and_put" in r.getMessage()]
    assert len(warnings) == 1
    assert host.logger.name == HOST_LOGGER
