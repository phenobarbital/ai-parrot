"""
SkillRegistry - Git-like versioned skill/knowledge store.

Provides:
- Skill CRUD with automatic versioning
- Unified diff storage for efficiency
- Vector search for skill discovery
- Auto-extraction of skills from conversations
"""

from __future__ import annotations

import asyncio
import contextvars
import difflib
import functools
import inspect
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from collections.abc import Collection
from typing import Any

import numpy as np
from navconfig.logging import logging

try:
    from parrot.utils.faiss_logging import quiet_faiss_loader

    quiet_faiss_loader()
    import faiss

    FAISS_AVAILABLE = True
except ImportError:
    FAISS_AVAILABLE = False
    faiss = None

try:
    from redis.asyncio import Redis

    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False
    Redis = None

from .models import (
    ContentType,
    ExtractedSkill,
    Skill,
    SkillCategory,
    SkillMetadata,
    SkillSearchResult,
    SkillStatus,
    SkillVersion,
)

from parrot.conf import SKILL_EMBEDDING_MODEL
from parrot.embeddings.registry import EmbeddingRegistry, SkillEncoderPin

_SYNC_EMBEDDING_CONCURRENCY = 4
_SKILL_EMBEDDING_EXECUTOR: ThreadPoolExecutor | None = None
_SKILL_EMBEDDING_EXECUTOR_LOCK = threading.Lock()


def _load_skill_encoder(model_name: str) -> Any:
    """Construct a local encoder from trusted settings outside the event loop.

    This is the single trusted factory handed to
    :meth:`EmbeddingRegistry.acquire_skill_encoder`; it is also used for the
    private fallback so both paths build identical encoders.
    """
    from parrot._imports import lazy_import

    module = lazy_import(
        "sentence_transformers",
        package_name="sentence-transformers",
        extra="embeddings",
    )
    try:
        # Cached model: no Hugging Face Hub requests at boot, and it works offline.
        return module.SentenceTransformer(model_name, local_files_only=True)
    except (OSError, ValueError) as exc:
        logging.getLogger(__name__).info("Skill encoder %s is not cached (%s); downloading it", model_name, exc)
        return module.SentenceTransformer(model_name)


def _skill_embedding_executor() -> ThreadPoolExecutor:
    """Process-wide bounded executor for synchronous encoder calls; lazy, lock-guarded, reset in a forked child."""
    global _SKILL_EMBEDDING_EXECUTOR
    with _SKILL_EMBEDDING_EXECUTOR_LOCK:
        if _SKILL_EMBEDDING_EXECUTOR is None:
            _SKILL_EMBEDDING_EXECUTOR = ThreadPoolExecutor(
                max_workers=_SYNC_EMBEDDING_CONCURRENCY,
                thread_name_prefix="skill-embedding",
            )
        return _SKILL_EMBEDDING_EXECUTOR


def _forget_skill_embedding_executor_in_child() -> None:
    """A forked child has no executor threads: drop the inherited executor and lock."""
    global _SKILL_EMBEDDING_EXECUTOR, _SKILL_EMBEDDING_EXECUTOR_LOCK
    _SKILL_EMBEDDING_EXECUTOR = None
    _SKILL_EMBEDDING_EXECUTOR_LOCK = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_skill_embedding_executor_in_child)


def _is_async_callable(function: Any) -> bool:
    """Return whether a function or callable object has a native async entry point."""
    if inspect.iscoroutinefunction(function):
        return True
    return callable(function) and inspect.iscoroutinefunction(type(function).__call__)


