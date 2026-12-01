"""EpisodicMemoryStore — main orchestrator for episodic memory.

Coordinates backend storage, embedding, reflection, and caching to provide
a unified API for recording, recalling, and maintaining agent episodes.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import unicodedata
from collections import OrderedDict
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, TypeVar

from pydantic import BaseModel

from parrot.memory.lexical import query_terms
from parrot.memory.dynamics.grade import select_grade
from parrot.memory.dynamics.models import (
    MemoryCitation,
    MemoryParameters,
    MemoryRef,
    MemoryState,
    ReviewCommand,
    ReviewReceipt,
    ReviewSignal,
)

from .backends.abstract import AbstractEpisodeBackend
from .cache import EpisodeRedisCache
from .embedding import EpisodeEmbeddingProvider
from .models import (
    EpisodeCategory,
    EpisodeOutcome,
    EpisodeSearchResult,
    EpisodicMemory,
    MemoryNamespace,
)
from .recall import HybridBM25Strategy, RecallStrategy, episode_state_ref, rank_episodes
from .reflection import ReflectionEngine
from .scoring import ImportanceScorer
from .visibility import recall_scopes, visible_to_scope

logger = logging.getLogger(__name__)

_QUERY_EMBEDDINGS: ContextVar[dict[tuple[int, str], asyncio.Task[list[float] | None]] | None] = ContextVar(
    "episodic_query_embeddings", default=None
)

# Citations kept in process only for backends that cannot persist them; least recently cited go first.
_MAX_LOCAL_CITATIONS = 1024
_LEXICAL_PAGE_SIZE = 256
_EXPLICIT_LESSON_KEY = "_parrot_explicit_lesson"
_EXPLICIT_REFLECTION_KEY = "_parrot_explicit_reflection"
_EPISODIC_REVIEW_PARAMETERS = MemoryParameters(
    algorithm="fsrs-6",
    time_policy="days-v1",
    parameter_id="episodic-neutral-v1",
    provenance="episodic-review",
)

# Known error types that boost importance
_KNOWN_ERROR_TYPES = {
    "timeout",
    "rate_limit",
    "permission",
    "connection",
    "validation",
}

# Domain tag of the digest a text-redacted tool episode keeps in place of its failure signature.
_ERROR_SIGNATURE_DIGEST_TAG = "parrot.episodic.error_signature.v1"


def _error_signature_digest(signature: str) -> str:
    """Return the domain-tagged SHA-256 hex digest of an error signature.

    The signature is normalized exactly as ``ReviewSignal`` normalizes ``error_signature`` (NFKC, lowercase,
    whitespace collapsed, first 200 characters), so a recorded digest matches the signal of the same failure.

    Args:
        signature: Raw or already-normalized failure signature.

    Returns:
        The 64-character hexadecimal digest.
    """
    normalized = " ".join(unicodedata.normalize("NFKC", signature).lower().split())[:200]
    return hashlib.sha256(f"{_ERROR_SIGNATURE_DIGEST_TAG}\x00{normalized}".encode("utf-8")).hexdigest()


def _auto_importance(
    outcome: EpisodeOutcome,
    error_type: str | None = None,
) -> int:
    """Compute default importance score based on outcome and error type."""
    if outcome in (EpisodeOutcome.FAILURE, EpisodeOutcome.TIMEOUT):
        base = 7
    elif outcome == EpisodeOutcome.PARTIAL:
        base = 5
    else:
        base = 3

    if error_type and error_type.lower() in _KNOWN_ERROR_TYPES:
        base = min(base + 2, 10)

    return base


_RETRACTED_FEEDBACK_KEY = "coder_feedback_retracted"
_Recalled = TypeVar("_Recalled", bound=EpisodicMemory)


def _exclude_retracted(episodes: list[_Recalled]) -> list[_Recalled]:
    """Drop imported coder-feedback lessons whose ledger entry was retracted (spec C12, AC16)."""
    return [episode for episode in episodes if episode.metadata.get(_RETRACTED_FEEDBACK_KEY) is not True]


# Statuses that report failure when the tool set ``status`` itself (FEAT-892 E4).
_EXPLICIT_FAILURE_STATUSES = frozenset({"error", "failed"})


def _tool_outcome(tool_result: Any) -> tuple[EpisodeOutcome, bool]:
    """Map a tool result to an episode outcome using explicit evidence only.

    Only fields the tool set itself count as evidence (FEAT-892 E4): the
    ``success`` / ``status`` fields of a Pydantic result (such as
    ``ToolResult``) listed in its ``model_fields_set``. Field defaults,
    ``getattr`` fallbacks, dicts and plain objects carrying a ``success``
    attribute are never read as evidence.

    Args:
        tool_result: The value the tool execution returned.

    Returns:
        A ``(outcome, verified)`` pair. ``verified`` is ``False`` when the
        tool set neither field (or did not return a Pydantic result); the
        outcome is then ``PARTIAL``, the unverified-outcome marker, never
        ``SUCCESS``.
    """
    if not isinstance(tool_result, BaseModel):
        return EpisodeOutcome.PARTIAL, False
    # model_fields_set names only fields the caller passed, so no default is ever read.
    explicit = {
        name: getattr(tool_result, name) for name in ("success", "status") if name in tool_result.model_fields_set
    }
    success = explicit.get("success")
    status = explicit.get("status")

    if success is False or status in _EXPLICIT_FAILURE_STATUSES:
        return EpisodeOutcome.FAILURE, True
    if status == "timeout":
        return EpisodeOutcome.TIMEOUT, True
    if status == "partial":
        return EpisodeOutcome.PARTIAL, True
    if success is True or status == "success":
        return EpisodeOutcome.SUCCESS, True
    return EpisodeOutcome.PARTIAL, False


class EpisodicMemoryStore:
    """Main orchestrator for episodic memory operations.

    Coordinates a backend (PgVector, FAISS, or RedisVector), an optional
    embedding provider (sentence-transformers), an optional reflection engine
    (LLM + heuristic), and an optional Redis cache for fast recent/failure
    lookups.

    Pluggable strategies:
    - ``importance_scorer``: When provided, used to compute episode importance
      in ``record_episode()`` instead of the inline heuristic. Must satisfy
      the ``ImportanceScorer`` protocol.
    - ``recall_strategy``: When provided, used in ``recall_similar()`` instead
      of calling ``backend.search_similar()`` directly. Must satisfy the
      ``RecallStrategy`` protocol.

    When neither is provided, behavior is identical to the pre-FEAT-075
    implementation (no breaking changes).

    Args:
        backend: Storage backend (PgVector, FAISS, or RedisVector).
        embedding_provider: Optional embedding provider for semantic search.
        reflection_engine: Optional reflection engine for lesson extraction.
        redis_cache: Optional Redis cache for hot episodes.
        default_ttl_days: Default time-to-live for episodes (0 = no expiry).
        importance_scorer: Optional pluggable importance scorer.
        recall_strategy: Optional pluggable recall strategy.
    """

    def __init__(
        self,
        backend: AbstractEpisodeBackend,
        embedding_provider: EpisodeEmbeddingProvider | None = None,
        reflection_engine: ReflectionEngine | None = None,
        redis_cache: EpisodeRedisCache | None = None,
        default_ttl_days: int = 90,
        importance_scorer: ImportanceScorer | None = None,
        recall_strategy: RecallStrategy | None = None,
    ) -> None:
        self._backend = backend
        self._embedding = embedding_provider
        self._reflection = reflection_engine
        self._cache = redis_cache
        self._default_ttl_days = default_ttl_days
        self._importance_scorer = importance_scorer
        self._recall_strategy = recall_strategy
        self._warned_no_forgotten_query = False
        self._citations: OrderedDict[str, MemoryCitation] = OrderedDict()
        self._released_citations: OrderedDict[str, None] = OrderedDict()
        self._review_revisions: dict[str, int] = {}
        self._review_expected_revisions: dict[str, int] = {}

    @asynccontextmanager
    async def recall_context(self) -> AsyncIterator[None]:
        """Reuse query embeddings only within one invocation, including concurrent scope searches."""
        pending: dict[tuple[int, str], asyncio.Task[list[float] | None]] = {}
        token = _QUERY_EMBEDDINGS.set(pending)
        try:
            yield
        finally:
            _QUERY_EMBEDDINGS.reset(token)
            for task in pending.values():
                if not task.done():
                    task.cancel()
            if pending:
                await asyncio.gather(*pending.values(), return_exceptions=True)

    async def _embed_query(self, query: str) -> list[float] | None:
        """Share in-flight inference and degrade to lexical retrieval if inference fails."""
        if self._embedding is None:
            return None

        async def generate() -> list[float] | None:
            try:
                return await self._embedding.embed(query)
            except Exception as exc:
                logger.warning("Episodic query embedding failed; using lexical recall: %s", type(exc).__name__)
                return None

        pending = _QUERY_EMBEDDINGS.get()
        if pending is None:
            return await generate()
        key = (id(self), query)
        if key not in pending:
            pending[key] = asyncio.create_task(generate())
        return await asyncio.shield(pending[key])

    @staticmethod
    def _merge_recall_results(*groups: list[EpisodeSearchResult]) -> list[EpisodeSearchResult]:
        """Keep the strongest score per episode when merging semantic and lexical candidates."""
        merged: dict[str, EpisodeSearchResult] = {}
        for group in groups:
            for result in group:
                previous = merged.get(result.episode_id)
                if previous is None or result.score > previous.score:
                    merged[result.episode_id] = result
        return list(merged.values())

    # ── Recording API ──

    async def record_episode(
        self,
        namespace: MemoryNamespace,
        situation: str,
        action_taken: str,
        outcome: EpisodeOutcome,
        outcome_details: str | None = None,
        error_type: str | None = None,
        error_message: str | None = None,
        category: EpisodeCategory = EpisodeCategory.TOOL_EXECUTION,
        importance: int | None = None,
        related_tools: list[str] | None = None,
        related_entities: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        generate_reflection: bool = True,
        ttl_days: int | None = None,
        episode_id: str | None = None,
    ) -> EpisodicMemory:
        """Record a new episode with auto-enrichment.

        Auto-computes importance, generates reflection (if engine available),
        embeds text for similarity search, stores in backend, and caches.

        Args:
            namespace: Scoping dimensions for this episode.
            situation: What the agent was trying to do.
            action_taken: What action was executed.
            outcome: The result classification.
            outcome_details: Additional outcome description.
            error_type: Error category if applicable.
            error_message: Detailed error message.
            category: Episode classification.
            importance: Override auto-computed importance (1-10).
            related_tools: Tools involved in this episode.
            related_entities: Entities referenced.
            metadata: Additional key-value metadata.
            generate_reflection: Whether to generate reflection via engine.
            ttl_days: Override default TTL. 0 = no expiry.
            episode_id: Caller-supplied stable ID. Backends store an episode write-once by ID, so recording the same
                ID again (a retried event) does not create a second episode.

        Returns:
            The stored EpisodicMemory with all enrichments.
        """
        # Auto-compute importance (deferred until after episode is built if scorer)
        if importance is None and self._importance_scorer is None:
            importance = _auto_importance(outcome, error_type)
        elif importance is None:
            # Use inline heuristic as default; scorer overrides after build
            importance = _auto_importance(outcome, error_type)

        is_failure = outcome in (EpisodeOutcome.FAILURE, EpisodeOutcome.TIMEOUT)

        # Compute TTL
        effective_ttl = ttl_days if ttl_days is not None else self._default_ttl_days
        expires_at = None
        if effective_ttl > 0:
            expires_at = datetime.now(timezone.utc) + timedelta(days=effective_ttl)

        episode_metadata = dict(metadata or {})
        explicit_lesson = episode_metadata.pop(_EXPLICIT_LESSON_KEY, None)
        explicit_reflection = episode_metadata.pop(_EXPLICIT_REFLECTION_KEY, None)

        # Generate reflection
        reflection = None
        lesson_learned = None
        suggested_action = None
        if generate_reflection and self._reflection is not None:
            try:
                result = await self._reflection.reflect(situation, action_taken, outcome, error_message)
                reflection = result.reflection
                lesson_learned = result.lesson_learned
                suggested_action = result.suggested_action
            except Exception as e:
                logger.warning("Reflection generation failed: %s", e)

        if explicit_lesson is not None:
            lesson_learned = str(explicit_lesson)
        if explicit_reflection is not None:
            reflection = str(explicit_reflection)

        # Build episode
        episode = EpisodicMemory(
            **({"episode_id": episode_id} if episode_id else {}),
            tenant_id=namespace.tenant_id,
            agent_id=namespace.agent_id,
            model_id=namespace.model_id,
            user_id=namespace.user_id,
            session_id=namespace.session_id,
            room_id=namespace.room_id,
            crew_id=namespace.crew_id,
            situation=situation,
            action_taken=action_taken,
            outcome=outcome,
            outcome_details=outcome_details,
            error_type=error_type,
            error_message=error_message,
            reflection=reflection,
            lesson_learned=lesson_learned,
            suggested_action=suggested_action,
            category=category,
            importance=importance,
            is_failure=is_failure,
            related_tools=related_tools or [],
            related_entities=related_entities or [],
            expires_at=expires_at,
            metadata=episode_metadata,
        )

        # Apply importance scorer if provided (overrides inline heuristic)
        if self._importance_scorer is not None:
            try:
                raw_score = self._importance_scorer.score(episode)
                # Normalize [0.0, 1.0] → [1, 10] integer scale
                episode.importance = max(1, min(10, round(raw_score * 10)))
            except Exception as e:
                logger.warning("ImportanceScorer.score() failed: %s", e)

        # Generate embedding
        if self._embedding is not None:
            try:
                text = EpisodeEmbeddingProvider.get_searchable_text(episode)
                episode.embedding = await self._embedding.embed(text)
                identity = getattr(self._embedding, "identity", None)
                if isinstance(identity, str):
                    episode.metadata["embedding_identity"] = identity
            except Exception as e:
                logger.warning("Embedding generation failed: %s", e)

        # Store in backend
        await self._backend.store(episode)
        self._invalidate_recall_index(namespace)

        # Cache in Redis
        if self._cache is not None:
            await self._cache.cache_episode(namespace, episode)

        logger.debug(
            "Recorded episode %s: %s → %s",
            episode.episode_id,
            category.value,
            outcome.value,
        )
        return episode

    def _invalidate_recall_index(self, namespace: MemoryNamespace) -> None:
        """Discard the hybrid lexical index after a committed scope mutation."""
        if isinstance(self._recall_strategy, HybridBM25Strategy):
            self._recall_strategy.invalidate(namespace.build_filter())

    @property
    def backend(self) -> AbstractEpisodeBackend:
        """The storage backend this store coordinates (read-only)."""
        return self._backend

    async def invalidate_scope_cache(self, namespace: MemoryNamespace) -> None:
        """Invalidate derived recall state (hybrid index, cache) for ``namespace`` after a committed mutation.

        Args:
            namespace: The scope whose derived recall state changed.
        """
        await self._invalidate_scope_cache(namespace)

    async def _invalidate_scope_cache(self, namespace: MemoryNamespace) -> None:
        """Invalidate derived recall state after a committed review mutation."""
        self._invalidate_recall_index(namespace)
        if self._cache is not None:
            await self._cache.invalidate(namespace)

    async def _get_scoped_recent(
        self,
        namespace: MemoryNamespace,
        *,
        limit: int,
    ) -> list[EpisodicMemory]:
        """Read recent episodes from the full-scope cache or backend."""
        if self._cache is not None:
            cached = await self._cache.get_recent(namespace, limit=limit)
            # The cache keeps only a bounded recent window: a shorter answer than requested is partial, not complete.
            if cached is not None and len(cached) >= limit:
                return cached
        return await self._backend.get_recent(namespace.build_filter(), limit=limit)

    async def _fallback_lexical_search(
        self,
        query: str,
        namespace: MemoryNamespace,
        *,
        top_k: int,
        score_threshold: float,
        include_failures_only: bool,
        null_dimensions: tuple[str, ...] = (),
        interaction_mode: bool = False,
        exclude_session_id: str | None = None,
    ) -> list[EpisodeSearchResult]:
        """Page lexical matches with interaction-only exclusions applied before the result limit."""
        terms = query_terms(query)
        if not terms or top_k == 0:
            return []
        namespace_filter = namespace.build_filter(null_dimensions=null_dimensions)
        get_recent_matching = getattr(self._backend, "get_recent_matching", None)
        if not callable(get_recent_matching):
            count = await self._backend.count(namespace_filter)
            episodes = await self._backend.get_recent(namespace_filter, limit=count)
            if interaction_mode:
                episodes = [
                    episode
                    for episode in _exclude_retracted(episodes)
                    if not episode.is_failure
                    and (exclude_session_id is None or episode.session_id != exclude_session_id)
                ]
            return self._lexical_matches(
                episodes,
                terms,
                score_threshold=score_threshold,
                include_failures_only=include_failures_only and not interaction_mode,
            )[:top_k]

        # Matches are returned newest first, so paging can stop as soon as top_k are found.
        matches: list[EpisodeSearchResult] = []
        before_id: str | None = None
        while len(matches) < top_k:
            page = await get_recent_matching(
                namespace_filter,
                limit=_LEXICAL_PAGE_SIZE,
                failures_only=include_failures_only and not interaction_mode,
                before_id=before_id,
            )
            eligible_page = page
            if interaction_mode:
                eligible_page = [
                    episode
                    for episode in _exclude_retracted(page)
                    if not episode.is_failure
                    and (exclude_session_id is None or episode.session_id != exclude_session_id)
                ]
            matches.extend(
                self._lexical_matches(
                    eligible_page,
                    terms,
                    score_threshold=score_threshold,
                    include_failures_only=include_failures_only and not interaction_mode,
                )
            )
            if len(page) < _LEXICAL_PAGE_SIZE:
                break
            before_id = page[-1].episode_id
        return matches[:top_k]

    @staticmethod
    def _lexical_matches(
        episodes: Sequence[EpisodicMemory],
        terms: tuple[str, ...],
        *,
        score_threshold: float,
        include_failures_only: bool,
    ) -> list[EpisodeSearchResult]:
        """Score episodes by the share of query terms found in their searchable text.

        Args:
            episodes: Candidate episodes, in the order the results must keep.
            terms: Case-folded query terms; never empty.
            score_threshold: Minimum share of matched terms to keep.
            include_failures_only: Whether to drop episodes that are not failures.

        Returns:
            Matching episodes with their lexical score, in candidate order.
        """
        matches: list[EpisodeSearchResult] = []
        for episode in episodes:
            if include_failures_only and not episode.is_failure:
                continue
            searchable = episode.searchable_text().casefold()
            score = sum(term in searchable for term in terms) / len(terms)
            if score >= score_threshold:
                matches.append(EpisodeSearchResult(**episode.model_dump(), embedding=episode.embedding, score=score))
        return matches

    async def _read_matching(
        self,
        namespace: MemoryNamespace,
        *,
        categories: Sequence[EpisodeCategory] | None = None,
        failures_only: bool = False,
    ) -> list[EpisodicMemory] | None:
        """Read only the scoped episodes a route needs, when the backend can select them.

        Selecting in the backend is an optional capability. Without it the
        caller keeps its own full-scope read and filters in Python, so both
        paths yield the same episodes.

        Args:
            namespace: Scope of the read.
            categories: Categories to keep; ``None`` keeps every category.
            failures_only: Whether to keep only failure episodes.

        Returns:
            The matching episodes newest first, or ``None`` when the backend cannot select them.
        """
        get_recent_matching = getattr(self._backend, "get_recent_matching", None)
        if not callable(get_recent_matching):
            return None
        return await get_recent_matching(
            namespace.build_filter(),
            categories=[category.value for category in categories] if categories is not None else None,
            failures_only=failures_only,
        )

    async def cite(
        self,
        memory_ids: list[str],
        *,
        namespace: MemoryNamespace,
        exposure_id: str,
    ) -> MemoryCitation:
        """Bind visible episode versions, under their recording identities, to a runtime exposure.

        Citation is intentionally bookkeeping-only: it does not call the
        review backend and therefore cannot change earned dynamics state.

        Args:
            memory_ids: Episode identifiers cited from the delivered context.
            namespace: Trusted runtime namespace for the delivery.
            exposure_id: Runtime-minted final-delivery identifier.

        Returns:
            The validated citation for the requested episode versions.

        Raises:
            ValueError: If the exposure, cardinality, or any reference is unavailable.
        """
        if not exposure_id.strip():
            raise ValueError("exposure_id must be non-blank")
        unique_ids = list(dict.fromkeys(memory_ids))
        if not unique_ids or len(unique_ids) > 64:
            raise ValueError("citation must contain between 1 and 64 memory references")

        episodes = await self._resolve_episodes(unique_ids, namespace=namespace)
        refs = tuple(self._episode_ref(episodes[memory_id]) for memory_id in unique_ids)
        citation = MemoryCitation(exposure_id=exposure_id, refs=refs)

        merge_citation = getattr(self._backend, "merge_citation", None)
        if callable(merge_citation):
            # The backend is the authority: a separate process, or this one after
            # a restart, reviews against exactly what was committed here.
            await self._flush_released_citations()
            await merge_citation(citation)
            return citation

        previous = self._citations.get(exposure_id)
        self._citations[exposure_id] = citation if previous is None else previous.merged_with(citation)
        self._citations.move_to_end(exposure_id)
        while len(self._citations) > _MAX_LOCAL_CITATIONS:
            self._citations.popitem(last=False)
        return citation

    async def get_citation(self, exposure_id: str) -> MemoryCitation | None:
        """Return the references cited for an exposure from the authoritative source.

        Args:
            exposure_id: Final-delivery exposure identifier.

        Returns:
            The durable citation when the backend persists citations, otherwise
            the process-local one; ``None`` when the exposure is unknown or released.
        """
        if exposure_id in self._released_citations:
            return None
        get_citation = getattr(self._backend, "get_citation", None)
        if callable(get_citation):
            return await get_citation(exposure_id)
        return self._citations.get(exposure_id)

    def release_citation(self, exposure_id: str) -> None:
        """Stop admitting reviews for an exposure whose invocation has ended.

        The release takes effect in this process immediately. It is callable
        from synchronous lifecycle code, so a durable citation is deleted by
        the next citation or review; one never reached that way is removed by
        the backend's retention pruning.

        Args:
            exposure_id: Final-delivery exposure identifier to release.
        """
        self._citations.pop(exposure_id, None)
        if not callable(getattr(self._backend, "delete_citations", None)):
            return
        self._released_citations[exposure_id] = None
        self._released_citations.move_to_end(exposure_id)
        while len(self._released_citations) > _MAX_LOCAL_CITATIONS:
            self._released_citations.popitem(last=False)

    async def _flush_released_citations(self) -> None:
        """Delete durably the citations released since the last flush; a failure is retried later."""
        delete_citations = getattr(self._backend, "delete_citations", None)
        if not self._released_citations or not callable(delete_citations):
            return
        released = list(self._released_citations)
        try:
            await delete_citations(released)
        except Exception as exc:
            logger.warning("Released citation cleanup failed; it will be retried: %s", exc)
            return
        for exposure_id in released:
            self._released_citations.pop(exposure_id, None)

    async def _committed_expected_revision(self, dedupe_key: str) -> int | None:
        """Read the ``expected_revision`` a review was committed with, when the backend can.

        Args:
            dedupe_key: Idempotency identity of the review about to be applied.

        Returns:
            The committed command's ``expected_revision``; ``None`` when nothing
            is committed for the key or the backend cannot tell.
        """
        get_expected_revision = getattr(self._backend, "get_review_expected_revision", None)
        if not callable(get_expected_revision):
            return None
        return await get_expected_revision(dedupe_key)

    async def review(
        self,
        memory_ids: list[str],
        signal: ReviewSignal,
        *,
        namespace: MemoryNamespace,
        exposure_id: str,
    ) -> list[ReviewReceipt]:
        """Admit cited evidence and apply each review durably at most once.

        Args:
            memory_ids: Episode identifiers attributed to the verified outcome.
            signal: Trusted runtime or coder outcome evidence.
            namespace: Trusted requesting namespace, checked against the signal.
            exposure_id: Final-delivery exposure previously bound by :meth:`cite`.

        Returns:
            One durable or explicitly ignored receipt per distinct episode.

        Raises:
            ValueError: If scope, exposure, or delivered-version admission fails.
        """
        unique_ids = list(dict.fromkeys(memory_ids))
        if not unique_ids:
            return []
        if not self._signal_matches_namespace(signal, namespace):
            raise ValueError("review scope or delivered exposure is unavailable")

        await self._flush_released_citations()
        citation = await self.get_citation(exposure_id)
        if citation is None or citation.exposure_id != exposure_id:
            raise ValueError("review scope or delivered exposure is unavailable")
        cited_refs = {
            ref.memory_id: ref
            for ref in citation.refs
            if ref.kind == "episode" and visible_to_scope(ref.namespace, namespace)
        }
        if any(memory_id not in cited_refs for memory_id in unique_ids):
            raise ValueError("review scope or delivered exposure is unavailable")
        if not signal.can_review:
            return []

        episodes = await self._resolve_episodes(unique_ids, namespace=namespace)
        if any(self._episode_ref(episodes[memory_id]) != cited_refs[memory_id] for memory_id in unique_ids):
            raise ValueError("review scope or delivered exposure is unavailable")
        apply_review = getattr(self._backend, "apply_review", None)
        if not callable(apply_review):
            return [
                self._unavailable_receipt(cited_refs[memory_id], signal, reason="backend has no review capability")
                for memory_id in unique_ids
            ]

        receipts: list[ReviewReceipt] = []
        state_changed = False
        changed_namespaces: list[MemoryNamespace] = []
        for memory_id in unique_ids:
            ref = cited_refs[memory_id]
            episode = episodes[memory_id]
            grade = select_grade(
                signal,
                attribution="cited",
                memory_error_signature=self._grading_signature(episode, signal),
                verified_recovery=bool(signal.recovery_refs),
            )
            provisional = ReviewCommand(
                ref=ref,
                signal=signal,
                exposure_id=exposure_id,
                expected_revision=0,
            )
            if grade is None:
                receipts.append(
                    ReviewReceipt(
                        status="ignored",
                        dedupe_key=provisional.dedupe_key,
                        outcome_id=signal.outcome_id,
                        ref_key=ref.canonical_key,
                        reason="verified evidence selected no review grade",
                    )
                )
                continue

            try:
                # A committed review is replayed with the revision it was committed at,
                # read from the backend so a retry through a new store instance (a
                # restart, another process) is a duplicate and never a false conflict.
                # The in-process maps only serve backends that cannot answer that.
                expected_revision = await self._committed_expected_revision(provisional.dedupe_key)
                if expected_revision is None:
                    expected_revision = self._review_expected_revisions.get(
                        provisional.dedupe_key,
                        self._review_revisions.get(ref.canonical_key, 0),
                    )
                command = provisional.model_copy(update={"expected_revision": expected_revision})
                receipt, command = await self._apply_review_with_current_revision(
                    apply_review,
                    command,
                    grade=grade,
                    memory_error_signature=episode.error_message or episode.error_type,
                    parameters=_EPISODIC_REVIEW_PARAMETERS,
                )
            except Exception as exc:
                logger.warning("Review application failed for %s: %s", ref.canonical_key, exc)
                receipts.append(self._unavailable_receipt(ref, signal, reason="review storage is unavailable"))
                continue

            self._review_expected_revisions[command.dedupe_key] = command.expected_revision
            if receipt.apply_revision is not None:
                self._review_revisions[ref.canonical_key] = max(
                    receipt.apply_revision,
                    self._review_revisions.get(ref.canonical_key, 0),
                )
            if receipt.status == "applied":
                state_changed = True
                if ref.namespace not in changed_namespaces:
                    changed_namespaces.append(ref.namespace)
            receipts.append(receipt)
        if state_changed:
            if namespace not in changed_namespaces:
                changed_namespaces.append(namespace)
            for changed_namespace in changed_namespaces:
                await self._invalidate_scope_cache(changed_namespace)
        return receipts

    async def list_reviews(self, namespace: MemoryNamespace, *, limit: int | None = None) -> list[dict[str, Any]]:
        """List committed reviews for one namespace; fails visibly when the backend cannot.

        Args:
            namespace: Scope of committed review commands to return. Every set dimension must match;
                unset dimensions are unconstrained, exactly as in ``build_filter``.
            limit: Optional maximum row count after scope filtering and ordering.

        Returns:
            Committed review rows supplied by the configured backend.

        Raises:
            RuntimeError: If the configured backend cannot list committed reviews.
        """
        list_reviews = getattr(self._backend, "list_reviews", None)
        if not callable(list_reviews):
            raise RuntimeError("review listing is unavailable: backend has no list_reviews capability")
        return await list_reviews(namespace, limit=limit)

    async def _apply_review_with_current_revision(
        self,
        apply_review: Any,
        command: ReviewCommand,
        **record: Any,
    ) -> tuple[ReviewReceipt, ReviewCommand]:
        """Retry only a compare-and-swap miss using the backend's committed revision."""
        current_command = command
        for _ in range(3):
            receipt = await apply_review(current_command, **record)
            expected_miss = (
                receipt.status == "stale_revision"
                and receipt.apply_revision is not None
                and receipt.reason is not None
                and receipt.reason.startswith("expected apply_revision=")
            )
            if not expected_miss:
                return receipt, current_command
            current_command = current_command.model_copy(update={"expected_revision": receipt.apply_revision})
        return receipt, current_command

    async def _resolve_dynamics_states(
        self,
        episodes: Sequence[EpisodicMemory],
    ) -> dict[str, MemoryState]:
        """Read the earned dynamics state of retrieved episodes, when the backend can.

        Reading state is an optional backend capability and never a reason to
        fail recall: a backend without it, or a failed read, ranks neutrally.

        Args:
            episodes: Episodes about to be ranked.

        Returns:
            Earned states keyed by :func:`episode_state_ref`; empty when none are available.
        """
        get_memory_states = getattr(self._backend, "get_memory_states", None)
        if not episodes or not callable(get_memory_states):
            return {}
        try:
            return await get_memory_states([episode_state_ref(episode) for episode in episodes])
        except Exception as exc:
            logger.warning("Dynamics state read failed; ranking neutrally: %s", exc)
            return {}

    async def _resolve_episodes(
        self,
        memory_ids: list[str],
        *,
        namespace: MemoryNamespace,
    ) -> dict[str, EpisodicMemory]:
        """Resolve visible episodes without distinguishing missing from inaccessible IDs."""
        get_by_ids = getattr(self._backend, "get_by_ids", None)
        resolved: dict[str, EpisodicMemory] = {}
        for recall_namespace, null_dimensions in recall_scopes(namespace):
            namespace_filter = recall_namespace.build_filter(null_dimensions=null_dimensions)
            if callable(get_by_ids):
                episodes = await get_by_ids(memory_ids, namespace_filter)
            else:
                count = await self._backend.count(namespace_filter)
                episodes = await self._backend.get_recent(namespace_filter=namespace_filter, limit=max(1, count))
            for episode in episodes:
                if episode.episode_id in memory_ids and visible_to_scope(episode, namespace):
                    resolved[episode.episode_id] = episode
        if any(memory_id not in resolved for memory_id in memory_ids):
            raise ValueError("one or more memory references are unavailable")
        return resolved

    @staticmethod
    def _episode_ref(episode: EpisodicMemory) -> MemoryRef:
        """Create the immutable write-once version reference for one episode."""
        namespace = MemoryNamespace(**{field: getattr(episode, field) for field in MemoryNamespace.model_fields})
        return MemoryRef(namespace=namespace, kind="episode", memory_id=episode.episode_id, content_version="v1")

    @staticmethod
    def _episode_matches_namespace(episode: EpisodicMemory, namespace: MemoryNamespace) -> bool:
        """Require every namespace dimension, including absent values, to match."""
        return (
            episode.tenant_id,
            episode.agent_id,
            episode.user_id,
            episode.session_id,
            episode.room_id,
            episode.crew_id,
            episode.model_id,
        ) == (
            namespace.tenant_id,
            namespace.agent_id,
            namespace.user_id,
            namespace.session_id,
            namespace.room_id,
            namespace.crew_id,
            namespace.model_id,
        )

    @staticmethod
    def _grading_signature(episode: EpisodicMemory, signal: ReviewSignal) -> str | None:
        """Return the memory signature a review grades against; never raw text of a redacted episode.

        A text-redacted tool episode keeps only a digest of its failure signature. It is graded against the
        signal's own signature when that hashes to the stored digest, and against nothing otherwise, so its
        redacted label can never match by coincidence (issue:c7ba5f8de8ab). Any other episode is graded
        against its recorded error message or type, as before.

        Args:
            episode: The cited episode under review.
            signal: The verified outcome evidence.

        Returns:
            The signature passed to ``select_grade``, or ``None`` when the episode cannot match.
        """
        if not episode.metadata.get("text_redacted"):
            return episode.error_message or episode.error_type
        digest = episode.metadata.get("error_signature_digest")
        if not isinstance(digest, str) or not signal.error_signature:
            return None
        if hmac.compare_digest(digest, _error_signature_digest(signal.error_signature)):
            return signal.error_signature
        return None

    @staticmethod
    def _signal_matches_namespace(signal: ReviewSignal, namespace: MemoryNamespace) -> bool:
        """Compare the outcome's trusted scope with every episodic namespace dimension."""
        return (
            signal.scope.tenant_id,
            signal.scope.agent_id,
            signal.scope.user_id,
            signal.scope.session_id,
            signal.scope.room_id,
            signal.scope.crew_id,
            signal.scope.model_id,
        ) == (
            namespace.tenant_id,
            namespace.agent_id,
            namespace.user_id,
            namespace.session_id,
            namespace.room_id,
            namespace.crew_id,
            namespace.model_id,
        )

    @staticmethod
    def _unavailable_receipt(ref: MemoryRef, signal: ReviewSignal, *, reason: str) -> ReviewReceipt:
        """Return a failure receipt without claiming an applied or durable pending write."""
        command = ReviewCommand(ref=ref, signal=signal, exposure_id="unavailable", expected_revision=0)
        return ReviewReceipt(
            status="storage_unavailable",
            dedupe_key=command.dedupe_key,
            outcome_id=signal.outcome_id,
            ref_key=ref.canonical_key,
            reason=reason,
        )

    async def record_tool_episode(
        self,
        namespace: MemoryNamespace,
        tool_name: str,
        tool_args: dict[str, Any],
        tool_result: Any,
        user_query: str | None = None,
        episode_id: str | None = None,
        *,
        redact_text: bool = False,
        error_class: str | None = None,
        error_signature: str | None = None,
    ) -> EpisodicMemory:
        """Record an episode from a tool execution.

        Extracts episode fields from a ToolResult and delegates to
        record_episode(). The outcome comes only from ``success`` /
        ``status`` fields the tool set explicitly (FEAT-892 E4); a result
        that sets neither is recorded as ``PARTIAL`` with
        ``metadata["outcome_verified"] = False`` rather than as a success.
        When redaction is requested, it keeps only the exception class and
        classified error type from tool text, plus a digest of the failure
        signature so a recurring failure can still be graded AGAIN
        (issue:c7ba5f8de8ab).

        Args:
            namespace: Scoping dimensions.
            tool_name: Name of the tool that was called.
            tool_args: Arguments passed to the tool.
            tool_result: The ToolResult from the tool execution.
            user_query: The original user query that triggered the tool.
            episode_id: Stable id for the episode, so a retried attempt is written once.
            redact_text: Whether to omit the result and raw error text from the episode.
            error_class: Exception class retained in a redacted error message.
            error_signature: Failure signature the runtime review signal carries for this attempt; a
                redacted episode stores only its digest under ``metadata["error_signature_digest"]``.

        Returns:
            The stored episode.
        """
        # Build situation
        situation = user_query or f"Tool execution: {tool_name}"

        # Summarize args (truncate long values)
        summarized = {k: str(v)[:100] for k, v in (tool_args or {}).items()}
        action_taken = f"Called {tool_name}({json.dumps(summarized)})"

        # Map outcome from explicit evidence only (FEAT-892 E4)
        outcome, outcome_verified = _tool_outcome(tool_result)
        error = getattr(tool_result, "error", None)

        # Extract error details
        error_type = None
        error_message = None
        if error:
            raw_error = str(error)[:500]
            # Try to classify error type
            error_lower = raw_error.lower()
            for etype in _KNOWN_ERROR_TYPES:
                if etype in error_lower:
                    error_type = etype
                    break
            if redact_text:
                label = error_class or "tool error"
                error_message = f"{label} ({error_type})" if error_type else label
            else:
                error_message = raw_error

        outcome_details = None
        result_val = getattr(tool_result, "result", None)
        if result_val is not None and not redact_text:
            outcome_details = str(result_val)[:200]

        metadata: dict[str, Any] = {"outcome_verified": outcome_verified}
        if redact_text:
            metadata["text_redacted"] = True
            if error_signature:
                metadata["error_signature_digest"] = _error_signature_digest(error_signature)

        return await self.record_episode(
            namespace=namespace,
            situation=situation,
            action_taken=action_taken,
            outcome=outcome,
            outcome_details=outcome_details,
            error_type=error_type,
            error_message=error_message,
            category=EpisodeCategory.TOOL_EXECUTION,
            related_tools=[tool_name],
            metadata=metadata,
            episode_id=episode_id,
        )

    async def record_crew_episode(
        self,
        namespace: MemoryNamespace,
        crew_result: Any,
        flow_description: str,
        per_agent: bool = True,
    ) -> list[EpisodicMemory]:
        """Record episodes from a crew execution.

        Creates a crew-level episode and optionally per-agent episodes.

        Args:
            namespace: Scoping dimensions (should include crew_id).
            crew_result: The result from AgentCrew execution.
            flow_description: Description of the workflow.
            per_agent: If True, create one episode per participating agent.

        Returns:
            List of all created episodes.
        """
        episodes = []

        # Crew-level episode
        success = getattr(crew_result, "success", True)
        outcome = EpisodeOutcome.SUCCESS if success else EpisodeOutcome.FAILURE
        error = getattr(crew_result, "error", None)

        crew_ep = await self.record_episode(
            namespace=namespace,
            situation=f"Crew execution: {flow_description}",
            action_taken="Ran crew workflow with agents",
            outcome=outcome,
            error_message=str(error)[:500] if error else None,
            category=EpisodeCategory.WORKFLOW_PATTERN,
            importance=6,
        )
        episodes.append(crew_ep)

        # Per-agent episodes
        if per_agent:
            agent_results = getattr(crew_result, "agent_results", None) or {}
            for agent_id, agent_result in agent_results.items():
                agent_success = getattr(agent_result, "success", True)
                agent_outcome = EpisodeOutcome.SUCCESS if agent_success else EpisodeOutcome.FAILURE
                agent_ns = MemoryNamespace(
                    tenant_id=namespace.tenant_id,
                    agent_id=agent_id,
                    crew_id=namespace.crew_id,
                )
                agent_error = getattr(agent_result, "error", None)
                agent_ep = await self.record_episode(
                    namespace=agent_ns,
                    situation=f"Agent participation in crew: {flow_description}",
                    action_taken="Executed assigned task in crew workflow",
                    outcome=agent_outcome,
                    error_message=str(agent_error)[:500] if agent_error else None,
                    category=EpisodeCategory.WORKFLOW_PATTERN,
                    importance=5,
                )
                episodes.append(agent_ep)

        return episodes

    # ── Recall API ──

    async def recall_interactions(
        self,
        query: str,
        namespace: MemoryNamespace,
        *,
        top_k: int = 3,
        score_threshold: float = 0.3,
        exclude_session_id: str | None = None,
        null_dimensions: tuple[str, ...] = (),
    ) -> list[EpisodeSearchResult]:
        """Recall nonfailure interactions with scoped semantic and lexical candidates.

        Args:
            query: Natural language query to search for.
            namespace: Scoping dimensions for filtering.
            top_k: Maximum results after interaction eligibility is applied.
            score_threshold: Minimum lexical term-overlap score from zero to one.
            exclude_session_id: Exact non-null session to reject, or ``None`` to reject no session.
            null_dimensions: Unset namespace dimensions that must match only unset values.

        Returns:
            Eligible episodes ranked by the shared episodic dynamics policy.

        Raises:
            ValueError: If ``top_k`` is negative or ``score_threshold`` is outside zero to one.
        """
        if top_k < 0:
            raise ValueError("top_k must be non-negative")
        if not 0.0 <= score_threshold <= 1.0:
            raise ValueError("score_threshold must be between 0 and 1")
        if top_k == 0:
            return []

        results = await self._fallback_lexical_search(
            query,
            namespace,
            top_k=top_k,
            score_threshold=score_threshold,
            include_failures_only=False,
            null_dimensions=null_dimensions,
            interaction_mode=True,
            exclude_session_id=exclude_session_id,
        )
        semantic_search = getattr(self._backend, "search_semantic", None)
        if self._embedding is not None and callable(semantic_search):
            embedding = await self._embed_query(query)
            if embedding is not None:
                semantic = await semantic_search(
                    embedding=embedding,
                    namespace_filter=namespace.build_filter(null_dimensions=null_dimensions),
                    top_k=top_k,
                    score_threshold=score_threshold,
                    interaction_mode=True,
                    exclude_session_id=exclude_session_id,
                    embedding_identity=getattr(self._embedding, "identity", None),
                )
                results = self._merge_recall_results(results, semantic)
        results = _exclude_retracted(results)
        ranked = rank_episodes(results, namespace=namespace, states=await self._resolve_dynamics_states(results))
        return [result for result in ranked if isinstance(result, EpisodeSearchResult)][:top_k]

    async def recall_similar(
        self,
        query: str,
        namespace: MemoryNamespace,
        top_k: int = 5,
        score_threshold: float = 0.3,
        category: EpisodeCategory | None = None,
        include_failures_only: bool = False,
        null_dimensions: tuple[str, ...] = (),
    ) -> list[EpisodeSearchResult]:
        """Recall episodes similar to a query.

        Embeds the query and performs vector similarity search with
        namespace filtering.

        Args:
            query: Natural language query to search for.
            namespace: Scoping dimensions for filtering.
            top_k: Maximum results.
            score_threshold: Minimum similarity score (0-1).
            category: Optional category filter (applied post-search).
            include_failures_only: If True, only return failure episodes.
            null_dimensions: Unset namespace dimensions that must match only episodes leaving them
                unset, instead of every value (see ``MemoryNamespace.build_filter``).

        Returns:
            List of episodes ranked by similarity score.
        """
        ns_filter = namespace.build_filter(null_dimensions=null_dimensions)
        if top_k < 0 or not 0.0 <= score_threshold <= 1.0:
            raise ValueError("top_k must be non-negative and score_threshold must be between zero and one")
        if top_k == 0:
            return []
        effective_top_k = top_k * 2 if category else top_k  # over-fetch for post-filter
        embedding = await self._embed_query(query)
        if embedding is None:
            logger.debug("No query embedding; using local lexical recall fallback")
            results = await self._fallback_lexical_search(
                query,
                namespace,
                top_k=effective_top_k,
                score_threshold=score_threshold,
                include_failures_only=include_failures_only,
                null_dimensions=null_dimensions,
            )
        else:
            if self._recall_strategy is not None:
                # Use pluggable recall strategy
                results = await self._recall_strategy.search(
                    query=query,
                    query_embedding=embedding,
                    backend=self._backend,
                    namespace_filter=ns_filter,
                    top_k=effective_top_k,
                    score_threshold=score_threshold,
                    include_failures_only=include_failures_only,
                )
            elif callable(semantic_search := getattr(self._backend, "search_semantic", None)):
                semantic = await semantic_search(
                    embedding=embedding,
                    namespace_filter=ns_filter,
                    top_k=effective_top_k,
                    score_threshold=score_threshold,
                    include_failures_only=include_failures_only,
                    embedding_identity=getattr(self._embedding, "identity", None),
                )
                lexical = await self._fallback_lexical_search(
                    query,
                    namespace,
                    top_k=effective_top_k,
                    score_threshold=score_threshold,
                    include_failures_only=include_failures_only,
                    null_dimensions=null_dimensions,
                )
                results = self._merge_recall_results(semantic, lexical)
            else:
                # Default: direct backend call (unchanged behavior)
                results = await self._backend.search_similar(
                    embedding=embedding,
                    namespace_filter=ns_filter,
                    top_k=effective_top_k,
                    score_threshold=score_threshold,
                    include_failures_only=include_failures_only,
                )

        if category is not None:
            results = [r for r in results if r.category == category]
        results = _exclude_retracted(results)

        ranked = rank_episodes(results, namespace=namespace, states=await self._resolve_dynamics_states(results))
        return [result for result in ranked if isinstance(result, EpisodeSearchResult)][:top_k]

    async def get_failure_warnings(
        self,
        namespace: MemoryNamespace,
        current_query: str | None = None,
        max_warnings: int = 5,
    ) -> str:
        """Generate injectable warning text from past failures.

        Combines semantically similar failures (if query provided)
        with recent failures, deduplicates, and formats as text
        suitable for system prompt injection.

        Args:
            namespace: Scoping dimensions.
            current_query: Current user query for semantic matching.
            max_warnings: Maximum number of warnings.

        Returns:
            Formatted warning text (empty string if no failures found).
        """
        failures: dict[str, EpisodicMemory] = {}

        # Semantic search for similar failures
        if current_query and self._embedding is not None:
            try:
                similar = await self.recall_similar(
                    query=current_query,
                    namespace=namespace,
                    top_k=max_warnings,
                    include_failures_only=True,
                )
                for ep in similar:
                    failures[ep.episode_id] = ep
            except Exception as e:
                logger.warning("Failure recall failed: %s", e)

        # Full-scope cached failures fall back to full-scope recent retrieval.
        try:
            recent_failures: list[EpisodicMemory] | None = None
            # The cache holds an episode only under the exact namespace it was recorded with, while a session-unset
            # namespace's backend filter also matches every session-scoped episode: only a session-bound read may
            # take the cached answer as complete (issue:48cced521c2d).
            if self._cache is not None and namespace.session_id is not None:
                recent_failures = await self._cache.get_failures(namespace, limit=max_warnings)
            if recent_failures is None:
                recent_failures = await self._read_matching(namespace, failures_only=True)
            if recent_failures is None:
                count = await self._backend.count(namespace.build_filter())
                recent_failures = await self._backend.get_recent(namespace.build_filter(), limit=count)
            for ep in _exclude_retracted(recent_failures):
                if ep.is_failure and ep.episode_id not in failures:
                    failures[ep.episode_id] = ep
        except Exception as e:
            logger.warning("get_failures failed: %s", e)

        if not failures:
            return ""

        candidates = list(failures.values())
        states = await self._resolve_dynamics_states(candidates)
        sorted_failures = rank_episodes(candidates, namespace=namespace, states=states)[:max_warnings]

        # Format warnings
        lines_mistakes = []
        lines_success = []

        for ep in sorted_failures:
            tool_info = f" (tool: {', '.join(ep.related_tools)})" if ep.related_tools else ""
            if ep.lesson_learned:
                lines_mistakes.append(f"- {ep.situation[:100]}{tool_info} — {ep.lesson_learned}")
            elif ep.error_message:
                lines_mistakes.append(f"- {ep.situation[:100]}{tool_info} — {ep.error_message[:100]}")
            if ep.suggested_action:
                lines_success.append(f"- {ep.suggested_action}")

        parts = []
        if lines_mistakes:
            parts.append("MISTAKES TO AVOID:")
            parts.extend(lines_mistakes)
        if lines_success:
            parts.append("SUGGESTED APPROACHES:")
            parts.extend(lines_success)

        return "\n".join(parts)

    async def get_user_preferences(
        self,
        namespace: MemoryNamespace,
        limit: int = 10,
    ) -> list[EpisodicMemory]:
        """Get user preference episodes.

        Args:
            namespace: Must include user_id for meaningful results.
            limit: Maximum preferences to return.

        Returns:
            List of USER_PREFERENCE category episodes.
        """
        episodes = await self._read_matching(namespace, categories=[EpisodeCategory.USER_PREFERENCE])
        if episodes is None:
            count = await self._backend.count(namespace.build_filter())
            episodes = await self._get_scoped_recent(namespace, limit=count)
        episodes = _exclude_retracted(episodes)
        preferences = [episode for episode in episodes if episode.category == EpisodeCategory.USER_PREFERENCE]
        states = await self._resolve_dynamics_states(preferences)
        return rank_episodes(preferences, namespace=namespace, states=states)[:limit]

    async def get_room_context(
        self,
        namespace: MemoryNamespace,
        limit: int = 10,
        categories: list[EpisodeCategory] | None = None,
    ) -> list[EpisodicMemory]:
        """Get recent episodes for a room.

        Args:
            namespace: Must include room_id for room scoping.
            limit: Maximum episodes to return.
            categories: Optional category filter (applied post-retrieval).

        Returns:
            List of recent room-scoped episodes.
        """
        # Without categories there is nothing to select in the backend: keep the cache-aware full-scope read.
        episodes = await self._read_matching(namespace, categories=categories) if categories else None
        if episodes is None:
            count = await self._backend.count(namespace.build_filter())
            episodes = await self._get_scoped_recent(namespace, limit=count)
        episodes = _exclude_retracted(episodes)

        if categories:
            cat_values = {c.value for c in categories}
            episodes = [ep for ep in episodes if ep.category.value in cat_values]

        states = await self._resolve_dynamics_states(episodes)
        return rank_episodes(episodes, namespace=namespace, states=states)[:limit]

    # ── Maintenance API ──

    async def mark_consolidated(
        self,
        episode_ids: list[str],
        page_id: str,
    ) -> int:
        """Mark episodes as consolidated into a dream-cycle brain wiki page.

        Thin passthrough over ``backend.update_metadata()`` (FEAT-390).
        Never deletes episodes — existing TTL/compaction keeps pruning.
        Backends that do not implement ``update_metadata`` are tolerated
        (watermark-only mode): this returns 0 with a WARNING logged.

        Args:
            episode_ids: Episode ids to mark as consolidated.
            page_id: Brain wiki page id the episodes were distilled into.

        Returns:
            Number of episodes actually updated.
        """
        if not hasattr(self._backend, "update_metadata"):
            logger.warning(
                "Backend %s has no update_metadata(); mark_consolidated() " "is a no-op (watermark-only mode)",
                type(self._backend).__name__,
            )
            return 0

        return await self._backend.update_metadata(episode_ids, {"consolidated_into": page_id})

    async def get_episodes(
        self,
        episode_ids: Sequence[str],
        namespace_filter: dict[str, Any],
    ) -> list[EpisodicMemory]:
        """Read episodes by id, keeping only those inside a scope.

        Thin passthrough over ``backend.get_by_ids()``. An unknown id and an id outside the scope are
        both simply absent. A backend without an id lookup returns no episode, with a WARNING.

        Args:
            episode_ids: Episode ids to read.
            namespace_filter: Scope dimensions every returned episode must match.

        Returns:
            The matching episodes.
        """
        reader = getattr(self._backend, "get_by_ids", None)
        if not callable(reader):
            logger.warning(
                "Backend %s cannot read episodes by id; get_episodes() returns none",
                type(self._backend).__name__,
            )
            return []
        return await reader(list(episode_ids), namespace_filter)

    async def mark_forgotten(self, episode_ids: list[str]) -> int:
        """Exclude episodes from every future dream cycle without deleting them.

        Used when a user forgets a fact that cites these episodes: they never become brain knowledge.

        Args:
            episode_ids: Episode ids to exclude.

        Returns:
            Number of episodes actually updated.
        """
        if not episode_ids:
            return 0
        return await self._backend.update_metadata(episode_ids, {"forgotten": True})

    async def get_forgotten_derivations(
        self,
        namespace_filter: dict[str, Any],
        limit: int = 500,
    ) -> list[EpisodicMemory]:
        """Return forgotten episodes whose derived brain page is not removed yet.

        Thin passthrough over ``backend.get_forgotten_derivations()``. A backend without it returns no
        episode, with one WARNING per store.

        Args:
            namespace_filter: Scope dimensions every returned episode must match.
            limit: Maximum number of episodes to return.

        Returns:
            The matching episodes.
        """
        reader = getattr(self._backend, "get_forgotten_derivations", None)
        if not callable(reader):
            if not getattr(self, "_warned_no_forgotten_query", False):
                self._warned_no_forgotten_query = True
                logger.warning(
                    "Backend %s cannot list forgotten episodes; their derived brain pages are not removed",
                    type(self._backend).__name__,
                )
            return []
        return await reader(namespace_filter, limit)

    async def mark_derivation_removed(self, episode_ids: list[str]) -> int:
        """Record that the brain page derived from these forgotten episodes is gone.

        Args:
            episode_ids: Forgotten episodes whose page was deleted or found absent.

        Returns:
            Number of episodes actually updated.
        """
        if not episode_ids:
            return 0
        return await self._backend.update_metadata(episode_ids, {"forgotten_page_removed": True})

    async def cleanup_expired(self) -> int:
        """Delete expired episodes from the backend.

        Returns:
            Number of episodes deleted.
        """
        count = await self._backend.delete_expired()
        if count > 0:
            logger.info("Cleaned up %d expired episodes", count)
        return count

    async def compact_namespace(
        self,
        namespace: MemoryNamespace,
        keep_top_n: int = 100,
        keep_all_failures: bool = True,
    ) -> int:
        """Compact a namespace by keeping only the most important episodes.

        Retains the top-N episodes by importance score, plus all failure
        episodes if keep_all_failures is True. Deletes the rest.

        Args:
            namespace: The namespace to compact.
            keep_top_n: Number of top episodes to retain.
            keep_all_failures: If True, retain all failure episodes.

        Returns:
            Number of episodes deleted.
        """
        ns_filter = namespace.build_filter()

        # Get all episodes in namespace
        total = await self._backend.count(ns_filter)
        if total <= keep_top_n:
            return 0

        # Get all episodes sorted by importance
        all_episodes = await self._backend.get_recent(
            namespace_filter=ns_filter,
            limit=total,
        )

        # Sort by importance DESC
        all_episodes.sort(key=lambda ep: ep.importance, reverse=True)

        # Determine which to keep
        keep_ids = set()
        for ep in all_episodes[:keep_top_n]:
            keep_ids.add(ep.episode_id)

        if keep_all_failures:
            for ep in all_episodes:
                if ep.is_failure:
                    keep_ids.add(ep.episode_id)

        # Delete the rest (not directly supported by backend protocol,
        # so we rebuild by deleting individually if the backend supports it,
        # or log a warning)
        deleted = 0
        for ep in all_episodes:
            if ep.episode_id not in keep_ids:
                # Mark as expired for next cleanup
                ep.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                deleted += 1

        # Trigger cleanup to remove the newly-expired episodes
        if deleted > 0:
            actual = await self._backend.delete_expired()
            logger.info(
                "Compacted namespace %s: marked %d for deletion, cleaned %d",
                namespace.scope_label,
                deleted,
                actual,
            )

        # Invalidate cache for this namespace
        if self._cache is not None:
            await self._cache.invalidate(namespace)

        return deleted

    async def export_episodes(
        self,
        namespace: MemoryNamespace,
        limit: int = 1000,
    ) -> str:
        """Export episodes as JSONL string.

        Args:
            namespace: The namespace to export.
            limit: Maximum episodes to export.

        Returns:
            JSONL-formatted string of episodes.
        """
        ns_filter = namespace.build_filter()
        episodes = await self._backend.get_recent(
            namespace_filter=ns_filter,
            limit=limit,
        )

        lines = [json.dumps(ep.to_dict()) for ep in episodes]
        return "\n".join(lines)

    # ── Factory Methods ──

    @classmethod
    async def create_pgvector(
        cls,
        dsn: str,
        schema: str = "parrot_memory",
        table: str = "episodic_memory",
        embedding_provider: EpisodeEmbeddingProvider | None = None,
        reflection_engine: ReflectionEngine | None = None,
        redis_cache: EpisodeRedisCache | None = None,
        recall_strategy: RecallStrategy | None = None,
        importance_scorer: ImportanceScorer | None = None,
        **kwargs: Any,
    ) -> "EpisodicMemoryStore":
        """Create a store with PgVector backend.

        Args:
            dsn: PostgreSQL connection string.
            schema: PostgreSQL schema name.
            table: Table name.
            embedding_provider: Optional embedding provider.
            reflection_engine: Optional reflection engine.
            redis_cache: Optional Redis cache.
            recall_strategy: Optional recall strategy.
            importance_scorer: Optional importance scorer.
            **kwargs: Additional kwargs for EpisodicMemoryStore.

        Returns:
            Configured EpisodicMemoryStore with PgVector backend.
        """
        from .backends.pgvector import PgVectorBackend

        backend = PgVectorBackend(dsn=dsn, schema=schema, table=table)
        await backend.configure()

        return cls(
            backend=backend,
            embedding_provider=embedding_provider,
            reflection_engine=reflection_engine,
            redis_cache=redis_cache,
            recall_strategy=recall_strategy,
            importance_scorer=importance_scorer,
            **kwargs,
        )

    @classmethod
    async def create_redis_vector(
        cls,
        redis_url: str,
        index_name: str = "idx:episodes",
        embedding_dim: int = 384,
        namespace: MemoryNamespace | None = None,
        embedding_provider: EpisodeEmbeddingProvider | None = None,
        reflection_engine: ReflectionEngine | None = None,
        redis_cache: EpisodeRedisCache | None = None,
        recall_strategy: RecallStrategy | None = None,
        importance_scorer: ImportanceScorer | None = None,
        **kwargs: Any,
    ) -> "EpisodicMemoryStore":
        """Create a store with RedisVectorBackend.

        Requires Redis Stack with RediSearch module enabled.

        Args:
            redis_url: Redis connection URL (e.g., ``redis://localhost:6379``).
            index_name: RediSearch index name.
            embedding_dim: Dimension of embedding vectors.
            namespace: Optional namespace for default scoping.
            embedding_provider: Optional embedding provider.
            reflection_engine: Optional reflection engine.
            redis_cache: Optional Redis cache (separate from vector backend).
            recall_strategy: Optional recall strategy.
            importance_scorer: Optional importance scorer.
            **kwargs: Additional kwargs for EpisodicMemoryStore.

        Returns:
            Configured EpisodicMemoryStore with RedisVectorBackend.
        """
        from .backends.redis_vector import RedisVectorBackend

        backend = RedisVectorBackend(
            redis_url=redis_url,
            index_name=index_name,
            embedding_dim=embedding_dim,
        )
        await backend.configure()

        return cls(
            backend=backend,
            embedding_provider=embedding_provider,
            reflection_engine=reflection_engine,
            redis_cache=redis_cache,
            recall_strategy=recall_strategy,
            importance_scorer=importance_scorer,
            **kwargs,
        )

    @classmethod
    async def create_faiss(
        cls,
        persistence_path: str | None = None,
        dimension: int = 384,
        max_episodes: int = 10000,
        embedding_provider: EpisodeEmbeddingProvider | None = None,
        reflection_engine: ReflectionEngine | None = None,
        redis_cache: EpisodeRedisCache | None = None,
        **kwargs: Any,
    ) -> "EpisodicMemoryStore":
        """Create a store with FAISS backend.

        Args:
            persistence_path: Directory for disk persistence (None = in-memory only).
            dimension: Embedding vector dimension.
            max_episodes: Maximum episodes in the FAISS index.
            embedding_provider: Optional embedding provider.
            reflection_engine: Optional reflection engine.
            redis_cache: Optional Redis cache.
            **kwargs: Additional kwargs for EpisodicMemoryStore.

        Returns:
            Configured EpisodicMemoryStore with FAISS backend.
        """
        from .backends.faiss import FAISSBackend

        backend = FAISSBackend(
            dimension=dimension,
            persistence_path=persistence_path,
            max_episodes=max_episodes,
        )
        await backend.configure()

        return cls(
            backend=backend,
            embedding_provider=embedding_provider,
            reflection_engine=reflection_engine,
            redis_cache=redis_cache,
            **kwargs,
        )
