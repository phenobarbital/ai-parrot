"""
EmbeddingRegistry — Process-wide singleton for embedding model caching.

Provides LRU eviction, per-key async locks for concurrent-safe loading,
GPU memory tracking, and explicit preload/unload APIs.

Usage:
    from parrot.embeddings.registry import EmbeddingRegistry

    # Get or create cached model (async)
    model = await EmbeddingRegistry.instance().get_or_create("all-MiniLM-L6-v2")

    # Sync variant (for @property contexts)
    model = EmbeddingRegistry.instance().get_or_create_sync("all-MiniLM-L6-v2")

    # Preload models at startup
    await EmbeddingRegistry.instance().preload([
        {"model_name": "all-MiniLM-L6-v2", "model_type": "huggingface"},
    ])
"""
from __future__ import annotations
import asyncio
import os
import threading
import weakref
import importlib
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple, Any

from navconfig.logging import logging
from parrot._imports import lazy_import  # noqa: F401 — used by subclasses for lazy sentence-transformers


# FEAT-150: CacheKey extended from 2-tuple to 3-tuple to include the
# Matryoshka truncation dimension.  The third element is None when no
# truncation is requested, preserving backward-compat for all existing
# callers that pass only (model_name, model_type).
# FEAT-237: Extended to 5-tuple to include backend and file_name so that
# two callers requesting different backends for the same model do not get
# the same cached instance (cache key collision fix).
# FEAT-1053: Extended to 6-tuple to include the provider output dimension
# (``output_dimensionality`` / ``dimensions``) so two callers requesting
# different vector sizes for the same model get separate cached instances.
CacheKey = Tuple[str, str, Optional[int], Optional[str], Optional[str], Optional[int]]
# (model_name, model_type, matryoshka_dim, backend, file_name, output_dim)

# Live registries, held weakly so a dropped registry is collected even though
# the module-level fork hook below is registered only once per process.
_LIVE_REGISTRIES: "weakref.WeakSet[EmbeddingRegistry]" = weakref.WeakSet()


@dataclass
class RegistryStats:
    """Statistics exposed by the EmbeddingRegistry."""

    loaded_models: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    evictions: int = 0
    gpu_memory_mb: Optional[float] = None


class _SkillEncoderEntry:
    """Private per-key bookkeeping for one shared raw skill encoder.

    Tracks the thread-safe load completion, the owner (lease) count, the
    number of pinned in-flight uses and the retirement flag.  All fields
    are mutated only while holding the registry's raw-state lock.
    """

    __slots__ = ("future", "owners", "pins", "retiring")

    def __init__(self, future: Future) -> None:
        self.future: Future = future
        self.owners: int = 0
        self.pins: int = 0
        self.retiring: bool = False


class SkillEncoderPin:
    """One reserved in-flight use of a shared skill encoder, released exactly once (FEAT-1053)."""

    def __init__(self, registry: "EmbeddingRegistry", key: str, entry: "_SkillEncoderEntry", model: Any) -> None:
        self._registry = registry
        self._key = key
        self._entry = entry
        self.model: Any = model
        self._state = "reserved"
        self._lock = threading.Lock()

    def claim(self) -> bool:
        """Worker side: reserved -> claimed. False when the pin was already released (the worker must not run)."""
        with self._lock:
            if self._state != "reserved":
                return False
            self._state = "claimed"
            return True

    def release_if_unclaimed(self) -> bool:
        """Awaiter side: reserved -> released and unpin; True. False when claimed or already released."""
        with self._lock:
            if self._state != "reserved":
                return False
            self._state = "released"
        # Unpin AFTER leaving the pin lock: _skill_unpin takes the registry's
        # _skill_lock, which must never be acquired while holding this lock.
        self._registry._skill_unpin(self._key, self._entry)
        return True

    def release(self) -> None:
        """Idempotent: the first call unpins (outside the pin lock), later calls do nothing."""
        with self._lock:
            if self._state == "released":
                return
            self._state = "released"
        self._registry._skill_unpin(self._key, self._entry)

    def __enter__(self) -> Any:
        """claim() and return the model; RuntimeError when the pin was already released."""
        if not self.claim():
            raise RuntimeError("SkillEncoderPin entered after release()")
        return self.model

    def __exit__(self, *exc_info: Any) -> None:
        """release()."""
        self.release()


