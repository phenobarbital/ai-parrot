"""Redis Stack (RediSearch) vector backend for episodic memory.

Implements AbstractEpisodeBackend using Redis Stack with HNSW vector index
and RediSearch FT.SEARCH for namespace-filtered vector similarity search.

Requires Redis Stack with the RediSearch module installed.
"""

from __future__ import annotations

import json
import logging
import re
import struct
from datetime import datetime, timezone
from typing import Any

from ..models import (
    EpisodeCategory,
    EpisodeOutcome,
    EpisodeSearchResult,
    EpisodicMemory,
)

logger = logging.getLogger(__name__)

# Redis key prefix for episode hashes
_KEY_PREFIX = "ep:"

# RediSearch index name default
_DEFAULT_INDEX = "idx:episodes"

_TAG_SPECIAL_CHARACTERS = re.compile(r"([\\,.<>{}\[\]\"':;!@#$%^&*()\-+=~|/ ])")

# Namespace dimensions an episode may leave unset (stored as an empty TAG). They are indexed with INDEXEMPTY so a
# ``None`` filter value can match "unset" before KNN/LIMIT (issue:ccf7419d7d6c).
_OPTIONAL_DIMENSIONS = ("model_id", "user_id", "session_id", "room_id", "crew_id")

# RediSearch 2.10.0 (MODULE LIST "ver" 21000) introduced INDEXEMPTY. An older server keeps the legacy schema.
_INDEXEMPTY_MIN_SEARCH_VERSION = 21000

# Write-once, atomic episode write (issue:f36630fccd91 finding d). A hash that already carries ``created_at`` is a
# stored episode and is left alone; a stub without it (an interrupted pre-FEAT-921 HSETNX + HSET) is completed.
_STORE_ONCE_LUA = """
if redis.call('HEXISTS', KEYS[1], 'created_at') == 1 then
  return 0
end
redis.call('HSET', KEYS[1], unpack(ARGV))
return 1
"""


def _embedding_to_bytes(embedding: list[float]) -> bytes:
    """Convert a float list embedding to bytes (IEEE 754 float32).

    Args:
        embedding: List of float values.

    Returns:
        Bytes representation as FLOAT32 array.
    """
    return struct.pack(f"{len(embedding)}f", *embedding)


def _bytes_to_embedding(data: bytes) -> list[float]:
    """Convert bytes back to a float list embedding.

    Args:
        data: Bytes from Redis HASH field.

    Returns:
        List of float values.
    """
    n = len(data) // 4
    return list(struct.unpack(f"{n}f", data))


def _escape_tag_value(value: Any) -> str:
    """Escape a value for an exact RediSearch TAG query."""
    return _TAG_SPECIAL_CHARACTERS.sub(r"\\\1", str(value))


def _matches_unset_dimension(namespace_filter: dict[str, Any]) -> bool:
    """Report a filter a legacy index cannot apply: one that matches only unset dimensions.

    An unset dimension is stored as an empty TAG value. An index without ``INDEXEMPTY`` (created before
    FEAT-921, or on RediSearch < 2.10) does not hold it, so the filter cannot be applied before the limit.
    Callers return no rows instead of ignoring it, because ignoring it would widen the scope to every value of
    that dimension. An ``INDEXEMPTY`` index matches it instead (see ``RedisVectorBackend._namespace_clauses``).

    Args:
        namespace_filter: Dict of field_name -> value; ``None`` asks for unset values only.

    Returns:
        True when the filter names at least one unset-only dimension.
    """
    if any(value is None for value in namespace_filter.values()):
        logger.debug("RedisVectorBackend cannot match unset namespace dimensions; returning no rows")
        return True
    return False


def _already_exists(error: Exception) -> bool:
    """True when a RediSearch error says the index (or field) already exists."""
    return "already exists" in str(error).lower()


def _text(value: Any) -> str:
    """Decode a RESP value to ``str``."""
    return value.decode() if isinstance(value, bytes) else str(value)


def _info_field(info: Any, name: str) -> Any:
    """Read one field of an ``FT.INFO`` reply (RESP2 flat list or RESP3 map)."""
    if isinstance(info, dict):
        for key, value in info.items():
            if _text(key) == name:
                return value
        return None
    items = list(info or [])
    for index in range(0, len(items) - 1, 2):
        if _text(items[index]) == name:
            return items[index + 1]
    return None


