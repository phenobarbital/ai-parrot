"""Unified Memory Manager — coordinates all long-term memory subsystems.

Orchestrates parallel retrieval from episodic memory, skill registry, and
conversation memory, then passes results through ContextAssembler for
token-budgeted context assembly.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import uuid
from typing import Any, Optional, Protocol, runtime_checkable

from parrot.memory.abstract import ConversationMemory
from parrot.memory.agent_memory.attribution import (
    ToolAttempt,
    build_tool_signal,
    tool_error_signature,
    validate_citation,
)
from parrot.memory.agent_memory.models import (
    MemoryEvent,
    MemoryRequestScope,
    MemoryWriteReceipt,
    response_episode_id,
)
from parrot.memory.dynamics.models import MemoryExposure, MemoryRef
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.memory.episodic.visibility import recall_scopes, visible_to_scope
from parrot.memory.unified.models import MemoryCandidate
from parrot.memory.user.consolidation import UserConsolidator
from parrot.memory.user.extraction import extract_user_knowledge
from parrot.memory.user.intentions import IntentionStore
from parrot.memory.user.models import UserKnowledge, UserKnowledgeCommand, UserMemoryReceipt
from parrot.memory.user.store import MAX_QUERY_CHARS, ForgetPrincipal, UserMemoryStore
from parrot.tools.abstract import ToolResult

from .context import ContextAssembler
from .models import MemoryConfig, MemoryContext
from .routing import CrossDomainRouter

logger = logging.getLogger(__name__)
_FORGET_SWEEP_BATCH = 500
"""Queued forget entries handed over per page (the user-memory store's largest page)."""


@runtime_checkable
class SkillRegistry(Protocol):
    """Structural protocol for skill registries.

    Any object that implements ``get_relevant_skills`` satisfies this
    protocol without explicit inheritance.
    """

    async def get_relevant_skills(
        self,
        query: str,
        max_skills: int = 3,
    ) -> str:
        """Return relevant skill descriptions for *query* as formatted text."""
        ...

    async def configure(self, **kwargs: Any) -> None:
        """Optional lifecycle hook — initialise the registry."""
        ...

    async def cleanup(self) -> None:
        """Optional lifecycle hook — release resources."""
        ...


class UnifiedMemoryManager:
    """Coordinates episodic memory, skill registry, and conversation memory.

    All retrieval in ``get_context_for_query`` runs concurrently via
    ``asyncio.gather``.  Subsystems that are ``None`` are silently skipped.

    When ``cross_domain_router`` is provided, ``get_context_for_query`` also
    queries episodic memories from relevant agent namespaces identified by the
    router. Cross-domain results are labeled and appended to the episodic
    warnings text. Warnings are limited to the requesting user's failures;
    anonymous calls receive none because the cached lookup cannot require an
    unset user, so agent-level failures are excluded on this legacy path.
    Cross-domain failures never break the main retrieval flow.

    Args:
        namespace: Scoping dimensions for episodic memory queries.
        conversation_memory: Optional conversation history store.
        episodic_store: Optional episodic memory store.
        skill_registry: Optional skill registry (duck-typed via SkillRegistry
            protocol).
        config: Optional memory configuration; defaults to ``MemoryConfig()``.
        cross_domain_router: Optional router for multi-agent memory sharing.
        user_memory_store: Optional independently-owned user knowledge store.
        extraction_client: Optional client used for bounded user-knowledge extraction.
        brain_service: Optional injected tenant-bound brain service.

    Example:
        manager = UnifiedMemoryManager(
            namespace=MemoryNamespace(agent_id="my-agent"),
            episodic_store=store,
            cross_domain_router=router,
        )
        ctx = await manager.get_context_for_query("user query", "u1", "s1")
        prompt += ctx.to_prompt_string()
    """

    def __init__(
        self,
        namespace: MemoryNamespace,
        conversation_memory: Optional[ConversationMemory] = None,
        episodic_store: Optional[EpisodicMemoryStore] = None,
        skill_registry: Optional[Any] = None,
        config: Optional[MemoryConfig] = None,
        cross_domain_router: Optional[CrossDomainRouter] = None,
        user_memory_store: UserMemoryStore | None = None,
        extraction_client: Any | None = None,
        brain_service: Any | None = None,
        extraction_client_factory: Callable[[], Any] | None = None,
        user_embedding_provider: Any | None = None,
    ) -> None:
        self.namespace = namespace
        self.conversation = conversation_memory
        self.episodic = episodic_store
        self.skills = skill_registry
        self.config = config or MemoryConfig()
        self._assembler = ContextAssembler(self.config)
        self._cross_domain_router = cross_domain_router
        self.user_memory_store = user_memory_store
        self.extraction_client = extraction_client
        self.extraction_client_factory = extraction_client_factory
        self._extraction_lock = asyncio.Lock()
        self.brain_service = brain_service
        self.intentions: IntentionStore | None = (
            IntentionStore(user_memory_store, grace=timedelta(hours=self.config.intention_grace_hours))
            if self.config.enable_intentions and user_memory_store is not None
            else None
        )
        self._user_embedding_provider = user_embedding_provider
        self.consolidator: UserConsolidator | None = (
            UserConsolidator(
                user_memory_store,
                config=self.config.user_consolidation,
                embedding_provider=user_embedding_provider,
            )
            if self.config.enable_user_consolidation and user_memory_store is not None
            else None
        )
        self._memory_exposures: dict[str, MemoryExposure] = {}
        self._active_memory_exposures: set[str] = set()
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def configure(self, **kwargs: Any) -> None:
        """Initialise all non-None subsystems, then hand over the forgets still queued.

        Calls ``configure(**kwargs)`` on each subsystem that exposes it.
        Subsystems that lack a ``configure`` method are silently skipped.
        Derived-page invalidations a committed forget left queued — its
        hand-off failed, or the process stopped before it ran — are then
        processed (:meth:`process_pending_forgets`); that step never fails
        the configuration.

        Args:
            **kwargs: Forwarded verbatim to each subsystem's ``configure``.
        """
        for name, subsystem in self._subsystems():
            method = getattr(subsystem, "configure", None)
            if callable(method):
                self.logger.debug("Configuring subsystem: %s", name)
                await method(**kwargs)
        await self.process_pending_forgets()

    async def cleanup(self) -> None:
        """Release resources held by all non-None subsystems.

        Calls ``cleanup()`` on each subsystem that exposes it.
        """
        first_error: Exception | None = None
        for name, subsystem in self._subsystems():
            method = getattr(subsystem, "cleanup", None) or getattr(subsystem, "close", None)
            if callable(method):
                self.logger.debug("Cleaning up subsystem: %s", name)
                try:
                    await method()
                except Exception as exc:  # noqa: BLE001 - a failing subsystem must not leak the others
                    self.logger.warning("Cleanup of subsystem %s failed: %s", name, type(exc).__name__)
                    if first_error is None:
                        first_error = exc
        provider, self._user_embedding_provider = self._user_embedding_provider, None
        if provider is not None:
            try:
                await provider.close()
            except Exception as exc:  # noqa: BLE001 - release failures must not hide an earlier cleanup failure
                self.logger.warning("Cleanup of user embedding provider failed: %s", type(exc).__name__)
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error

    # ------------------------------------------------------------------
    # Primary API
    # ------------------------------------------------------------------

    async def get_context_for_query(
        self,
        query: str,
        user_id: str,
        session_id: str,
    ) -> MemoryContext:
        """Retrieve and assemble context from all memory subsystems.

        All three retrieval calls run concurrently via ``asyncio.gather``.
        If a subsystem is ``None`` or raises an exception its section is
        returned as an empty string. Episodic warnings include only this
        requesting user's failures across sessions; an anonymous call gets no
        warning text because the cached lookup cannot require an unset user,
        so agent-level failures are excluded on this legacy path.

        Args:
            query: Current user query — used for semantic similarity search.
            user_id: User identifier for conversation history lookup.
            session_id: Session identifier for conversation history lookup.

        Returns:
            ``MemoryContext`` assembled within the configured token budget.
        """
        episodic_task = self._get_episodic_warnings(query, user_id)
        skills_task = self._get_relevant_skills(query)
        conversation_task = self._get_conversation(user_id, session_id)
        brain_task = self._get_brain_knowledge(query)

        episodic_text, skills_text, conv_text, brain_text = await asyncio.gather(
            episodic_task,
            skills_task,
            conversation_task,
            brain_task,
        )

        return self._assembler.assemble(
            episodic_warnings=episodic_text,
            relevant_skills=skills_text,
            conversation=conv_text,
            semantic_knowledge=brain_text,
        )

    async def prepare_context(self, query: str, *, scope: MemoryRequestScope) -> MemoryContext:
        """Retrieve enabled supplementary capabilities under an immutable request scope.

        Unlike :meth:`get_context_for_query`, this agent-owned path never retrieves
        conversation history.  The host already owns hydrated history and adding it
        here would create a second, unguarded history source.

        Args:
            query: Current user query used for scoped retrieval.
            scope: Server-resolved immutable request identity.

        Returns:
            One bounded supplementary context assembled from complete candidates.
        """
        episodic_task = self._get_episodic_candidates(query, scope)
        skills_task = self._get_skill_candidates(query, scope)
        user_task = self._get_user_candidates(query, scope)
        brain_task = self._get_brain_candidates(query, scope)
        intention_task = self._get_intention_candidates(scope)
        candidate_groups = await asyncio.gather(episodic_task, skills_task, user_task, brain_task, intention_task)
        candidates = [candidate for group in candidate_groups for candidate in group]
        context = self._assembler.assemble_candidates(candidates, scope=scope)

        # BrainService phase one returns plain text.  It is useful contextual data,
        # but it does not identify a versioned brain page and therefore cannot be
        # exposed as reviewable evidence.
        brain_prefix = "brain_text:"
        return context.model_copy(
            update={"delivered_refs": tuple(ref for ref in context.delivered_refs if not ref.startswith(brain_prefix))}
        )

    def commit_memory_exposure(self, context: MemoryContext, *, scope: MemoryRequestScope) -> MemoryContext:
        """Mint and retain the complete final-delivery manifest for review admission.

        Only versioned episodic references can be reviewed by this feature. User facts,
        skills, and the phase-one text-only brain service remain contextual data without
        dynamics attribution.
        """
        if self.episodic is None or context.packed_digest is None:
            return context
        refs_by_key = {
            memory_ref.canonical_key: memory_ref
            for delivered_ref in context.delivered_refs
            if (memory_ref := self._delivered_memory_ref(delivered_ref, scope, context.memory_refs)) is not None
        }
        refs = tuple(refs_by_key.values())
        if not refs:
            return context

        exposure_id = f"exposure-{uuid.uuid4().hex}"
        exposure = MemoryExposure(
            exposure_id=exposure_id,
            scope=scope,
            attempt_id=scope.turn_id,
            refs=refs,
            packed_digest=context.packed_digest,
        )
        self._memory_exposures[exposure_id] = exposure
        return context.model_copy(
            update={
                "exposure_id": exposure_id,
                "exposure_metadata": {
                    "attempt_id": scope.turn_id,
                    "packed_digest": context.packed_digest,
                },
            }
        )

    def activate_memory_exposure(self, exposure_id: str, scope: MemoryRequestScope) -> bool:
        """Make a manifest reviewable only after its provider response completed."""
        exposure = self._memory_exposures.get(exposure_id)
        if exposure is None or exposure.scope != scope:
            return False
        self._active_memory_exposures.add(exposure_id)
        return True

    def deactivate_memory_exposure(self, exposure_id: str) -> None:
        """Reject later events for a manifest after its invocation has been admitted.

        The manifest is released, not retained: an unknown ID is rejected by ``activate_memory_exposure`` and by tool
        events, so the registry does not grow with every invocation.
        """
        self._active_memory_exposures.discard(exposure_id)
        self._memory_exposures.pop(exposure_id, None)
        if self.episodic is not None:
            self.episodic.release_citation(exposure_id)

    def discard_memory_exposure(self, exposure_id: str) -> None:
        """Invalidate a provider-failed or cancelled manifest without revealing its refs."""
        self._active_memory_exposures.discard(exposure_id)
        self._memory_exposures.pop(exposure_id, None)
        if self.episodic is not None:
            self.episodic.release_citation(exposure_id)

    async def record_event(self, event: MemoryEvent) -> MemoryWriteReceipt:
        """Route an observed event to its owning stores without replaying tool attempts.

        A response without verified outcome evidence becomes one PARTIAL episodic
        record.  An executed tool attempt becomes one TOOL_EXECUTION episode (FEAT-889
        R8) and, when it failed while citing delivered memory, a review of that memory.
        User extraction is independent of episodic recording and preserves any durable
        write failures in the returned receipt.

        Args:
            event: Validated, scoped observation from one request lifecycle.

        Returns:
            A receipt describing only durable effects and recorded failures.
        """
        if event.kind == "tool":
            return await self._record_tool_event(event)

        episode_ids: list[str] = []
        knowledge_ids: list[str] = []
        statuses: list[str] = []
        failures: list[str] = []

        if event.kind == "response" and self.config.enable_episodic and self.episodic is not None:
            try:
                episode = await self._record_response_event(event)
                episode_ids.append(episode.episode_id)
                statuses.append("applied")
            except Exception as exc:  # noqa: BLE001
                self.logger.warning("response episode recording failed: %s", type(exc).__name__)
                statuses.append("storage_unavailable")
                failures.append(f"episodic:{type(exc).__name__}")

        if event.kind in {"response", "user_knowledge"}:
            user_statuses, user_ids, user_failures = await self._record_user_knowledge(event)
            statuses.extend(user_statuses)
            knowledge_ids.extend(user_ids)
            failures.extend(user_failures)

        return MemoryWriteReceipt(
            event_id=event.event_id,
            scope=event.scope,
            status=self._receipt_status(statuses),
            episode_ids=tuple(episode_ids),
            knowledge_ids=tuple(knowledge_ids),
            failures=tuple(failures),
        )

    async def _record_tool_event(self, event: MemoryEvent) -> MemoryWriteReceipt:
        """Record the attempt as a tool episode, then apply a cited runtime failure to delivered memory."""
        episode_ids, statuses, failures = await self._record_tool_episode(event)
        review = await self._review_tool_failure(event)
        if review.status != "ignored":
            statuses.append(review.status)
        return MemoryWriteReceipt(
            event_id=event.event_id,
            scope=event.scope,
            status=self._receipt_status(statuses),
            episode_ids=tuple(episode_ids),
            review_ids=review.review_ids,
            failures=(*failures, *review.failures),
        )

    async def _record_tool_episode(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]:
        """Persist one executed tool attempt as a TOOL_EXECUTION episode (FEAT-889 R8).

        The episode is stored under the request's namespace with a stable id, so a retried turn is
        written once. A raised attempt is recorded as an explicit failure; a cancelled one has no
        outcome and is skipped. The situation is the tool's name, never the user's question, and the
        tool's arguments are not part of the observed attempt. Neither the tool's result nor its error
        message is stored: only the exception class and classified error type are retained, so text a
        tool echoes from its input never reaches readers that serve other users (issue:80222ad2ca22). A
        digest of the attempt's failure signature is kept so a cited episode whose failure recurs still
        earns an AGAIN review (issue:c7ba5f8de8ab).

        Args:
            event: A ``tool`` event carrying the observed ``ToolAttempt``.

        Returns:
            The recorded episode ids, the component statuses and the recorded failures.
        """
        attempt = event.payload.get("attempt")
        if (
            not self.config.enable_episodic
            or self.episodic is None
            or not isinstance(attempt, ToolAttempt)
            or attempt.terminal == "cancelled"
        ):
            return [], [], []
        error_class: str | None = None
        if attempt.terminal == "raised":
            error_class = attempt.exception_class or "Exception"
            error = error_class
            if attempt.exception_message:
                error = f"{error}: {attempt.exception_message}"
            tool_result: Any = ToolResult(success=False, status="error", result=None, error=error)
        else:
            tool_result = attempt.returned
        try:
            episode = await self.episodic.record_tool_episode(
                namespace=self._namespace_for_scope(event.scope),
                tool_name=attempt.tool_name,
                tool_args={},
                tool_result=tool_result,
                episode_id=self._tool_episode_id(event),
                redact_text=True,
                error_class=error_class,
                error_signature=tool_error_signature(attempt),
            )
        except Exception as exc:  # noqa: BLE001 - memory recording never changes the tool result
            self.logger.warning("tool episode recording failed: %s", type(exc).__name__)
            return [], ["storage_unavailable"], [f"episodic:{type(exc).__name__}"]
        return [episode.episode_id], ["applied"], []

    async def _review_tool_failure(self, event: MemoryEvent) -> MemoryWriteReceipt:
        """Apply only cited runtime failures against the active delivered manifest."""
        ignored = MemoryWriteReceipt(event_id=event.event_id, scope=event.scope, status="ignored")
        if self.episodic is None or not event.evidence_refs:
            return ignored
        exposure_id = event.payload.get("exposure_id")
        attempt = event.payload.get("attempt")
        if not isinstance(exposure_id, str) or not isinstance(attempt, ToolAttempt):
            return ignored
        if exposure_id not in self._active_memory_exposures:
            return ignored
        exposure = self._memory_exposures.get(exposure_id)
        citation = await self.episodic.get_citation(exposure_id)
        if exposure is None or citation is None:
            return ignored
        try:
            validate_citation(citation, exposure, scope=event.scope)
            signal = build_tool_signal(attempt, scope=event.scope, evidence_ref=event.evidence_refs[0])
        except ValueError:
            return ignored
        if signal is None or signal.outcome != "failure":
            return ignored

        try:
            receipts = await self.episodic.review(
                [ref.memory_id for ref in citation.refs],
                signal,
                namespace=self._namespace_for_scope(event.scope),
                exposure_id=exposure_id,
            )
        except ValueError:
            return ignored
        statuses = {receipt.status for receipt in receipts}
        if "applied" in statuses:
            status = "applied"
        elif statuses == {"duplicate"}:
            status = "duplicate"
        elif "storage_unavailable" in statuses:
            status = "storage_unavailable"
        elif statuses & {"conflict", "stale_revision"}:
            status = "conflict"
        else:
            status = "ignored"
        return MemoryWriteReceipt(
            event_id=event.event_id,
            scope=event.scope,
            status=status,
            review_ids=tuple(receipt.dedupe_key for receipt in receipts if receipt.status in {"applied", "duplicate"}),
            failures=tuple(
                receipt.reason or "review storage is unavailable"
                for receipt in receipts
                if receipt.status == "storage_unavailable"
            ),
        )

    async def forget_user_knowledge(
        self,
        command: UserKnowledgeCommand,
        *,
        scope: MemoryRequestScope,
    ) -> UserMemoryReceipt:
        """Forget one user fact and hand the brain knowledge derived from it to the brain (FEAT-889 R7).

        The forget commits first, queuing its source episodes — the fact's ``episode:`` evidence and the
        response episode of each ``event:`` evidence — under the requesting principal. Every entry that
        principal has queued, this forget's and any an earlier hand-off left behind, is then handed over
        (:meth:`_forget_source_episodes`): the principal's own episodes are marked ``forgotten``, so they
        are never consolidated again, and the agent's own brain deletes the pages they were consolidated
        into on its next drain (:meth:`BrainService.drain_forgotten`), under its scheduler lease. A failure
        there leaves the entries queued for the principal's next forget or the next
        :meth:`configure`, and never undoes or fails the committed forget. Entries are keyed by the
        principal that queued them, so another user's forget never reaches them.

        Args:
            command: Revision-checked forget command.
            scope: Trusted principal of the request.

        Returns:
            The durable user-memory receipt.

        Raises:
            ValueError: If user memory is not enabled or the command is not a forget.
        """
        if self.user_memory_store is None:
            raise ValueError("user memory is not explicitly enabled")
        receipt = await self.user_memory_store.forget(command, scope=scope)
        if scope.user_id is not None:
            await self._forget_source_episodes(ForgetPrincipal(scope.tenant_id, scope.agent_id, scope.user_id))
        return receipt

    async def process_pending_forgets(self) -> int:
        """Hand over every principal's queued derived-page invalidations (FEAT-889 R7). Never raises.

        Recovers the hand-offs a committed forget could not finish — a transient failure, or a stop
        before it ran — without waiting for the same user to forget again. Each principal is handled
        on its own, so one whose episodes keep failing never holds up another.

        Returns:
            Number of episodes marked ``forgotten``.
        """
        if self.episodic is None or self.user_memory_store is None:
            return 0
        try:
            principals = await self.user_memory_store.derivative_forget_principals()
        except Exception as exc:  # noqa: BLE001 - the queue keeps the work for the next sweep
            self.logger.warning("queued forgets could not be listed: %s", type(exc).__name__)
            return 0
        marked = 0
        for principal in principals:
            marked += await self._forget_source_episodes(principal)
        return marked

    async def _forget_source_episodes(self, principal: ForgetPrincipal) -> int:
        """Mark the episodes this principal's committed forgets queued as ``forgotten``. Never raises.

        An entry is honoured only when its episode is the principal's own (same tenant, agent and user):
        the episode is marked, then the entry cleared. An entry whose episode exists but is another
        user's (cited as evidence) can never be honoured, since no other principal ever reads it, and is
        dropped. An entry whose episode is not found stays queued: the episode may still be written (a
        response episode recorded after the forget), and is handed over by a later sweep. Entries are
        read a page at a time in id order, so entries still waiting never hold up the rest. A failure
        leaves the current page queued.

        Args:
            principal: Principal whose queue is handed over.

        Returns:
            Number of episodes marked ``forgotten``.
        """
        if self.episodic is None or self.user_memory_store is None:
            return 0
        marked = 0
        dropped = 0
        waiting = 0
        after: str | None = None
        try:
            while True:
                queued = await self.user_memory_store.derivative_forgets(
                    principal, after=after, limit=_FORGET_SWEEP_BATCH
                )
                if not queued:
                    break
                # Look for the episode in any scope first: one written between the two reads is then the
                # principal's own (marked) or not found (waiting), never mistaken for another user's.
                present_ids = {episode.episode_id for episode in await self.episodic.get_episodes(queued, {})}
                owned = await self.episodic.get_episodes(
                    queued,
                    {"tenant_id": principal.tenant_id, "agent_id": principal.agent_id, "user_id": principal.user_id},
                )
                owned_ids = [episode.episode_id for episode in owned]
                foreign_ids = sorted(present_ids.difference(owned_ids))
                await self.episodic.mark_forgotten(owned_ids)
                await self.user_memory_store.complete_derivative_forgets(principal, [*owned_ids, *foreign_ids])
                marked += len(owned_ids)
                dropped += len(foreign_ids)
                waiting += len(set(queued).difference(owned_ids, foreign_ids))
                if len(queued) < _FORGET_SWEEP_BATCH:
                    break
                after = queued[-1]
        except Exception as exc:  # noqa: BLE001 - the forget is committed; the queue keeps the work
            self.logger.warning(
                "forgotten source episodes were not marked for tenant %s: %s", principal.tenant_id, type(exc).__name__
            )
        if marked or dropped or waiting:
            self.logger.info(
                "forget marked %d source episode(s), dropped %d of other users and left %d not found yet "
                "for tenant %s",
                marked,
                dropped,
                waiting,
                principal.tenant_id,
            )
        return marked

    @staticmethod
    def _delivered_memory_ref(
        delivered_ref: str, scope: MemoryRequestScope, memory_refs: tuple[MemoryRef, ...]
    ) -> MemoryRef | None:
        """Look up the original visible episode ref for a final delivered token."""
        try:
            source, identity_and_version = delivered_ref.split(":", 1)
            memory_id, content_version = identity_and_version.rsplit(":", 1)
        except ValueError:
            return None
        if source != "episodic" or not memory_id or not content_version:
            return None
        matches = [
            ref
            for ref in memory_refs
            if ref.kind == "episode" and ref.memory_id == memory_id and ref.content_version == content_version
        ]
        if len(matches) != 1 or not visible_to_scope(matches[0].namespace, scope):
            return None
        return matches[0]

    async def record_interaction(
        self,
        query: str,
        response: Any,
        tool_calls: list[Any],
        user_id: str,
        session_id: str,
    ) -> None:
        """Record a completed interaction to episodic and conversation memory.

        This method is exception-safe: any error is logged at WARNING level
        and execution continues.  It is designed to be called fire-and-forget
        after returning a response to the user.

        Args:
            query: The user's original query.
            response: The agent's response object (content extracted as str).
            tool_calls: List of tool call objects from the interaction.
            user_id: User identifier.
            session_id: Session identifier.
        """
        try:
            if self.episodic is not None:
                await self._record_episodic(query, response, tool_calls, user_id, session_id)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("record_interaction: episodic recording failed — %s", exc)

    # ------------------------------------------------------------------
    # Private retrieval helpers
    # ------------------------------------------------------------------

    async def _get_episodic_warnings(self, query: str, user_id: str | None = None) -> str:
        """Retrieve the requesting user's failure warnings from episodic store.

        When a ``cross_domain_router`` is configured, also retrieves warnings
        for that user from relevant agent namespaces and appends them with a
        ``[cross-domain: <agent_id>]`` label.

        Cross-domain retrieval failures are caught and logged at WARNING level
        without breaking the main retrieval path. Anonymous calls receive no
        warnings because the cached lookup cannot require an unset user, so
        agent-level failures are excluded on this legacy path.

        Returns empty string when episodic store is ``None`` or on error.
        """
        if self.episodic is None:
            return ""
        namespace = self._legacy_warnings_namespace(user_id)
        if namespace is None:
            return ""

        # Primary episodic warnings for the requesting user.
        try:
            local_warnings = await self.episodic.get_failure_warnings(
                namespace=namespace,
                current_query=query,
                max_warnings=self.config.episodic_max_warnings,
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Episodic retrieval failed: %s", exc)
            return ""

        # Cross-domain routing (optional, never blocks main flow)
        if self._cross_domain_router is None:
            return local_warnings

        cross_domain_parts: list[str] = []
        try:
            embedding_provider = getattr(self.episodic, "_embedding", None)
            if embedding_provider is None:
                return local_warnings

            query_embedding = await embedding_provider.embed(query)
            relevant_agents = await self._cross_domain_router.find_relevant_agents(
                query_embedding=query_embedding,
                current_agent_id=self.namespace.agent_id,
                embedding_provider=embedding_provider,
                tenant_id=self.namespace.tenant_id,
            )

            if relevant_agents:
                cross_ns_tasks = [
                    self.episodic.get_failure_warnings(
                        namespace=MemoryNamespace(
                            tenant_id=self.namespace.tenant_id,
                            agent_id=agent_id,
                            user_id=namespace.user_id,
                        ),
                        current_query=query,
                        max_warnings=2,  # Limit cross-domain results
                    )
                    for agent_id in relevant_agents
                ]

                cross_results = await asyncio.gather(*cross_ns_tasks, return_exceptions=True)

                for agent_id, result in zip(relevant_agents, cross_results, strict=True):
                    if isinstance(result, Exception):
                        self.logger.warning(
                            "Cross-domain retrieval from %s failed: %s",
                            agent_id,
                            result,
                        )
                        continue
                    if result and isinstance(result, str):
                        cross_domain_parts.append(f"[cross-domain: {agent_id}]\n{result}")

        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Cross-domain routing failed: %s", exc)

        if cross_domain_parts:
            parts = [p for p in [local_warnings] + cross_domain_parts if p]
            return "\n\n".join(parts)

        return local_warnings

    async def _get_relevant_skills(self, query: str) -> str:
        """Retrieve relevant skills from the skill registry.

        Returns empty string when skill registry is ``None`` or on error.
        """
        if self.skills is None:
            return ""
        try:
            return await self.skills.get_relevant_skills(
                query=query,
                max_skills=self.config.skill_max_context,
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Skill retrieval failed: %s", exc)
            return ""

    async def _get_conversation(self, user_id: str, session_id: str) -> str:
        """Retrieve and format recent conversation history.

        Returns empty string when conversation memory is ``None`` or on error.
        """
        if self.conversation is None:
            return ""
        try:
            history = await self.conversation.get_history(
                user_id=user_id,
                session_id=session_id,
            )
            if history is None or not history.turns:
                return ""
            lines: list[str] = []
            for turn in history.turns:
                lines.append(f"User: {turn.user_message}")
                lines.append(f"Assistant: {turn.assistant_response}")
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Conversation retrieval failed: %s", exc)
            return ""

    async def _get_brain_knowledge(self, query: str) -> str:
        """Retrieve plain-text brain knowledge for the legacy text API.

        Args:
            query: Current user query.

        Returns:
            Packed brain-knowledge text, or ``""`` when unavailable.
        """
        if self.brain_service is None:
            return ""
        try:
            result = await self.brain_service.search(
                query,
                self.namespace.tenant_id,
                self.config.max_context_tokens,
            )
            return result if isinstance(result, str) else ""
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Brain retrieval failed: %s", exc)
            return ""

    async def _get_episodic_candidates(
        self,
        query: str,
        scope: MemoryRequestScope,
    ) -> list[MemoryCandidate]:
        """Share query inference across warnings and interaction searches for this invocation."""
        if isinstance(self.episodic, EpisodicMemoryStore):
            async with self.episodic.recall_context():
                return await self._collect_episodic_candidates(query, scope)
        return await self._collect_episodic_candidates(query, scope)

    async def _collect_episodic_candidates(
        self,
        query: str,
        scope: MemoryRequestScope,
    ) -> list[MemoryCandidate]:
        """Retrieve the experiential candidates visible to one request without mutating manager state.

        Visibility is the requester's own episodes across sessions plus the agent-level ones (see
        :meth:`_recall_scopes`). Each scope is filtered by the backend before its own top-k, and every
        returned episode is checked again here, so a backend that ignores a filter cannot widen it.

        Every visible episode retains its recorded namespace in a typed reference. Only references
        whose complete candidate content is ultimately delivered can enter the review manifest.
        """
        if not self.config.enable_episodic or self.episodic is None:
            return []
        warning_top_k = self.config.episodic_max_warnings
        warning_groups = await asyncio.gather(
            *(
                self.episodic.recall_similar(
                    query=query,
                    namespace=namespace,
                    top_k=warning_top_k,
                    include_failures_only=True,
                    null_dimensions=null_dimensions,
                )
                for namespace, null_dimensions in self._recall_scopes(scope)
            ),
            return_exceptions=True,
        )
        visible_warnings: dict[str, Any] = {}
        for group in warning_groups:
            if isinstance(group, BaseException):
                if not isinstance(group, Exception):
                    raise group
                self.logger.warning("Episodic candidate retrieval failed: %s", type(group).__name__)
                continue
            for episode in group:
                if self._visible_to_scope(episode, scope):
                    visible_warnings.setdefault(episode.episode_id, episode)

        def _score(episode: Any) -> float:
            return episode.ranking_score if episode.ranking_score is not None else episode.score

        warning_episodes = sorted(
            visible_warnings.values(), key=lambda episode: (-_score(episode), episode.episode_id)
        )[:warning_top_k]

        candidates: list[MemoryCandidate] = []
        for episode in warning_episodes:
            text = episode.searchable_text()
            if not text:
                continue
            score = _score(episode)
            candidates.append(
                MemoryCandidate(
                    scope=scope,
                    memory_id=episode.episode_id,
                    content_version="v1",
                    source="episodic",
                    memory_ref=MemoryRef(
                        namespace=MemoryNamespace(
                            **{field: getattr(episode, field) for field in MemoryNamespace.model_fields}
                        ),
                        kind="episode",
                        memory_id=episode.episode_id,
                        content_version="v1",
                    ),
                    text=text,
                    relevance=min(max(score, 0.0), 1.0),
                    similarity=min(max(episode.score, 0.0), 1.0),
                    ranking_score=score,
                    candidate_type="episodic",
                    importance=episode.importance,
                )
            )

        recall_top_k = self.config.episodic_max_recall
        if recall_top_k == 0:
            return candidates

        recall_groups = await asyncio.gather(
            *(
                self.episodic.recall_interactions(
                    query=query,
                    namespace=namespace,
                    top_k=recall_top_k,
                    exclude_session_id=scope.session_id,
                    null_dimensions=null_dimensions,
                )
                for namespace, null_dimensions in self._recall_scopes(scope)
            ),
            return_exceptions=True,
        )
        warning_ids = {episode.episode_id for episode in warning_episodes}
        visible_recall: dict[str, Any] = {}
        for group in recall_groups:
            if isinstance(group, BaseException):
                if not isinstance(group, Exception):
                    raise group
                self.logger.warning("Episodic interaction recall failed: %s", type(group).__name__)
                continue
            for episode in group:
                if (
                    episode.is_failure
                    or (scope.session_id is not None and episode.session_id == scope.session_id)
                    or episode.episode_id in warning_ids
                    or not self._visible_to_scope(episode, scope)
                ):
                    continue
                visible_recall.setdefault(episode.episode_id, episode)

        recall_episodes = sorted(visible_recall.values(), key=lambda episode: (-_score(episode), episode.episode_id))[
            :recall_top_k
        ]
        for episode in recall_episodes:
            text = episode.searchable_text()
            if not text:
                continue
            score = _score(episode)
            candidates.append(
                MemoryCandidate(
                    scope=scope,
                    memory_id=episode.episode_id,
                    content_version="v1",
                    source="episodic",
                    memory_ref=MemoryRef(
                        namespace=MemoryNamespace(
                            **{field: getattr(episode, field) for field in MemoryNamespace.model_fields}
                        ),
                        kind="episode",
                        memory_id=episode.episode_id,
                        content_version="v1",
                    ),
                    text=text,
                    relevance=min(max(score, 0.0), 1.0),
                    similarity=min(max(episode.score, 0.0), 1.0),
                    ranking_score=score,
                    candidate_type="episodic",
                    importance=episode.importance,
                    lane="recall",
                )
            )
        return candidates

    async def _get_skill_candidates(self, query: str, scope: MemoryRequestScope) -> list[MemoryCandidate]:
        """Return the formatted skill result as one non-experiential candidate."""
        if not self.config.enable_skills:
            return []
        text = await self._get_relevant_skills(query)
        if not text:
            return []
        return [
            MemoryCandidate(
                scope=scope,
                memory_id=self._text_id("skill", query),
                content_version="text-v1",
                source="skill",
                text=text,
                relevance=1.0,
                candidate_type="skill",
            )
        ]

    async def _get_user_candidates(self, query: str, scope: MemoryRequestScope) -> list[MemoryCandidate]:
        """Retrieve active user knowledge independently of episodic capability."""
        if not self.config.enable_user_memory or self.user_memory_store is None or scope.user_id is None:
            return []
        try:
            knowledge = await self.user_memory_store.profile(
                scope=scope,
                query=query[:MAX_QUERY_CHARS],
                limit=self.config.user_max_records,
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("User knowledge retrieval failed: %s", type(exc).__name__)
            return []
        return [
            self._user_candidate(item, scope, relevance=1.0 - index / len(knowledge))
            for index, item in enumerate(knowledge)
        ]

    async def _get_intention_candidates(self, scope: MemoryRequestScope) -> list[MemoryCandidate]:
        """Sweep expired intentions, then return due and upcoming ones as candidates."""
        if self.intentions is None or scope.user_id is None:
            return []
        try:
            now = datetime.now(timezone.utc)
            await self.intentions.sweep_expired(scope=scope, now=now)
            intentions = await self.intentions.open(
                scope=scope,
                now=now,
                horizon=timedelta(hours=self.config.intention_horizon_hours),
            )
        except Exception as exc:  # noqa: BLE001 - retrieval failures must not break a request
            self.logger.warning("Intention candidate retrieval failed: %s", type(exc).__name__)
            return []
        return [
            MemoryCandidate(
                scope=scope,
                memory_id=intention.intention_id,
                content_version=str(intention.revision),
                source="user_intention",
                text=(
                    f"[{'due' if intention.due_at <= now else 'upcoming'}] {intention.statement} "
                    f"(due {intention.due_at.isoformat()}, id={intention.intention_id}, rev={intention.revision})"
                ),
                relevance=1.0 - index / len(intentions),
                candidate_type="user",
            )
            for index, intention in enumerate(intentions)
        ]

    async def _get_brain_candidates(self, query: str, scope: MemoryRequestScope) -> list[MemoryCandidate]:
        """Retrieve tenant-bound plain-text brain context without a page reference."""
        if not self.config.enable_brain or self.brain_service is None:
            return []
        try:
            text = await self.brain_service.search(query, scope.tenant_id, self.config.max_context_tokens)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Brain candidate retrieval failed: %s", type(exc).__name__)
            return []
        if not isinstance(text, str) or not text:
            return []
        return [
            MemoryCandidate(
                scope=scope,
                memory_id=self._text_id("brain", query),
                content_version="text-only",
                source="brain_text",
                text=text,
                relevance=1.0,
                candidate_type="brain",
            )
        ]

    async def _record_response_event(self, event: MemoryEvent) -> Any:
        """Persist one unverified response as a PARTIAL query-resolution episode."""
        query = self._event_text(event.payload, "query", "user_message", "prompt")
        response = self._event_text(event.payload, "response", "response_text", "assistant_message")
        return await self.episodic.record_episode(  # type: ignore[union-attr]
            episode_id=self._response_episode_id(event.event_id),
            namespace=self._namespace_for_scope(event.scope),
            situation=query[:500],
            action_taken=f"Responded: {response}",
            outcome=EpisodeOutcome.PARTIAL,
            category=EpisodeCategory.QUERY_RESOLUTION,
        )

    async def _record_user_knowledge(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]:
        """Extract and persist scoped user knowledge, retaining each durable result."""
        if (
            not self.config.enable_user_memory
            or self.user_memory_store is None
            or (self.extraction_client is None and self.extraction_client_factory is None)
        ):
            return [], [], []
        try:
            if self.extraction_client_factory is not None:
                client = self.extraction_client_factory()
                async with AsyncExitStack() as resources:
                    close = getattr(client, "close", None)
                    if callable(close):
                        resources.push_async_callback(close)
                    if hasattr(client, "__aenter__"):
                        # Register before entry: AbstractClient can open its HTTP session before SDK setup fails.
                        # Its context exit closes that session; close() additionally drains SDK client pools.
                        resources.push_async_exit(client)
                        client = await client.__aenter__()
                    candidates = await extract_user_knowledge(event, client=client)
            else:
                # Standalone callers may lend a client; serialize its contexts and never overwrite it per turn.
                async with self._extraction_lock:
                    client = self.extraction_client
                    if hasattr(client, "__aenter__"):
                        async with client as entered:
                            candidates = await extract_user_knowledge(event, client=entered)
                    else:
                        candidates = await extract_user_knowledge(event, client=client)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("User knowledge extraction failed: %s", type(exc).__name__)
            return ["storage_unavailable"], [], [f"user_extraction:{type(exc).__name__}"]

        statuses: list[str] = []
        knowledge_ids: list[str] = []
        failures: list[str] = []
        for index, candidate in enumerate(candidates):
            command = UserKnowledgeCommand(
                event_id=self._candidate_event_id(event.event_id, index),
                candidate=candidate,
                evidence_refs=event.evidence_refs,
            )
            try:
                receipt: UserMemoryReceipt = await self.user_memory_store.upsert(command, scope=event.scope)
            except Exception as exc:  # noqa: BLE001
                self.logger.warning("User knowledge persistence failed: %s", type(exc).__name__)
                statuses.append("storage_unavailable")
                failures.append(f"user_memory:{type(exc).__name__}")
                continue
            statuses.append(receipt.status)
            if receipt.knowledge_id is not None:
                knowledge_ids.append(receipt.knowledge_id)
        if "applied" in statuses:
            await self._run_user_consolidation(event.scope)
        return statuses, knowledge_ids, failures

    async def _run_user_consolidation(self, scope: MemoryRequestScope) -> None:
        """Run the consolidator after extraction applied at least one record; never raise."""
        if self.consolidator is None or scope.user_id is None:
            return
        try:
            await self.consolidator.run(scope=scope, now=datetime.now(timezone.utc))
        except Exception as exc:  # noqa: BLE001 - consolidation must never fail the write path
            self.logger.warning("User consolidation failed: %s", type(exc).__name__)

    @staticmethod
    def _namespace_for_scope(scope: MemoryRequestScope) -> MemoryNamespace:
        """Build a per-request episodic namespace without changing ``self.namespace``."""
        return MemoryNamespace(
            tenant_id=scope.tenant_id,
            agent_id=scope.agent_id,
            model_id=scope.model_id,
            user_id=scope.user_id,
            session_id=scope.session_id,
            room_id=scope.room_id,
            crew_id=scope.crew_id,
        )

    def _legacy_warnings_namespace(self, user_id: str | None) -> MemoryNamespace | None:
        """Pick the namespace whose failures ``get_context_for_query`` may render as warnings.

        The requesting user's own failures across sessions (issue:80222ad2ca22). A call without a user
        gets none, and so does a user outside a user-bound manager namespace: the cached failure lookup
        cannot require an unset user, so agent-level failures are not included on this legacy path.
        """
        if not user_id:
            return None
        if self.namespace.user_id is not None and self.namespace.user_id != user_id:
            return None
        return self.namespace.model_copy(update={"user_id": user_id, "session_id": None})

    @staticmethod
    def _recall_scopes(scope: MemoryRequestScope) -> list[tuple[MemoryNamespace, tuple[str, ...]]]:
        """Return the namespace filters of one request's episodic recall visibility.

        The policy lives in :func:`parrot.memory.episodic.visibility.recall_scopes`, shared with the
        agent-facing tools. Writes are not affected: an episode is still recorded under the full
        request namespace.
        """
        return recall_scopes(scope)

    @staticmethod
    def _visible_to_scope(episode: Any, scope: MemoryRequestScope) -> bool:
        """Apply the recall visibility of :meth:`_recall_scopes` to one returned episode."""
        return visible_to_scope(episode, scope)

    @staticmethod
    def _recorded_under(episode: Any, namespace: MemoryNamespace) -> bool:
        """Tell whether an episode was recorded under exactly this namespace, unset dimensions included."""
        dimensions = ("tenant_id", "agent_id", "user_id", "session_id", "room_id", "crew_id", "model_id")
        return all(getattr(episode, dimension) == getattr(namespace, dimension) for dimension in dimensions)

    @staticmethod
    def _response_episode_id(event_id: str) -> str:
        """Derive a stable episode ID from the response event so a retried turn is written once (spec F3)."""
        return response_episode_id(event_id)

    @staticmethod
    def _tool_episode_id(event: MemoryEvent) -> str:
        """Derive a stable episode ID from the tool event and its full scope.

        A retried attempt is written once, and two scopes that reuse a turn id never share an episode:
        the tool event id alone hashes only the turn id, the attempt's position and the tool name.
        """
        scope = event.scope
        identity = json.dumps(
            [
                scope.tenant_id,
                scope.agent_id,
                scope.user_id,
                scope.session_id,
                scope.room_id,
                scope.crew_id,
                scope.model_id,
                scope.turn_id,
                event.event_id,
            ]
        )
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"parrot:agent-memory:tool-episode:{identity}"))

    @staticmethod
    def _event_text(payload: dict[str, Any], *keys: str) -> str:
        """Return the first textual payload value from trusted event data."""
        for key in keys:
            value = payload.get(key)
            if isinstance(value, str):
                return value
        return ""

    @staticmethod
    def _candidate_event_id(event_id: str, index: int) -> str:
        """Derive a bounded, deterministic store event identity per extracted claim."""
        material = f"{event_id}\x00{index}".encode("utf-8")
        return f"knowledge-{hashlib.sha256(material).hexdigest()}"

    @staticmethod
    def _text_id(kind: str, text: str) -> str:
        """Return a stable identifier for non-versioned contextual text."""
        return f"{kind}-{hashlib.sha256(text.encode('utf-8')).hexdigest()}"

    @staticmethod
    def _receipt_status(statuses: list[str]) -> str:
        """Summarize component receipts without claiming success after a failed write."""
        if "applied" in statuses:
            return "applied"
        if "duplicate" in statuses:
            return "duplicate"
        if "conflict" in statuses:
            return "conflict"
        if "storage_unavailable" in statuses:
            return "storage_unavailable"
        return "ignored"

    @staticmethod
    def _user_candidate(knowledge: UserKnowledge, scope: MemoryRequestScope, relevance: float) -> MemoryCandidate:
        """Translate one ranked profile record without experiential dynamics."""
        value = json.dumps(knowledge.value, ensure_ascii=False, sort_keys=True)
        return MemoryCandidate(
            scope=scope,
            memory_id=knowledge.knowledge_id,
            content_version=str(knowledge.revision),
            source="user_memory",
            text=f"{knowledge.kind}: {value}",
            relevance=relevance,
            candidate_type="user",
        )

    async def _record_episodic(
        self,
        query: str,
        response: Any,
        tool_calls: list[Any],
        user_id: str,
        session_id: str,
    ) -> None:
        """Record the interaction to episodic memory.

        Args:
            query: User's original query.
            response: Agent response (str or object with .content attribute).
            tool_calls: Tool calls made during the interaction.
            user_id: User identifier.
            session_id: Session identifier.
        """
        ns = MemoryNamespace(
            tenant_id=self.namespace.tenant_id,
            agent_id=self.namespace.agent_id,
            user_id=user_id,
            session_id=session_id,
            room_id=self.namespace.room_id,
            crew_id=self.namespace.crew_id,
        )
        response_text = response if isinstance(response, str) else getattr(response, "content", str(response))
        if not isinstance(response_text, str):
            response_text = str(response_text)
        # ``tool_calls`` is accepted for signature compatibility only: tool calls
        # are not proof of success and their own hooks record tool episodes
        # (FEAT-571 M0). A conversation turn has no verified outcome here, so it
        # is recorded as PARTIAL and no memory review is emitted.
        self.logger.debug(
            "_record_episodic: recording query episode for %s/%s (tool_calls=%d ignored)",
            user_id,
            session_id,
            len(tool_calls or []),
        )
        await self.episodic.record_episode(  # type: ignore[union-attr]
            namespace=ns,
            situation=query[:500],
            action_taken=f"Responded: {response_text}",
            outcome=EpisodeOutcome.PARTIAL,
            category=EpisodeCategory.QUERY_RESOLUTION,
        )

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------

    def _subsystems(self) -> list[tuple[str, Any]]:
        """Return (name, instance) pairs for all non-None subsystems."""
        return [
            (name, obj)
            for name, obj in [
                ("episodic", self.episodic),
                ("skills", self.skills),
                ("conversation", self.conversation),
                ("user_memory", self.user_memory_store),
            ]
            if obj is not None
        ]
