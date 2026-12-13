"""Unit tests for RedisVectorBackend with mocked Redis."""
import json
import struct
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from parrot.memory.episodic.backends.redis_vector import (
    _STORE_ONCE_LUA,
    RedisVectorBackend,
    _embedding_to_bytes,
    _bytes_to_embedding,
    _episode_to_hash,
    _hash_to_episode,
)
from parrot.memory.episodic.models import (
    EpisodeCategory,
    EpisodeOutcome,
    EpisodicMemory,
    MemoryNamespace,
)


@pytest.fixture
def sample_episode() -> EpisodicMemory:
    """A sample episode with embedding."""
    return EpisodicMemory(
        agent_id="test-agent",
        tenant_id="tenant-1",
        situation="User asked about weather forecast for tomorrow",
        action_taken="Called weather API with location parameter",
        outcome=EpisodeOutcome.SUCCESS,
        outcome_details="Returned 5-day forecast",
        category=EpisodeCategory.TOOL_EXECUTION,
        related_tools=["weather_api"],
        embedding=[0.1] * 384,
    )


@pytest.fixture
def failure_episode() -> EpisodicMemory:
    """A failure episode."""
    return EpisodicMemory(
        agent_id="test-agent",
        tenant_id="tenant-1",
        situation="Database connection failed",
        action_taken="Retried with backoff",
        outcome=EpisodeOutcome.FAILURE,
        category=EpisodeCategory.ERROR_RECOVERY,
        is_failure=True,
        embedding=[0.5] * 384,
    )


@pytest.fixture
def mock_redis() -> AsyncMock:
    """A mocked Redis async client."""
    redis = AsyncMock()
    redis.hset = AsyncMock(return_value=1)
    redis.eval = AsyncMock(return_value=1)
    redis.hgetall = AsyncMock(return_value={})
    redis.delete = AsyncMock(return_value=1)
    redis.execute_command = AsyncMock(return_value=[0])
    redis.aclose = AsyncMock()
    return redis


@pytest.fixture
def backend(mock_redis: AsyncMock) -> RedisVectorBackend:
    """A RedisVectorBackend with mocked Redis client."""
    b = RedisVectorBackend(redis_url="redis://localhost:6379")
    b._redis = mock_redis
    return b


class TestEmbeddingRoundtrip:
    """Tests for embedding serialization utilities."""

    def test_embedding_to_bytes_and_back(self) -> None:
        """Round-trip embedding through bytes should preserve values."""
        original = [0.1, 0.5, -0.3, 0.0, 1.0]
        serialized = _embedding_to_bytes(original)
        restored = _bytes_to_embedding(serialized)
        assert len(restored) == len(original)
        for a, b in zip(original, restored, strict=True):
            assert abs(a - b) < 1e-5

    def test_bytes_length(self) -> None:
        """Float32 bytes should be 4 bytes per element."""
        embedding = [0.1] * 384
        data = _embedding_to_bytes(embedding)
        assert len(data) == 384 * 4


class TestEpisodeHashSerialization:
    """Tests for episode hash serialization."""

    def test_episode_to_hash_contains_required_fields(
        self, sample_episode: EpisodicMemory
    ) -> None:
        """Hash must contain all required Redis fields."""
        h = _episode_to_hash(sample_episode)
        assert "episode_id" in h
        assert "agent_id" in h
        assert "tenant_id" in h
        assert "embedding" in h
        assert "outcome" in h
        assert "is_failure" in h
        assert "created_at" in h

    def test_episode_roundtrip(self, sample_episode: EpisodicMemory) -> None:
        """Serializing and deserializing should produce equivalent episode."""
        h = _episode_to_hash(sample_episode)
        # Simulate Redis returning bytes for string fields
        decoded = {}
        for k, v in h.items():
            if k == "embedding":
                decoded[k] = v  # keep as bytes
            elif isinstance(v, (int, float)):
                decoded[k] = str(v)
            else:
                decoded[k] = str(v)
        restored = _hash_to_episode(decoded)
        assert restored.episode_id == sample_episode.episode_id
        assert restored.agent_id == sample_episode.agent_id
        assert restored.outcome == sample_episode.outcome