def _write_json_atomic(path: Path, data: Any) -> None:
    """Write ``data`` as JSON through a temporary file, so readers never see a partial write."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(temporary, "w") as handle:
            json.dump(data, handle, indent=2)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path: Path) -> Any:
    """Read one JSON document."""
    with open(path, "r") as handle:
        return json.load(handle)


def _normalize_embedding(value: Any, *, allow_zero: bool = False) -> np.ndarray:
    """Convert one embedding result into a finite, normalized float32 vector."""
    try:
        vector = np.asarray(value, dtype=np.float32)
    except (TypeError, ValueError) as exc:
        raise ValueError("Embedding must be a numeric vector") from exc

    if vector.ndim == 2 and vector.shape[0] == 1:
        vector = vector[0]
    if vector.ndim != 1 or vector.size == 0:
        raise ValueError("Embedding must be a non-empty one-dimensional vector")
    if not np.all(np.isfinite(vector)):
        raise ValueError("Embedding must contain only finite values")

    norm = float(np.linalg.norm(vector))
    if not np.isfinite(norm):
        raise ValueError("Embedding must have a finite non-zero norm")
    if norm <= 0.0 and allow_zero:
        return np.ascontiguousarray(vector, dtype=np.float32)
    if norm <= 0.0:
        raise ValueError("Embedding must have a finite non-zero norm")
    return np.ascontiguousarray(vector / norm, dtype=np.float32)


def compute_unified_diff(old_content: str, new_content: str, context_lines: int = 3) -> str:
    """Compute unified diff between two versions."""
    old_lines = old_content.splitlines(keepends=True)
    new_lines = new_content.splitlines(keepends=True)

    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile="previous",
        tofile="current",
        n=context_lines,
    )
    return "".join(diff)


def apply_unified_diff(base_content: str, diff_content: str) -> str:
    """Apply unified diff to reconstruct content."""
    # Simple implementation - for production, use patch library
    base_lines = base_content.splitlines(keepends=True)
    result_lines = []

    diff_lines = diff_content.splitlines(keepends=True)
    i = 0
    base_idx = 0

    while i < len(diff_lines):
        line = diff_lines[i]

        # Skip header lines
        if line.startswith(("---", "+++")):
            i += 1
            continue

        # Parse hunk header
        if line.startswith("@@"):
            # @@ -start,count +start,count @@
            parts = line.split()
            old_range = parts[1]  # -start,count
            old_start = int(old_range.split(",")[0][1:]) - 1

            # Add unchanged lines before this hunk
            while base_idx < old_start and base_idx < len(base_lines):
                result_lines.append(base_lines[base_idx])
                base_idx += 1

            i += 1
            continue

        if line.startswith("-"):
            # Removed line - skip in base
            base_idx += 1
            i += 1
        elif line.startswith("+"):
            # Added line - add to result
            result_lines.append(line[1:])
            i += 1
        elif line.startswith(" "):
            # Context line
            result_lines.append(line[1:])
            base_idx += 1
            i += 1
        else:
            i += 1

    # Add remaining base lines
    while base_idx < len(base_lines):
        result_lines.append(base_lines[base_idx])
        base_idx += 1

    return "".join(result_lines)


class SkillRegistry:
    """
    Git-like versioned skill registry.

    Features:
    - Create/update skills with automatic versioning
    - Store diffs for space efficiency
    - Reconstruct any historical version
    - Vector search for skill discovery
    - Agent-driven skill extraction

    Namespace convention: ``"<org_id>/<agent_id>"`` isolates skills to a
    single agent (the default, existing usage). FEAT-467 (Agent Studio)
    additionally uses the reserved agent segment ``"_shared"`` —
    ``"<org_id>/_shared"`` — for the org-wide shared skills catalog. No
    behavioral special-casing is needed here: a shared-namespace registry
    is constructed and used exactly like any other (see
    ``handlers/studio/skills_catalog/``'s dual-write with the NEW
    ``navigator.ai_skills_catalog`` Postgres table, the durable record and
    SQL query plane for that catalog).
    """

    def __init__(
        self,
        namespace: str = "default",
        embedding_model: str | Any = SKILL_EMBEDDING_MODEL,
        dimension: int = 768,
        redis_url: str | None = None,
        persistence_path: Path | None = None,
        extraction_llm: Any | None = None,
        min_diff_threshold: int = 50,  # Min chars changed to create new version
    ):
        """
        Initialize SkillRegistry.

        Args:
            namespace: Namespace for skill isolation (org_id/agent_id)
            embedding_model: Model for vector search (default: ``SKILL_EMBEDDING_MODEL`` setting)
            dimension: Embedding dimension
            redis_url: Redis URL for storage
            persistence_path: Path for file-based persistence
            extraction_llm: LLM for auto-extracting skills
            min_diff_threshold: Minimum change size to create version
        """
        self.logger = logging.getLogger(f"parrot.skills.{self.__class__.__name__}")
        self.namespace = namespace
        self.min_diff_threshold = min_diff_threshold

        # Embedding
        self._embedding_model_name = embedding_model
        self._embedding_model = None
        self._model_tag: str | None = None  # trusted model name recorded next to persisted vectors
        self._disk_lock = asyncio.Lock()
        self.dimension = dimension

        # Shared-encoder leases (FEAT-1035). ``_encoder_lease`` is owned by
        # this store and released exactly once on cleanup; a tenant store
        # receives ``_borrowed_encoder_lease`` from its parent solely to pin
        # the parent's model during inference and never releases it.
        self._encoder_lease: Any | None = None
        self._borrowed_encoder_lease: Any | None = None
        self._borrowed_from: str | None = None

        # Storage
        self.redis_url = redis_url
        self._redis: Redis | None = None
        self._use_redis = bool(redis_url) and REDIS_AVAILABLE

        # In-memory storage
        self._skills: dict[str, Skill] = {}
        self._versions: dict[str, list[SkillVersion]] = {}  # skill_id -> versions

        # FAISS index for search
        self._faiss_index: Any | None = None
        self._skill_ids: list[str] = []  # Maps index position to skill_id

        # Persistence
        self.persistence_path = Path(persistence_path) if persistence_path else None

        # Extraction LLM
        self._extraction_llm = extraction_llm

        # State
        self._configured = False
        self._setup_failed = False
        self._lock = asyncio.Lock()

    def _record_encoder_acquisition(self, *, reused: bool | None, elapsed_ms: float) -> None:
        """Report a known lease outcome or unknown. Never emit model keys or user text."""
        from parrot.observability.turn import current_turn_recorder

        recorder = current_turn_recorder()
        if recorder is None:
            return
        recorder.add("embedding_acquisition_ms", elapsed_ms)
        recorder.record_encoder(reused)

    async def configure(
        self,
        extraction_llm: Any | None = None,
        embedding_model: Any | None = None,
        *,
        share_embedding_model: bool = False,
    ) -> None:
        """Configure a private store and optionally borrow compatible weights.

        An explicitly injected ``embedding_model`` object always stays
        caller-owned and never enters the shared cache.  A trusted model name
        (or the store default) is eligible for the shared registry only when
        ``share_embedding_model`` is true; when the shared registry is busy
        the store logs a warning and loads a private encoder instead.
        """
        if self._configured:
            return

        self.logger.info("Configuring SkillRegistry...")
        self._setup_failed = False
        previous_model = self._embedding_model

        named = embedding_model is None and isinstance(self._embedding_model_name, str)
        self._model_tag = self._embedding_model_name if named else None

        try:
            # Initialize embedding model.  An injected object is resolved
            # first — including falsey objects — and stays caller-owned.
            acquisition_started = time.perf_counter()
            reused: bool | None = None
            try:
                if embedding_model is not None:
                    self._embedding_model = embedding_model
                elif not isinstance(self._embedding_model_name, str):
                    # A constructor-supplied object (including a callable) is
                    # resolved with the same ownership rules as an injected one.
                    self._embedding_model = self._embedding_model_name
                else:
                    model_name = self._embedding_model_name
                    if share_embedding_model:
                        try:
                            lease = await EmbeddingRegistry.instance().acquire_skill_encoder(
                                model_name,
                                loader=_load_skill_encoder,
                            )
                        except ImportError:
                            # Same contract as the private path: a missing
                            # optional dependency leaves the store without a model.
                            self.logger.warning("sentence-transformers not available")
                            model_name = None
                        except RuntimeError as exc:
                            if str(exc) != "skill_encoder_busy":
                                raise
                            self.logger.warning("Shared skill encoder busy, loading privately")
                        else:
                            self._encoder_lease = lease
                            self._embedding_model = lease.model
                            reused = lease.reused
                    if self._embedding_model is None and model_name is not None:
                        try:
                            self._embedding_model = await asyncio.to_thread(_load_skill_encoder, model_name)
                        except ImportError:
                            self.logger.warning("sentence-transformers not available")
                if self._embedding_model is not None:
                    await self._validate_model_dimension()
            finally:
                self._record_encoder_acquisition(
                    reused=reused,
                    elapsed_ms=(time.perf_counter() - acquisition_started) * 1000,
                )

            # Initialize FAISS
            if FAISS_AVAILABLE:
                self._faiss_index = faiss.IndexFlatIP(self.dimension)
                self._skill_ids = []
                self.logger.info(f"FAISS index created, dim={self.dimension}")

            # Initialize Redis
            if self._use_redis:
                try:
                    self._redis = Redis.from_url(
                        self.redis_url,
                        decode_responses=True,
                        socket_connect_timeout=5,
                    )
                    await self._redis.ping()
                    self.logger.info("Redis connected")
                except Exception as e:
                    self.logger.warning(f"Redis failed: {e}, using in-memory")
                    self._use_redis = False

            # Load persisted data
            if self.persistence_path and self.persistence_path.exists():
                await self._load_from_disk()
        except BaseException:
            # Unwind only resources created during this attempt so a failed
            # or cancelled setup never leaks an owned lease or a half-open
            # Redis connection; the original error stays visible.  The store
            # is marked so a later cleanup never overwrites persisted files
            # with the empty in-memory state.
            self._embedding_model = previous_model
            self._faiss_index = None
            self._skill_ids = []
            self._setup_failed = True
            await self._release_setup_resources()
            raise

        if extraction_llm:
            self._extraction_llm = extraction_llm

        self._configured = True
        self.logger.info(f"SkillRegistry configured: {len(self._skills)} skills loaded")

    async def _validate_model_dimension(self) -> None:
        """Dimension from get_sentence_embedding_dimension(), else one probe embedding; probe failure keeps the constructor value."""
        get_dimension = getattr(self._embedding_model, "get_sentence_embedding_dimension", None)
        if callable(get_dimension):
            self.dimension = int(get_dimension())
        else:
            # Probe the model by embedding a fixed text and measuring the vector length
            try:
                probe = await self._embedding_value("dimension probe")
                # Use numpy's size to handle both 1D vectors and 2D batches
                self.dimension = np.asarray(probe).size
            except Exception as e:
                self.logger.warning(
                    f"Dimension probe failed for namespace {self.namespace!r}: {e}; keeping constructor dimension {self.dimension}"
                )
        if not isinstance(self.dimension, int) or self.dimension <= 0:
            raise ValueError(f"Embedding dimension must be a positive integer, got {self.dimension!r}")

    async def _release_setup_resources(self) -> None:
        """Release the owned lease and Redis connection after a failed setup."""
        lease, self._encoder_lease = self._encoder_lease, None
        if lease is not None:
            try:
                await lease.release()
            except Exception:
                self.logger.warning("Failed to release shared skill encoder lease", exc_info=True)
        redis, self._redis = self._redis, None
        if redis is not None:
            try:
                await redis.close()
            except Exception:
                self.logger.warning("Failed to close Redis after setup failure", exc_info=True)

    async def _embedding_value(self, text: str) -> Any:
        """Invoke the configured embedding model without blocking the event loop.

        When the model came from a shared lease (owned or borrowed from a
        parent store), a use pin is reserved before the synchronous worker is
        submitted and held until the worker actually finishes, so the shared
        weights are never freed while inference is queued or running — even
        if the awaiting coroutine is cancelled.
        """
        if self._embedding_model is None:
            raise RuntimeError("Embedding model not configured")

        if hasattr(self._embedding_model, "encode"):
            encoder = self._embedding_model.encode
            arguments = ([text],)
            keywords = {
                "convert_to_numpy": True,
                "normalize_embeddings": True,
            }
            if _is_async_callable(encoder):
                embedding = await encoder(*arguments, **keywords)
            else:
                embedding = await self._run_gated(encoder, *arguments, **keywords)
        elif callable(self._embedding_model):
            if _is_async_callable(self._embedding_model):
                embedding = await self._embedding_model(text)
            else:
                embedding = await self._run_gated(self._embedding_model, text)
        else:
            raise RuntimeError(f"Unknown embedding model: {type(self._embedding_model)}")

        if inspect.isawaitable(embedding):
            embedding = await embedding
        return embedding

    async def _run_gated(self, function: Any, *args: Any, **kwargs: Any) -> Any:
        """Run one sync call on the bounded executor; with a lease reserve a pin first and release_if_unclaimed() on any error."""
        loop = asyncio.get_running_loop()
        executor = _skill_embedding_executor()
        lease = self._encoder_lease if self._encoder_lease is not None else self._borrowed_encoder_lease
        context = contextvars.copy_context()
        if lease is None:
            return await loop.run_in_executor(executor, functools.partial(context.run, function, *args, **kwargs))
        try:
            pin = lease.use()
        except RuntimeError as exc:
            if self._encoder_lease is None:
                raise RuntimeError(
                    f"Skill store {self.namespace!r} cannot embed: "
                    f"the shared encoder borrowed from {self._borrowed_from!r} was released"
                ) from exc
            raise RuntimeError(
                f"Skill store {self.namespace!r} cannot embed: its encoder lease was released by cleanup()"
            ) from exc
        try:
            return await loop.run_in_executor(
                executor, context.run, self._run_pinned_sync, pin, function, args, kwargs
            )
        except BaseException:
            # Submission failed or the awaiter was cancelled before the
            # worker claimed the pin: release the reservation here.  Once the
            # worker has claimed it, the worker owns the release and this is
            # a no-op.
            pin.release_if_unclaimed()
            raise

    @staticmethod
    def _run_pinned_sync(pin: SkillEncoderPin, function: Any, args: tuple, kwargs: dict) -> Any:
        """Worker body: claim() or raise RuntimeError; release() in finally."""
        if not pin.claim():
            raise RuntimeError("skill embedding cancelled before start")
        try:
            return function(*args, **kwargs)
        finally:
            pin.release()

    def borrow_encoder_from(self, parent: "SkillRegistry") -> None:
        """Pin the parent's owned lease during this store's inference without owning it; record parent.namespace."""
        self._borrowed_encoder_lease = parent._encoder_lease
        self._borrowed_from = parent.namespace if parent._encoder_lease is not None else None

    async def embed_text(self, text: str) -> np.ndarray:
        """Return a normalized embedding without blocking the event loop."""
        return _normalize_embedding(await self._embedding_value(text))

    async def _embed(self, text: str) -> np.ndarray:
        """Generate a normalized embedding for existing registry operations."""
        return _normalize_embedding(await self._embedding_value(text), allow_zero=True)

    async def upload_skill(
        self,
        name: str,
        content: str,
        agent_id: str,
        description: str = "",
        category: SkillCategory | str = SkillCategory.GENERAL,
        tags: list[str] | None = None,
        triggers: list[str] | None = None,
        related_tools: list[str] | None = None,
        commit_message: str = "",
        skill_id: str | None = None,
        owner_user_id: str = "",
    ) -> tuple[Skill, SkillVersion]:
        """
        Upload a new skill or new version of existing skill.

        Args:
            name: Skill name
            content: Full skill content (Markdown)
            agent_id: Creating agent
            description: Brief description
            category: Skill category
            tags: Searchable tags
            triggers: Activation patterns
            related_tools: Tools this skill uses
            commit_message: Why this version was created
            skill_id: Existing skill to update (looked up in ``self._skills``);
                when NOT found, also used as the NEW skill's id instead of
                auto-generating one (FEAT-467 TASK-2515 — lets an external
                system-of-record, e.g. a Postgres catalog row, mirror this
                registry's ``skill_id`` 1:1). ``None`` still auto-generates.
            owner_user_id: Session-user owner stamp (FEAT-467 TASK-2515 —
                distinct from ``agent_id``/``owner_agent_id``, which tracks
                the creating AGENT). Only applied when creating a NEW skill;
                an update preserves the existing skill's owner_user_id.

        Returns:
            Tuple of (Skill, SkillVersion)
        """
        if not self._configured:
            await self.configure()

        async with self._lock:
            # Normalize category
            if isinstance(category, str):
                category = SkillCategory(category.lower())

            # Check if updating existing skill
            existing_skill = None
            if skill_id and skill_id in self._skills:
                existing_skill = self._skills[skill_id]

            if existing_skill:
                # Update existing skill
                return await self._create_new_version(
                    skill=existing_skill,
                    content=content,
                    agent_id=agent_id,
                    name=name,
                    description=description,
                    category=category,
                    tags=tags,
                    triggers=triggers,
                    related_tools=related_tools,
                    commit_message=commit_message,
                )
            else:
                # Create new skill
                return await self._create_new_skill(
                    content=content,
                    agent_id=agent_id,
                    name=name,
                    description=description,
                    category=category,
                    skill_id=skill_id,
                    owner_user_id=owner_user_id,
                    tags=tags or [],
                    triggers=triggers or [],
                    related_tools=related_tools or [],
                    commit_message=commit_message,
                )

    async def _create_new_skill(
        self,
        content: str,
        agent_id: str,
        name: str,
        description: str,
        category: SkillCategory,
        tags: list[str],
        triggers: list[str],
        related_tools: list[str],
        commit_message: str,
        skill_id: str | None = None,
        owner_user_id: str = "",
    ) -> tuple[Skill, SkillVersion]:
        """Create a new skill with version 0."""
        # Create metadata
        metadata = SkillMetadata(
            name=name,
            description=description,
            category=category,
            tags=tags,
            triggers=triggers,
            related_tools=related_tools,
        )

        # Create skill. `skill_id` lets an external system-of-record
        # (FEAT-467's Postgres skills catalog) mirror this registry's id
        # 1:1 — falls back to Skill's own default_factory (a fresh uuid4)
        # when not provided.
        skill_kwargs = {
            "namespace": self.namespace,
            "owner_agent_id": agent_id,
            "owner_user_id": owner_user_id,
            "metadata": metadata,
            "status": SkillStatus.ACTIVE,
            "current_version": 0,
            "version_count": 1,
        }
        if skill_id:
            skill_kwargs["skill_id"] = skill_id
        skill = Skill(**skill_kwargs)

        # Create version 0 (full content)
        version = SkillVersion(
            skill_id=skill.skill_id,
            version_number=0,
            content_type=ContentType.FULL,
            content=content,
            created_by=agent_id,
            commit_message=commit_message or "Initial version",
        )

        # Generate embedding
        embedding = await self._embed(self._embedding_text(skill, content))
        skill.embedding = embedding.tolist()

        # Store
        self._skills[skill.skill_id] = skill
        self._versions[skill.skill_id] = [version]

        # Update FAISS
        if self._faiss_index is not None:
            faiss.normalize_L2(embedding.reshape(1, -1))
            self._faiss_index.add(embedding.reshape(1, -1))
            self._skill_ids.append(skill.skill_id)

        # Persist
        await self._persist_skill(skill)
        await self._persist_version(version)

        self.logger.info(f"Created skill: {skill.skill_id} ({name}) v0")
        return skill, version

    async def _create_new_version(
        self,
        skill: Skill,
        content: str,
        agent_id: str,
        name: str,
        description: str,
        category: SkillCategory,
        tags: list[str] | None,
        triggers: list[str] | None,
        related_tools: list[str] | None,
        commit_message: str,
    ) -> tuple[Skill, SkillVersion]:
        """Create new version of existing skill."""
        # Get current content
        current_content = await self.read_skill(skill.skill_id)

        # Check if change is significant
        diff = compute_unified_diff(current_content, content)
        if len(diff) < self.min_diff_threshold and current_content.strip() == content.strip():
            self.logger.debug(f"No significant changes for {skill.skill_id}")
            latest_version = self._versions[skill.skill_id][-1]
            return skill, latest_version

        # Update metadata
        skill.metadata.name = name
        if description:
            skill.metadata.description = description
        skill.metadata.category = category
        if tags is not None:
            skill.metadata.tags = tags
        if triggers is not None:
            skill.metadata.triggers = triggers
        if related_tools is not None:
            skill.metadata.related_tools = related_tools

        # Create new version with diff
        new_version_number = skill.current_version + 1
        prev_version = self._versions[skill.skill_id][-1]

        version = SkillVersion(
            skill_id=skill.skill_id,
            version_number=new_version_number,
            content_type=ContentType.DELTA,
            content=diff,
            created_by=agent_id,
            commit_message=commit_message or f"Update v{new_version_number}",
            parent_version_id=prev_version.version_id,
        )
        # Set hash of reconstructed content
        version.content_hash = SkillVersion._compute_hash(content)

        # Update skill
        skill.current_version = new_version_number
        skill.version_count += 1
        skill.updated_at = datetime.now()

        # Update embedding
        embedding = await self._embed(self._embedding_text(skill, content))
        skill.embedding = embedding.tolist()

        # Store version
        self._versions[skill.skill_id].append(version)

        # Update FAISS (replace embedding)
        self._rebuild_faiss_index()

        # Persist
        await self._persist_skill(skill)
        await self._persist_version(version)

        self.logger.info(f"Created version {new_version_number} for {skill.skill_id} ({name})")
        return skill, version

    async def _reconstruct_content(self, skill_id: str, version: int | None = None) -> str:
        """Rebuild a version's content from its diffs without counting an access; KeyError as read_skill."""
        if skill_id not in self._skills:
            raise KeyError(f"Skill not found: {skill_id}")

        versions = self._versions.get(skill_id, [])
        if not versions:
            raise KeyError(f"No versions for skill: {skill_id}")

        # Determine target version
        target_version = version if version is not None else self._skills[skill_id].current_version

        # Filter versions up to target
        relevant_versions = [v for v in versions if v.version_number <= target_version]
        relevant_versions.sort(key=lambda v: v.version_number)

        # Reconstruct content
        content = ""
        for v in relevant_versions:
            if v.content_type == ContentType.FULL:
                content = v.content
            else:
                content = apply_unified_diff(content, v.content)

        return content

    async def read_skill(self, skill_id: str, version: int | None = None) -> str:
        """Read skill content, reconstructing from diffs if needed, and count one access."""
        content = await self._reconstruct_content(skill_id, version)
        self._skills[skill_id].access_count += 1
        return content

    async def search_skills(
        self,
        query: str,
        category: SkillCategory | None = None,
        tags: list[str] | None = None,
        include_deprecated: bool = False,
        max_results: int = 5,
        *,
        query_embedding: np.ndarray | None = None,
        min_similarity: float | None = None,
        exclude_names: Collection[str] = (),
        count_access: bool = True,
    ) -> list[SkillSearchResult]:
        """
        Search for relevant skills.

        Args:
            query: Search query
            category: Filter by category
            tags: Filter by tags (any match)
            include_deprecated: Include deprecated skills
            max_results: Maximum results
            query_embedding: Optional precomputed embedding for the query.

        Returns:
            List of SkillSearchResult
        """
        if not self._configured:
            await self.configure()

        if self._faiss_index is None or self._faiss_index.ntotal == 0:
            return []

        # Generate or copy the query embedding because FAISS normalization is in-place.
        if query_embedding is None:
            query_vector = await self._embed(query)
        else:
            query_vector = _normalize_embedding(np.array(query_embedding, dtype=np.float32, copy=True))
        faiss.normalize_L2(query_vector.reshape(1, -1))

        # Search
        search_k = min(max_results * 3, self._faiss_index.ntotal)
        distances, indices = self._faiss_index.search(
            query_vector.reshape(1, -1),
            search_k,
        )

        results: list[SkillSearchResult] = []

        for idx, distance in zip(indices[0], distances[0], strict=True):
            if idx < 0 or idx >= len(self._skill_ids):
                continue

            skill_id = self._skill_ids[idx]
            skill = self._skills.get(skill_id)

            if skill is None:
                continue

            # Apply filters
            if not include_deprecated and skill.status == SkillStatus.DEPRECATED:
                continue
            if skill.status == SkillStatus.REVOKED:
                continue
            if category and skill.metadata.category != category:
                continue
            if tags and not any(t in skill.metadata.tags for t in tags):
                continue

            # Apply similarity and name filters before reading content
            similarity = float(distance)
            if min_similarity is not None and similarity < min_similarity:
                continue
            if skill.metadata.name in exclude_names:
                continue

            # Get content
            content = await self._reconstruct_content(skill_id)
            if count_access:
                self._skills[skill_id].access_count += 1

            # Calculate relevance
            usefulness = skill.usefulness_score
            relevance = 0.7 * similarity + 0.3 * (usefulness / 10.0)

            results.append(
                SkillSearchResult(
                    skill=skill,
                    content=content,
                    similarity_score=similarity,
                    relevance_score=relevance,
                )
            )

            if len(results) >= max_results:
                break

        results.sort(key=lambda x: x.relevance_score, reverse=True)
        return results

    async def get_skill_versions(
        self,
        skill_id: str,
    ) -> list[dict[str, Any]]:
        """Get version history for a skill."""
        if skill_id not in self._versions:
            return []

        versions = []
        for v in self._versions[skill_id]:
            versions.append(
                {
                    "version_id": v.version_id,
                    "version_number": v.version_number,
                    "created_by": v.created_by,
                    "created_at": v.created_at.isoformat(),
                    "commit_message": v.commit_message,
                    "content_type": v.content_type.value,
                    "content_hash": v.content_hash,
                }
            )
        return versions

    async def deprecate_skill(
        self,
        skill_id: str,
        reason: str = "",
    ) -> Skill:
        """Mark skill as deprecated."""
        if skill_id not in self._skills:
            raise KeyError(f"Skill not found: {skill_id}")

        skill = self._skills[skill_id]
        skill.status = SkillStatus.DEPRECATED
        skill.updated_at = datetime.now()

        await self._persist_skill(skill)
        self.logger.info(f"Deprecated skill: {skill_id} - {reason}")
        return skill

    async def revoke_skill(
        self,
        skill_id: str,
        reason: str = "",
    ) -> Skill:
        """Mark skill as revoked (do not use)."""
        if skill_id not in self._skills:
            raise KeyError(f"Skill not found: {skill_id}")

        skill = self._skills[skill_id]
        skill.status = SkillStatus.REVOKED
        skill.updated_at = datetime.now()

        await self._persist_skill(skill)
        self.logger.info(f"Revoked skill: {skill_id} - {reason}")
        return skill

    async def extract_skill_from_conversation(
        self,
        conversation: str,
        agent_id: str,
        context: str | None = None,
    ) -> tuple[Skill, SkillVersion] | None:
        """
        Use LLM to extract a skill from conversation.

        Args:
            conversation: Conversation text to analyze
            agent_id: Agent doing the extraction
            context: Additional context

        Returns:
            Created Skill and Version, or None if nothing worth saving
        """
        if not self._extraction_llm:
            self.logger.warning("No extraction LLM configured")
            return None

        prompt = f"""Analyze this conversation and determine if there's a reusable skill or pattern worth documenting.

CONVERSATION:
{conversation[:3000]}

{f"CONTEXT: {context}" if context else ""}

If there's a valuable skill or pattern, extract it. Consider:
- Tool usage patterns that worked well
- Problem-solving approaches
- Domain knowledge discovered
- Error handling strategies

Respond with JSON:
{{
    "name": "skill name",
    "description": "brief description",
    "content": "full skill documentation in Markdown",
    "category": "tool_usage|workflow|domain|error_handling|general",
    "tags": ["tag1", "tag2"],
    "triggers": ["when to use this skill"],
    "confidence": 0.0-1.0
}}

If nothing worth saving, respond with {{"confidence": 0.0}}"""

        try:
            response = await self._extraction_llm.ask(
                prompt=prompt,
                structured_output=ExtractedSkill,
                temperature=0.3,
                max_tokens=2000,
            )

            extracted = None
            if hasattr(response, "output") and isinstance(response.output, ExtractedSkill):
                extracted = response.output
            else:
                # Parse from JSON
                content = response.content if hasattr(response, "content") else str(response)
                data = json.loads(content)
                extracted = ExtractedSkill(**data)

            if extracted.confidence < 0.5:
                self.logger.debug("Extraction confidence too low")
                return None

            # Create the skill
            return await self.upload_skill(
                name=extracted.name,
                content=extracted.content,
                agent_id=agent_id,
                description=extracted.description,
                category=extracted.category,
                tags=extracted.tags,
                triggers=extracted.triggers,
                commit_message="Auto-extracted from conversation",
            )

        except Exception as e:
            self.logger.warning(f"Skill extraction failed: {e}")
            return None

    async def get_relevant_skills(
        self,
        query: str,
        max_skills: int = 3,
        max_tokens: int = 2000,
    ) -> str:
        """
        Get relevant skills formatted for context injection.

        Returns formatted Markdown suitable for system prompt.
        """
        results = await self.search_skills(query, max_results=max_skills)

        if not results:
            return ""

        sections = ["<relevant_skills>"]
        tokens_used = 0

        for r in results:
            skill_section = f"""
### {r.skill.metadata.name}
{r.skill.metadata.description}

{r.content[:2000]}
"""
            section_tokens = len(skill_section) // 4  # Rough estimate
            if tokens_used + section_tokens > max_tokens:
                break

            sections.append(skill_section)
            tokens_used += section_tokens

        sections.append("</relevant_skills>")
        return "\n".join(sections)

    async def list_skills(
        self,
        include_deprecated: bool = False,
    ) -> list[dict[str, Any]]:
        """List all skills with summary info."""
        skills = []
        for skill in self._skills.values():
            if not include_deprecated and skill.status == SkillStatus.DEPRECATED:
                continue
            if skill.status == SkillStatus.REVOKED:
                continue

            skills.append(
                {
                    "skill_id": skill.skill_id,
                    "name": skill.metadata.name,
                    "description": skill.metadata.description,
                    "category": skill.metadata.category.value,
                    "tags": skill.metadata.tags,
                    "status": skill.status.value,
                    "version_count": skill.version_count,
                    "current_version": skill.current_version,
                    "access_count": skill.access_count,
                }
            )
        return skills

    @staticmethod
    def _embedding_text(skill: Skill, content: str) -> str:
        """Text a skill's vector is computed from."""
        return skill.searchable_text + " " + content[:500]

    def _index_vector(self, skill_id: str, embedding: list[float]) -> None:
        """Append one normalized row and its id, keeping FAISS rows and ``_skill_ids`` aligned."""
        row = np.array(embedding, dtype=np.float32).reshape(1, -1)
        faiss.normalize_L2(row)
        self._faiss_index.add(row)
        self._skill_ids.append(skill_id)

    def _rebuild_faiss_index(self) -> None:
        """Rebuild from the in-memory vectors (a flat index cannot replace a row in place)."""
        if self._faiss_index is None:
            return
        self._faiss_index.reset()
        self._skill_ids = []
        for skill_id, skill in self._skills.items():
            if skill.embedding and len(skill.embedding) == self.dimension:
                self._index_vector(skill_id, skill.embedding)

    async def _persist_skill(self, skill: Skill) -> None:
        """Persist skill to storage."""
        if self._use_redis and self._redis:
            key = f"skill:{self.namespace}:{skill.skill_id}"
            await self._redis.hset(key, "data", json.dumps(skill.to_dict()))

        if self.persistence_path:
            await self._save_to_disk()

    async def _persist_version(self, version: SkillVersion) -> None:
        """Persist version to storage."""
        if self._use_redis and self._redis:
            key = f"skill_version:{self.namespace}:{version.skill_id}:{version.version_id}"
            await self._redis.set(key, json.dumps(version.to_dict()))

    async def _save_to_disk(self) -> None:
        """Save all data to disk."""
        if not self.persistence_path:
            return

        self.persistence_path.mkdir(parents=True, exist_ok=True)

        # One save at a time, snapshotting inside the lock so the newest state wins;
        # the writes run off the event loop.
        async with self._disk_lock:
            skills_data = {}
            for skill_id, skill in self._skills.items():
                record = skill.to_dict()
                if skill.embedding:
                    record["embedding"] = skill.embedding
                    record["embedding_model"] = self._model_tag
                skills_data[skill_id] = record
            versions_data = {skill_id: [v.to_dict() for v in versions] for skill_id, versions in self._versions.items()}
            await asyncio.to_thread(_write_json_atomic, self.persistence_path / "skills.json", skills_data)
            await asyncio.to_thread(_write_json_atomic, self.persistence_path / "versions.json", versions_data)

    async def _load_from_disk(self) -> None:
        """Load data from disk.

        Restore is staged: every persisted non-empty embedding vector is
        validated against the configured dimension *before* any row is added
        to the private index, so a dimension mismatch raises ``ValueError``
        without publishing partial state. Records this store wrote (they carry
        ``embedding_model``) are re-embedded instead when the model changed,
        as are skills saved without a vector.
        """
        if not self.persistence_path:
            return

        skills_file = self.persistence_path / "skills.json"
        versions_file = self.persistence_path / "versions.json"

        staged_skills: dict[str, Skill] = {}
        staged_versions: dict[str, list[SkillVersion]] = {}
        skills_data: dict[str, Any] = {}

        if skills_file.exists():
            skills_data = await asyncio.to_thread(_read_json, skills_file)
            staged_skills = {k: Skill.from_dict(v) for k, v in skills_data.items()}

        if versions_file.exists():
            data = await asyncio.to_thread(_read_json, versions_file)
            for skill_id, versions in data.items():
                staged_versions[skill_id] = [SkillVersion.from_dict(v) for v in versions]

        # Validate every persisted non-empty vector in the raw JSON records
        # before committing anything or touching the private index.
        for skill_id, record in skills_data.items():
            raw_vector = record.get("embedding") if isinstance(record, dict) else None
            if not raw_vector:
                continue
            own_record = "embedding_model" in record
            if own_record and record["embedding_model"] != self._model_tag:
                continue
            try:
                embedding = np.asarray(raw_vector, dtype=np.float32)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Persisted embedding for skill {skill_id!r} is not numeric") from exc
            if embedding.ndim != 1 or embedding.size != self.dimension:
                if own_record:
                    continue
                raise ValueError(
                    f"Persisted embedding dimension mismatch for skill {skill_id!r}: "
                    f"expected {self.dimension}, got {embedding.size if embedding.ndim == 1 else embedding.shape}"
                )
            staged_skills[skill_id].embedding = embedding.tolist()

        # Commit staged state only after every validation passed.
        self._skills = staged_skills
        if versions_file.exists():
            self._versions = staged_versions

        await self._embed_missing_skills()
        self._rebuild_faiss_index()

    async def _embed_missing_skills(self) -> None:
        """Embed loaded skills that have no usable vector; a failure leaves that skill unindexed."""
        if self._embedding_model is None or self._faiss_index is None:
            return
        for skill_id, skill in self._skills.items():
            if skill.embedding:
                continue
            try:
                content = await self._reconstruct_content(skill_id)
                skill.embedding = (await self._embed(self._embedding_text(skill, content))).tolist()
            except Exception as exc:  # noqa: BLE001 - one bad skill must not fail configure()
                self.logger.warning("Skill %r left unindexed: %s", skill.metadata.name, exc)

    async def cleanup(self) -> None:
        """Cleanup resources.

        Persistence errors stay visible, but the owned shared-encoder lease
        is released exactly once in a ``finally`` path — including on double
        cleanup — and an injected (caller-owned) model is never closed.  A
        store whose setup failed is not configured, so no save runs and the
        persisted files stay byte-identical.
        """
        try:
            if not self._setup_failed:
                await self._save_to_disk()
            if self._redis:
                await self._redis.close()
        finally:
            self._configured = False
            self._embedding_model = None
            self._borrowed_encoder_lease = None
            lease, self._encoder_lease = self._encoder_lease, None
            if lease is not None:
                try:
                    await lease.release()
                except Exception:
                    self.logger.warning("Failed to release shared skill encoder lease", exc_info=True)


def create_skill_registry(
    namespace: str,
    persistence_path: str | None = None,
    redis_url: str | None = None,
    **kwargs,
) -> SkillRegistry:
    """Factory function for SkillRegistry."""
    if persistence_path is None:
        persistence_path = Path.home() / ".parrot" / "skills" / namespace

    return SkillRegistry(
        namespace=namespace,
        persistence_path=Path(persistence_path),
        redis_url=redis_url,
        **kwargs,
    )