class SkillEncoderLease:
    """Hold a borrowed encoder. # shortcut: local encoders only, revisit for a second compatible provider."""

    def __init__(
        self,
        registry: "EmbeddingRegistry",
        key: str,
        entry: _SkillEncoderEntry,
        model: Any,
        reused: bool,
    ) -> None:
        self._registry = registry
        self._key = key
        self._entry = entry
        self.model: Any = model
        self.reused: bool = reused
        self._released: bool = False

    def use(self) -> SkillEncoderPin:
        """Reserve one pin; RuntimeError("SkillEncoderLease.use() called after release()") after release().

        Returns:
            A ``SkillEncoderPin`` holding the shared encoder.  The pin is
            claimed atomically on entry and released exactly once, so an
            active inference keeps the model alive even across an
            administrative ``clear()``.

        Raises:
            RuntimeError: If the lease was already released.
        """
        registry = self._registry
        with registry._skill_lock:
            if self._released:
                raise RuntimeError("SkillEncoderLease.use() called after release()")
            self._entry.pins += 1
        return SkillEncoderPin(registry, self._key, self._entry, self.model)

    async def release(self) -> None:
        """Relinquish one owner once, allowing queued and running work to drain."""
        registry = self._registry
        with registry._skill_lock:
            if self._released:
                return
            self._released = True
        registry._skill_release_owner(self._key, self._entry)


