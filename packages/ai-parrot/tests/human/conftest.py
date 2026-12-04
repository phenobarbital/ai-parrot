"""Shared pytest fixtures for parrot.human tests."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import shutil
import socket
import sys
import types
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import asyncpg
import redis.asyncio as aioredis
import pytest
import pytest_asyncio
from redis.asyncio import Redis

from parrot.human.events import HitlLifecycleEvent
from parrot.human.journal import HitlTransitionConflict
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult


@pytest.fixture
def notify_log(monkeypatch):
    """Install a fake ``notify`` module and return the captured-send log.

    The log is a list of dicts; each dict has at minimum:
    - ``provider``: the provider name passed to ``Notify(provider, ...)``
    - ``opts``: the kwargs passed to ``Notify(provider, **opts)``
    - all kwargs forwarded to ``conn.send(**kwargs)``
      (e.g. ``recipient``, ``message``, ``subject``, ``cc``)
    """
    log: list = []

    class _Conn:
        def __init__(self, provider: str, opts: dict) -> None:
            self.provider = provider
            self.opts = opts

        async def __aenter__(self) -> "_Conn":
            return self

        async def __aexit__(self, *exc: object) -> bool:
            return False

        async def send(self, **kwargs: object) -> list:
            log.append({"provider": self.provider, "opts": self.opts, **kwargs})
            return [types.SimpleNamespace(message_id="fake-1")]

    def _notify(provider: str, **opts: object) -> _Conn:
        return _Conn(provider, opts)

    notify_mod = types.ModuleType("notify")
    notify_mod.Notify = _notify
    models_mod = types.ModuleType("notify.models")

    class Actor:
        def __init__(self, name: str | None = None, account: dict | None = None) -> None:
            self.name = name
            self.account = account or {}

    class Chat:
        def __init__(self, chat_id: str | None = None) -> None:
            self.chat_id = chat_id

    class Channel:
        def __init__(self, channel_id: str | None = None) -> None:
            self.channel_id = channel_id

    models_mod.Actor = Actor
    models_mod.Chat = Chat
    models_mod.Channel = Channel
    notify_mod.models = models_mod

    monkeypatch.setitem(sys.modules, "notify", notify_mod)
    monkeypatch.setitem(sys.modules, "notify.models", models_mod)
    return log


class FakeHumanChannel:
    """Record interaction and notification calls while reporting delivery."""

    def __init__(self) -> None:
        self.sent: list = []
        self.notifications: list = []

    async def send_interaction(self, interaction, human_id: str) -> bool:
        """Record a delivered interaction."""
        self.sent.append((interaction.interaction_id, human_id))
        return True

    async def send_notification(self, recipient: str, message: str) -> None:
        """Record a notification."""
        self.notifications.append((recipient, message))

    async def register_response_handler(self, callback) -> None:
        """Accept a response handler without storing it."""
        return None

    async def register_cancel_handler(self, callback) -> None:
        """Accept a cancellation handler without storing it."""
        return None


class InMemoryRedis:
    """Minimal async Redis stand-in used by HITL manager tests."""

    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.published: list[tuple[str, str]] = []

    async def get(self, key: str):
        """Return the stored value for *key*."""
        return self.values.get(key)

    async def set(self, key: str, value: object, nx: bool = False, ex: int | None = None):
        """Store *value*, preserving redis-py ``nx`` return semantics."""
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    async def setex(self, key: str, ttl: int, value: object) -> bool:
        """Store *value* and accept the supplied expiration time."""
        self.values[key] = value
        return True

    async def publish(self, channel: str, message: str) -> None:
        """Record a published message."""
        self.published.append((channel, message))

    async def delete(self, *keys: str) -> int:
        """Delete stored keys and return their count."""
        deleted = 0
        for key in keys:
            if key in self.values:
                del self.values[key]
                deleted += 1
        return deleted

    async def close(self) -> None:
        """Match the Redis client close interface."""
        return None


def _delivery_attempts(events: list[HitlLifecycleEvent], interaction_id: str) -> list[dict[str, object]]:
    """Mirror the journal's delivery index from recorded dispatch evidence."""
    return [
        {
            "attempt": event.delivery_id,
            "channel": event.channel,
            "interaction_id": event.interaction_id,
            "recipient": event.recipient,
            "tier_level": event.tier_level,
        }
        for event in events
        if event.event_name == "hitl.dispatch.before" and event.interaction_id == interaction_id
    ]