class TestRedisVectorBackendStore:
    """Tests for RedisVectorBackend.store()."""

    async def test_store_is_one_atomic_eval(
        self, backend: RedisVectorBackend, sample_episode: EpisodicMemory, mock_redis: AsyncMock
    ) -> None:
        """store() writes the whole hash in ONE write-once EVAL (FEAT-921): no HSETNX + HSET window."""
        result = await backend.store(sample_episode)
        mock_redis.eval.assert_called_once()
        script, numkeys, key, *arguments = mock_redis.eval.call_args.args
        assert script == _STORE_ONCE_LUA
        assert numkeys == 1
        assert key == f"ep:{sample_episode.episode_id}"
        fields = dict(zip(arguments[0::2], arguments[1::2], strict=True))
        assert fields == _episode_to_hash(sample_episode)
        mock_redis.hset.assert_not_called()
        assert result == sample_episode.episode_id

    async def test_store_returns_episode_id(
        self, backend: RedisVectorBackend, sample_episode: EpisodicMemory
    ) -> None:
        """store() should return the episode_id."""
        result = await backend.store(sample_episode)
        assert result == sample_episode.episode_id

    async def test_store_graceful_on_redis_error(
        self, backend: RedisVectorBackend, sample_episode: EpisodicMemory, mock_redis: AsyncMock
    ) -> None:
        """store() should not raise on Redis connection error."""
        mock_redis.eval = AsyncMock(side_effect=ConnectionError("Redis down"))
        result = await backend.store(sample_episode)
        # Should return episode_id without raising
        assert result == sample_episode.episode_id

    async def test_store_without_configure_logs_warning(
        self, sample_episode: EpisodicMemory
    ) -> None:
        """store() without configure() should return episode_id without raising."""
        backend = RedisVectorBackend()
        result = await backend.store(sample_episode)
        assert result == sample_episode.episode_id


