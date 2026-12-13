"""Explicit, resumable vector backfill outside conversation requests.

Run with ``python -m parrot.memory.episodic.backfill --help``.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path
from typing import Any

from .backends.sqlite import SQLiteEpisodeBackend
from .embedding import EpisodeEmbeddingProvider
from .local_embedding import EpisodicEmbeddingConfig, SharedEpisodeEmbeddingProvider

logger = logging.getLogger(__name__)


async def backfill_embeddings(
    backend: SQLiteEpisodeBackend,
    provider: EpisodeEmbeddingProvider,
    namespace_filter: dict[str, Any],
    *,
    embedding_identity: str,
    batch_size: int = 16,
) -> dict[str, int]:
    """Fill missing or mismatched vectors in bounded pages without rewriting source memories.

    Args:
        backend: Configured SQLite backend, owned by the caller.
        provider: Loaded embedding provider, owned by the caller.
        namespace_filter: Explicit tenant and agent, optionally further scoped.
        embedding_identity: Vector-space identity to persist with each successful update.
        batch_size: Maximum number of episodes encoded per batch.

    Returns:
        Counts of updated episodes and concurrent changes skipped; skips can be retried.
    """
    if not namespace_filter.get("tenant_id") or not namespace_filter.get("agent_id"):
        raise ValueError("backfill requires explicit tenant_id and agent_id")
    if batch_size <= 0 or not embedding_identity:
        raise ValueError("backfill requires a positive batch size and embedding identity")
    after_id = ""
    counts = {"updated": 0, "skipped": 0}
    while page := await backend.embedding_backfill_page(
        namespace_filter, embedding_identity, after_id=after_id, limit=batch_size
    ):
        vectors = await provider.embed_batch([provider.get_searchable_text(episode) for episode, _ in page])
        if len(vectors) != len(page) or any(len(vector) != provider.dimension for vector in vectors):
            raise ValueError("backfill provider returned an invalid batch shape")
        for (episode, payload), vector in zip(page, vectors, strict=True):
            updated = await backend.update_episode_embedding(
                episode.episode_id,
                namespace_filter,
                expected_payload=payload,
                embedding=vector,
                embedding_identity=embedding_identity,
            )
            counts["updated" if updated else "skipped"] += 1
        after_id = page[-1][0].episode_id
        logger.info("Episodic vector backfill: updated=%d skipped=%d", counts["updated"], counts["skipped"])
    return counts


async def _run(args: argparse.Namespace) -> None:
    """Own the model and database for one explicit maintenance invocation."""
    path = Path(args.storage_path)
    config = EpisodicEmbeddingConfig(
        model_name=args.model_name,
        revision=args.revision,
        dimension=args.dimension,
        local_files_only=args.local_files_only,
        batch_size=args.batch_size,
    )
    provider = SharedEpisodeEmbeddingProvider.acquire(config)
    try:
        await provider.preload()
        async with SQLiteEpisodeBackend(path) as backend:
            result = await backfill_embeddings(
                backend,
                provider,
                {"tenant_id": args.tenant_id, "agent_id": args.agent_id},
                embedding_identity=config.identity,
                batch_size=config.batch_size,
            )
            logger.info("Backfill complete: %s", result)
    finally:
        await provider.close()


def main() -> None:
    """Parse the explicit maintenance scope and run the offline backfill."""
    defaults = EpisodicEmbeddingConfig()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--storage-path", required=True)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--model-name", default=defaults.model_name)
    parser.add_argument("--revision")
    parser.add_argument("--dimension", type=int, default=defaults.dimension)
    parser.add_argument("--batch-size", type=int, default=defaults.batch_size)
    parser.add_argument("--local-files-only", action="store_true")
    logging.basicConfig(level=logging.INFO)
    args = parser.parse_args()
    if not Path(args.storage_path).is_file():
        parser.error("storage-path must name an existing memory database")
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
