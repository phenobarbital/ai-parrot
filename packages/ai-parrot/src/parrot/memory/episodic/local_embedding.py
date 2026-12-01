"""Shared, preloaded local inference in a dedicated process, without blocking async callers."""

from __future__ import annotations

import asyncio
import hashlib
import json
import multiprocessing
import os
from concurrent.futures import Future, ProcessPoolExecutor
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from parrot._imports import lazy_import

from .embedding import EpisodeEmbeddingProvider

_DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
_DEFAULT_REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"


class EpisodicEmbeddingConfig(BaseModel):
    """Explicit local-model settings; omitted configuration keeps lexical recall enabled."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_name: str = Field(default=_DEFAULT_MODEL, min_length=1)
    revision: str | None = None
    dimension: int = Field(default=384, gt=0)
    device: str = Field(default="cpu", min_length=1)
    batch_size: int = Field(default=16, gt=0, le=128)
    cpu_threads: int = Field(default=1, gt=0, le=32)
    local_files_only: bool = False

    @property
    def resolved_revision(self) -> str | None:
        """Pin the built-in model so a later download cannot silently change its vector space."""
        return self.revision or (_DEFAULT_REVISION if self.model_name == _DEFAULT_MODEL else None)

    @property
    def identity(self) -> str:
        """Identify the vector space independently of device and execution settings."""
        payload = json.dumps([self.model_name, self.resolved_revision, self.dimension], separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


@lru_cache(maxsize=1)
def _worker_model(config: EpisodicEmbeddingConfig) -> Any:
    """Load exactly one model inside the spawned inference worker."""
    # Standalone maintenance does not necessarily import the application configuration
    # before spawning. Establish its cache before Hugging Face freezes environment paths.
    from parrot.conf import HUGGINGFACE_EMBEDDING_CACHE_DIR

    os.environ.setdefault("HF_HOME", str(HUGGINGFACE_EMBEDDING_CACHE_DIR))
    torch = lazy_import("torch", package_name="torch", extra="embeddings")
    torch.set_num_threads(config.cpu_threads)
    sentence_transformers = lazy_import(
        "sentence_transformers", package_name="sentence-transformers", extra="embeddings"
    )
    model = sentence_transformers.SentenceTransformer(
        config.model_name,
        revision=config.resolved_revision,
        device=config.device,
        local_files_only=config.local_files_only,
    )
    if model.get_sentence_embedding_dimension() != config.dimension:
        raise ValueError("configured episodic embedding dimension does not match the model")
    return model


def _worker_encode(config: EpisodicEmbeddingConfig, texts: list[str]) -> list[list[float]]:
    """Encode a batch in the worker; no model objects cross process boundaries."""
    model = _worker_model(config)
    vectors = model.encode(texts, batch_size=config.batch_size, normalize_embeddings=True, show_progress_bar=False)
    return [vector.tolist() for vector in vectors]


class SharedEpisodeEmbeddingProvider(EpisodeEmbeddingProvider):
    """Reference-count a single inference worker per configuration and application process."""

    _providers: dict[tuple[int, EpisodicEmbeddingConfig], SharedEpisodeEmbeddingProvider] = {}

    def __init__(self, config: EpisodicEmbeddingConfig) -> None:
        """Create a lazy process executor; callers acquire ownership through ``acquire``."""
        super().__init__(config.model_name, config.dimension, config.device, config.batch_size)
        self.config = config
        self._owners = 0
        self._executor = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
        self._warmup: Future[list[list[float]]] | None = None

    @property
    def identity(self) -> str:
        """Return the identity stored alongside vectors to prevent mixed-model comparison."""
        return self.config.identity

    @classmethod
    def acquire(cls, config: EpisodicEmbeddingConfig) -> SharedEpisodeEmbeddingProvider:
        """Acquire one owner synchronously before any async initialization can interleave."""
        key = (os.getpid(), config)
        provider = cls._providers.get(key)
        if provider is None:
            provider = cls(config)
            cls._providers[key] = provider
        provider._owners += 1
        return provider

    async def preload(self) -> None:
        """Share model loading and warmup across concurrent agent initialization."""
        if self._warmup is None:
            self._warmup = self._executor.submit(_worker_encode, self.config, ["memory warmup"])
        await asyncio.shield(asyncio.wrap_future(self._warmup))

    async def embed(self, text: str) -> list[float]:
        """Encode one query without running model inference in the application process."""
        return (await self.embed_batch([text]))[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Submit one bounded batch to the shared worker."""
        if not texts:
            return []
        if self._owners == 0:
            raise RuntimeError("episodic embedding provider has been released")
        await self.preload()
        future = self._executor.submit(_worker_encode, self.config, texts)
        return await asyncio.wrap_future(future)

    async def close(self) -> None:
        """Release an owner and stop the worker after the last agent releases it."""
        if self._owners == 0:
            return
        self._owners -= 1
        if self._owners == 0:
            self._providers.pop((os.getpid(), self.config), None)
            self._executor.shutdown(wait=False, cancel_futures=True)
