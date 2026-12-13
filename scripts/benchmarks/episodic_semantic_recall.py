"""Measure real local-model startup, recall and recording against lexical memory.

Run from the repository root with ``python -m scripts.benchmarks.episodic_semantic_recall``.
Only temporary synthetic episodes are used. Model download requires ``--allow-download``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import platform
import statistics
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Any

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.local_embedding import EpisodicEmbeddingConfig, SharedEpisodeEmbeddingProvider
from parrot.memory.episodic.models import EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.memory.unified.manager import UnifiedMemoryManager

logger = logging.getLogger(__name__)
_QUERIES = (
    "¿Cómo resolvimos el problema al iniciar sesión?",
    "Necesito recordar cómo corregimos la autenticación del servicio.",
    "¿Qué hicimos cuando falló la conexión a la base de datos?",
    "How did we fix the login problem last time?",
)
_MEMORIES = (
    "Las credenciales habían caducado. Renovamos la contraseña y recuperamos el acceso.",
    "El token de autenticación expiró. Solicitamos uno nuevo y reintentamos la operación.",
    "El servidor PostgreSQL rechazaba conexiones. Corregimos la configuración del puerto.",
    "The user could not log in. Resetting the password restored access to the application.",
)


def summary(samples: list[float]) -> dict[str, float]:
    """Report milliseconds with nearest-rank p95, without optional statistics packages."""
    ordered = sorted(samples)
    return {
        "p50_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3),
    }


async def benchmark(args: argparse.Namespace) -> dict[str, Any]:
    """Own one real model and isolated synthetic memory database for all measurements."""
    config = EpisodicEmbeddingConfig(
        model_name=args.model_name,
        revision=args.revision,
        local_files_only=not args.allow_download,
        cpu_threads=args.cpu_threads,
    )
    provider = SharedEpisodeEmbeddingProvider.acquire(config)
    try:
        started = perf_counter()
        await provider.preload()
        cold_ms = (perf_counter() - started) * 1000
        logger.info("Model loaded and warmed in %.1f ms", cold_ms)
        with tempfile.TemporaryDirectory(prefix="parrot-semantic-benchmark-") as temporary:
            async with SQLiteEpisodeBackend(Path(temporary) / "memory.db") as backend:
                seed_vectors = await provider.embed_batch(list(_MEMORIES))
                namespace = MemoryNamespace(tenant_id="benchmark", agent_id="benchmark", user_id="user")
                for index in range(args.episodes):
                    await backend.store(
                        EpisodicMemory(
                            episode_id=f"seed-{index:06}",
                            **namespace.model_dump(exclude={"session_id"}),
                            session_id="past",
                            situation=_MEMORIES[index % len(_MEMORIES)],
                            action_taken="Resolved the incident.",
                            outcome=EpisodeOutcome.PARTIAL,
                            embedding=seed_vectors[index % len(seed_vectors)],
                            metadata={"embedding_identity": config.identity},
                        )
                    )
                stores = {
                    "lexical": EpisodicMemoryStore(backend),
                    "semantic": EpisodicMemoryStore(backend, embedding_provider=provider),
                }
                proof_scope = MemoryNamespace(tenant_id="benchmark", agent_id="semantic-proof", user_id="user")
                proof_episode = await stores["semantic"].record_episode(
                    namespace=proof_scope,
                    situation="Restablecimos la contraseña del usuario.",
                    action_taken="Renovación de credenciales.",
                    outcome=EpisodeOutcome.PARTIAL,
                    generate_reflection=False,
                )
                proof_query = "Olvidé mi clave de acceso"
                lexical_proof = await stores["lexical"].recall_interactions(proof_query, proof_scope)
                semantic_proof = await stores["semantic"].recall_interactions(proof_query, proof_scope)
                semantic_match = next(
                    (item for item in semantic_proof if item.episode_id == proof_episode.episode_id), None
                )
                if lexical_proof or semantic_match is None:
                    raise RuntimeError("real-model Spanish paraphrase did not demonstrate semantic-only recall")
                managers = {
                    name: UnifiedMemoryManager(namespace=namespace, episodic_store=store)
                    for name, store in stores.items()
                }
                scope = MemoryRequestScope(
                    tenant_id="benchmark",
                    agent_id="benchmark",
                    user_id="user",
                    session_id="current",
                    turn_id="benchmark",
                    identity_provenance="runtime_derived",
                )
                samples: dict[str, list[float]] = {name: [] for name in managers}

                async def recall(name: str, index: int, measured: bool = True) -> None:
                    started = perf_counter()
                    await managers[name].prepare_context(_QUERIES[index % len(_QUERIES)], scope=scope)
                    if measured:
                        samples[name].append((perf_counter() - started) * 1000)

                for name in managers:
                    await recall(name, 0, measured=False)
                for index in range(0, args.iterations, args.concurrency):
                    for name in managers:
                        await asyncio.gather(
                            *(
                                recall(name, item)
                                for item in range(index, min(index + args.concurrency, args.iterations))
                            )
                        )
                recall_results = {name: summary(values) for name, values in samples.items()}
                write_results: dict[str, dict[str, float]] = {}
                for name, store in stores.items():
                    writes: list[float] = []
                    for index in range(args.iterations):
                        started = perf_counter()
                        await store.record_episode(
                            namespace=namespace,
                            situation=_QUERIES[index % len(_QUERIES)],
                            action_taken=_MEMORIES[index % len(_MEMORIES)],
                            outcome=EpisodeOutcome.PARTIAL,
                            generate_reflection=False,
                        )
                        writes.append((perf_counter() - started) * 1000)
                    write_results[name] = summary(writes)
                increment = recall_results["semantic"]["p95_ms"] - recall_results["lexical"]["p95_ms"]
                return {
                    "model": config.model_name,
                    "revision": config.resolved_revision,
                    "cpu_threads": config.cpu_threads,
                    "cpu_count": os.cpu_count(),
                    "platform": platform.platform(),
                    "episodes": args.episodes,
                    "iterations": args.iterations,
                    "concurrency": args.concurrency,
                    "startup_including_warmup_ms": round(cold_ms, 3),
                    "recall": recall_results,
                    "record_episode_sequential": write_results,
                    "recall_p95_increment_ms": round(increment, 3),
                    "recall_p95_increment_under_200ms": increment < 200,
                    "spanish_semantic_only_match_score": round(semantic_match.score, 4),
                    "limitations": "Synthetic scoped SQLite corpus; excludes LLM generation, HTTP and production contention.",
                }
    finally:
        await provider.close()


def main() -> None:
    """Write measured evidence to a JSON artifact and report it through logging."""
    defaults = EpisodicEmbeddingConfig()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-name", default=defaults.model_name)
    parser.add_argument("--revision")
    parser.add_argument("--episodes", type=int, default=500)
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--cpu-threads", type=int, default=1)
    parser.add_argument("--allow-download", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("artifacts/logs/episodic_semantic_benchmark.json"))
    args = parser.parse_args()
    if min(args.episodes, args.iterations, args.concurrency) <= 0:
        parser.error("episodes, iterations and concurrency must be positive")
    logging.basicConfig(level=logging.INFO)
    result = asyncio.run(benchmark(args))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    logger.info("Benchmark: %s", json.dumps(result))


if __name__ == "__main__":
    main()