class TestRedisVectorBackendSearch:
    """Tests for RedisVectorBackend.search_similar()."""

    async def test_search_returns_list(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """search_similar() should always return a list."""
        # FT.SEARCH returns empty result
        mock_redis.execute_command = AsyncMock(return_value=[0])
        results = await backend.search_similar(
            embedding=[0.1] * 384,
            namespace_filter={"agent_id": "test-agent"},
            top_k=5,
        )
        assert isinstance(results, list)

    async def test_search_graceful_on_redis_error(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """search_similar() should return [] on Redis connection error."""
        mock_redis.execute_command = AsyncMock(side_effect=ConnectionError("Redis down"))
        results = await backend.search_similar(
            embedding=[0.1] * 384,
            namespace_filter={"agent_id": "test-agent"},
            top_k=5,
        )
        assert results == []

    async def test_search_without_configure_logs_warning(self) -> None:
        """search_similar() without configure() should return []."""
        backend = RedisVectorBackend()
        results = await backend.search_similar(
            embedding=[0.1] * 384,
            namespace_filter={"agent_id": "test-agent"},
        )
        assert results == []

    async def test_namespace_filtering_builds_query(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """Namespace filter fields should appear in the FT.SEARCH query."""
        mock_redis.execute_command = AsyncMock(return_value=[0])
        ns = MemoryNamespace(agent_id="agent-1", tenant_id="t1")
        await backend.search_similar(
            embedding=[0.1] * 384,
            namespace_filter=ns.build_filter(),
            top_k=5,
        )
        # Verify FT.SEARCH was called
        mock_redis.execute_command.assert_called_once()
        call_args = str(mock_redis.execute_command.call_args)
        assert "agent-1" in call_args or "agent_id" in call_args


class TestRedisVectorBackendGetRecent:
    """Tests for RedisVectorBackend.get_recent()."""

    async def test_get_recent_returns_list(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """get_recent() should return a list."""
        mock_redis.execute_command = AsyncMock(return_value=[0])
        results = await backend.get_recent(
            namespace_filter={"agent_id": "test-agent"},
            limit=10,
        )
        assert isinstance(results, list)

    async def test_get_recent_graceful_on_error(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """get_recent() should return [] on error."""
        mock_redis.execute_command = AsyncMock(side_effect=Exception("fail"))
        results = await backend.get_recent(
            namespace_filter={"agent_id": "test-agent"},
        )
        assert results == []


class TestRedisVectorBackendCount:
    """Tests for RedisVectorBackend.count()."""

    async def test_count_returns_int(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """count() should return an integer."""
        mock_redis.execute_command = AsyncMock(return_value=[42])
        result = await backend.count({"agent_id": "test-agent"})
        assert result == 42

    async def test_count_graceful_on_error(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """count() should return 0 on error."""
        mock_redis.execute_command = AsyncMock(side_effect=Exception("fail"))
        result = await backend.count({"agent_id": "test-agent"})
        assert result == 0

    async def test_count_without_configure(self) -> None:
        """count() without configure() should return 0."""
        backend = RedisVectorBackend()
        result = await backend.count({"agent_id": "test-agent"})
        assert result == 0


class TestRedisVectorBackendDeleteExpired:
    """Tests for RedisVectorBackend.delete_expired()."""

    async def test_delete_expired_returns_int(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """delete_expired() should return an integer."""
        mock_redis.execute_command = AsyncMock(return_value=[0])
        result = await backend.delete_expired()
        assert isinstance(result, int)

    async def test_delete_expired_graceful_on_error(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """delete_expired() should return 0 on error."""
        mock_redis.execute_command = AsyncMock(side_effect=Exception("fail"))
        result = await backend.delete_expired()
        assert result == 0


class TestRedisVectorBackendCleanup:
    """Tests for RedisVectorBackend.cleanup()."""

    async def test_cleanup_closes_redis(
        self, backend: RedisVectorBackend, mock_redis: AsyncMock
    ) -> None:
        """cleanup() should close the Redis connection."""
        await backend.cleanup()
        mock_redis.aclose.assert_called_once()
        assert backend._redis is None

    async def test_cleanup_idempotent(self) -> None:
        """cleanup() without configure() should not raise."""
        backend = RedisVectorBackend()
        await backend.cleanup()  # Should not raise



class _IndexRedis:
    """Scripted RediSearch admin replies for configure()'s create / migrate / legacy paths."""

    def __init__(self, *, exists: bool, indexempty: bool, search_ver: int, rejects_indexempty: bool = False) -> None:
        self.exists = exists
        self.indexempty = indexempty
        self.search_ver = search_ver
        self.rejects_indexempty = rejects_indexempty
        self.commands: list[tuple] = []

    async def execute_command(self, *args):
        self.commands.append(args)
        name = args[0]
        if name == "FT.CREATE":
            if self.exists:
                raise Exception("Index already exists")
            if self.rejects_indexempty and "INDEXEMPTY" in args:
                raise Exception("Unknown argument `INDEXEMPTY`")
            self.exists, self.indexempty = True, "INDEXEMPTY" in args
            return b"OK"
        if name == "FT.INFO":
            rows = []
            for field in ("tenant_id", "agent_id", "model_id", "user_id", "session_id", "room_id", "crew_id"):
                row = [b"identifier", field.encode(), b"attribute", field.encode(), b"type", b"TAG", b"SEPARATOR", b","]
                if self.indexempty and field not in ("tenant_id", "agent_id"):
                    row.append(b"INDEXEMPTY")
                rows.append(row)
            return [b"index_name", b"idx:episodes", b"attributes", rows]
        if name == "FT.DROPINDEX":
            self.exists = False
            return b"OK"
        if name == "MODULE LIST":
            return [{b"name": b"search", b"ver": self.search_ver}]
        if name == "FT.ALTER":
            raise Exception("Duplicate field in schema - model_id")
        raise AssertionError(f"unexpected command {args!r}")


def _names(fake: _IndexRedis) -> list[str]:
    return [command[0] for command in fake.commands]


class TestRedisVectorBackendIndexSchema:
    """configure()'s index creation and one-time INDEXEMPTY migration (FEAT-921, issue:ccf7419d7d6c)."""

    async def test_new_index_is_created_with_indexempty(self) -> None:
        fake = _IndexRedis(exists=False, indexempty=False, search_ver=81201)
        backend = RedisVectorBackend(embedding_dim=2)
        backend._redis = fake
        await backend._create_or_migrate_index()
        create = fake.commands[0]
        for dimension in ("model_id", "user_id", "session_id", "room_id", "crew_id"):
            position = create.index(dimension)
            assert create[position + 1 : position + 3] == ("TAG", "INDEXEMPTY")
        assert create[create.index("agent_id") + 2] != "INDEXEMPTY"
        assert backend._indexes_empty is True

    async def test_legacy_index_is_migrated_once(self) -> None:
        fake = _IndexRedis(exists=True, indexempty=False, search_ver=21000)
        backend = RedisVectorBackend(embedding_dim=2)
        backend._redis = fake
        await backend._create_or_migrate_index()
        assert _names(fake) == ["FT.CREATE", "FT.INFO", "MODULE LIST", "FT.DROPINDEX", "FT.CREATE"]
        assert "DD" not in fake.commands[3]  # documents are kept
        assert backend._indexes_empty is True

        fake.commands.clear()
        again = RedisVectorBackend(embedding_dim=2)
        again._redis = fake
        await again._create_or_migrate_index()
        assert _names(fake) == ["FT.CREATE", "FT.INFO"]  # no second drop
        assert again._indexes_empty is True

    async def test_legacy_index_kept_on_old_search_module(self) -> None:
        fake = _IndexRedis(exists=True, indexempty=False, search_ver=20808)
        backend = RedisVectorBackend(embedding_dim=2)
        backend._redis = fake
        await backend._create_or_migrate_index()
        assert "FT.DROPINDEX" not in _names(fake)
        assert backend._indexes_empty is False
        assert await backend.count({"agent_id": "a", "user_id": None}) == 0  # fails closed, no query sent
        assert _names(fake)[-1] == "FT.ALTER"

    async def test_server_rejecting_indexempty_gets_the_legacy_schema(self) -> None:
        fake = _IndexRedis(exists=False, indexempty=False, search_ver=20808, rejects_indexempty=True)
        backend = RedisVectorBackend(embedding_dim=2)
        backend._redis = fake
        await backend._create_or_migrate_index()
        assert _names(fake) == ["FT.CREATE", "FT.CREATE"]
        assert "INDEXEMPTY" not in fake.commands[1]
        assert backend._indexes_empty is False

    async def test_unset_dimension_becomes_empty_tag_clause(self) -> None:
        backend = RedisVectorBackend(embedding_dim=2)
        backend._indexes_empty = True
        clauses = backend._namespace_clauses({"agent_id": "a-1", "user_id": None})
        assert clauses == ["@agent_id:{a\\-1}", '@user_id:{""}']
        backend._indexes_empty = False
        assert backend._namespace_clauses({"agent_id": "a-1", "user_id": None}) is None