class EmbeddingRegistry:
    """Process-wide singleton for embedding model caching with LRU eviction.

    Bots, stores and KBs reuse a wrapper when all five cache key fields match.

    Eviction is LRU (Least Recently Used) and triggers when the cache
    exceeds ``max_models``.  Eviction calls ``model.free()`` and logs a
    warning so operators can tune ``max_models``.

    Thread-safety:
        - Singleton creation is protected by a ``threading.Lock``.
        - Async concurrent first-access for the *same* key is serialised
          by a per-key ``asyncio.Lock``.  Different keys do NOT block each
          other.
        - The sync variant (``get_or_create_sync``) uses a ``threading.Lock``
          and NEVER calls ``asyncio.run()`` — safe to call from within a
          running event loop.
    """

    _instance: Optional["EmbeddingRegistry"] = None
    _instance_lock: threading.Lock = threading.Lock()

    def __init__(self, max_models: int = None) -> None:
        """Initialise the registry.  Called internally by ``instance()`` only."""
        from . import supported_embeddings as _supported_embeddings  # noqa: E402
        from ..conf import EMBEDDING_REGISTRY_MAX_MODELS  # noqa: E402

        self._supported_embeddings = _supported_embeddings
        self._max_models: int = max_models or EMBEDDING_REGISTRY_MAX_MODELS
        self._cache: OrderedDict[CacheKey, Any] = OrderedDict()
        # Per-key async locks so concurrent requests for *different* models
        # do not block each other.
        self._async_locks: Dict[CacheKey, asyncio.Lock] = {}
        # A global threading lock guards mutation of _async_locks dict itself
        # and also the sync path.
        self._sync_lock: threading.Lock = threading.Lock()
        self._stats: Dict[str, int] = {
            "hits": 0,
            "misses": 0,
            "evictions": 0,
        }
        self.logger = logging.getLogger("parrot.EmbeddingRegistry")
        # FEAT-1035: separate state for shared raw skill encoders.  Kept
        # fully independent from the wrapper LRU above so wrapper eviction
        # can never free a model with active owners or in-flight inference.
        self._skill_lock: threading.Lock = threading.Lock()
        self._skill_entries: Dict[str, _SkillEncoderEntry] = {}
        # FEAT-1053: one module-level fork hook walks this WeakSet instead of
        # a per-instance closure that would keep every registry alive.
        _LIVE_REGISTRIES.add(self)

    # ------------------------------------------------------------------
    # Singleton
    # ------------------------------------------------------------------

    @classmethod
    def instance(cls, max_models: int = None) -> "EmbeddingRegistry":
        """Get or create the process-wide singleton.

        Args:
            max_models: Override the LRU cache size.  Only respected on the
                *first* call — subsequent calls return the existing instance.

        Returns:
            The singleton ``EmbeddingRegistry`` instance.
        """
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls(max_models=max_models)
            return cls._instance

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_matryoshka_dim(kwargs: dict) -> Optional[int]:
        """Extract the Matryoshka truncation dimension from kwargs.

        Returns ``None`` when the caller did not pass ``matryoshka``,
        passed ``None``, or set ``enabled=False``.  This value becomes
        the third element of the cache key so two bots that use the same
        model but different truncation dimensions always land in separate
        cache slots.

        This helper is intentionally permissive — full validation belongs
        to ``validate_against_catalog`` which is invoked inside
        ``SentenceTransformerModel.__init__``.  The registry only needs a
        stable cache discriminator.

        Args:
            kwargs: The ``**kwargs`` dict passed to ``get_or_create`` /
                ``get_or_create_sync``.

        Returns:
            The requested truncation dimension as an ``int``, or ``None``.
        """
        cfg = kwargs.get("matryoshka")
        if not isinstance(cfg, dict):
            return None
        if not cfg.get("enabled"):
            return None
        dim = cfg.get("dimension")
        return int(dim) if isinstance(dim, int) and dim > 0 else None

    @staticmethod
    def _extract_output_dim(kwargs: dict) -> Optional[int]:
        """output_dimensionality, else dimensions, when a positive int; otherwise None.

        Reads without popping: the provider constructor still needs the
        kwarg.  ``bool`` is rejected even though it is an ``int`` subclass.

        Args:
            kwargs: The ``**kwargs`` dict passed to ``get_or_create`` /
                ``get_or_create_sync``.

        Returns:
            The requested provider output dimension as an ``int``, or ``None``.
        """
        value = kwargs.get("output_dimensionality")
        if not (isinstance(value, int) and not isinstance(value, bool) and value > 0):
            value = kwargs.get("dimensions")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return int(value)
        return None

    def _build_model(self, model_name: str, model_type: str, **kwargs) -> Any:
        """Instantiate an embedding model using ``supported_embeddings``.

        Args:
            model_name: Model identifier (e.g. ``"all-MiniLM-L6-v2"``).
            model_type: Registry key (e.g. ``"huggingface"``).
            **kwargs: Extra keyword arguments forwarded to the model class.

        Returns:
            An instantiated ``EmbeddingModel`` subclass instance.

        Raises:
            ValueError: If ``model_type`` is not in ``supported_embeddings``.
            ImportError: If the model module cannot be imported.
        """
        if model_type not in self._supported_embeddings:
            raise ValueError(
                f"Unsupported embedding model type: '{model_type}'. "
                f"Supported: {list(self._supported_embeddings)}"
            )
        cls_name = self._supported_embeddings[model_type]
        module_path = f"parrot.embeddings.{model_type}"
        try:
            module = importlib.import_module(module_path)
            klass = getattr(module, cls_name)
            return klass(model_name=model_name, **kwargs)
        except ImportError as exc:
            raise ImportError(
                f"Cannot import embedding module '{module_path}': {exc}"
            ) from exc

    def _evict_if_needed(self) -> None:
        """Evict the oldest cache entry if the cache is full.

        This is called while holding an appropriate lock — but since
        ``asyncio.Lock`` can only be awaited (not ``with``-used), the
        caller must ensure serialisation for the async path.
        """
        while len(self._cache) >= self._max_models:
            # popitem(last=False) removes the *oldest* (LRU) entry
            evicted_key, evicted_model = self._cache.popitem(last=False)
            self._stats["evictions"] += 1
            # evicted_key is a 6-tuple (model_name, model_type, matryoshka_dim, backend, file_name, output_dim)
            self.logger.warning(
                "Evicting embedding model '%s' (type=%s, matryoshka_dim=%s, backend=%s, output_dim=%s) "
                "from cache (cache full: %d/%d)",
                evicted_key[0],
                evicted_key[1],
                evicted_key[2] if len(evicted_key) > 2 else None,
                evicted_key[3] if len(evicted_key) > 3 else None,
                evicted_key[5] if len(evicted_key) > 5 else None,
                len(self._cache),
                self._max_models,
            )
            try:
                evicted_model.free()
            except Exception:  # pragma: no cover
                pass
            # Clean up the per-key async lock
            self._async_locks.pop(evicted_key, None)

    def _get_or_create_lock(self, key: CacheKey) -> asyncio.Lock:
        """Return (and lazily create) the per-key async lock."""
        if key not in self._async_locks:
            self._async_locks[key] = asyncio.Lock()
        return self._async_locks[key]

    # ------------------------------------------------------------------
    # Public async API
    # ------------------------------------------------------------------

    async def get_or_create(
        self,
        model_name: str,
        model_type: str = "huggingface",
        **kwargs,
    ) -> Any:
        """Get a cached model or create and cache it on first access.

        Async-safe: concurrent calls for the **same** ``(model_name,
        model_type)`` key await a per-key lock so the model is loaded
        exactly once.  Requests for *different* keys proceed in parallel.

        Args:
            model_name: Model identifier.
            model_type: Embedding backend (default ``"huggingface"``).
            **kwargs: Extra arguments forwarded to the model constructor.

        Returns:
            A cached (or freshly created) ``EmbeddingModel`` instance.
        """
        # FEAT-150: include matryoshka_dim in the cache key so two bots
        # using the same model with different truncation dims do not share
        # a cached instance.  A null third element (no truncation) is
        # backward-compatible with all pre-FEAT-150 callers.
        # FEAT-237: also include backend and file_name to prevent collision
        # when two callers request different backends for the same model.
        matryoshka_dim = self._extract_matryoshka_dim(kwargs)
        backend_val = kwargs.get("backend")
        file_name_val = kwargs.get("file_name")
        output_dim = self._extract_output_dim(kwargs)
        key: CacheKey = (model_name, model_type, matryoshka_dim, backend_val, file_name_val, output_dim)

        # Fast path — already cached
        if key in self._cache:
            self._stats["hits"] += 1
            self._cache.move_to_end(key)  # LRU refresh
            self.logger.debug(
                "Cache hit for embedding model '%s' (type=%s)", model_name, model_type
            )
            return self._cache[key]

        # Slow path — acquire per-key lock to prevent duplicate loads
        lock = self._get_or_create_lock(key)
        async with lock:
            # Double-checked locking: another coroutine may have loaded it
            if key in self._cache:
                self._stats["hits"] += 1
                self._cache.move_to_end(key)
                return self._cache[key]

            self._stats["misses"] += 1
            self.logger.info(
                "Loading embedding model '%s' (type=%s) into registry",
                model_name,
                model_type,
            )

            # Evict before adding new entry
            self._evict_if_needed()

            # Build model in thread pool to keep event loop responsive
            loop = asyncio.get_event_loop()
            model = await loop.run_in_executor(
                None,
                lambda: self._build_model(model_name, model_type, **kwargs),
            )
            self._cache[key] = model

        return model

    # ------------------------------------------------------------------
    # Shared raw skill encoders (FEAT-1035)
    # ------------------------------------------------------------------

    async def acquire_skill_encoder(
        self,
        model_name: str,
        *,
        loader: Callable[[str], Any],
    ) -> SkillEncoderLease:
        """Join or own one off-loop load. Raise ValueError for invalid names and signal busy capacity.

        The first compatible acquisition reserves a slot and constructs the
        encoder off the event loop; concurrent acquisitions for the same
        name join the same load through a thread-safe ``Future`` and a
        shielded loop-local wait, so cancelling one waiter never aborts the
        others.  Raw entries are counted separately from the wrapper LRU
        and capped by the same ``_max_models`` limit.

        Args:
            model_name: Canonical model identifier from trusted settings.
            loader: Trusted factory called once, off-loop, with the name.

        Returns:
            A ``SkillEncoderLease`` owning one reference to the shared
            encoder.  ``lease.reused`` is ``False`` for the cold initiator
            and ``True`` for joiners.

        Raises:
            ValueError: If ``model_name`` is empty or not a string.
            RuntimeError: ``"skill_encoder_busy"`` when every raw slot is
                occupied or the key is being retired.
            Exception: Whatever the loader raised, fanned out to every
                waiter; the failed entry is forgotten so a retry reloads.
        """
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("acquire_skill_encoder requires a non-empty model name")
        key = model_name.strip()

        with self._skill_lock:
            entry = self._skill_entries.get(key)
            if entry is not None and entry.retiring:
                raise RuntimeError("skill_encoder_busy")
            if entry is None:
                if len(self._skill_entries) >= self._max_models:
                    raise RuntimeError("skill_encoder_busy")
                future: Future = Future()
                entry = _SkillEncoderEntry(future)
                self._skill_entries[key] = entry
                reused = False
                thread = threading.Thread(
                    target=self._run_skill_loader,
                    args=(key, entry, loader),
                    name=f"skill-encoder-load-{key}",
                    daemon=True,
                )
                thread.start()
            else:
                reused = True
            entry.owners += 1
            future = entry.future

        try:
            model = await asyncio.shield(asyncio.wrap_future(future))
        except BaseException:
            # Detach only this waiter: cancellation must not abort the
            # shared load, and a failure fans out without being retained.
            with self._skill_lock:
                entry.owners -= 1
                to_dispose = self._skill_maybe_drain_locked(key, entry)
            if to_dispose is not None:
                self._dispose_skill_model(to_dispose)
            raise

        return SkillEncoderLease(self, key, entry, model, reused)

    def _run_skill_loader(
        self,
        key: str,
        entry: _SkillEncoderEntry,
        loader: Callable[[str], Any],
    ) -> None:
        """Construct the encoder off-loop and complete the shared future.

        Runs on a dedicated daemon thread so the result is delivered even
        if every initiating loop stops waiting.  A failed result is
        forgotten immediately — the registry never retains the exception
        or its traceback — so a later acquisition retries the load.
        """
        try:
            model = loader(key)
        except BaseException as exc:
            with self._skill_lock:
                # Fence late completions by entry identity: only forget the
                # entry this load actually belongs to.
                if self._skill_entries.get(key) is entry:
                    del self._skill_entries[key]
            entry.future.set_exception(exc)
            return
        entry.future.set_result(model)
        with self._skill_lock:
            # Drain a completed load whose waiters all vanished so a
            # cancellation cannot strand capacity.
            to_dispose = self._skill_maybe_drain_locked(key, entry)
        if to_dispose is not None:
            self._dispose_skill_model(to_dispose)

    def _skill_maybe_drain_locked(self, key: str, entry: _SkillEncoderEntry) -> Any:
        """Drop an idle entry and return its model for disposal after the lock is released (None if nothing to free)."""
        if entry.owners > 0 or entry.pins > 0:
            return None
        if not entry.future.done():
            # Load still in flight; the worker drains it on completion.
            return None
        if self._skill_entries.get(key) is entry:
            del self._skill_entries[key]
        exc = entry.future.exception()
        return entry.future.result() if exc is None else None

    def _skill_release_owner(self, key: str, entry: _SkillEncoderEntry) -> None:
        """Drop one owner reference and drain the entry when it reaches zero."""
        with self._skill_lock:
            entry.owners -= 1
            to_dispose = self._skill_maybe_drain_locked(key, entry)
        if to_dispose is not None:
            self._dispose_skill_model(to_dispose)

    def _skill_unpin(self, key: str, entry: _SkillEncoderEntry) -> None:
        """Release one in-flight use; the final exit disposes a retired model."""
        with self._skill_lock:
            entry.pins -= 1
            to_dispose = self._skill_maybe_drain_locked(key, entry)
        if to_dispose is not None:
            self._dispose_skill_model(to_dispose)

    def _dispose_skill_model(self, model: Any) -> None:
        """Best-effort disposal of a raw encoder; never raises, never logs content."""
        free = getattr(model, "free", None)
        if not callable(free):
            return
        try:
            free()
        except Exception:  # pragma: no cover
            pass

    async def preload(self, models: List[Dict[str, str]]) -> None:
        """Eagerly load a list of models into the registry cache.

        Each dict must contain at least ``model_name``; ``model_type``
        defaults to ``"huggingface"``.

        Args:
            models: List of dicts like ``{"model_name": ..., "model_type": ...}``.
        """
        for spec in models:
            model_name = spec.get("model_name", "")
            model_type = spec.get("model_type", "huggingface")
            if not model_name:
                continue
            # Pass any extra keys as kwargs
            extra = {k: v for k, v in spec.items() if k not in ("model_name", "model_type")}
            await self.get_or_create(model_name, model_type, **extra)

    async def unload(self, model_name: str, model_type: str = "huggingface") -> bool:
        """Remove a model from the cache and free its resources.

        Remove all entries matching the model name and type, regardless of
        truncation dimension, backend or file name.

        Args:
            model_name: Model identifier.
            model_type: Embedding backend (default ``"huggingface"``).

        Returns:
            ``True`` if at least one cached entry was removed; ``False`` if
            the model was not found in the cache.
        """
        # Collect all keys whose (model_name, model_type) prefix matches.
        keys_to_remove = [
            k for k in self._cache
            if k[0] == model_name and k[1] == model_type
        ]
        if not keys_to_remove:
            return False

        for key in keys_to_remove:
            model = self._cache.pop(key)
            self._async_locks.pop(key, None)
            self.logger.info(
                "Unloading embedding model '%s' (type=%s, matryoshka_dim=%s, backend=%s) "
                "from registry",
                model_name,
                model_type,
                key[2],
                key[3] if len(key) > 3 else None,
            )
            try:
                model.free()
            except Exception:  # pragma: no cover
                pass
        return True

    # ------------------------------------------------------------------
    # Public sync API (for @property / non-async contexts)
    # ------------------------------------------------------------------

    def get_or_create_sync(
        self,
        model_name: str,
        model_type: str = "huggingface",
        **kwargs,
    ) -> Any:
        """Sync variant of ``get_or_create`` for non-async contexts.

        Uses a ``threading.Lock`` for mutual exclusion.  Does NOT call
        ``asyncio.run()`` — safe inside a running event loop.

        Args:
            model_name: Model identifier.
            model_type: Embedding backend (default ``"huggingface"``).
            **kwargs: Extra arguments forwarded to the model constructor.

        Returns:
            A cached (or freshly created) ``EmbeddingModel`` instance.
        """
        # FEAT-150: include matryoshka_dim in the cache key (see get_or_create).
        # FEAT-237: also include backend and file_name (see get_or_create).
        matryoshka_dim = self._extract_matryoshka_dim(kwargs)
        backend_val = kwargs.get("backend")
        file_name_val = kwargs.get("file_name")
        output_dim = self._extract_output_dim(kwargs)
        key: CacheKey = (model_name, model_type, matryoshka_dim, backend_val, file_name_val, output_dim)

        # Fast path — no lock needed if already cached
        if key in self._cache:
            self._stats["hits"] += 1
            self._cache.move_to_end(key)
            self.logger.debug(
                "Cache hit (sync) for embedding model '%s' (type=%s)",
                model_name,
                model_type,
            )
            return self._cache[key]

        with self._sync_lock:
            # Double-checked locking
            if key in self._cache:
                self._stats["hits"] += 1
                self._cache.move_to_end(key)
                return self._cache[key]

            self._stats["misses"] += 1
            self.logger.info(
                "Loading embedding model '%s' (type=%s) into registry (sync)",
                model_name,
                model_type,
            )
            self._evict_if_needed()
            model = self._build_model(model_name, model_type, **kwargs)
            self._cache[key] = model

        return model

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def loaded_models(self) -> List[CacheKey]:
        """Return cached wrapper keys as ``(model_name, model_type, matryoshka_dim, backend, file_name, output_dim)``.

        Returns:
            List of tuples ordered from LRU (oldest) to MRU (newest).
        """
        return list(self._cache.keys())

    def stats(self) -> RegistryStats:
        """Return a snapshot of cache statistics.

        Returns:
            ``RegistryStats`` dataclass with hit/miss/eviction counts and
            optional GPU memory usage in MB.
        """
        gpu_mb: Optional[float] = None
        try:
            import torch

            if torch.cuda.is_available():
                gpu_mb = torch.cuda.memory_allocated() / 1024 / 1024
        except ImportError:
            pass

        return RegistryStats(
            loaded_models=len(self._cache),
            cache_hits=self._stats["hits"],
            cache_misses=self._stats["misses"],
            evictions=self._stats["evictions"],
            gpu_memory_mb=gpu_mb,
        )

    def clear(self) -> None:
        """Remove all cached models and free their GPU resources.

        Intended for test isolation.  Calls ``free()`` on every cached model.
        Additionally retires every raw skill-encoder entry: existing owners
        and in-flight uses keep the model alive until the final use exits,
        while new acquisitions of a retiring key are rejected with
        ``RuntimeError("skill_encoder_busy")``.
        """
        for key, model in list(self._cache.items()):
            try:
                model.free()
            except Exception:  # pragma: no cover
                pass
        self._cache.clear()
        self._async_locks.clear()
        self._stats = {"hits": 0, "misses": 0, "evictions": 0}
        with self._skill_lock:
            entries = list(self._skill_entries.items())
            for _key, entry in entries:
                entry.retiring = True
            to_dispose = [
                self._skill_maybe_drain_locked(key, entry) for key, entry in entries
            ]
        for model in to_dispose:
            if model is not None:
                self._dispose_skill_model(model)
        self.logger.debug("EmbeddingRegistry cache cleared")


def _reset_skill_state_in_children() -> None:
    """After fork in the child: new _skill_lock and empty _skill_entries for every live registry (registered once)."""
    for registry in list(_LIVE_REGISTRIES):
        registry._skill_lock = threading.Lock()
        registry._skill_entries = {}


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_skill_state_in_children)