class _RecordingHitlJournal:
    """Deterministic journal double for manager tests unrelated to Redis Lua."""

    def __init__(self, redis: object) -> None:
        self.redis = redis
        self.stream = "test:hitl:events"
        self.events: list[HitlLifecycleEvent] = []
        self.interactions: dict[str, HumanInteraction] = {}
        self.results: dict[str, InteractionResult] = {}
        self.responses: dict[str, list[HumanResponse]] = {}
        self._event_by_id: dict[str, HitlLifecycleEvent] = {}
        self._sequences: dict[str, int] = {}

    def _redis_values(self) -> dict[str, object] | None:
        """Return the backing dictionary exposed by a supported fake Redis."""
        values = getattr(self.redis, "values", None)
        if not isinstance(values, dict):
            values = getattr(self.redis, "_store", None)
        return values if isinstance(values, dict) else None

    def _stored_interaction(self, interaction_id: str) -> HumanInteraction | None:
        """Load the latest snapshot from journal state or the shared fake."""
        stored = self.interactions.get(interaction_id)
        values = self._redis_values()
        raw = values.get(f"hitl:interaction:{interaction_id}") if values is not None else None
        if isinstance(raw, (str, bytes)):
            stored = HumanInteraction.model_validate_json(raw)
        return stored

    async def get(self, event_id: str) -> HitlLifecycleEvent | None:
        """Return previously recorded evidence."""
        return self._event_by_id.get(event_id)

    async def deliveries(self, interaction_id: str) -> list[dict[str, object]]:
        """Return recorded delivery attempts, oldest first."""
        return _delivery_attempts(self.events, interaction_id)

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Record immutable evidence once and assign aggregate-local sequence."""
        existing = self._event_by_id.get(event.event_id)
        if existing is not None:
            comparable = event.model_copy(update={"sequence": existing.sequence})
            if comparable != existing:
                raise ValueError("event_id already identifies different content")
            return existing
        aggregate = event.interaction_id or f"correlation:{event.correlation_id}"
        sequence = self._sequences.get(aggregate, 0) + 1
        self._sequences[aggregate] = sequence
        stored = event.model_copy(update={"sequence": sequence})
        self.events.append(stored)
        self._event_by_id[stored.event_id] = stored
        return stored

    async def commit_progress(
        self,
        *,
        before: HumanInteraction | None,
        after: HumanInteraction,
        responses: list[HumanResponse] | None,
        events: list[HitlLifecycleEvent],
        ttl: int,
    ) -> None:
        """Compare revisions and record one deterministic progress transition."""
        if ttl <= 0:
            raise ValueError("ttl must be positive")
        stored = self._stored_interaction(after.interaction_id)
        values = self._redis_values()
        if before is None:
            if stored is not None:
                raise HitlTransitionConflict("interaction already exists")
            next_revision = after.revision
        else:
            if stored is None or stored.revision != before.revision:
                raise HitlTransitionConflict("interaction revision changed")
            if after.interaction_id in self.results or (
                values is not None and f"hitl:result:{after.interaction_id}" in values
            ):
                raise HitlTransitionConflict("a terminal result already exists")
            next_revision = before.revision + 1
        for event in events:
            await self.append(event)
        after.revision = next_revision
        snapshot = after.model_copy(deep=True)
        self.interactions[after.interaction_id] = snapshot
        if responses is not None:
            self.responses[after.interaction_id] = [response.model_copy(deep=True) for response in responses]
        if isinstance(values, dict):
            values[f"hitl:interaction:{after.interaction_id}"] = snapshot.model_dump_json()
            if responses is not None:
                values[f"hitl:responses:{after.interaction_id}"] = json.dumps(
                    [response.model_dump(mode="json") for response in responses]
                )

    async def commit_terminal(
        self,
        *,
        interaction: HumanInteraction,
        result: InteractionResult,
        events: list[HitlLifecycleEvent],
    ) -> bool:
        """Record exactly one terminal result and its assigned events."""
        values = self._redis_values()
        if interaction.interaction_id in self.results or (
            values is not None and f"hitl:result:{interaction.interaction_id}" in values
        ):
            return False
        stored = self._stored_interaction(interaction.interaction_id)
        if stored is None or stored.revision != interaction.revision:
            raise HitlTransitionConflict("interaction revision changed")
        for event in events:
            await self.append(event)
        self.results[interaction.interaction_id] = result.model_copy(deep=True)
        if values is not None:
            values[f"hitl:result:{interaction.interaction_id}"] = result.model_dump_json()
        return True


_HITL_KEY_PATTERNS = ("hitl:*", "parrot:hitl:*")
_HITL_TEST_LOCK = "parrot-test-lock:hitl"


def _is_loopback(host: str | None) -> bool:
    """Return whether every address of *host* is a loopback address."""
    if not host:
        return False
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return all(ipaddress.ip_address(address.split("%")[0]).is_loopback for address in addresses)


async def _hitl_keys(client: Redis) -> list[str]:
    """List the keys in the namespaces owned by the HITL durability tests."""
    return [key for pattern in _HITL_KEY_PATTERNS async for key in client.scan_iter(match=pattern)]


async def _loopback_redis() -> AsyncIterator[Redis]:
    """Borrow the HITL namespaces of a running loopback Redis for one test.

    Databases 15, 14 and 13 are tried in order (``HITL_TEST_REDIS_URL`` pins a single
    one). A database that already holds HITL keys is left untouched, so the fixture
    only ever deletes test-made keys.
    """
    override = os.environ.get("HITL_TEST_REDIS_URL")
    urls = [override] if override else [f"redis://127.0.0.1:6379/{database}" for database in (15, 14, 13)]
    occupied: list[str] = []
    for url in urls:
        if not _is_loopback(urlsplit(url).hostname):
            pytest.fail("HITL_TEST_REDIS_URL must point to a loopback Redis server", pytrace=False)
        client = Redis.from_url(url, decode_responses=True)
        token = uuid.uuid4().hex
        locked = False
        try:
            try:
                for _ in range(600):
                    locked = bool(await client.set(_HITL_TEST_LOCK, token, nx=True, ex=120))
                    if locked:
                        break
                    await asyncio.sleep(0.1)
            except Exception as exc:
                pytest.fail(f"no redis-server on PATH and the loopback Redis is unreachable: {exc}", pytrace=False)
            if not locked:
                pytest.fail("timed out waiting for the HITL test Redis lock", pytrace=False)
            existing = sorted(await _hitl_keys(client))
            if existing:
                database = urlsplit(url).path.lstrip("/")
                occupied.append(f"database {database} holds {len(existing)} keys such as {existing[:3]}")
                continue
            try:
                yield client
            finally:
                # A task still finishing during teardown may add keys after a scan.
                for _ in range(20):
                    keys = await _hitl_keys(client)
                    if not keys:
                        break
                    await client.delete(*keys)
                    await asyncio.sleep(0.05)
            return
        finally:
            if locked and await client.get(_HITL_TEST_LOCK) == token:
                await client.delete(_HITL_TEST_LOCK)
            await client.aclose()
    pytest.fail(f"every test Redis database already holds HITL keys; refusing to touch them: {occupied}", pytrace=False)


@pytest_asyncio.fixture
async def hitl_redis(tmp_path: Path) -> AsyncIterator[Redis]:
    """Provide real Redis: a private server process, else the loopback test database."""
    binary = shutil.which("redis-server")
    if binary is None:
        async with asynccontextmanager(_loopback_redis)() as shared:
            yield shared
        return

    socket_path = tmp_path / "redis.sock"
    process = await asyncio.create_subprocess_exec(
        binary,
        "--port",
        "0",
        "--unixsocket",
        str(socket_path),
        "--unixsocketperm",
        "700",
        "--save",
        "",
        "--appendonly",
        "no",
        "--dir",
        str(tmp_path),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    client = Redis(unix_socket_path=str(socket_path), decode_responses=True)
    try:
        last_error: Exception | None = None
        for _ in range(100):
            if process.returncode is not None:
                stderr = await process.stderr.read() if process.stderr is not None else b""
                pytest.fail(
                    f"isolated redis-server exited with code {process.returncode}: "
                    f"{stderr.decode('utf-8', errors='replace').strip()}",
                    pytrace=False,
                )
            try:
                await client.ping()
                break
            except Exception as exc:
                last_error = exc
                await asyncio.sleep(0.05)
        else:
            pytest.fail(
                f"isolated redis-server did not become ready on {socket_path}: {last_error}",
                pytrace=False,
            )
        yield client
    finally:
        await client.aclose()
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5.0)
            except TimeoutError:
                process.kill()
                await process.wait()


def _loopback_admin_dsn() -> str:
    """Build an admin DSN from the configured credentials, for loopback servers only."""
    from navconfig import config

    user = config.get("DBUSER")
    password = config.get("DBPWD")
    host = config.get("DBHOST", fallback="localhost")
    port = config.get("DBPORT", fallback=5432)
    if not user or not _is_loopback(str(host)):
        pytest.fail(
            "set HITL_TEST_POSTGRES_ADMIN_DSN, or configure DBUSER/DBPWD for a loopback PostgreSQL server",
            pytrace=False,
        )
    credentials = quote(str(user), safe="")
    if password:
        credentials = f"{credentials}:{quote(str(password), safe='')}"
    return f"postgresql://{credentials}@{host}:{port}/postgres"


@pytest_asyncio.fixture
async def hitl_postgres_dsn() -> AsyncIterator[str]:
    """Own a disposable UUID-named database on the test server.

    Uses ``HITL_TEST_POSTGRES_ADMIN_DSN`` when set, else the loopback credentials
    from the environment configuration. Only the database created here is dropped.
    """
    admin_dsn = os.environ.get("HITL_TEST_POSTGRES_ADMIN_DSN") or _loopback_admin_dsn()

    parsed = urlsplit(admin_dsn)
    if parsed.scheme not in {"postgres", "postgresql"}:
        pytest.fail(
            "HITL_TEST_POSTGRES_ADMIN_DSN must be a postgres:// or postgresql:// URI",
            pytrace=False,
        )

    database_name = f"parrot_hitl_{uuid.uuid4().hex}"
    database_dsn = urlunsplit(parsed._replace(path=f"/{database_name}"))
    admin: asyncpg.Connection | None = None
    try:
        admin = await asyncpg.connect(admin_dsn)
        await admin.execute(f'CREATE DATABASE "{database_name}"')
    except Exception as exc:
        if admin is not None:
            await admin.close()
        pytest.fail(
            f"cannot create isolated HITL PostgreSQL database on the configured test server: {exc}",
            pytrace=False,
        )

    try:
        yield database_dsn
    finally:
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
        finally:
            await admin.close()


@pytest.fixture
def tier_events():
    """Return a callback that records received tier events."""
    events: list = []

    async def _record(event) -> None:
        events.append(event)

    _record.events = events
    return _record


@pytest.fixture
def hitl_manager():
    """Provide a manager backed by in-memory Redis and a fake channel."""
    from parrot.human.manager import HumanInteractionManager

    redis = InMemoryRedis()
    manager = HumanInteractionManager(
        channels={"fake": FakeHumanChannel()},
        event_journal=_RecordingHitlJournal(redis),
    )
    manager._redis = redis
    return manager


@dataclass
class _IsolatedRedis:
    """Connection details and tracked HITL interaction ids for one test."""

    url: str
    client: object
    interaction_ids: set[str] = field(default_factory=set)

    def track(self, interaction_id: str) -> None:
        """Track an interaction whose scoped Redis keys need cleanup."""
        self.interaction_ids.add(interaction_id)


@pytest.fixture
async def isolated_redis():
    """Provide Redis db 15 for claim races, skipping when it is unavailable."""
    url = "redis://localhost:6379/15"
    client = aioredis.from_url(url, decode_responses=True)
    try:
        await client.ping()
    except Exception:
        await client.aclose()
        pytest.skip("local Redis db 15 is unreachable: cross-manager race evidence unavailable")

    isolated = _IsolatedRedis(url=url, client=client)
    try:
        yield isolated
    finally:
        keys = [
            f"hitl:{kind}:{interaction_id}"
            for interaction_id in isolated.interaction_ids
            for kind in ("result", "interaction", "responses", "callback")
        ]
        if keys:
            await client.delete(*keys)
        await client.aclose()