def _episode_to_hash(episode: EpisodicMemory) -> dict[str, Any]:
    """Convert an EpisodicMemory to a flat Redis HASH mapping.

    Args:
        episode: The episode to serialize.

    Returns:
        Dict of field_name -> value suitable for Redis HSET.
    """
    return {
        "episode_id": episode.episode_id,
        "created_at": episode.created_at.timestamp(),
        "updated_at": episode.updated_at.timestamp(),
        "expires_at": episode.expires_at.timestamp() if episode.expires_at else -1.0,
        "tenant_id": episode.tenant_id,
        "agent_id": episode.agent_id,
        "model_id": episode.model_id or "",
        "user_id": episode.user_id or "",
        "session_id": episode.session_id or "",
        "room_id": episode.room_id or "",
        "crew_id": episode.crew_id or "",
        "situation": episode.situation,
        "action_taken": episode.action_taken,
        "outcome": episode.outcome.value,
        "outcome_details": episode.outcome_details or "",
        "error_type": episode.error_type or "",
        "error_message": episode.error_message or "",
        "reflection": episode.reflection or "",
        "lesson_learned": episode.lesson_learned or "",
        "suggested_action": episode.suggested_action or "",
        "category": episode.category.value,
        "importance": episode.importance,
        "is_failure": 1 if episode.is_failure else 0,
        "related_tools": json.dumps(episode.related_tools),
        "related_entities": json.dumps(episode.related_entities),
        "metadata": json.dumps(episode.metadata),
        "embedding": _embedding_to_bytes(episode.embedding) if episode.embedding else b"",
    }


def _hash_to_episode(data: dict[str, Any]) -> EpisodicMemory:
    """Convert a Redis HASH mapping back to an EpisodicMemory.

    Args:
        data: Dict from Redis HGETALL or HSET response.

    Returns:
        EpisodicMemory instance.
    """
    expires_ts = float(data.get("expires_at", -1))
    expires_at = datetime.fromtimestamp(expires_ts, tz=timezone.utc) if expires_ts > 0 else None

    embedding_bytes = data.get("embedding", b"")
    embedding = _bytes_to_embedding(embedding_bytes) if embedding_bytes else None

    return EpisodicMemory(
        episode_id=str(data["episode_id"]),
        created_at=datetime.fromtimestamp(float(data["created_at"]), tz=timezone.utc),
        updated_at=datetime.fromtimestamp(float(data["updated_at"]), tz=timezone.utc),
        expires_at=expires_at,
        tenant_id=str(data["tenant_id"]),
        agent_id=str(data["agent_id"]),
        model_id=str(data.get("model_id", "")) or None,
        user_id=str(data["user_id"]) or None,
        session_id=str(data["session_id"]) or None,
        room_id=str(data["room_id"]) or None,
        crew_id=str(data["crew_id"]) or None,
        situation=str(data["situation"]),
        action_taken=str(data["action_taken"]),
        outcome=EpisodeOutcome(str(data["outcome"])),
        outcome_details=str(data.get("outcome_details", "")) or None,
        error_type=str(data.get("error_type", "")) or None,
        error_message=str(data.get("error_message", "")) or None,
        reflection=str(data.get("reflection", "")) or None,
        lesson_learned=str(data.get("lesson_learned", "")) or None,
        suggested_action=str(data.get("suggested_action", "")) or None,
        category=EpisodeCategory(str(data.get("category", "tool_execution"))),
        importance=int(data.get("importance", 5)),
        is_failure=bool(int(data.get("is_failure", 0))),
        related_tools=json.loads(data.get("related_tools", "[]")),
        related_entities=json.loads(data.get("related_entities", "[]")),
        metadata=json.loads(data.get("metadata", "{}")),
        embedding=embedding,
    )


