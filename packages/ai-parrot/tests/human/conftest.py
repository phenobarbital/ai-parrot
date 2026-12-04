"""Shared pytest fixtures for parrot.human tests."""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import types
import uuid
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import redis.asyncio as aioredis
import pytest
import pytest_asyncio
from redis.asyncio import Redis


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


@pytest_asyncio.fixture
async def hitl_redis(tmp_path: Path) -> AsyncIterator[Redis]:
    """Own one isolated redis-server process and client per test."""
    binary = shutil.which("redis-server")
    if binary is None:
        pytest.fail(
            "redis-server is required for HITL durability tests; install it on the test host PATH",
            pytrace=False,
        )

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


@pytest_asyncio.fixture
async def hitl_postgres_dsn() -> AsyncIterator[str]:
    """Own a disposable UUID-named database on the explicit test server."""
    admin_dsn = os.environ.get("HITL_TEST_POSTGRES_ADMIN_DSN")
    if not admin_dsn:
        pytest.fail(
            "HITL_TEST_POSTGRES_ADMIN_DSN must point to a dedicated PostgreSQL test server",
            pytrace=False,
        )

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

    manager = HumanInteractionManager(channels={"fake": FakeHumanChannel()})
    manager._redis = InMemoryRedis()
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
