"""Live RediSearch evidence for RedisVectorBackend (FEAT-921, issue:ccf7419d7d6c, issue:f36630fccd91 finding d).

Runs only when ``PARROT_TEST_REDIS_STACK_URL`` points at a throwaway Redis with the query engine (RediSearch >= 2.10,
e.g. the official ``redis:8`` image). Every test uses its own index name and key prefix scan, and drops what it
created. Never point it at a shared Redis: the tests create and drop indexes.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from parrot.memory.episodic.backends.redis_vector import _KEY_PREFIX, RedisVectorBackend
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory, MemoryNamespace

REDIS_URL = os.environ.get("PARROT_TEST_REDIS_STACK_URL")

pytestmark = pytest.mark.skipif(
    not REDIS_URL, reason="set PARROT_TEST_REDIS_STACK_URL to a throwaway Redis 8 / Redis Stack (RediSearch >= 2.10)"
)

_LEGACY_SCHEMA = [
    "embedding", "VECTOR", "HNSW", "6", "TYPE", "FLOAT32", "DIM", "2", "DISTANCE_METRIC", "COSINE",
    "tenant_id", "TAG", "agent_id", "TAG", "model_id", "TAG", "user_id", "TAG", "session_id", "TAG",
    "room_id", "TAG", "crew_id", "TAG", "is_failure", "TAG", "category", "TAG",
    "importance", "NUMERIC", "SORTABLE", "created_at", "NUMERIC", "SORTABLE", "expires_at", "NUMERIC", "SORTABLE",
    "situation", "TEXT", "action_taken", "TEXT", "lesson_learned", "TEXT",
]  # fmt: skip


def _episode(agent_id: str, **overrides: Any) -> EpisodicMemory:
    values: dict[str, Any] = {
        "episode_id": str(uuid.uuid4()),
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        "tenant_id": "tenant-live",
        "agent_id": agent_id,
        "situation": "agent-level lesson",
        "action_taken": "recorded",
        "outcome": EpisodeOutcome.SUCCESS,
        "category": EpisodeCategory.WORKFLOW_PATTERN,
        "embedding": [1.0, 0.0],
    }
    values.update(overrides)
    return EpisodicMemory(**values)


async def _backend(index: str) -> RedisVectorBackend:
    backend = RedisVectorBackend(redis_url=REDIS_URL, index_name=index, embedding_dim=2)
    await backend.configure()
    return backend


async def _wait_indexed(backend: RedisVectorBackend, namespace_filter: dict[str, Any], expected: int) -> int:
    count = -1
    for _ in range(100):
        count = await backend.count(namespace_filter)
        if count >= expected:
            return count
        await asyncio.sleep(0.05)
    return count


async def _drop(backend: RedisVectorBackend, index: str, keys: list[str]) -> None:
    try:
        await backend._redis.execute_command("FT.DROPINDEX", index)
    except Exception:  # noqa: BLE001 - best-effort cleanup of a throwaway index
        pass
    if keys:
        await backend._redis.delete(*keys)
    await backend.cleanup()


@pytest.mark.asyncio
async def test_live_migration_and_unset_dimension_recall() -> None:
    """A legacy index is migrated once; agent-level (user/session unset) recall then returns only those episodes."""
    index = f"idx:feat921:{uuid.uuid4().hex[:8]}"
    agent_id = f"agent-{uuid.uuid4().hex[:8]}"
    probe = RedisVectorBackend(redis_url=REDIS_URL, index_name=index, embedding_dim=2)
    import redis.asyncio as aioredis

    probe._redis = aioredis.from_url(REDIS_URL, decode_responses=False)
    await probe._redis.execute_command(
        "FT.CREATE", index, "ON", "HASH", "PREFIX", "1", _KEY_PREFIX, "SCHEMA", *_LEGACY_SCHEMA
    )
    agent_level = _episode(agent_id)
    user_level = _episode(agent_id, user_id="user-1", session_id="sess-1", situation="user lesson")
    await probe.store(agent_level)
    await probe.store(user_level)
    keys = [f"{_KEY_PREFIX}{agent_level.episode_id}", f"{_KEY_PREFIX}{user_level.episode_id}"]
    backend = None
    try:
        backend = await _backend(index)  # migrates the legacy index in place
        assert backend._indexes_empty is True
        namespace = MemoryNamespace(tenant_id="tenant-live", agent_id=agent_id)
        agent_filter = {**namespace.build_filter(), "user_id": None, "session_id": None}
        assert await _wait_indexed(backend, agent_filter, 1) == 1

        recent = await backend.get_recent(agent_filter, limit=10)
        assert [episode.episode_id for episode in recent] == [agent_level.episode_id]
        similar = await backend.search_similar([1.0, 0.0], agent_filter, top_k=5, score_threshold=0.0)
        assert [result.episode_id for result in similar] == [agent_level.episode_id]
        user_filter = {**namespace.build_filter(), "user_id": "user-1"}
        assert [e.episode_id for e in await backend.get_recent(user_filter, limit=10)] == [user_level.episode_id]

        info = await backend._redis.execute_command("FT.INFO", index)
        attributes = info[info.index(b"attributes") + 1]
        flagged = {row[1].decode() for row in attributes if b"INDEXEMPTY" in row}
        assert {"model_id", "user_id", "session_id", "room_id", "crew_id"} <= flagged

        again = await _backend(index)  # a second configure keeps the migrated index
        assert again._indexes_empty is True
        assert await again.count(agent_filter) == 1
        await again.cleanup()
    finally:
        await probe.cleanup()
        if backend is not None:
            await _drop(backend, index, keys)


@pytest.mark.asyncio
async def test_live_store_is_write_once_and_repairs_a_stub() -> None:
    """store() never overwrites a stored episode and completes a stub hash left by an interrupted write."""
    index = f"idx:feat921:{uuid.uuid4().hex[:8]}"
    agent_id = f"agent-{uuid.uuid4().hex[:8]}"
    backend = await _backend(index)
    first = _episode(agent_id, situation="first content")
    stub = _episode(agent_id, situation="stub content")
    keys = [f"{_KEY_PREFIX}{first.episode_id}", f"{_KEY_PREFIX}{stub.episode_id}"]
    try:
        await backend.store(first)
        await backend.store(first.model_copy(update={"situation": "replacement"}))
        stored = await backend._redis.hget(keys[0], "situation")
        assert stored == b"first content"

        await backend._redis.hset(keys[1], "episode_id", stub.episode_id)  # the pre-FEAT-921 HSETNX leftover
        await backend.store(stub)
        assert await backend._redis.hget(keys[1], "situation") == b"stub content"
        assert await backend._redis.hget(keys[1], "created_at") is not None
    finally:
        await _drop(backend, index, keys)
