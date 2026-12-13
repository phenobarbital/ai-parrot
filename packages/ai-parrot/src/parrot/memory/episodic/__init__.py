"""Episodic Memory Store for AI-Parrot agents.

Provides long-term experiential memory: what agents did, what happened,
and what they learned — scoped per user, per room, per crew, and per agent.

Every export resolves lazily (PEP 562): ``parrot.memory.episodic.models`` is imported by pure model modules
(``parrot.memory.dynamics.models``), and an eager import here loaded the backends and the navconfig bootstrap
with it (issue:f82571ff889e).
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .cache import (
        EpisodeRedisCache,
    )
    from .embedding import (
        EpisodeEmbeddingProvider,
    )
    from .models import (
        EpisodeCategory,
        EpisodeOutcome,
        EpisodeSearchResult,
        EpisodicMemory,
        MemoryNamespace,
        ReflectionResult,
    )
    from .recall import (
        HybridBM25Strategy,
        RecallStrategy,
        SemanticOnlyStrategy,
    )
    from .reflection import (
        ReflectionEngine,
    )
    from .scoring import (
        HeuristicScorer,
        ImportanceScorer,
        ValueScorer,
    )
    from .store import (
        EpisodicMemoryStore,
    )
    from .tools import (
        EpisodicMemoryToolkit,
    )

_LAZY_EXPORTS: dict[str, str] = {
    "EpisodeRedisCache": ".cache",
    "EpisodeEmbeddingProvider": ".embedding",
    "EpisodeCategory": ".models",
    "EpisodeOutcome": ".models",
    "EpisodeSearchResult": ".models",
    "EpisodicMemory": ".models",
    "MemoryNamespace": ".models",
    "ReflectionResult": ".models",
    "HybridBM25Strategy": ".recall",
    "RecallStrategy": ".recall",
    "SemanticOnlyStrategy": ".recall",
    "ReflectionEngine": ".reflection",
    "HeuristicScorer": ".scoring",
    "ImportanceScorer": ".scoring",
    "ValueScorer": ".scoring",
    "EpisodicMemoryStore": ".store",
    "EpisodicMemoryToolkit": ".tools",
}


def __getattr__(name: str) -> Any:
    """Resolve a package export on first access and cache it."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Expose the lazy exports to :func:`dir`."""
    return sorted(set(globals()) | set(_LAZY_EXPORTS))


__all__ = [
    "EpisodeCategory",
    "EpisodeOutcome",
    "EpisodeRedisCache",
    "EpisodeSearchResult",
    "EpisodeEmbeddingProvider",
    "EpisodicMemory",
    "EpisodicMemoryStore",
    "EpisodicMemoryToolkit",
    "HeuristicScorer",
    "HybridBM25Strategy",
    "ImportanceScorer",
    "MemoryNamespace",
    "RecallStrategy",
    "ReflectionEngine",
    "ReflectionResult",
    "SemanticOnlyStrategy",
    "ValueScorer",
]