class RedisVectorBackend:
    """Redis Stack (RediSearch) backend for episodic memory vector search.

    Stores episodes as Redis HASHes with a RediSearch index for
    vector similarity (HNSW) and tag-based namespace filtering.

    Requires Redis Stack with the RediSearch module enabled.
    Use ``configure()`` to create the index before performing any operations.

    Graceful degradation: all methods return empty results (or None) on
    connection failure, logging a warning rather than raising.

    Args:
        redis_url: Redis connection URL (e.g., ``redis://localhost:6379``).
        index_name: RediSearch index name. Default ``idx:episodes``.
        embedding_dim: Dimension of the embedding vectors. Default 384.
        hnsw_m: HNSW graph connectivity parameter. Default 16.
        hnsw_ef_construction: HNSW build-time search depth. Default 200.

    Example:
        backend = RedisVectorBackend(redis_url="redis://localhost:6379")
        await backend.configure()
        await backend.store(episode)
        results = await backend.search_similar(embedding=[...], namespace_filter={...})
        await backend.cleanup()
    """

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        index_name: str = _DEFAULT_INDEX,
        embedding_dim: int = 384,
        hnsw_m: int = 16,
        hnsw_ef_construction: int = 200,
    ) -> None:
        self._redis_url = redis_url
        self._index_name = index_name
        self._embedding_dim = embedding_dim
        self._hnsw_m = hnsw_m
        self._hnsw_ef_construction = hnsw_ef_construction
        self._redis: Any = None
        # True once configure() knows the index holds empty TAGs (INDEXEMPTY); until then unset-dimension
        # filters fail closed.
        self._indexes_empty = False

    async def configure(self) -> None:
        """Connect to Redis and create (or migrate) the RediSearch index.

        Creates the index with ``INDEXEMPTY`` on the optional namespace dimensions when it does not exist. An
        existing index without it is migrated once, when the server's RediSearch is >= 2.10: ``FT.DROPINDEX``
        (documents kept) and ``FT.CREATE`` again; RediSearch re-indexes the existing ``ep:`` hashes in the
        background, so queries may return partial results until that finishes. Older servers keep the legacy
        schema, and a ``None`` filter value then returns no rows, as before. Raises a RuntimeError if
        Redis Stack / RediSearch is not available.

        Raises:
            RuntimeError: If RediSearch module is not loaded on the server.
            ImportError: If the redis package is not installed.
        """
        try:
            import redis.asyncio as aioredis
        except ImportError as e:
            raise ImportError(
                "redis[hiredis] package is required for RedisVectorBackend. "
                "Install with: pip install 'redis[hiredis]'"
            ) from e

        self._redis = aioredis.from_url(self._redis_url, decode_responses=False)

        # Verify RediSearch is available
        try:
            modules = await self._redis.execute_command("MODULE LIST")
            has_search = any(b"search" in (m[1] if isinstance(m, list) else m).lower() for m in (modules or []) if m)
            if not has_search:
                raise RuntimeError(
                    "RediSearch module not found on Redis server. "
                    "RedisVectorBackend requires Redis Stack or RediSearch module. "
                    "See: https://redis.io/docs/stack/search/"
                )
        except RuntimeError:
            raise
        except Exception as e:
            logger.warning("Could not verify RediSearch module: %s", e)

        await self._create_or_migrate_index()

    def _index_schema(self, index_empty: bool) -> list[str]:
        """The ``FT.CREATE`` SCHEMA arguments; ``index_empty`` adds ``INDEXEMPTY`` to the optional dimensions."""
        schema = [
            "embedding",
            "VECTOR",
            "HNSW",
            "6",
            "TYPE",
            "FLOAT32",
            "DIM",
            str(self._embedding_dim),
            "DISTANCE_METRIC",
            "COSINE",
            "tenant_id",
            "TAG",
            "agent_id",
            "TAG",
        ]
        for dimension in _OPTIONAL_DIMENSIONS:
            schema.extend([dimension, "TAG", "INDEXEMPTY"] if index_empty else [dimension, "TAG"])
        schema.extend(
            [
                "is_failure",
                "TAG",
                "category",
                "TAG",
                "importance",
                "NUMERIC",
                "SORTABLE",
                "created_at",
                "NUMERIC",
                "SORTABLE",
                "expires_at",
                "NUMERIC",
                "SORTABLE",
                "situation",
                "TEXT",
                "action_taken",
                "TEXT",
                "lesson_learned",
                "TEXT",
            ]
        )
        return schema

    async def _create_index(self, index_empty: bool) -> None:
        """Run ``FT.CREATE`` for this backend's index and key prefix."""
        await self._redis.execute_command(
            "FT.CREATE",
            self._index_name,
            "ON",
            "HASH",
            "PREFIX",
            "1",
            _KEY_PREFIX,
            "SCHEMA",
            *self._index_schema(index_empty),
        )

    async def _create_legacy_index(self) -> None:
        """Create the index without ``INDEXEMPTY`` (a server that rejects it); unset filters fail closed."""
        self._indexes_empty = False
        try:
            await self._create_index(index_empty=False)
            logger.info("RediSearch index created without INDEXEMPTY: %s", self._index_name)
        except Exception as e:
            if _already_exists(e):
                logger.debug("RediSearch index already exists: %s", self._index_name)
            else:
                logger.warning("Failed to create RediSearch index: %s", e)

    async def _create_or_migrate_index(self) -> None:
        """Create the ``INDEXEMPTY`` index, or migrate an existing legacy one (see :meth:`configure`)."""
        try:
            await self._create_index(index_empty=True)
            self._indexes_empty = True
            logger.info("RediSearch index created: %s", self._index_name)
            return
        except Exception as e:
            if not _already_exists(e):
                logger.warning("RediSearch rejected the INDEXEMPTY schema (%s); using the legacy schema", e)
                await self._create_legacy_index()
                return
        logger.debug("RediSearch index already exists: %s", self._index_name)
        missing = await self._dimensions_without_indexempty()
        if missing is None:
            self._indexes_empty = False
            return
        if not missing:
            self._indexes_empty = True
            return
        version = await self._search_module_version()
        if version is None or version < _INDEXEMPTY_MIN_SEARCH_VERSION:
            logger.warning(
                "RediSearch index %s lacks INDEXEMPTY and the server cannot add it (search module %s); "
                "filters on unset namespace dimensions return no rows",
                self._index_name,
                version,
            )
            self._indexes_empty = False
            await self._ensure_model_index_field()
            return
        await self._migrate_index(missing)

    async def _dimensions_without_indexempty(self) -> list[str] | None:
        """Optional dimensions the existing index does not hold empty values for; ``None`` when unreadable."""
        try:
            info = await self._redis.execute_command("FT.INFO", self._index_name)
        except Exception as e:
            logger.warning("Could not read RediSearch index info for %s: %s", self._index_name, e)
            return None
        flagged: set[str] = set()
        for row in _info_field(info, "attributes") or []:
            # RESP2 rows are flat lists (``identifier, x, attribute, x, type, TAG, ..., INDEXEMPTY``); RESP3 rows maps.
            pairs = row.items() if isinstance(row, dict) else [(token, None) for token in row]
            tokens = [_text(token) for pair in pairs for token in pair if token is not None]
            if "INDEXEMPTY" not in tokens:
                continue
            if "attribute" in tokens and tokens.index("attribute") + 1 < len(tokens):
                flagged.add(tokens[tokens.index("attribute") + 1])
            elif "identifier" in tokens and tokens.index("identifier") + 1 < len(tokens):
                flagged.add(tokens[tokens.index("identifier") + 1])
        return [dimension for dimension in _OPTIONAL_DIMENSIONS if dimension not in flagged]

    async def _search_module_version(self) -> int | None:
        """The RediSearch module version from ``MODULE LIST`` (e.g. 21000 for 2.10.0), or ``None``."""
        try:
            modules = await self._redis.execute_command("MODULE LIST")
        except Exception as e:
            logger.debug("MODULE LIST failed: %s", e)
            return None
        for module in modules or []:
            if isinstance(module, dict):
                fields = {_text(key).lower(): value for key, value in module.items()}
            else:
                items = list(module or [])
                fields = {_text(items[i]).lower(): items[i + 1] for i in range(0, len(items) - 1, 2)}
            if _text(fields.get("name", "")).lower() in ("search", "ft"):
                try:
                    return int(_text(fields.get("ver")))
                except (TypeError, ValueError):
                    return None
        return None

    async def _migrate_index(self, missing: list[str]) -> None:
        """Re-create a legacy index with ``INDEXEMPTY``; the hashes stay and are re-indexed by RediSearch."""
        logger.info(
            "Migrating RediSearch index %s: INDEXEMPTY on %s (documents are kept and re-indexed)",
            self._index_name,
            ", ".join(missing),
        )
        try:
            await self._redis.execute_command("FT.DROPINDEX", self._index_name)
        except Exception as e:
            if "unknown index" not in str(e).lower():
                logger.warning("Could not drop legacy RediSearch index %s: %s", self._index_name, e)
                self._indexes_empty = False
                return
        try:
            await self._create_index(index_empty=True)
        except Exception as e:
            if _already_exists(e):
                # Another process re-created it first: trust what it built.
                self._indexes_empty = (await self._dimensions_without_indexempty()) == []
                return
            logger.warning("Re-creating %s with INDEXEMPTY failed (%s); restoring the legacy schema", self._index_name, e)
            await self._create_legacy_index()
            return
        self._indexes_empty = True
        logger.info("RediSearch index migrated: %s", self._index_name)

    def _namespace_clauses(self, namespace_filter: dict[str, Any]) -> list[str] | None:
        """TAG pre-filter clauses for ``namespace_filter``; ``None`` when the index cannot apply it (fail closed).

        A ``None`` value asks for an unset optional dimension: ``@field:{""}`` on an ``INDEXEMPTY`` index.

        Args:
            namespace_filter: Dict of field_name -> value; ``None`` matches unset values only.

        Returns:
            The clauses, or ``None`` when the filter names an unset dimension the index does not hold.
        """
        if not self._indexes_empty and _matches_unset_dimension(namespace_filter):
            return None
        clauses: list[str] = []
        for field, value in namespace_filter.items():
            if value is None:
                if field not in _OPTIONAL_DIMENSIONS:
                    logger.debug("Namespace dimension %s cannot be unset; returning no rows", field)
                    return None
                clauses.append(f'@{field}:{{""}}')
            else:
                clauses.append(f"@{field}:{{{_escape_tag_value(value)}}}")
        return clauses

    async def _ensure_model_index_field(self) -> None:
        """Add the optional model TAG field to an existing index."""
        try:
            await self._redis.execute_command(
                "FT.ALTER",
                self._index_name,
                "SCHEMA",
                "ADD",
                "model_id",
                "TAG",
            )
        except Exception as e:
            error_msg = str(e).lower()
            if "already exists" in error_msg or "duplicate" in error_msg:
                logger.debug("RediSearch model_id field already exists: %s", self._index_name)
            else:
                raise

    async def cleanup(self) -> None:
        """Close the Redis connection pool.

        Safe to call even if configure() was not called.
        """
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception as e:
                logger.warning("Error closing Redis connection: %s", e)
            finally:
                self._redis = None

    async def store(self, episode: EpisodicMemory) -> str:
        """Store an episode as a Redis HASH, atomically and write-once.

        Args:
            episode: The episode to store.

        Returns:
            The episode_id of the stored episode, or the episode_id on failure.
        """
        if self._redis is None:
            logger.warning("RedisVectorBackend not configured; store() is a no-op")
            return episode.episode_id

        try:
            key = f"{_KEY_PREFIX}{episode.episode_id}"
            arguments: list[Any] = []
            for field, value in _episode_to_hash(episode).items():
                arguments.extend((field, value))
            # One atomic, write-once EVAL: an existing episode is never overwritten, a stub is completed.
            written = await self._redis.eval(_STORE_ONCE_LUA, 1, key, *arguments)
            if written:
                logger.debug("Stored episode %s", episode.episode_id)
            return episode.episode_id
        except Exception as e:
            logger.warning("RedisVectorBackend.store() failed: %s", e)
            return episode.episode_id

    async def search_similar(
        self,
        embedding: list[float],
        namespace_filter: dict[str, Any],
        top_k: int = 5,
        score_threshold: float = 0.3,
        include_failures_only: bool = False,
    ) -> list[EpisodeSearchResult]:
        """Search episodes by KNN vector similarity with namespace pre-filtering.

        Builds a RediSearch FT.SEARCH query with TAG pre-filters and KNN
        vector search on the embedding field.

        Args:
            embedding: Query embedding vector (must match embedding_dim).
            namespace_filter: Dict of field_name -> value for TAG pre-filtering.
            top_k: Maximum results to return.
            score_threshold: Minimum cosine similarity score (0-1).
            include_failures_only: If True, only return is_failure=1 episodes.

        Returns:
            List of EpisodeSearchResult ranked by similarity (highest first).
        """
        if self._redis is None:
            logger.warning("RedisVectorBackend not configured; search_similar() returns []")
            return []
        clauses = self._namespace_clauses(namespace_filter)
        if clauses is None:
            return []

        try:
            # Pre-filter string for TAG fields (applied before KNN)
            filter_parts = list(clauses)

            if include_failures_only:
                filter_parts.append("@is_failure:{1}")

            pre_filter = " ".join(filter_parts) if filter_parts else "*"

            # KNN query
            query = f"({pre_filter})=>[KNN {top_k} @embedding $vec AS vector_score]"

            embedding_bytes = _embedding_to_bytes(embedding)

            raw = await self._redis.execute_command(
                "FT.SEARCH",
                self._index_name,
                query,
                "PARAMS",
                "2",
                "vec",
                embedding_bytes,
                "SORTBY",
                "vector_score",
                "LIMIT",
                "0",
                str(top_k),
                "RETURN",
                "0",
                "DIALECT",
                "2",
            )

            if not raw or len(raw) < 2:
                return []

            results: list[EpisodeSearchResult] = []
            # FT.SEARCH returns [total, key1, [fields...], key2, [fields...], ...]
            # With RETURN 0, it returns keys only: [total, key1, [], key2, [], ...]
            idx = 1
            while idx < len(raw):
                key = raw[idx].decode() if isinstance(raw[idx], bytes) else raw[idx]
                idx += 2  # skip key and empty field list

                # Fetch the full hash
                hash_data = await self._redis.hgetall(key)
                if not hash_data:
                    continue

                # Decode bytes keys/values
                decoded = {}
                for k, v in hash_data.items():
                    dk = k.decode() if isinstance(k, bytes) else k
                    if dk == "embedding":
                        decoded[dk] = v  # keep as bytes for conversion
                    else:
                        decoded[dk] = v.decode() if isinstance(v, bytes) else v

                episode = _hash_to_episode(decoded)

                # Compute semantic similarity score (cosine)
                if episode.embedding and embedding:
                    dot = sum(a * b for a, b in zip(embedding, episode.embedding, strict=False))
                    norm_a = sum(x * x for x in embedding) ** 0.5
                    norm_b = sum(x * x for x in episode.embedding) ** 0.5
                    score = dot / (norm_a * norm_b) if norm_a and norm_b else 0.0
                    score = max(0.0, min(1.0, score))
                else:
                    score = 0.0

                if score >= score_threshold:
                    results.append(
                        EpisodeSearchResult(
                            **episode.model_dump(),
                            embedding=episode.embedding,
                            score=score,
                        )
                    )

            results.sort(key=lambda r: r.score, reverse=True)
            return results

        except Exception as e:
            logger.warning("RedisVectorBackend.search_similar() failed: %s", e)
            return []

    async def get_recent(
        self,
        namespace_filter: dict[str, Any],
        limit: int = 10,
        since: datetime | None = None,
    ) -> list[EpisodicMemory]:
        """Get recent episodes by namespace, ordered by created_at DESC.

        Args:
            namespace_filter: Dict of field_name -> value for TAG filtering.
            limit: Maximum results to return.
            since: Only return episodes created after this datetime.

        Returns:
            List of recent episodes.
        """
        if self._redis is None:
            logger.warning("RedisVectorBackend not configured; get_recent() returns []")
            return []
        clauses = self._namespace_clauses(namespace_filter)
        if clauses is None:
            return []

        try:
            filter_parts = list(clauses)

            if since is not None:
                filter_parts.append(f"@created_at:[{since.timestamp()} +inf]")

            query_filter = " ".join(filter_parts) if filter_parts else "*"

            raw = await self._redis.execute_command(
                "FT.SEARCH",
                self._index_name,
                query_filter,
                "SORTBY",
                "created_at",
                "DESC",
                "LIMIT",
                "0",
                str(limit),
                "RETURN",
                "0",
                "DIALECT",
                "2",
            )

            if not raw or len(raw) < 2:
                return []

            episodes = []
            idx = 1
            while idx < len(raw):
                key = raw[idx].decode() if isinstance(raw[idx], bytes) else raw[idx]
                idx += 2

                hash_data = await self._redis.hgetall(key)
                if not hash_data:
                    continue

                decoded = {}
                for k, v in hash_data.items():
                    dk = k.decode() if isinstance(k, bytes) else k
                    if dk == "embedding":
                        decoded[dk] = v
                    else:
                        decoded[dk] = v.decode() if isinstance(v, bytes) else v

                episodes.append(_hash_to_episode(decoded))

            return episodes

        except Exception as e:
            logger.warning("RedisVectorBackend.get_recent() failed: %s", e)
            return []

    async def get_failures(
        self,
        agent_id: str,
        tenant_id: str = "default",
        limit: int = 5,
    ) -> list[EpisodicMemory]:
        """Get recent failure episodes for an agent.

        Args:
            agent_id: Agent identifier.
            tenant_id: Tenant identifier.
            limit: Maximum results to return.

        Returns:
            List of failure episodes, most recent first.
        """
        return await self.get_recent(
            namespace_filter={
                "agent_id": agent_id,
                "tenant_id": tenant_id,
                "is_failure": "1",
            },
            limit=limit,
        )

    async def delete_expired(self) -> int:
        """Delete episodes that have passed their expires_at timestamp.

        Scans all episodes and deletes those with expires_at < now.

        Returns:
            Number of episodes deleted.
        """
        if self._redis is None:
            logger.warning("RedisVectorBackend not configured; delete_expired() returns 0")
            return 0

        try:
            now = datetime.now(timezone.utc).timestamp()
            # Find expired episodes via RediSearch
            raw = await self._redis.execute_command(
                "FT.SEARCH",
                self._index_name,
                f"@expires_at:[-inf ({now}]",
                "LIMIT",
                "0",
                "1000",
                "RETURN",
                "0",
                "DIALECT",
                "2",
            )

            if not raw or len(raw) < 2:
                return 0

            keys = []
            idx = 1
            while idx < len(raw):
                key = raw[idx].decode() if isinstance(raw[idx], bytes) else raw[idx]
                keys.append(key)
                idx += 2

            if keys:
                await self._redis.delete(*keys)
                logger.info("Deleted %d expired episodes from Redis", len(keys))

            return len(keys)

        except Exception as e:
            logger.warning("RedisVectorBackend.delete_expired() failed: %s", e)
            return 0

    async def update_metadata(
        self,
        episode_ids: list[str],
        patch: dict[str, Any],
    ) -> int:
        """Merge ``patch`` into the stored ``metadata`` JSON field.

        Reads each episode's current metadata, merges ``patch`` into it,
        and rewrites only the ``metadata`` HASH field — all other fields
        (including the vector) are left untouched.

        Args:
            episode_ids: Episode ids to patch. Unknown ids are ignored.
            patch: Key-value pairs merged into each episode's ``metadata``.

        Returns:
            Number of episodes actually updated.
        """
        if not episode_ids:
            return 0

        if self._redis is None:
            logger.warning("RedisVectorBackend not configured; update_metadata() returns 0")
            return 0

        updated = 0
        for episode_id in episode_ids:
            key = f"{_KEY_PREFIX}{episode_id}"
            try:
                raw_metadata = await self._redis.hget(key, "metadata")
                if raw_metadata is None:
                    # Unknown/missing episode — not an error, just skip.
                    if not await self._redis.exists(key):
                        continue
                    raw_metadata = b"{}"
                current = json.loads(raw_metadata.decode() if isinstance(raw_metadata, bytes) else raw_metadata)
                current.update(patch)
                await self._redis.hset(key, "metadata", json.dumps(current))
                updated += 1
            except Exception as e:
                logger.warning(
                    "RedisVectorBackend.update_metadata() failed for %s: %s",
                    episode_id,
                    e,
                )

        return updated

    async def count(self, namespace_filter: dict[str, Any]) -> int:
        """Count episodes matching a namespace filter.

        Args:
            namespace_filter: Dict of field_name -> value for TAG filtering.

        Returns:
            Number of matching episodes.
        """
        if self._redis is None:
            logger.warning("RedisVectorBackend not configured; count() returns 0")
            return 0
        clauses = self._namespace_clauses(namespace_filter)
        if clauses is None:
            return 0

        try:
            filter_parts = list(clauses)
            query_filter = " ".join(filter_parts) if filter_parts else "*"

            raw = await self._redis.execute_command(
                "FT.SEARCH",
                self._index_name,
                query_filter,
                "LIMIT",
                "0",
                "0",
                "DIALECT",
                "2",
            )

            # FT.SEARCH with LIMIT 0 0 returns [total_count]
            return int(raw[0]) if raw else 0

        except Exception as e:
            logger.warning("RedisVectorBackend.count() failed: %s", e)
            return 0
