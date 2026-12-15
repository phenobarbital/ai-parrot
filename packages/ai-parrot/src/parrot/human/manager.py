"""Central engine for human-in-the-loop interactions."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Coroutine, Dict, List, Literal, Optional, Set, Tuple
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from weakref import WeakValueDictionary

from navconfig.logging import logging

from .actions.notify import NotifyAction, NotifyConfig
from .actions.ticket import TicketAction
from .channels.base import ESCALATE_OPTION_KEY, HumanChannel
from .escalation_intent import RejectIntentDetector
from .events import (
    HitlChainExhaustedEvent,
    HitlLifecycleEvent,
    HitlTierActionExecutedEvent,
    HitlTierActionFailedEvent,
    HitlTierAdvancedEvent,
    HitlTierEnteredEvent,
    HitlTierEvent,
    ResponseComment,
    TierCallback,
)
from .ingress import current_hitl_message
from .journal import HitlEventJournal, HitlTransitionConflict
from .models import (
    ConsensusMode,
    EscalationActionType,
    EscalationPolicy,
    HumanInteraction,
    HumanResponse,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    PromptState,
    Severity,
    TimeoutAction,
    COMMENT_MAX_LENGTH,
    HitlCommentRequired,
    comment_requirement,
)

# Maximum allowed TTL for multi-tier chains (24h in seconds)
_MAX_REDIS_TTL = 86400
# Seconds close() waits for detached tier callbacks and requester notices.
_CLOSE_DRAIN_TIMEOUT = 5.0
# Seconds close() then waits for the cancelled ones to unwind.
_CLOSE_CANCEL_TIMEOUT = 1.0


def _stable_key(value: Any) -> str:
    """Produce a stable hashable key for consensus vote counting.

    Compared to ``str(value)``, this is deterministic for dicts/lists
    (sorted keys) and preserves semantic identity.
    """
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


class HumanInteractionManager:
    """Orchestrates the full lifecycle of human interactions.

    Responsibilities:
    - Persist pending interactions in Redis
    - Dispatch questions to the correct channel
    - Receive and validate responses
    - Apply consensus logic
    - Handle timeouts and escalation
    - Resolve the caller's future (long-polling) or trigger rehydration (suspend/resume)
    """

    # Response types that are compatible (channel may translate)
    _COMPATIBLE_TYPES = {
        "form": {"form", "free_text"},  # Telegram sends form as free_text
        "poll": {"poll", "single_choice"},  # CLI renders polls as single_choice
        "free_text": {"free_text"},
        "approval": {"approval"},
        "single_choice": {"single_choice"},
        "multi_choice": {"multi_choice"},
    }

    def __init__(
        self,
        channels: Optional[Dict[str, HumanChannel]] = None,
        redis_url: Optional[str] = None,
        reject_detector: Optional[RejectIntentDetector] = None,
        on_event: Optional[Callable[[str, Any], Awaitable[None]]] = None,
        *,
        event_journal: HitlEventJournal | None = None,
    ) -> None:
        self.channels: Dict[str, HumanChannel] = channels or {}
        self._redis_url = redis_url
        self._redis = None
        self._redis_lock = asyncio.Lock()
        self._event_journal = event_journal
        self._pending_futures: Dict[str, asyncio.Future] = {}
        self._timeout_tasks: Dict[str, asyncio.Task] = {}
        self.logger = logging.getLogger("parrot.human.manager")
        self._actions: Dict[EscalationActionType, Any] = {
            EscalationActionType.TICKET: TicketAction(),
            EscalationActionType.NOTIFY: NotifyAction(),
        }
        self._policies: Dict[str, EscalationPolicy] = {}
        self._reject_detector: Optional[RejectIntentDetector] = reject_detector
        self._on_event: Optional[Callable[[str, Any], Awaitable[None]]] = on_event
        self._tier_callbacks: Dict[Tuple[str, int], TierCallback] = {}
        self._policy_callbacks: Dict[str, TierCallback] = {}
        self._policy_actions: Dict[str, NotifyAction] = {}
        self._callback_tasks: Set[asyncio.Task] = set()
        # Weakly held per-interaction locks serializing best-effort prompt updates.
        self._prompt_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    # ------------------------------------------------------------------
    # Public registration API
    # ------------------------------------------------------------------

    def register_policy(self, policy: EscalationPolicy, *, notify: Optional[NotifyConfig] = None) -> None:
        """Register a policy and its runtime-only callbacks and notify action.

        Re-registering a policy replaces its existing tier callbacks, policy
        callback, and policy-specific notify action.
        """
        policy_id = policy.policy_id
        self._policies[policy_id] = policy
        for key in [key for key in self._tier_callbacks if key[0] == policy_id]:
            del self._tier_callbacks[key]
        self._policy_callbacks.pop(policy_id, None)
        self._policy_actions.pop(policy_id, None)

        has_callback = False
        for tier in policy.tiers:
            if tier.on_event is not None:
                self._tier_callbacks[(policy_id, tier.level)] = tier.on_event
                has_callback = True
        if policy.on_event is not None:
            self._policy_callbacks[policy_id] = policy.on_event
            has_callback = True
        if notify is not None:
            self._policy_actions[policy_id] = NotifyAction(notify_cfg=notify)
        if has_callback:
            try:
                UUID(policy_id)
            except ValueError:
                pass
            else:
                self.logger.warning(
                    "Policy %s has callbacks but uses a UUID policy_id; callbacks " "are local to each worker.",
                    policy_id,
                )

    def set_action(self, action_type: EscalationActionType, action: Any) -> None:
        """Set (or replace) the handler for *action_type*."""
        self._actions[action_type] = action

    # ------------------------------------------------------------------
    # Event emission helpers
    # ------------------------------------------------------------------

    async def _emit(
        self,
        event_name: str,
        payload: Any,
        interaction: Optional[HumanInteraction] = None,
    ) -> None:
        """Emit to the manager-wide subscriber and schedule a tier callback.

        The manager-wide subscriber retains its existing await semantics. A
        resolved tier callback runs separately, so a failed or slow callback
        never interrupts the interaction lifecycle.
        """
        if self._on_event is not None:
            try:
                await self._on_event(event_name, payload)
            except Exception:
                self.logger.exception("HITL event subscriber raised for event %r", event_name)
        if interaction is None:
            return
        try:
            event = self._to_tier_event(event_name, payload, interaction)
            callback = (
                self._resolve_tier_callback(interaction.policy_id, event.tier_level) if event is not None else None
            )
            if callback is not None:
                self._spawn(self._run_tier_callback(callback, event))
        except Exception:
            self.logger.exception("HITL tier callback dispatch failed for event %r", event_name)

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task:
        """Run *coro* detached, keeping a reference so ``close()`` can drain it."""
        task = asyncio.create_task(coro)
        self._callback_tasks.add(task)
        task.add_done_callback(self._callback_tasks.discard)
        return task

    async def _drain_detached_tasks(self, timeout: float) -> None:
        """Wait up to *timeout* seconds for detached callbacks and notices, then cancel the rest."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        current = asyncio.current_task()
        # A draining task may spawn another one, so look again until the set is empty.
        while pending := {task for task in self._callback_tasks if task is not current and not task.done()}:
            remaining = deadline - loop.time()
            if remaining <= 0:
                self.logger.warning("HITL close: cancelling %d unfinished callback/notice task(s)", len(pending))
                for task in pending:
                    task.cancel()
                # A task may suppress cancellation or clean up slowly; never let it hang shutdown.
                _, stuck = await asyncio.wait(pending, timeout=_CLOSE_CANCEL_TIMEOUT)
                if stuck:
                    self.logger.error("HITL close: %d task(s) did not stop after cancellation", len(stuck))
                return
            await asyncio.wait(pending, timeout=remaining)

    def _resolve_tier_callback(self, policy_id: Optional[str], level: int) -> Optional[TierCallback]:
        """Return the tier callback, policy fallback, or ``None``."""
        if not policy_id:
            return None
        return self._tier_callbacks.get((policy_id, level)) or self._policy_callbacks.get(policy_id)

    def _to_tier_event(
        self,
        event_name: str,
        payload: Any,
        interaction: HumanInteraction,
    ) -> Optional[HitlTierEvent]:
        """Map a manager emission to a callback event, when supported."""
        if isinstance(payload, HitlTierEvent):
            return payload

        tier_level: int
        kind: str
        cause: Optional[str] = None
        action_metadata: Dict[str, Any] = {}
        if event_name == "hitl.tier.entered":
            kind = "entered"
            tier_level = payload.tier_level
            cause = payload.cause
        elif event_name == "hitl.tier.advanced":
            tier_level = payload.from_level
            cause = payload.cause
            kind = {
                "reject": "escalated",
                "timeout": "timeout",
            }.get(cause, "advanced")
        elif event_name == "hitl.tier.action_executed":
            kind = "action_executed"
            tier_level = payload.tier_level
            action_metadata = payload.action_metadata
        elif event_name == "hitl.tier.action_failed":
            kind = "action_failed"
            tier_level = payload.tier_level
            action_metadata = {"reason": payload.reason}
        elif event_name == "hitl.chain.exhausted":
            kind = "exhausted"
            tier_level = interaction.current_tier_level
        else:
            return None

        return HitlTierEvent(
            kind=kind,
            interaction_id=interaction.interaction_id,
            policy_id=interaction.policy_id,
            tier_level=tier_level,
            tier_name=self._tier_name(interaction, tier_level),
            cause=cause,
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            question=interaction.question,
            action_metadata=action_metadata,
        )

    @staticmethod
    def _tier_name(interaction: HumanInteraction, level: int) -> Optional[str]:
        """Return the policy tier name for *level*, if one exists."""
        policy = interaction.policy
        if policy is None:
            return None
        return next((tier.name for tier in policy.tiers if tier.level == level), None)

    async def _run_tier_callback(self, callback: TierCallback, event: HitlTierEvent) -> None:
        """Run a callback without allowing its exceptions to escape."""
        try:
            await callback(event)
        except Exception:
            self.logger.exception(
                "HITL tier callback failed (interaction=%s, kind=%s)",
                event.interaction_id,
                event.kind,
            )

    # ------------------------------------------------------------------
    # Redis helpers
    # ------------------------------------------------------------------

    async def _get_redis(self):
        """Lazy-init Redis connection (concurrency-safe)."""
        if self._redis is not None:
            return self._redis
        async with self._redis_lock:
            if self._redis is not None:
                return self._redis
            import redis.asyncio as aioredis

            url = self._redis_url
            if url is None:
                try:
                    from parrot.conf import REDIS_URL

                    url = REDIS_URL
                except ImportError:
                    url = "redis://localhost:6379/1"
            self._redis = aioredis.from_url(url, decode_responses=True)
        return self._redis

    async def get_event_journal(self) -> HitlEventJournal:
        """Return the durable journal bound to this manager's Redis database.

        Returns:
            The configured journal, creating one lazily when necessary.

        Raises:
            ValueError: If an injected journal uses a different Redis database.
        """
        redis = await self._get_redis()
        async with self._redis_lock:
            if self._event_journal is None:
                self._event_journal = HitlEventJournal(redis)
            elif not self._redis_clients_match(redis, self._event_journal.redis):
                raise ValueError("event_journal must use the manager's Redis database")
            return self._event_journal

    @staticmethod
    def _redis_clients_match(manager_redis: Any, journal_redis: Any) -> bool:
        """Return whether two Redis clients identify the same database."""
        if manager_redis is journal_redis:
            return True
        manager_pool = getattr(manager_redis, "connection_pool", None)
        journal_pool = getattr(journal_redis, "connection_pool", None)
        manager_options = getattr(manager_pool, "connection_kwargs", None)
        journal_options = getattr(journal_pool, "connection_kwargs", None)
        if not isinstance(manager_options, dict) or not isinstance(journal_options, dict):
            return False
        identity_fields = ("host", "port", "db", "path", "username")
        return tuple(manager_options.get(field) for field in identity_fields) == tuple(
            journal_options.get(field) for field in identity_fields
        )

    def _compute_ttl(self, interaction: HumanInteraction) -> int:
        """Compute a Redis TTL that covers the full multi-tier chain.

        For single-hop interactions, this is ``int(interaction.timeout) + 60``.
        For policy-bound interactions, it is at least the sum of all tier
        timeouts plus a 60-second buffer, capped at 24h.

        Args:
            interaction: The interaction to compute TTL for.

        Returns:
            TTL in seconds (integer), capped at 24h.
        """
        base_ttl = int(interaction.timeout) + 60
        if interaction.policy and interaction.policy.tiers:
            tier_total = int(sum(t.timeout for t in interaction.policy.tiers)) + 60
            ttl = max(base_ttl, tier_total)
        else:
            ttl = base_ttl
        return min(ttl, _MAX_REDIS_TTL)

    async def _persist_interaction(self, interaction: HumanInteraction) -> None:
        """Store an interaction in Redis with TTL covering the full multi-tier chain."""
        redis = await self._get_redis()
        key = f"hitl:interaction:{interaction.interaction_id}"
        ttl = self._compute_ttl(interaction)
        await redis.setex(key, ttl, interaction.model_dump_json())

    async def _load_interaction(self, interaction_id: str) -> Optional[HumanInteraction]:
        """Load an interaction from Redis by ID."""
        redis = await self._get_redis()
        raw = await redis.get(f"hitl:interaction:{interaction_id}")
        if raw is None:
            return None
        return HumanInteraction.model_validate_json(raw)

    async def _update_status(self, interaction: HumanInteraction) -> None:
        """Overwrite the persisted interaction with updated status."""
        await self._persist_interaction(interaction)

    async def _persist_responses(self, interaction_id: str, responses: List[HumanResponse]) -> None:
        """Store accumulated responses in Redis."""
        redis = await self._get_redis()
        key = f"hitl:responses:{interaction_id}"
        data = json.dumps([r.model_dump(mode="json") for r in responses])
        await redis.setex(key, 86400, data)

    async def _load_responses(self, interaction_id: str) -> List[HumanResponse]:
        """Load accumulated responses from Redis.

        Ensures multi-human consensus survives process restarts.
        """
        redis = await self._get_redis()
        raw = await redis.get(f"hitl:responses:{interaction_id}")
        if raw is None:
            return []
        try:
            items = json.loads(raw)
            return [HumanResponse.model_validate(r) for r in items]
        except Exception:
            self.logger.exception("Failed to deserialize responses for %s", interaction_id)
            return []

    async def _persist_result(
        self,
        result: InteractionResult,
        *,
        interaction: HumanInteraction,
        events: list[HitlLifecycleEvent],
    ) -> bool:
        """Claim a terminal result and its evidence before terminal effects.

        Args:
            result: Immutable terminal result to persist.
            interaction: Current server-owned interaction snapshot.
            events: Terminal lifecycle evidence committed with the result.

        Returns:
            ``True`` only when this caller owns the terminal outcome.
        """
        self._detach_current_timer(result.interaction_id)
        # Build the canonical prompt context before the terminal claim so the
        # committed snapshot is identical to the winner's channel updates.
        state = self._prompt_state_for(interaction, result)
        respondent: Optional[str] = None
        decided_at: Optional[datetime] = None
        comment: Optional[str] = None
        if state in (PromptState.APPROVED, PromptState.REJECTED, PromptState.COMPLETED):
            if interaction.consensus_mode == ConsensusMode.FIRST_RESPONSE and result.responses:
                accepted = result.responses[0]
                respondent = accepted.metadata.get("respondent_name") or accepted.respondent
                decided_at = accepted.timestamp
                comment = accepted.comment
            else:
                decided_at = events[-1].occurred_at if events else None
        prompt_context: Dict[str, Any] = {
            "state": state.value,
            "respondent": respondent,
            "decided_at": decided_at.isoformat() if decided_at is not None else None,
            "comment": comment,
        }
        result.action_metadata = {**result.action_metadata, "_prompt": prompt_context}
        journal = await self.get_event_journal()
        won = await journal.commit_terminal(interaction=interaction, result=result, events=events)
        if won:
            self._spawn(
                self._update_prompts(
                    result.interaction_id,
                    state,
                    respondent=respondent,
                    decided_at=decided_at,
                    comment=comment,
                )
            )
        return won

    @staticmethod
    def _prompt_state_for(interaction: HumanInteraction, result: InteractionResult) -> PromptState:
        """Map a terminal result to its cosmetic prompt state."""
        if result.timed_out:
            # A timed-out default still returns its COMPLETED business result,
            # but the prompt must show expiry (FEAT-993 AC5).
            return PromptState.EXPIRED
        if result.status == InteractionStatus.COMPLETED:
            if interaction.interaction_type == InteractionType.APPROVAL:
                if result.consolidated_value is True:
                    return PromptState.APPROVED
                if result.consolidated_value is False:
                    return PromptState.REJECTED
            return PromptState.COMPLETED
        if result.status == InteractionStatus.CANCELLED:
            return PromptState.CANCELLED
        return PromptState.EXPIRED

    async def _update_prompts(
        self,
        interaction_id: str,
        state: PromptState,
        *,
        tier_level: Optional[int] = None,
        respondent: Optional[str] = None,
        decided_at: Optional[datetime] = None,
        comment: Optional[str] = None,
    ) -> None:
        """Update journaled deliveries best-effort, optionally limited to one tier.

        Passes for one interaction are serialized through a weakly held lock;
        a nonterminal pass that finds a terminal result already persisted
        yields to the terminal pass instead of overwriting it.
        """
        lock = self._prompt_locks.get(interaction_id)
        if lock is None:
            lock = asyncio.Lock()
            self._prompt_locks[interaction_id] = lock
        # Hold a strong local reference through every await so the weakly held
        # entry cannot vanish mid-pass.
        async with lock:
            if not state.is_terminal:
                try:
                    if await self.get_result(interaction_id) is not None:
                        # A terminal result already exists: this stale
                        # nonterminal pass must not overwrite the terminal card.
                        return
                except Exception:
                    self.logger.exception(
                        "Failed to recheck terminal state for interaction %s",
                        interaction_id,
                    )
                    return
            try:
                records = await self._delivery_records(interaction_id)
            except Exception:
                self.logger.exception("Failed to load prompt deliveries for interaction %s", interaction_id)
                return

            for record in records:
                if tier_level is not None and record.get("tier_level") != tier_level:
                    continue
                channel_name = record.get("channel")
                channel = self.channels.get(channel_name)
                if channel is None:
                    self.logger.warning(
                        "Cannot update prompt for interaction %s: channel %r is not registered",
                        interaction_id,
                        channel_name,
                    )
                    continue
                extra: Dict[str, Any] = {"comment": comment} if comment is not None else {}
                try:
                    await channel.update_interaction(
                        interaction_id,
                        record["recipient"],
                        delivery_id=record.get("attempt"),
                        state=state,
                        respondent=respondent,
                        decided_at=decided_at,
                        **extra,
                    )
                except Exception:
                    self.logger.exception(
                        "Failed to update prompt for interaction %s via channel %r",
                        interaction_id,
                        channel_name,
                    )

    @staticmethod
    def _normalize_comment(raw: Any) -> tuple[Optional[str], bool]:
        """Return ``(comment, truncated)`` for a raw channel comment (FEAT-996).

        Non-str, empty or whitespace-only input gives ``(None, False)``; otherwise the stripped text,
        cut to ``COMMENT_MAX_LENGTH`` with ``truncated=True`` when cut.
        """
        if not isinstance(raw, str):
            return None, False
        text = raw.strip()
        if not text:
            return None, False
        if len(text) > COMMENT_MAX_LENGTH:
            return text[:COMMENT_MAX_LENGTH], True
        return text, False

    @staticmethod
    def _comment_details(interaction: HumanInteraction, response: HumanResponse, truncated: bool) -> Dict[str, Any]:
        """Detail fragment for response evidence (keys allowlisted in events._ALLOWED_DETAIL_KEYS)."""
        details: Dict[str, Any] = {}
        if response.comment is not None:
            details["comment"] = response.comment
        elif comment_requirement(interaction, response.value) == "required":
            details["comment_missing"] = True
        if truncated:
            details["comment_truncated"] = True
        return details

    @staticmethod
    def _response_event_id(response: HumanResponse, event_name: str) -> str:
        """Return a stable event UUID for one transport response and topic."""
        identity = f"{response.interaction_id}:{response.respondent}:{response.response_id}"
        return str(uuid5(NAMESPACE_URL, f"parrot:hitl:{identity}:{event_name}"))

    @staticmethod
    def _same_submission(stored: HitlLifecycleEvent, candidate: HitlLifecycleEvent) -> bool:
        """Whether two receipts describe one submission, ignoring capture times."""
        fields = {"actor_id", "delivery_id", "value", "details"}
        return stored.model_dump(mode="json", include=fields) == candidate.model_dump(mode="json", include=fields)

    def _response_event(
        self,
        *,
        interaction: HumanInteraction,
        response: HumanResponse,
        event_name: Literal[
            "hitl.response.received",
            "hitl.response.ignored",
            "hitl.response.approved",
            "hitl.response.rejected",
            "hitl.response.escalated",
            "hitl.response.commented",
        ],
        tier_level: int,
        channel: str | None,
        recipient: str | None,
        causation_id: str | None = None,
        cause: str | None = None,
        attribution: str | None = None,
        comment_truncated: bool = False,
    ) -> HitlLifecycleEvent:
        """Build immutable response evidence from trusted server context."""
        response_time = response.timestamp
        if response_time.tzinfo is None or response_time.utcoffset() != timezone.utc.utcoffset(response_time):
            response_time = datetime.now(timezone.utc)
            response.timestamp = response_time
        return HitlLifecycleEvent(
            event_id=self._response_event_id(response, event_name),
            event_name=event_name,
            occurred_at=response_time,
            captured_at=response_time,
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            tier_level=tier_level,
            tier_name=self._tier_name(interaction, tier_level),
            actor_kind="human",
            actor_id=response.respondent,
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=channel,
            recipient=recipient,
            response_id=response.response_id,
            delivery_id=response.delivery_id,
            cause=cause,
            value=response.value,
            details={
                "response_type": response.response_type.value,
                **({"delivery_attribution": attribution} if attribution is not None else {}),
                **self._comment_details(interaction, response, comment_truncated),
            },
        )

    def _terminal_event(
        self,
        *,
        interaction: HumanInteraction,
        result: InteractionResult,
        causation_id: str | None = None,
        actor_kind: Literal["human", "system", "agent", "unknown"] = "system",
        actor_id: str | None = "human_interaction_manager",
        cause: str | None = None,
    ) -> HitlLifecycleEvent:
        """Build the terminal event committed atomically with ``result``."""
        if result.status == InteractionStatus.CANCELLED:
            event_name = "hitl.interaction.cancelled"
        elif result.timed_out or result.status == InteractionStatus.TIMEOUT:
            event_name = "hitl.interaction.timed_out"
        elif interaction.interaction_type == InteractionType.APPROVAL and result.consolidated_value is True:
            event_name = "hitl.interaction.approved"
        elif interaction.interaction_type == InteractionType.APPROVAL and result.consolidated_value is False:
            event_name = "hitl.interaction.rejected"
        else:
            event_name = "hitl.interaction.completed"
        return HitlLifecycleEvent(
            event_id=str(uuid5(NAMESPACE_URL, f"parrot:hitl:{interaction.interaction_id}:{event_name}")),
            event_name=event_name,
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            tier_level=interaction.current_tier_level,
            tier_name=self._tier_name(interaction, interaction.current_tier_level),
            actor_kind=actor_kind,
            actor_id=actor_id,
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=interaction.channel,
            cause=cause,
            value=result.consolidated_value,
            details={
                "result_status": result.status.value,
                **({"reason": cause} if cause is not None else {}),
            },
        )

    async def _delivery_records(self, interaction_id: str) -> list[dict[str, Any]]:
        """Load one interaction's server delivery mappings, oldest first."""
        journal = await self.get_event_journal()
        return await journal.deliveries(interaction_id)

    async def _resolve_response_delivery(
        self,
        interaction: HumanInteraction,
        response: HumanResponse,
    ) -> tuple[int, str | None, str | None, str | None, str | None]:
        """Resolve response provenance.

        Returns:
            Tier level, channel, dispatched recipient, ignore reason when the
            reply is unsafe, and a marker when no single delivery attempt can
            be attributed to an otherwise acceptable reply.
        """
        mappings = await self._delivery_records(interaction.interaction_id)
        level = interaction.current_tier_level
        if response.delivery_id is None:
            return await self._resolve_unaddressed_response(interaction, response, mappings)

        matches = [mapping for mapping in mappings if mapping["attempt"] == response.delivery_id]
        if len(matches) != 1:
            return level, interaction.channel, None, "unknown_delivery", None
        mapping = matches[0]
        tier_level = mapping.get("tier_level")
        resolved_level = int(tier_level) if tier_level is not None else 0
        channel = mapping.get("channel")
        recipient = mapping.get("recipient")
        if recipient != response.respondent and not await self._is_recipient(channel, recipient, response):
            return resolved_level, channel, recipient, "respondent_mismatch", None
        if resolved_level != level:
            return resolved_level, channel, recipient, "stale_tier", None
        return resolved_level, channel, recipient, None, None

    async def _recorded_provenance(
        self,
        interaction: HumanInteraction,
        response: HumanResponse,
        prior: HitlLifecycleEvent,
    ) -> tuple[int, str | None, str | None, str | None, str | None]:
        """Rebuild the provenance of a redelivered reply from its stored receipt."""
        level = prior.tier_level or 0
        attribution = prior.details.get("delivery_attribution")
        error: str | None = "stale_tier" if level != interaction.current_tier_level else None
        if prior.delivery_id is None and attribution is None:
            # It was never acceptable, and later attempts cannot make it so.
            probe = response.model_copy()
            error = (await self._resolve_response_delivery(interaction, probe))[3] or "missing_delivery"
        response.delivery_id = prior.delivery_id
        if prior.delivery_id is not None:
            return await self._resolve_response_delivery(interaction, response)
        return level, prior.channel, prior.recipient, error, attribution

    async def _resolve_unaddressed_response(
        self,
        interaction: HumanInteraction,
        response: HumanResponse,
        mappings: list[dict[str, Any]],
    ) -> tuple[int, str | None, str | None, str | None, str | None]:
        """Resolve a reply that carries no delivery ID, never guessing between attempts."""
        level = interaction.current_tier_level
        matches = [
            mapping
            for mapping in mappings
            if mapping.get("recipient") == response.respondent and mapping.get("tier_level") == (level or None)
        ]
        if len(matches) == 1:
            response.delivery_id = matches[0]["attempt"]
            return level, matches[0].get("channel"), matches[0].get("recipient"), None, None
        if matches:
            return level, interaction.channel, None, "ambiguous_delivery", None
        # Nothing was ever dispatched. Tiered interactions stay closed: a late
        # reply from an earlier tier could not be told apart from a current one.
        if not mappings and interaction.policy_id is None:
            if not interaction.target_humans:
                return level, interaction.channel, None, None, "open_broadcast"
            if interaction.correlation_id is None:
                # Dispatched before delivery evidence existed: only a listed target counts.
                for target in interaction.target_humans:
                    if target == response.respondent or await self._is_recipient(interaction.channel, target, response):
                        return level, interaction.channel, target, None, "pre_audit"
                return level, interaction.channel, None, "respondent_mismatch", None
        return level, interaction.channel, None, "missing_delivery", None

    async def _is_recipient(self, channel: str | None, recipient: str | None, response: HumanResponse) -> bool:
        """Ask the delivery channel whether the respondent is the dispatched recipient."""
        channel_impl = self.channels.get(channel) if channel else None
        matcher = getattr(channel_impl, "is_recipient_identity", None)
        if recipient is None or matcher is None:
            return False
        try:
            return await matcher(recipient, response.respondent) is True
        except Exception:
            self.logger.exception("Could not verify respondent identity on channel %s", channel)
            return False

    async def _append_ignored_response(
        self,
        *,
        interaction: HumanInteraction,
        response: HumanResponse,
        receipt: HitlLifecycleEvent,
        tier_level: int,
        channel: str | None,
        recipient: str | None,
        reason: str,
    ) -> None:
        """Append one ignored classification without changing interaction state."""
        ignored = self._response_event(
            interaction=interaction,
            response=response,
            event_name="hitl.response.ignored",
            tier_level=tier_level,
            channel=channel,
            recipient=recipient,
            causation_id=receipt.event_id,
            cause=reason,
            attribution=receipt.details.get("delivery_attribution"),
            comment_truncated=bool(receipt.details.get("comment_truncated")),
        )
        journal = await self.get_event_journal()
        if await journal.get(ignored.event_id) is None:
            await journal.append(ignored)

    async def _ignore_overtaken_response(
        self,
        interaction: HumanInteraction,
        response: HumanResponse,
        reason: str,
    ) -> None:
        """Record that a received escalation lost to another transition."""
        journal = await self.get_event_journal()
        receipt = await journal.get(self._response_event_id(response, "hitl.response.received"))
        if receipt is None:
            return
        await self._append_ignored_response(
            interaction=interaction,
            response=response,
            receipt=receipt,
            tier_level=receipt.tier_level,
            channel=receipt.channel,
            recipient=receipt.recipient,
            reason=reason,
        )

    async def _retry_lost_transition(
        self,
        interaction_id: str,
        source_level: int,
        response: HumanResponse | None,
        conflicts: int,
    ) -> HumanInteraction | None:
        """Return the snapshot to retry a lost tier transition with.

        Returns:
            ``None`` when a terminal result or another tier change overtook it.

        Raises:
            HitlTransitionConflict: If the same tier keeps changing underneath.
        """
        latest = await self._load_interaction(interaction_id)
        resolved = await self.get_result(interaction_id) is not None
        if latest is None or resolved or latest.current_tier_level != source_level:
            if latest is not None and response is not None:
                await self._ignore_overtaken_response(latest, response, "late" if resolved else "stale_tier")
            if latest is None or resolved:
                await self._reconcile_local_waiter(interaction_id)
            return None
        if conflicts >= 2:
            raise HitlTransitionConflict(f"interaction {interaction_id} kept changing during escalation")
        return latest

    async def delivery_id_for(self, interaction_id: str, recipient: str | None = None) -> str | None:
        """Return the delivery ID of the single attempt at the current tier.

        Args:
            interaction_id: Pending interaction.
            recipient: Restrict the lookup to this dispatched recipient.

        Returns:
            The delivery ID, or ``None`` when it is absent or ambiguous.
        """
        interaction = await self._load_interaction(interaction_id)
        if interaction is None:
            return None
        matches = [
            mapping
            for mapping in await self._delivery_records(interaction_id)
            if mapping.get("tier_level") == (interaction.current_tier_level or None)
            and (recipient is None or mapping.get("recipient") == recipient)
        ]
        return matches[0]["attempt"] if len(matches) == 1 else None

    def _tier_advance_event(
        self,
        *,
        interaction: HumanInteraction,
        from_level: int,
        to_level: int,
        cause: str,
        actor_id: str | None,
        causation_id: str | None = None,
        skipped: bool = False,
    ) -> HitlLifecycleEvent:
        """Build durable evidence for one committed tier cursor change."""
        automatic = cause != "reject"
        return HitlLifecycleEvent(
            event_id=str(
                uuid5(
                    NAMESPACE_URL,
                    f"parrot:hitl:{interaction.interaction_id}:{interaction.revision}:{from_level}:{to_level}:{cause}",
                )
            ),
            event_name="hitl.tier.advanced",
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            tier_level=from_level,
            tier_name=self._tier_name(interaction, from_level),
            actor_kind="system" if automatic else ("human" if actor_id else "unknown"),
            actor_id=(cause if automatic else actor_id),
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=interaction.channel,
            from_level=from_level,
            to_level=to_level,
            cause="manual_escalation" if cause == "reject" else cause,
            details={"skipped": True} if skipped else {},
        )

    def _tier_entered_event(
        self,
        *,
        interaction: HumanInteraction,
        tier_level: int,
        cause: str,
        causation_id: str | None,
    ) -> HitlLifecycleEvent:
        """Build durable evidence for the tier selected by a cursor change."""
        return HitlLifecycleEvent(
            event_id=str(
                uuid5(
                    NAMESPACE_URL,
                    f"parrot:hitl:{interaction.interaction_id}:{causation_id or 'start'}:tier-entered:{tier_level}",
                )
            ),
            event_name="hitl.tier.entered",
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            tier_level=tier_level,
            tier_name=self._tier_name(interaction, tier_level),
            actor_kind="system",
            actor_id="human_interaction_manager",
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=interaction.channel,
            cause=cause,
        )

    async def _commit_initial_tier(
        self,
        *,
        before: HumanInteraction,
        interaction: HumanInteraction,
    ) -> None:
        """Commit starting-tier evidence before dispatch or legacy callbacks."""
        policy = interaction.policy
        if policy is None or not policy.tiers:
            return
        resolved_start = before.current_tier_level == 0
        if resolved_start and self._policies.get(interaction.policy_id or "") is not policy:
            return

        events: list[HitlLifecycleEvent] = []
        causation_id: str | None = None
        cursor = before.current_tier_level
        selected_level = interaction.current_tier_level
        # A caller-supplied cursor means no tier was evaluated, so none was skipped.
        candidates = sorted(policy.tiers, key=lambda item: item.level) if resolved_start else []
        for tier in candidates:
            if selected_level > 0 and tier.level >= selected_level:
                break
            skipped = self._tier_advance_event(
                interaction=before,
                from_level=cursor,
                to_level=tier.level,
                cause="starting_tier_skipped",
                actor_id=None,
                causation_id=causation_id,
                skipped=True,
            )
            events.append(skipped)
            causation_id = skipped.event_id
            cursor = tier.level

        if selected_level > 0:
            events.append(
                self._tier_entered_event(
                    interaction=interaction,
                    tier_level=selected_level,
                    cause="start",
                    causation_id=causation_id,
                )
            )
        if not events:
            return

        after = interaction.model_copy(deep=True)
        journal = await self.get_event_journal()
        await journal.commit_progress(
            before=before,
            after=after,
            responses=None,
            events=events,
            ttl=self._compute_ttl(after),
        )
        interaction.revision = after.revision
        if selected_level > 0 and resolved_start:
            await self._emit(
                "hitl.tier.entered",
                HitlTierEnteredEvent(
                    interaction_id=interaction.interaction_id,
                    policy_id=interaction.policy_id,
                    tier_level=selected_level,
                    cause="start",
                ),
                interaction=interaction,
            )

    def _tier_timed_out_event(self, interaction: HumanInteraction) -> HitlLifecycleEvent:
        """Build durable evidence for a timeout observed at the active tier."""
        return HitlLifecycleEvent(
            event_id=str(
                uuid5(
                    NAMESPACE_URL,
                    f"parrot:hitl:{interaction.interaction_id}:{interaction.revision}:tier-timeout:{interaction.current_tier_level}",
                )
            ),
            event_name="hitl.tier.timed_out",
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            policy_id=interaction.policy_id,
            tier_level=interaction.current_tier_level,
            tier_name=self._tier_name(interaction, interaction.current_tier_level),
            actor_kind="system",
            actor_id="timeout",
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=interaction.channel,
            cause="timeout",
        )

    def _tier_action_event(
        self,
        *,
        interaction: HumanInteraction,
        event_name: Literal[
            "hitl.tier.action_before",
            "hitl.tier.action_executed",
            "hitl.tier.action_failed",
        ],
        tier_level: int,
        action_kind: str,
        causation_id: str | None = None,
        error: str | bool | None = None,
        recipients: list[str] | None = None,
    ) -> HitlLifecycleEvent:
        """Build durable evidence for an action boundary without action payloads."""
        details: dict[str, Any] = {"action_kind": action_kind}
        if recipients is not None:
            details["recipients"] = list(recipients)
        if error is not None:
            details["error"] = error
        return HitlLifecycleEvent(
            event_id=str(uuid4()),
            event_name=event_name,
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            tier_level=tier_level,
            tier_name=self._tier_name(interaction, tier_level),
            actor_kind="system",
            actor_id="human_interaction_manager",
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=interaction.channel,
            details=details,
        )

    def _notification_event(
        self,
        *,
        interaction: HumanInteraction,
        event_name: Literal["hitl.notification.before", "hitl.notification.sent", "hitl.notification.failed"],
        channel: str,
        recipient: str,
        causation_id: str | None = None,
        error: str | None = None,
    ) -> HitlLifecycleEvent:
        """Build durable evidence for a requester-notification attempt."""
        details: dict[str, Any] = {"purpose": "originator"}
        if error is not None:
            details["error"] = error
        return HitlLifecycleEvent(
            event_id=str(uuid4()),
            event_name=event_name,
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            actor_kind="system",
            actor_id="human_interaction_manager",
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=channel,
            recipient=recipient,
            details=details,
        )

    def _chain_exhausted_event(
        self,
        interaction: HumanInteraction,
        *,
        causation_id: str | None = None,
    ) -> HitlLifecycleEvent:
        """Build durable evidence that no further policy tier is applicable."""
        return HitlLifecycleEvent(
            event_id=str(uuid5(NAMESPACE_URL, f"parrot:hitl:{interaction.interaction_id}:chain-exhausted")),
            event_name="hitl.chain.exhausted",
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id or interaction.interaction_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            tier_level=interaction.current_tier_level,
            tier_name=self._tier_name(interaction, interaction.current_tier_level),
            actor_kind="system",
            actor_id="human_interaction_manager",
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=interaction.channel,
            cause="chain_exhausted",
        )

    def _detach_current_timer(self, interaction_id: str) -> None:
        """Stop other terminal paths from cancelling this task when it is the timer making a claim.

        A losing contender cancels the registered timer once it sees a stored result. When the timer
        itself is the winner, that would kill the publish, events and notices that only it owes.
        The task stays referenced so ``close()`` can drain it.
        """
        current = asyncio.current_task()
        if current is None or self._timeout_tasks.get(interaction_id) is not current:
            return
        del self._timeout_tasks[interaction_id]
        self._callback_tasks.add(current)
        current.add_done_callback(self._callback_tasks.discard)

    async def _reconcile_local_waiter(self, interaction_id: str) -> Optional[InteractionResult]:
        """Resolve a local waiter with the stored terminal winner.

        This does not publish rehydration events or emit lifecycle events: a
        different terminal writer already owns those effects.
        """
        stored = await self.get_result(interaction_id)
        if stored is None:
            self.logger.error(
                "HITL %s: terminal claim lost but no stored result (storage inconsistency)",
                interaction_id,
            )
            return None

        timeout_task = self._timeout_tasks.pop(interaction_id, None)
        if timeout_task is not None and not timeout_task.done() and timeout_task is not asyncio.current_task():
            timeout_task.cancel()

        future = self._pending_futures.pop(interaction_id, None)
        if future is not None and not future.done():
            future.set_result(stored)
        return stored

    # ------------------------------------------------------------------
    # Ownership validation
    # ------------------------------------------------------------------

    async def is_valid_respondent(self, interaction_id: str, respondent: str) -> bool:
        """Check whether *respondent* is an intended recipient of the interaction.

        Fails closed: returns ``False`` when the interaction cannot be loaded
        from Redis, so a missing 404 check upstream cannot turn into an
        authorisation bypass. Returns ``True`` only when the interaction exists
        AND (target_humans is empty (open broadcast) OR respondent appears in
        target_humans).

        Args:
            interaction_id: UUID of the pending interaction.
            respondent: User identifier extracted from the authenticated session.

        Returns:
            ``True`` if the respondent is authorised, ``False`` otherwise.
        """
        interaction = await self._load_interaction(interaction_id)
        if interaction is None:
            return False
        if not interaction.target_humans:
            # No specific targets: open to any authenticated user.
            return True
        return respondent in interaction.target_humans

    # ------------------------------------------------------------------
    # Channel registration
    # ------------------------------------------------------------------

    def register_channel(self, name: str, channel: HumanChannel) -> None:
        """Register a communication channel."""
        self.channels[name] = channel

    async def startup(self) -> None:
        """Register response + cancel handlers on all channels."""
        for name, channel in self.channels.items():
            await channel.register_response_handler(self.receive_response)
            await channel.register_cancel_handler(self.cancel_pending)
            await channel.register_comment_handler(self.attach_comment)
            self.logger.info("Registered response + cancel handlers for channel: %s", name)

    async def _commit_requested(self, interaction: HumanInteraction) -> None:
        """Bind trusted correlation and durably create one pending interaction."""
        message = current_hitl_message()
        if message is not None:
            trusted_fields = {
                "correlation_id": message.correlation_id,
                "source_message_id": message.source_message_id,
                "source_message_received_at": message.received_at,
                "session_id": message.session_id,
            }
            for field_name, trusted_value in trusted_fields.items():
                current_value = getattr(interaction, field_name)
                if current_value is None:
                    setattr(interaction, field_name, trusted_value)
                elif trusted_value is not None and current_value != trusted_value:
                    raise ValueError(f"interaction {field_name} conflicts with trusted HITL context")
            # A tool or nested agent may legitimately ask under its own name.
            if interaction.source_agent is None:
                interaction.source_agent = message.source_agent
        elif interaction.correlation_id is None:
            interaction.correlation_id = str(uuid4())

        actor_id = interaction.source_agent
        requested = HitlLifecycleEvent(
            event_id=str(uuid4()),
            event_name="hitl.interaction.requested",
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            policy_id=interaction.policy_id,
            actor_kind="agent" if actor_id else "unknown",
            actor_id=actor_id,
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            details={
                "question": interaction.question,
                "requested_targets": list(interaction.target_humans),
            },
        )
        journal = await self.get_event_journal()
        await journal.commit_progress(
            before=None,
            after=interaction,
            responses=None,
            events=[requested],
            ttl=self._compute_ttl(interaction),
        )

    def _dispatch_event(
        self,
        *,
        event_name: Literal["hitl.dispatch.before", "hitl.dispatch.sent", "hitl.dispatch.failed"],
        interaction: HumanInteraction,
        channel: str,
        recipient: str,
        delivery_id: str,
        causation_id: str | None = None,
        error_code: str | None = None,
    ) -> HitlLifecycleEvent:
        """Build immutable evidence for one recipient delivery attempt."""
        details: Dict[str, Any] = {"purpose": "human_input"}
        if error_code is not None:
            details["error_code"] = error_code
        return HitlLifecycleEvent(
            event_id=str(uuid4()),
            event_name=event_name,
            occurred_at=datetime.now(timezone.utc),
            correlation_id=interaction.correlation_id,
            interaction_id=interaction.interaction_id,
            source_message_id=interaction.source_message_id,
            causation_id=causation_id,
            policy_id=interaction.policy_id,
            tier_level=interaction.current_tier_level or None,
            tier_name=self._tier_name(interaction, interaction.current_tier_level),
            actor_kind="agent" if interaction.source_agent else "system",
            actor_id=interaction.source_agent or "human_interaction_manager",
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
            session_id=interaction.session_id,
            channel=channel,
            recipient=recipient,
            delivery_id=delivery_id,
            details=details,
        )

    async def _record_delivery_status(
        self,
        *,
        before: HumanInteraction,
        interaction: HumanInteraction,
        outcome: HitlLifecycleEvent,
        delivered: bool,
    ) -> None:
        """Persist a known delivery outcome without overwriting newer state."""
        journal = await self.get_event_journal()
        stored_outcome = await journal.append(outcome)
        if not delivered:
            return
        after = before.model_copy(update={"status": InteractionStatus.DELIVERED})
        try:
            await journal.commit_progress(
                before=before,
                after=after,
                responses=None,
                events=[stored_outcome],
                ttl=self._compute_ttl(after),
            )
        except HitlTransitionConflict:
            return
        interaction.status = after.status
        interaction.revision = after.revision

    # ------------------------------------------------------------------
    # Public API: long-polling mode
    # ------------------------------------------------------------------

    async def _terminate_no_applicable_tier(self, interaction: HumanInteraction) -> InteractionResult:
        """Resolve an interaction whose policy yielded no applicable starting tier.

        ``_resolve_interaction_policy`` leaves ``current_tier_level`` at 0 when
        ``select_starting_tier`` returns ``None`` (every tier blocked by its
        severity floor / business-hours window). Both the blocking and the
        suspend entry points funnel through here so the behaviour is identical:
        emit ``hitl.chain.exhausted``, persist a terminal TIMEOUT result, and
        return it without dispatching to any channel.

        Returns:
            The persisted terminal :class:`InteractionResult` (status TIMEOUT).
        """
        self.logger.warning(
            "Interaction %s has policy %s but no applicable starting tier; " "terminating immediately.",
            interaction.interaction_id,
            interaction.policy_id,
        )
        result = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.TIMEOUT,
            timed_out=True,
            tier_level=interaction.current_tier_level,
        )
        exhausted_event = self._chain_exhausted_event(interaction)
        terminal_event = self._terminal_event(
            interaction=interaction,
            result=result,
            causation_id=exhausted_event.event_id,
            actor_id="human_interaction_manager",
            cause="no_applicable_tier",
        )
        if await self._persist_result(
            result,
            interaction=interaction,
            events=[exhausted_event, terminal_event],
        ):
            # Emit hitl.chain.exhausted when no applicable starting tier is found
            # (Issue 6), but only after winning the terminal claim.
            await self._emit(
                "hitl.chain.exhausted",
                HitlChainExhaustedEvent(
                    interaction_id=interaction.interaction_id,
                    policy_id=interaction.policy_id or "",
                ),
                interaction=interaction,
            )
            return result

        stored = await self.get_result(interaction.interaction_id)
        if stored is None:
            raise RuntimeError("Terminal claim lost but no stored result exists for " f"{interaction.interaction_id}")
        return stored

    async def request_human_input(
        self,
        interaction: HumanInteraction,
        channel: str = "telegram",
    ) -> InteractionResult:
        """Send an interaction and block until a result is available.

        This is the synchronous (long-polling) entry point used by
        ``HumanTool`` and ``HumanDecisionNode`` when the human is
        expected to respond within the timeout window.

        IMPORTANT: The future must be registered BEFORE dispatching to
        the channel.  Synchronous channels (e.g. CLIHumanChannel) block
        on user input inside ``send_interaction`` and fire the response
        callback inline — so the future must already exist for
        ``receive_response`` to resolve it.
        """
        # 1. Create durable request evidence before policy selection or dispatch.
        await self._commit_requested(interaction)
        requested = interaction.model_copy(deep=True)

        # 2. Resolve Policy (sets starting tier via select_starting_tier)
        await self._resolve_interaction_policy(interaction)
        await self._commit_initial_tier(before=requested, interaction=interaction)

        # 2b. If policy set but no applicable starting tier, terminate immediately.
        if interaction.policy and interaction.current_tier_level == 0:
            return await self._terminate_no_applicable_tier(interaction)

        # 3. Persist resolved routing before any external effect.
        interaction.channel = channel
        await self._persist_interaction(interaction)

        # 4. Create awaitable future BEFORE dispatch
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending_futures[interaction.interaction_id] = future

        # 5. Schedule timeout handler
        timeout_task = asyncio.create_task(self._handle_timeout(interaction, channel))
        self._timeout_tasks[interaction.interaction_id] = timeout_task

        # 6. Dispatch to channel (may resolve the future synchronously
        #    for CLI-style channels), then wait for resolution. Shielding the
        #    future keeps caller cancellation from turning the local waiter
        #    into a cancelled future before ``cancel_pending`` can resolve it.
        try:
            await self._dispatch_to_channel(interaction, channel)
            result: InteractionResult = await asyncio.shield(future)
            return result
        except asyncio.CancelledError as cancellation:
            if future.cancelled():
                # ``close()`` dropped the local waiter: nobody cancelled the
                # request, so it stays pending for suspend/resume.
                return InteractionResult(
                    interaction_id=interaction.interaction_id,
                    status=InteractionStatus.CANCELLED,
                )
            if not future.done():
                # Legacy escalation takes the waiter out of the map; put it
                # back so the cancellation resolves it instead of rehydrating.
                self._pending_futures[interaction.interaction_id] = future
            # A second cancel must not abort the durable commit halfway.
            commit = asyncio.ensure_future(self.cancel_pending(interaction.interaction_id, reason="caller_cancelled"))
            while not commit.done():
                try:
                    await asyncio.shield(commit)
                except asyncio.CancelledError:
                    continue
            commit.result()
            stored = await self.get_result(interaction.interaction_id)
            if stored is None:
                raise RuntimeError(
                    f"Caller cancellation completed without a stored result for {interaction.interaction_id}"
                ) from cancellation
            return stored
        finally:
            if not timeout_task.done():
                timeout_task.cancel()
            self._pending_futures.pop(interaction.interaction_id, None)
            self._timeout_tasks.pop(interaction.interaction_id, None)

    async def _resolve_interaction_policy(self, interaction: HumanInteraction) -> None:
        """Resolve policy_id to a policy object and seed starting tier.

        Uses ``select_starting_tier`` to pick the first applicable tier
        based on ``interaction.severity`` and the current time. If no tier
        is applicable (all blocked by severity floor / business hours),
        the interaction's ``current_tier_level`` is left at 0 — the
        caller (``request_human_input``) will detect this and terminate.
        """
        if not interaction.policy_id:
            return
        policy = self._policies.get(interaction.policy_id)
        if not policy:
            self.logger.warning(
                "Policy %s not registered for interaction %s",
                interaction.policy_id,
                interaction.interaction_id,
            )
            return
        interaction.policy = policy

        if interaction.current_tier_level == 0 and policy.tiers:
            now = datetime.now(timezone.utc)
            severity = getattr(interaction, "severity", Severity.NORMAL)
            starting_tier = policy.select_starting_tier(severity, now)
            if starting_tier is None:
                self.logger.info(
                    "Policy %s: no tier applicable at start for severity=%s; "
                    "interaction %s will terminate immediately.",
                    interaction.policy_id,
                    severity,
                    interaction.interaction_id,
                )
                # Leave current_tier_level at 0 — caller handles this.
                return
            interaction.current_tier_level = starting_tier.level
            # Adjust targets/timeout from starting tier
            interaction.target_humans = starting_tier.target_humans or interaction.target_humans
            interaction.timeout = starting_tier.timeout

    async def _dispatch_to_channel(self, interaction: HumanInteraction, channel: str) -> None:
        """Send one independently journaled attempt to every recipient."""
        if interaction.correlation_id is None:
            # Compatible pre-audit interactions have no request event to supply a
            # correlation key. Their stable interaction identity is the only
            # server-owned key available; never fabricate an original message.
            interaction.correlation_id = interaction.interaction_id
        interaction.channel = channel
        channel_impl = self.channels.get(channel)
        journal = await self.get_event_journal()
        delivered_count = 0
        failed: List[str] = []
        for human_id in interaction.target_humans:
            delivery_id = str(uuid4())
            state_before = interaction.model_copy(deep=True)
            delivery_snapshot = state_before.model_copy(
                deep=True,
                update={"channel": channel, "delivery_id": delivery_id},
            )
            before_event = self._dispatch_event(
                event_name="hitl.dispatch.before",
                interaction=delivery_snapshot,
                channel=channel,
                recipient=human_id,
                delivery_id=delivery_id,
            )
            stored_before = await journal.append(before_event)

            delivered = False
            error_code: str | None = None
            if channel_impl is None:
                error_code = "channel_not_registered"
            else:
                try:
                    delivered = bool(await channel_impl.send_interaction(delivery_snapshot, human_id))
                    if not delivered:
                        error_code = "not_accepted"
                except Exception as exc:
                    error_code = type(exc).__name__
                    self.logger.exception(
                        "Interaction %s: channel '%s' raised for recipient %s",
                        interaction.interaction_id,
                        channel,
                        human_id,
                    )

            outcome = self._dispatch_event(
                event_name="hitl.dispatch.sent" if delivered else "hitl.dispatch.failed",
                interaction=delivery_snapshot,
                channel=channel,
                recipient=human_id,
                delivery_id=delivery_id,
                causation_id=stored_before.event_id,
                error_code=error_code,
            )
            await self._record_delivery_status(
                before=state_before,
                interaction=interaction,
                outcome=outcome,
                delivered=delivered,
            )
            if delivered:
                delivered_count += 1
            else:
                failed.append(human_id)

        if channel_impl is None:
            self.logger.warning(
                "Channel '%s' not registered; interaction %s was persisted but not dispatched.",
                channel,
                interaction.interaction_id,
            )
        if interaction.target_humans and delivered_count == 0:
            self.logger.warning(
                "Interaction %s not delivered to any target on channel '%s' " "(targets=%s)",
                interaction.interaction_id,
                channel,
                interaction.target_humans,
            )
        elif failed:
            self.logger.warning(
                "Interaction %s: channel '%s' failed to deliver to %s",
                interaction.interaction_id,
                channel,
                failed,
            )

    # ------------------------------------------------------------------
    # Public API: hybrid mode (hot wait + suspend)
    # ------------------------------------------------------------------

    async def register_and_send(
        self,
        interaction: HumanInteraction,
        channel: str = "telegram",
    ) -> asyncio.Future:
        """Register an interaction and return a Future.

        Used by the HOT_THEN_SUSPEND strategy in HumanTool:
        - The tool awaits the future with a short timeout (hot_wait)
        - If the human responds quickly, the future resolves
        - If not, the tool raises AgentSuspendException
        - The future stays registered so receive_response can still
          resolve it (but if the agent is already suspended,
          rehydration kicks in instead)
        """
        await self._commit_requested(interaction)
        requested = interaction.model_copy(deep=True)
        await self._resolve_interaction_policy(interaction)
        await self._commit_initial_tier(before=requested, interaction=interaction)
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending_futures[interaction.interaction_id] = future

        if interaction.policy and interaction.current_tier_level == 0:
            result = await self._terminate_no_applicable_tier(interaction)
            self._pending_futures.pop(interaction.interaction_id, None)
            future.set_result(result)
            return future

        interaction.channel = channel
        await self._persist_interaction(interaction)
        try:
            await self._dispatch_to_channel(interaction, channel)
        except Exception:
            self._pending_futures.pop(interaction.interaction_id, None)
            raise

        return future

    # ------------------------------------------------------------------
    # Public API: suspend/resume mode
    # ------------------------------------------------------------------

    async def request_human_input_async(
        self,
        interaction: HumanInteraction,
        channel: str = "telegram",
        schedule_timeout: bool = True,
    ) -> str:
        """Non-blocking variant that returns the interaction_id immediately.

        The caller serialises its own state and resumes when the result
        appears in Redis (via ``get_result`` or a pub/sub listener).

        Args:
            interaction: The :class:`HumanInteraction` to register.
            channel: Channel name to dispatch the interaction on.
            schedule_timeout: When ``False`` the in-process
                :meth:`_handle_timeout` task is **not** created.  Pass
                ``False`` from the SUSPEND path (FEAT-204): the HTTP
                handler returns immediately after persisting state, so
                there is no running event loop to host a meaningful
                timeout task.  The interaction TTL in Redis provides the
                only expiry guarantee in that mode.
        """
        await self._commit_requested(interaction)
        requested = interaction.model_copy(deep=True)
        await self._resolve_interaction_policy(interaction)
        await self._commit_initial_tier(before=requested, interaction=interaction)

        # If policy set but no applicable starting tier, terminate immediately:
        # persist the terminal TIMEOUT result and return the id so the caller
        # resolves it on its next get_result poll (no dispatch, no timeout task).
        if interaction.policy and interaction.current_tier_level == 0:
            await self._terminate_no_applicable_tier(interaction)
            return interaction.interaction_id

        interaction.channel = channel
        await self._persist_interaction(interaction)
        await self._dispatch_to_channel(interaction, channel)

        # Store callback metadata for rehydration
        redis = await self._get_redis()
        callback_data = json.dumps(
            {
                "source_agent": interaction.source_agent,
                "source_flow": interaction.source_flow,
                "source_node": interaction.source_node,
                "correlation_id": interaction.correlation_id,
                "source_message_id": interaction.source_message_id,
                "source_message_received_at": (
                    interaction.source_message_received_at.isoformat()
                    if interaction.source_message_received_at is not None
                    else None
                ),
                "session_id": interaction.session_id,
            }
        )
        ttl = int(interaction.timeout)
        await redis.setex(
            f"hitl:callback:{interaction.interaction_id}",
            ttl,
            callback_data,
        )

        if schedule_timeout:
            # Schedule timeout — tracked so receive_response can cancel it.
            timeout_task = asyncio.create_task(self._handle_timeout(interaction, channel))
            self._timeout_tasks[interaction.interaction_id] = timeout_task

        return interaction.interaction_id

    async def get_result(self, interaction_id: str) -> Optional[InteractionResult]:
        """Poll Redis for a completed interaction result."""
        redis = await self._get_redis()
        raw = await redis.get(f"hitl:result:{interaction_id}")
        if raw is None:
            return None
        return InteractionResult.model_validate_json(raw)

    async def advance_chain(
        self,
        interaction_id: str,
        cause: Literal["timeout", "reject", "business_hours_off", "action_failed"] = "timeout",
        *,
        actor_id: str | None = None,
        response: HumanResponse | None = None,
    ) -> None:
        """Public entry point for advancing a tiered escalation chain.

        Called by channels (reject button), the web HITL handler, and tests.
        Loads the interaction from Redis, cancels any running timeout task,
        and delegates to ``_escalate_to_next_tier`` with the given *cause*.

        If the interaction is not found (expired or unknown id), the call
        is silently ignored.

        Args:
            interaction_id: UUID of the interaction to advance.
            cause: Reason for advancing — used for logging and future event
                emission.  One of ``"timeout"``, ``"reject"``,
                ``"business_hours_off"``, ``"action_failed"``.
            actor_id: Authenticated human actor for a manual transition.
            response: Accepted response that requested manual escalation. It is
                ignored when the tier it was submitted on has since changed.

        Raises:
            HitlTransitionConflict: If the same tier keeps changing underneath.
        """
        interaction = await self._load_interaction(interaction_id)
        if interaction is None:
            self.logger.debug("advance_chain: unknown or expired interaction %s", interaction_id)
            return

        # Already resolved — nothing to advance, but a local waiter may still be
        # blocked on a result another worker persisted.
        if await self.get_result(interaction_id) is not None:
            self.logger.debug("advance_chain: interaction %s already resolved", interaction_id)
            if response is not None:
                await self._ignore_overtaken_response(interaction, response, "late")
            if interaction_id in self._pending_futures or interaction_id in self._timeout_tasks:
                await self._reconcile_local_waiter(interaction_id)
            return

        # Derive the channel from the originating channel stored on the interaction
        # (Issue 7); fall back to first registered channel if not set.
        channel = interaction.channel or "telegram"
        if not interaction.channel and self.channels:
            channel = next(iter(self.channels))

        self.logger.info(
            "advance_chain: advancing interaction %s (cause=%s)",
            interaction_id,
            cause,
        )
        # NOTE: hitl.tier.advanced is emitted inside _escalate_to_next_tier
        # after confirming the tier is applicable (not skipped). Emitting here
        # would produce a duplicate event (Issue 8).
        if response is not None:
            journal = await self.get_event_journal()
            receipt = await journal.get(self._response_event_id(response, "hitl.response.received"))
            if receipt is not None and (receipt.tier_level or 0) != (interaction.current_tier_level or 0):
                await self._ignore_overtaken_response(interaction, response, "stale_tier")
                return
        for attempt in range(3):
            try:
                await self._escalate_to_next_tier(
                    interaction,
                    channel,
                    cause=cause,
                    actor_id=actor_id,
                    response=response,
                )
                return
            except HitlTransitionConflict:
                # A concurrent vote can beat the terminal claim of the last tier.
                latest = await self._retry_lost_transition(
                    interaction_id, interaction.current_tier_level, response, attempt
                )
                if latest is None:
                    return
                interaction = latest

    # ------------------------------------------------------------------
    # Response ingestion (called by channels)
    # ------------------------------------------------------------------

    async def receive_response(self, response: HumanResponse) -> Optional[PromptState]:
        """Record an authenticated submission and return its prompt verdict.

        Returns:
            None for ignored submissions; ESCALATED for accepted escalation signals;
            RECORDED for committed partial consensus; the terminal state for a winner.
        """
        interaction = await self._load_interaction(response.interaction_id)
        if interaction is None:
            self.logger.debug(
                "No interaction found for id=%s (expired?)",
                response.interaction_id,
            )
            return

        comment, comment_truncated = self._normalize_comment(response.comment)
        requirement = comment_requirement(interaction, response.value)
        if requirement == "none":
            comment, comment_truncated = None, False
        response.comment = comment
        if (
            interaction.comment_enforcement == "strict"
            and requirement == "required"
            and comment is None
            and await self.get_result(interaction.interaction_id) is None
        ):
            self.logger.info(
                "HITL %s: decision %r refused, a comment is required (strict)",
                interaction.interaction_id,
                response.value,
            )
            raise HitlCommentRequired(interaction.interaction_id, response.value)

        if response.response_id is None:
            response.response_id = str(uuid4())
        journal = await self.get_event_journal()
        prior = await journal.get(self._response_event_id(response, "hitl.response.received"))
        if prior is not None and response.delivery_id is None:
            # A redelivery keeps its first provenance even if a retry added attempts since.
            tier_level, channel, recipient, delivery_error, attribution = await self._recorded_provenance(
                interaction, response, prior
            )
        else:
            tier_level, channel, recipient, delivery_error, attribution = await self._resolve_response_delivery(
                interaction, response
            )
        receipt = self._response_event(
            interaction=interaction,
            response=response,
            event_name="hitl.response.received",
            tier_level=tier_level,
            channel=channel,
            recipient=recipient,
            attribution=attribution,
            comment_truncated=comment_truncated,
        )
        if prior is not None and self._same_submission(prior, receipt):
            # A transport redelivery rebuilds its timestamp: keep the recorded
            # one so every derived event stays identical.
            response.timestamp = prior.occurred_at
            receipt = prior
        else:
            receipt = await journal.append(receipt)

        if await self.get_result(interaction.interaction_id) is not None:
            await self._append_ignored_response(
                interaction=interaction,
                response=response,
                receipt=receipt,
                tier_level=tier_level,
                channel=channel,
                recipient=recipient,
                reason="late",
            )
            await self._reconcile_local_waiter(interaction.interaction_id)
            return

        if delivery_error is not None:
            await self._append_ignored_response(
                interaction=interaction,
                response=response,
                receipt=receipt,
                tier_level=tier_level,
                channel=channel,
                recipient=recipient,
                reason=delivery_error,
            )
            return

        # --- Escalate-sentinel interception (TASK-1279) ---
        # Check BEFORE type validation: the escalate sentinel may arrive as
        # FREE_TEXT even when the interaction is APPROVAL (Teams sends the
        # Escalate button as free_text).  It is a control signal, not a typed
        # response, so it must bypass compatibility checks.
        if interaction.policy is not None and isinstance(response.value, str) and response.value == ESCALATE_OPTION_KEY:
            self.logger.info(
                "Escalate button pressed for interaction %s; " "advancing chain (cause=reject).",
                response.interaction_id,
            )
            await self.advance_chain(
                response.interaction_id,
                cause="reject",
                actor_id=response.respondent,
                response=response,
            )
            return PromptState.ESCALATED

        # Validate response type is compatible
        if not self._validate_response(interaction, response):
            self.logger.warning(
                "Incompatible response for interaction %s: " "expected %s, got %s",
                response.interaction_id,
                interaction.interaction_type,
                response.response_type,
            )
            await self._append_ignored_response(
                interaction=interaction,
                response=response,
                receipt=receipt,
                tier_level=tier_level,
                channel=channel,
                recipient=recipient,
                reason="incompatible",
            )
            return

        # --- Escalation-intent interception (TASK-1278) ---
        # If the interaction is policy-bound and the user typed something
        # that looks like "I need a human", advance the chain instead of
        # accumulating the response.
        if (
            interaction.policy is not None
            and self._reject_detector is not None
            and interaction.interaction_type.value == "free_text"
            and isinstance(response.value, str)
            and await self._reject_detector.is_escalation_intent(response.value)
        ):
            self.logger.info(
                "Escalation intent detected in response for interaction %s; " "advancing chain (cause=reject).",
                response.interaction_id,
            )
            await self.advance_chain(
                response.interaction_id,
                cause="reject",
                actor_id=response.respondent,
                response=response,
            )
            return PromptState.ESCALATED

        for attempt in range(3):
            if attempt:
                reloaded = await self._load_interaction(response.interaction_id)
                if reloaded is None:
                    return
                interaction = reloaded
                if await self.get_result(response.interaction_id) is not None:
                    await self._append_ignored_response(
                        interaction=interaction,
                        response=response,
                        receipt=receipt,
                        tier_level=tier_level,
                        channel=channel,
                        recipient=recipient,
                        reason="late",
                    )
                    await self._reconcile_local_waiter(response.interaction_id)
                    return
                if interaction.current_tier_level != tier_level:
                    await self._append_ignored_response(
                        interaction=interaction,
                        response=response,
                        receipt=receipt,
                        tier_level=tier_level,
                        channel=channel,
                        recipient=recipient,
                        reason="stale_tier",
                    )
                    return

            acc = await self._load_responses(interaction.interaction_id)
            duplicate = any(
                item.respondent == response.respondent
                or (response.delivery_id is not None and item.delivery_id == response.delivery_id)
                for item in acc
            )
            if duplicate:
                self.logger.warning(
                    "Duplicate response from '%s' for interaction %s — ignored.",
                    response.respondent,
                    response.interaction_id,
                )
                await self._append_ignored_response(
                    interaction=interaction,
                    response=response,
                    receipt=receipt,
                    tier_level=tier_level,
                    channel=channel,
                    recipient=recipient,
                    reason="duplicate",
                )
                return

            acc.append(response)
            reached, consolidated = self._evaluate_consensus(interaction, acc)
            accepted_event = receipt
            if interaction.interaction_type == InteractionType.APPROVAL:
                accepted_event = self._response_event(
                    interaction=interaction,
                    response=response,
                    event_name="hitl.response.approved" if response.value is True else "hitl.response.rejected",
                    tier_level=tier_level,
                    channel=channel,
                    recipient=recipient,
                    causation_id=receipt.event_id,
                    attribution=receipt.details.get("delivery_attribution"),
                    comment_truncated=comment_truncated,
                )

            if not reached:
                before = interaction.model_copy(deep=True)
                after = interaction.model_copy(deep=True, update={"status": InteractionStatus.PARTIAL})
                try:
                    await journal.commit_progress(
                        before=before,
                        after=after,
                        responses=acc,
                        events=[accepted_event],
                        ttl=self._compute_ttl(after),
                    )
                except HitlTransitionConflict:
                    continue
                return PromptState.RECORDED

            result = InteractionResult(
                interaction_id=interaction.interaction_id,
                status=InteractionStatus.COMPLETED,
                responses=acc,
                consolidated_value=consolidated,
                tier_level=interaction.current_tier_level,
            )
            terminal_event = self._terminal_event(
                interaction=interaction,
                result=result,
                causation_id=accepted_event.event_id,
                actor_kind="human",
                actor_id=response.respondent,
            )
            try:
                won = await self._persist_result(
                    result,
                    interaction=interaction,
                    events=[accepted_event, terminal_event],
                )
            except HitlTransitionConflict:
                continue
            if not won:
                await self._append_ignored_response(
                    interaction=interaction,
                    response=response,
                    receipt=receipt,
                    tier_level=tier_level,
                    channel=channel,
                    recipient=recipient,
                    reason="late",
                )
                await self._reconcile_local_waiter(interaction.interaction_id)
                return
            break
        else:
            raise HitlTransitionConflict("response transition remained stale after three reloads")

        # Cancel timeout task in both modes — suspend/resume also schedules one.
        timeout_task = self._timeout_tasks.pop(interaction.interaction_id, None)
        if timeout_task and not timeout_task.done():
            timeout_task.cancel()

        # Resolve in-memory future (long-polling / hot-wait mode).
        future = self._pending_futures.pop(interaction.interaction_id, None)
        if future is not None and not future.done():
            future.set_result(result)
        else:
            # Suspend/resume mode — publish event for rehydration.
            await self._trigger_rehydration(interaction, result)

        if interaction.interaction_type == InteractionType.APPROVAL:
            value = result.consolidated_value
            approved: Optional[bool] = value if (value is True or value is False) else None
            if approved is None and not (isinstance(value, dict) and value.get("conflict") is True):
                self.logger.warning(
                    "HITL %s: non-boolean approval outcome %r treated as no-consensus",
                    interaction.interaction_id,
                    value,
                )
            if approved is not None:
                await self._emit(
                    "hitl.tier.decided",
                    HitlTierEvent(
                        kind="approved" if approved else "rejected",
                        interaction_id=interaction.interaction_id,
                        policy_id=interaction.policy_id,
                        tier_level=interaction.current_tier_level,
                        tier_name=self._tier_name(interaction, interaction.current_tier_level),
                        respondent=response.respondent,
                        value=approved,
                        comment=response.comment,
                        comment_missing=self._comment_details(interaction, response, False).get(
                            "comment_missing", False
                        ),
                        comments=[
                            ResponseComment(
                                respondent=r.respondent,
                                value=r.value,
                                comment=r.comment,
                                comment_missing=comment_requirement(interaction, r.value) == "required"
                                and r.comment is None,
                            )
                            for r in result.responses
                        ],
                        originator=interaction.originator,
                        source_agent=interaction.source_agent,
                        question=interaction.question,
                    ),
                    interaction=interaction,
                )
            self._spawn(
                self._notify_originator(
                    interaction,
                    self._build_user_decision_message(interaction, approved, comment=response.comment),
                )
            )
        return self._prompt_state_for(interaction, result)

    async def attach_comment(self, interaction_id: str, respondent: str, response_id: str, comment: str) -> bool:
        """Attach a late comment to ``respondent``'s recorded decision (FEAT-996 G7).

        Evidence-only: never changes the decision, the persisted result or consensus.
        Returns False and writes nothing when the interaction or the decision receipt is missing,
        the normalized comment is empty, or the decision already carries a comment (in the receipt
        or a prior amendment).
        """
        interaction = await self._load_interaction(interaction_id)
        if interaction is None:
            return False
        text, truncated = self._normalize_comment(comment)
        if text is None:
            return False
        journal = await self.get_event_journal()
        receipt_id = str(
            uuid5(NAMESPACE_URL, f"parrot:hitl:{interaction_id}:{respondent}:{response_id}:hitl.response.received")
        )
        receipt = await journal.get(receipt_id)
        if receipt is None or receipt.details.get("comment"):
            return False
        commented_id = str(
            uuid5(NAMESPACE_URL, f"parrot:hitl:{interaction_id}:{respondent}:{response_id}:hitl.response.commented")
        )
        if await journal.get(commented_id) is not None:
            return False
        try:
            response_type = InteractionType(receipt.details.get("response_type", "free_text"))
        except ValueError:
            response_type = InteractionType.FREE_TEXT
        amended = HumanResponse(
            interaction_id=interaction_id,
            respondent=respondent,
            response_id=response_id,
            delivery_id=receipt.delivery_id,
            response_type=response_type,
            value=receipt.value,
            comment=text,
        )
        event = self._response_event(
            interaction=interaction,
            response=amended,
            event_name="hitl.response.commented",
            tier_level=receipt.tier_level or 0,
            channel=receipt.channel,
            recipient=receipt.recipient,
            causation_id=receipt.event_id,
            comment_truncated=truncated,
        )
        await journal.append(event)
        await self._emit(
            "hitl.tier.commented",
            HitlTierEvent(
                kind="commented",
                interaction_id=interaction_id,
                policy_id=interaction.policy_id,
                tier_level=receipt.tier_level or 0,
                tier_name=self._tier_name(interaction, receipt.tier_level or 0),
                respondent=respondent,
                value=receipt.value,
                comment=text,
                comments=[ResponseComment(respondent=respondent, value=receipt.value, comment=text)],
                originator=interaction.originator,
                source_agent=interaction.source_agent,
                question=interaction.question,
            ),
            interaction=interaction,
        )
        result = await self.get_result(interaction_id)
        if result is not None:
            snapshot = (result.action_metadata or {}).get("_prompt") or {}
            if snapshot.get("respondent") == respondent:
                decided_raw = snapshot.get("decided_at")
                try:
                    decided_at = datetime.fromisoformat(decided_raw) if decided_raw else None
                except (TypeError, ValueError):
                    decided_at = None
                self._spawn(
                    self._update_prompts(
                        interaction_id,
                        self._prompt_state_for(interaction, result),
                        respondent=snapshot.get("respondent"),
                        decided_at=decided_at,
                        comment=text,
                    )
                )
            if interaction.notify_comment:
                self._spawn(self._notify_originator(interaction, f"Motivo: {text}"))
        return True

    # ------------------------------------------------------------------
    # User-initiated cancellation
    # ------------------------------------------------------------------

    async def cancel_pending(
        self,
        interaction_id: str,
        reason: str = "user_cancelled",
    ) -> bool:
        """Resolve a pending interaction with CANCELLED status.

        Intended to be invoked by a channel when the human cancels the
        interaction (e.g. ``/cancel`` command on Telegram, ✕ Cancel button).
        Cancels the timeout task, resolves the pending Future so the
        waiting ``ask_human`` call unblocks, persists the result, and —
        in suspend/resume mode — publishes a rehydration event.

        Args:
            interaction_id: Id of the interaction to cancel.
            reason: Short marker stored in the result metadata.

        Returns:
            True if a pending interaction was found and cancelled,
            False if there was nothing to cancel (already resolved,
            expired, or unknown id).
        """
        for attempt in range(3):
            interaction = await self._load_interaction(interaction_id)
            if await self.get_result(interaction_id) is not None:
                await self._reconcile_local_waiter(interaction_id)
                return False
            if interaction is None:
                if interaction_id in self._pending_futures:
                    self.logger.error("Cannot atomically cancel %s without persisted interaction state", interaction_id)
                return False

            result = InteractionResult(
                interaction_id=interaction_id,
                status=InteractionStatus.CANCELLED,
                tier_level=interaction.current_tier_level,
            )
            terminal_event = self._terminal_event(
                interaction=interaction,
                result=result,
                actor_kind="unknown",
                actor_id=None,
                cause=reason,
            )
            try:
                won = await self._persist_result(result, interaction=interaction, events=[terminal_event])
            except HitlTransitionConflict:
                # A concurrent vote or tier change moved the snapshot: reload and try again.
                if attempt == 2:
                    raise
                continue
            if not won:
                await self._reconcile_local_waiter(interaction_id)
                return False
            break

        timeout_task = self._timeout_tasks.pop(interaction_id, None)
        if timeout_task and not timeout_task.done():
            timeout_task.cancel()

        future = self._pending_futures.pop(interaction_id, None)
        if future is not None and not future.done():
            future.set_result(result)
            self.logger.info("Interaction %s cancelled (reason=%s)", interaction_id, reason)
        else:
            await self._trigger_rehydration(interaction, result)
            self.logger.info(
                "Interaction %s cancelled (suspend/resume, reason=%s)",
                interaction_id,
                reason,
            )

        event = HitlTierEvent(
            kind="cancelled",
            interaction_id=interaction_id,
            policy_id=interaction.policy_id,
            tier_level=interaction.current_tier_level,
            tier_name=self._tier_name(interaction, interaction.current_tier_level),
            originator=interaction.originator,
            source_agent=interaction.source_agent,
            question=interaction.question,
            action_metadata={"reason": reason},
        )
        await self._emit("hitl.interaction.cancelled", event, interaction=interaction)
        return True

    # ------------------------------------------------------------------
    # Consensus
    # ------------------------------------------------------------------

    @classmethod
    def _validate_response(
        cls,
        interaction: HumanInteraction,
        response: HumanResponse,
    ) -> bool:
        """Check that the response type is compatible with the interaction.

        Channels may translate interaction types (e.g. Telegram renders
        forms as free_text), so we allow compatible type pairs.
        """
        expected = interaction.interaction_type.value
        actual = response.response_type.value
        compatible = cls._COMPATIBLE_TYPES.get(expected, {expected})
        return actual in compatible

    @staticmethod
    def _evaluate_consensus(
        interaction: HumanInteraction,
        responses: List[HumanResponse],
    ) -> tuple[bool, Any]:
        """Determine whether consensus has been reached."""
        total_expected = max(len(interaction.target_humans), 1)
        total_received = len(responses)
        mode = interaction.consensus_mode

        if mode == ConsensusMode.FIRST_RESPONSE:
            return True, responses[0].value

        if mode == ConsensusMode.ALL_REQUIRED:
            if total_received < total_expected:
                return False, None
            values = [r.value for r in responses]
            unique = {_stable_key(v) for v in values}
            if len(unique) == 1:
                return True, values[0]
            return True, {"conflict": True, "responses": values}

        if mode == ConsensusMode.MAJORITY:
            threshold = total_expected // 2 + 1
            if total_received < threshold:
                return False, None
            winner_value, count = HumanInteractionManager._tally(responses)
            if count >= threshold:
                return True, winner_value
            # Below threshold — wait unless everyone has voted, in which
            # case it is a tie that will never break: emit a conflict result.
            if total_received >= total_expected:
                return True, {
                    "conflict": True,
                    "responses": [r.value for r in responses],
                }
            return False, None

        if mode == ConsensusMode.QUORUM:
            # At least half responded, and majority among those.
            if total_received < max(total_expected // 2, 1):
                return False, None
            winner_value, count = HumanInteractionManager._tally(responses)
            if count > total_received // 2:
                return True, winner_value
            # Strict-majority tie. Keep waiting if more votes can arrive,
            # else surface the deadlock as a conflict result.
            if total_received >= total_expected:
                return True, {
                    "conflict": True,
                    "responses": [r.value for r in responses],
                }
            return False, None

        return False, None

    @staticmethod
    def _tally(responses: List[HumanResponse]) -> tuple[Any, int]:
        """Return (winner_value, vote_count) for the most-voted response."""
        key_to_value: Dict[str, Any] = {}
        vote_keys: List[str] = []
        for r in responses:
            k = _stable_key(r.value)
            key_to_value[k] = r.value
            vote_keys.append(k)
        winner_key, count = Counter(vote_keys).most_common(1)[0]
        return key_to_value[winner_key], count

    # ------------------------------------------------------------------
    # Timeout & escalation
    # ------------------------------------------------------------------

    @staticmethod
    def _build_timeout_result(
        interaction: HumanInteraction,
    ) -> InteractionResult:
        """Build an InteractionResult for a timed-out interaction."""
        if interaction.timeout_action == TimeoutAction.DEFAULT:
            return InteractionResult(
                interaction_id=interaction.interaction_id,
                status=InteractionStatus.COMPLETED,
                consolidated_value=interaction.default_response,
                timed_out=True,
            )
        return InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.TIMEOUT,
            timed_out=True,
        )

    async def _handle_timeout(self, interaction: HumanInteraction, channel: str) -> None:
        """Wait for the timeout period, then apply the configured action.

        Works for both long-polling and suspend/resume modes — the action
        helpers (``_escalate_to_next_tier``, ``_retry``, ``_finish_with_timeout``)
        fall back to ``_trigger_rehydration`` when no future is registered.
        """
        await asyncio.sleep(interaction.timeout)
        try:
            await self._apply_timeout(interaction, channel)
        except Exception as exc:
            # This timer is the waiter's only deadline: surface the failure.
            self.logger.exception("Timeout handling failed for interaction %s", interaction.interaction_id)
            newer_timer = self._timeout_tasks.pop(interaction.interaction_id, None)
            if newer_timer is not None and newer_timer is not asyncio.current_task():
                newer_timer.cancel()
            future = self._pending_futures.pop(interaction.interaction_id, None)
            if future is not None and not future.done():
                future.set_exception(exc)

    async def _apply_timeout(self, interaction: HumanInteraction, channel: str) -> None:
        """Apply the timeout action to the current state, retrying lost commits."""
        for attempt in range(3):
            # If a result has already been persisted, nothing to do.
            if await self.get_result(interaction.interaction_id) is not None:
                await self._reconcile_local_waiter(interaction.interaction_id)
                return
            latest = await self._load_interaction(interaction.interaction_id)
            if latest is None:
                snapshot = interaction
            elif latest.current_tier_level != interaction.current_tier_level:
                return  # the newer tier owns its own deadline
            else:
                # Votes and delivery outcomes move the revision after dispatch.
                snapshot = latest.model_copy(update={"timeout_action": interaction.timeout_action})
            try:
                await self._run_timeout_action(snapshot, channel)
                return
            except HitlTransitionConflict:
                if attempt == 2:
                    raise

    async def _run_timeout_action(self, interaction: HumanInteraction, channel: str) -> None:
        """Execute the configured timeout action on one state snapshot."""
        action = interaction.timeout_action

        if action == TimeoutAction.ESCALATE:
            if interaction.policy:
                await self._escalate_to_next_tier(interaction, channel, cause="timeout")
            else:
                await self._escalate(interaction, channel)
            return

        if action == TimeoutAction.RETRY:
            await self._retry(interaction, channel)
            return

        # CANCEL or DEFAULT — resolve future if present, else publish event.
        result = self._build_timeout_result(interaction)
        result.tier_level = interaction.current_tier_level
        terminal_events: list[HitlLifecycleEvent] = []
        causation_id: str | None = None
        if self._tier_name(interaction, interaction.current_tier_level) is not None:
            timed_out = self._tier_timed_out_event(interaction)
            terminal_events.append(timed_out)
            causation_id = timed_out.event_id
        terminal_event = self._terminal_event(
            interaction=interaction,
            result=result,
            causation_id=causation_id,
            actor_id="timeout",
            cause="timeout",
        )
        terminal_events.append(terminal_event)
        if not await self._persist_result(result, interaction=interaction, events=terminal_events):
            await self._reconcile_local_waiter(interaction.interaction_id)
            return

        future = self._pending_futures.pop(interaction.interaction_id, None)
        if future is not None and not future.done():
            future.set_result(result)
        else:
            await self._trigger_rehydration(interaction, result)

    async def _escalate_to_next_tier(
        self,
        interaction: HumanInteraction,
        channel: str,
        cause: str = "timeout",
        _depth: int = 0,
        source_advance_emitted: bool = False,
        actor_id: str | None = None,
        response: HumanResponse | None = None,
        _conflicts: int = 0,
    ) -> None:
        """Move the interaction to the next applicable tier in its policy.

        Handles:
        - Severity / business-hours skip at tier-entry (also on advance).
        - Action failure: advances to the next tier instead of silently
          resolving with empty metadata.
        - Depth guard: aborts after traversing all tiers to prevent runaway
          recursion.

        Args:
            interaction: The current interaction.
            channel: The originating channel name (used as fallback).
            cause: Why we are advancing — one of ``"timeout"``,
                ``"reject"``, ``"business_hours_off"``, ``"action_failed"``.
            _depth: Internal recursion depth counter (DO NOT pass externally).
            source_advance_emitted: The caller already reported this departure
                from the source tier, so an off-hours skip must not deliver a
                second tier callback for it.
            actor_id: Authenticated actor for a manual transition.
            response: Accepted response that requested manual escalation.
        """
        if not interaction.policy or not interaction.policy.tiers:
            self.logger.warning(
                "Cannot escalate interaction %s: no policy tiers defined.",
                interaction.interaction_id,
            )
            await self._finish_chain(
                interaction,
                emit_exhausted=True,
                response=response,
                actor_id=actor_id,
                cause=cause,
                tier_timed_out=cause == "timeout",
            )
            return

        max_depth = len(interaction.policy.tiers)
        if _depth >= max_depth:
            self.logger.warning(
                "Escalation depth limit (%d) reached for interaction %s; " "terminating chain.",
                max_depth,
                interaction.interaction_id,
            )
            await self._finish_chain(
                interaction,
                emit_exhausted=True,
                response=response,
                actor_id=actor_id,
                cause=cause,
                tier_timed_out=cause == "timeout",
            )
            return

        source_level = interaction.current_tier_level
        manual_step = cause == "reject" and _depth == 0

        next_level = interaction.current_tier_level + 1
        next_tier = next((t for t in interaction.policy.tiers if t.level == next_level), None)

        if not next_tier:
            self.logger.info(
                "Level %d reached for interaction %s. No more tiers.",
                interaction.current_tier_level,
                interaction.interaction_id,
            )
            await self._finish_chain(
                interaction,
                emit_exhausted=True,
                response=response,
                actor_id=actor_id,
                cause=cause,
                tier_timed_out=cause == "timeout",
                departure_cause=cause if _depth == 0 and cause in ("reject", "timeout") else None,
            )
            return

        # Check business hours at tier-entry time
        now = datetime.now(timezone.utc)
        if next_tier.business_hours is not None and not next_tier.business_hours.contains(now):
            self.logger.info(
                "Tier %d (%s) is off-hours for interaction %s; skipping.",
                next_level,
                next_tier.name,
                interaction.interaction_id,
            )
            before = interaction.model_copy(deep=True)
            events: list[HitlLifecycleEvent] = []
            causation_id: str | None = None
            if cause == "timeout" and self._tier_name(interaction, source_level) is not None:
                timed_out = self._tier_timed_out_event(interaction)
                events.append(timed_out)
                causation_id = timed_out.event_id
            if manual_step and response is not None:
                receipt_id = self._response_event_id(response, "hitl.response.received")
                escalated = self._response_event(
                    interaction=interaction,
                    response=response,
                    event_name="hitl.response.escalated",
                    tier_level=source_level,
                    channel=channel,
                    recipient=response.respondent,
                    causation_id=receipt_id,
                )
                events.append(escalated)
                causation_id = escalated.event_id
            advanced = self._tier_advance_event(
                interaction=interaction,
                from_level=source_level,
                to_level=next_level,
                cause=cause,
                actor_id=actor_id,
                causation_id=causation_id,
                skipped=True,
            )
            events.append(advanced)
            after = interaction.model_copy(
                deep=True,
                update={"current_tier_level": next_level, "status": InteractionStatus.ESCALATED},
            )
            journal = await self.get_event_journal()
            try:
                await journal.commit_progress(
                    before=before,
                    after=after,
                    responses=[],
                    events=events,
                    ttl=self._compute_ttl(after),
                )
            except HitlTransitionConflict:
                latest = await self._retry_lost_transition(
                    interaction.interaction_id, source_level, response, _conflicts
                )
                if latest is None:
                    return
                await self._escalate_to_next_tier(
                    latest,
                    channel,
                    cause=cause,
                    _depth=_depth,
                    source_advance_emitted=source_advance_emitted,
                    actor_id=actor_id,
                    response=response,
                    _conflicts=_conflicts + 1,
                )
                return
            interaction = after
            self._spawn(
                self._update_prompts(
                    interaction.interaction_id,
                    PromptState.ESCALATED,
                    tier_level=source_level,
                )
            )
            await self._emit(
                "hitl.tier.advanced",
                HitlTierAdvancedEvent(
                    interaction_id=interaction.interaction_id,
                    policy_id=interaction.policy_id,
                    from_level=source_level,
                    to_level=next_level,
                    cause=cause,
                ),
                interaction=None if source_advance_emitted else interaction,
            )
            await self._escalate_to_next_tier(
                interaction,
                channel,
                cause="business_hours_off",
                _depth=_depth + 1,
                actor_id=actor_id,
                response=None,
            )
            return

        # 1. Commit state and evidence before actions or dispatch.
        before = interaction.model_copy(deep=True)
        transition_events: list[HitlLifecycleEvent] = []
        causation_id = None
        if cause == "timeout" and self._tier_name(interaction, source_level) is not None:
            timed_out = self._tier_timed_out_event(interaction)
            transition_events.append(timed_out)
            causation_id = timed_out.event_id
        if manual_step and response is not None:
            receipt_id = self._response_event_id(response, "hitl.response.received")
            escalated = self._response_event(
                interaction=interaction,
                response=response,
                event_name="hitl.response.escalated",
                tier_level=source_level,
                channel=channel,
                recipient=response.respondent,
                causation_id=receipt_id,
            )
            transition_events.append(escalated)
            causation_id = escalated.event_id
        advanced = self._tier_advance_event(
            interaction=interaction,
            from_level=source_level,
            to_level=next_level,
            cause=cause,
            actor_id=actor_id,
            causation_id=causation_id,
        )
        transition_events.append(advanced)
        transition_events.append(
            self._tier_entered_event(
                interaction=interaction,
                tier_level=next_level,
                cause=cause,
                causation_id=advanced.event_id,
            )
        )
        after_updates: dict[str, Any] = {
            "current_tier_level": next_level,
            "status": InteractionStatus.ESCALATED,
        }
        if next_tier.action_type == EscalationActionType.INTERACT:
            after_updates.update(
                target_humans=next_tier.target_humans,
                timeout=next_tier.timeout,
                channel=next_tier.channel_type or channel,
            )
        after = interaction.model_copy(deep=True, update=after_updates)
        journal = await self.get_event_journal()
        try:
            await journal.commit_progress(
                before=before,
                after=after,
                responses=[],
                events=transition_events,
                ttl=self._compute_ttl(after),
            )
        except HitlTransitionConflict:
            latest = await self._retry_lost_transition(interaction.interaction_id, source_level, response, _conflicts)
            if latest is None:
                return
            await self._escalate_to_next_tier(
                latest,
                channel,
                cause=cause,
                _depth=_depth,
                source_advance_emitted=source_advance_emitted,
                actor_id=actor_id,
                response=response,
                _conflicts=_conflicts + 1,
            )
            return
        interaction = after
        self._spawn(
            self._update_prompts(
                interaction.interaction_id,
                PromptState.ESCALATED,
                tier_level=source_level,
            )
        )

        timeout_task = self._timeout_tasks.pop(interaction.interaction_id, None)
        if timeout_task and not timeout_task.done() and timeout_task is not asyncio.current_task():
            timeout_task.cancel()

        await self._emit(
            "hitl.tier.advanced",
            HitlTierAdvancedEvent(
                interaction_id=interaction.interaction_id,
                policy_id=interaction.policy_id,
                from_level=source_level,
                to_level=next_level,
                cause=cause,
            ),
            interaction=None if source_advance_emitted else interaction,
        )

        await self._emit(
            "hitl.tier.entered",
            HitlTierEnteredEvent(
                interaction_id=interaction.interaction_id,
                policy_id=interaction.policy_id,
                tier_level=next_level,
                cause=cause,
            ),
            interaction=interaction,
        )
        self.logger.info(
            "Interaction %s entering tier %d (%s), cause=%s",
            interaction.interaction_id,
            next_level,
            next_tier.name,
            cause,
        )

        # 2. Execute Action if needed
        action_metadata: Dict[str, Any] = {}
        action_failed = False

        if next_tier.action_type in self._actions:
            action = self._actions[next_tier.action_type]
            if next_tier.action_type == EscalationActionType.NOTIFY and interaction.policy_id in self._policy_actions:
                action = self._policy_actions[interaction.policy_id]
            action_kind = str(next_tier.action_type.value)
            journal = await self.get_event_journal()
            action_before = await journal.append(
                self._tier_action_event(
                    interaction=interaction,
                    event_name="hitl.tier.action_before",
                    tier_level=next_level,
                    action_kind=action_kind,
                    causation_id=transition_events[-1].event_id,
                    recipients=next_tier.target_humans or [],
                )
            )
            try:
                action_metadata = await action.execute(interaction, next_tier)
            except Exception as exc:
                action_failed = True
                self.logger.exception(
                    "Action %s raised for interaction %s; advancing to next tier.",
                    next_tier.action_type,
                    interaction.interaction_id,
                )
                await journal.append(
                    self._tier_action_event(
                        interaction=interaction,
                        event_name="hitl.tier.action_failed",
                        tier_level=next_level,
                        action_kind=action_kind,
                        causation_id=action_before.event_id,
                        error=type(exc).__name__,
                    )
                )
                await self._emit(
                    "hitl.tier.action_failed",
                    HitlTierActionFailedEvent(
                        interaction_id=interaction.interaction_id,
                        policy_id=interaction.policy_id,
                        tier_level=next_level,
                        kind=action_kind,
                        reason=str(exc),
                    ),
                    interaction=interaction,
                )
            else:
                action_kind = str(action_metadata.get("kind", action_kind))
                if action_metadata.get("error"):
                    action_failed = True
                    self.logger.warning(
                        "Action %s returned error=True for interaction %s; advancing.",
                        next_tier.action_type,
                        interaction.interaction_id,
                    )
                    await journal.append(
                        self._tier_action_event(
                            interaction=interaction,
                            event_name="hitl.tier.action_failed",
                            tier_level=next_level,
                            action_kind=action_kind,
                            causation_id=action_before.event_id,
                            error="reported_error",
                        )
                    )
                    await self._emit(
                        "hitl.tier.action_failed",
                        HitlTierActionFailedEvent(
                            interaction_id=interaction.interaction_id,
                            policy_id=interaction.policy_id,
                            tier_level=next_level,
                            kind=action_kind,
                            reason=str(action_metadata.get("message", "error=True")),
                        ),
                        interaction=interaction,
                    )
                else:
                    await journal.append(
                        self._tier_action_event(
                            interaction=interaction,
                            event_name="hitl.tier.action_executed",
                            tier_level=next_level,
                            action_kind=action_kind,
                            causation_id=action_before.event_id,
                        )
                    )
                    await self._emit(
                        "hitl.tier.action_executed",
                        HitlTierActionExecutedEvent(
                            interaction_id=interaction.interaction_id,
                            policy_id=interaction.policy_id,
                            tier_level=next_level,
                            kind=action_kind,
                            action_metadata=action_metadata,
                        ),
                        interaction=interaction,
                    )

        # 3a. Action failed → advance to next tier instead of resolving with empty metadata
        if action_failed:
            await self._escalate_to_next_tier(
                interaction,
                channel,
                cause="action_failed",
                _depth=_depth + 1,
            )
            return

        # 3b. Re-dispatch or resolve at this tier
        if next_tier.action_type == EscalationActionType.INTERACT:
            # Apply new timeout BEFORE dispatch so the persisted blob is
            # consistent if we crash between dispatch and task scheduling.
            # Register the timeout task BEFORE dispatch to close the race
            # window where a human responds before the task is registered.
            self._timeout_tasks[interaction.interaction_id] = asyncio.create_task(
                self._handle_timeout(interaction, channel)
            )

            # Persist the new routing first: dispatch only stores state after a
            # delivery is accepted, and a failed tier must still be visible.
            tier_channel = next_tier.channel_type or channel
            await self._dispatch_to_channel(interaction, tier_channel)

            # Keep the requesting user informed that their case moved to the
            # next reviewer. Fire-and-forget so network I/O cannot block the
            # escalation path or orphan the timeout task.
            self._spawn(
                self._notify_originator(
                    interaction,
                    self._build_user_escalation_message(interaction, next_tier, "interact"),
                )
            )
        else:
            # For non-INTERACT actions (like TICKET, NOTIFY), resume agent immediately
            # as per fire-and-forget policy.
            self.logger.info(
                "Escalated to Tier %d (%s) for interaction %s. " "Resuming agent with action metadata.",
                next_level,
                next_tier.name,
                interaction.interaction_id,
            )
            result = InteractionResult(
                interaction_id=interaction.interaction_id,
                status=InteractionStatus.COMPLETED,
                tier_level=next_level,
                escalated=True,
                action_metadata=action_metadata,
            )
            terminal_event = self._terminal_event(
                interaction=interaction,
                result=result,
                actor_id="human_interaction_manager",
                cause="action_completed",
            )
            if not await self._persist_result(result, interaction=interaction, events=[terminal_event]):
                await self._reconcile_local_waiter(interaction.interaction_id)
                return

            future = self._pending_futures.pop(interaction.interaction_id, None)
            if future is not None and not future.done():
                future.set_result(result)
            else:
                # Suspend/resume mode — publish event for Orchestrator
                await self._trigger_rehydration(interaction, result)
            # Tell the user we have handed the case off to the responsibles.
            # Fire-and-forget so network I/O cannot delay agent resumption.
            self._spawn(
                self._notify_originator(
                    interaction,
                    self._build_user_escalation_message(interaction, next_tier, "notify"),
                )
            )

    # ------------------------------------------------------------------
    # Originator (requesting user) notifications
    # ------------------------------------------------------------------

    def _build_user_escalation_message(
        self,
        interaction: HumanInteraction,
        tier: Optional[Any],
        landed: str,
    ) -> str:
        """Build the status message shown to the requesting user.

        Args:
            interaction: The interaction being escalated.
            tier: The tier just entered (``None`` for chain exhaustion).
            landed: ``"interact"`` (escalated to another reviewer),
                ``"notify"`` (handed off via NOTIFY/TICKET), or
                ``"exhausted"`` (no decision reached).

        Returns:
            A user-facing status string. A NOTIFY tier may override the text
            via ``action_metadata["user_message"]``.
        """
        name = getattr(tier, "name", "") or ""
        if tier is not None:
            override = (tier.action_metadata or {}).get("user_message")
            if override:
                return str(override)
        if landed == "interact":
            return f"Tu solicitud fue escalada a {name}. Por favor espera un " "momento mientras la revisan."
        if landed == "notify":
            suffix = f" ({name})" if name else ""
            return f"Hemos notificado a los responsables{suffix}. Te avisaremos " "en cuanto haya una decisión."
        return (
            "No recibimos una respuesta a tiempo; tu solicitud sigue "
            "pendiente de revisión y te avisaremos cuando se resuelva."
        )

    def _build_user_decision_message(
        self, interaction: HumanInteraction, approved: Optional[bool], comment: Optional[str] = None
    ) -> str:
        """Build the final requester notice for an approval decision.

        The deciding tier may override the default text through its
        ``action_metadata`` using ``approved_message``, ``rejected_message``,
        or ``conflict_message``. A tier override containing ``{comment}`` gets it substituted
        (``str.replace``, never ``str.format``); otherwise `` Motivo: <comment>`` is appended when
        ``interaction.notify_comment`` is set and a comment exists (FEAT-996).
        """
        key, default = {
            True: ("approved_message", "Tu solicitud fue aprobada."),
            False: ("rejected_message", "Tu solicitud fue rechazada."),
            None: ("conflict_message", "No se alcanzó un consenso sobre tu solicitud."),
        }[approved]
        policy = interaction.policy
        tier = (
            next((item for item in policy.tiers if item.level == interaction.current_tier_level), None)
            if policy is not None
            else None
        )
        override = (tier.action_metadata or {}).get(key) if tier is not None else None
        if override and "{comment}" in str(override):
            return str(override).replace("{comment}", comment or "")
        message = str(override) if override else default
        if interaction.notify_comment and comment:
            message = f"{message} Motivo: {comment}"
        return message

    async def _notify_originator(self, interaction: HumanInteraction, message: str) -> None:
        """Best-effort status notification to the requesting end-user.

        Resolves ``interaction.notify_channel`` to either a registered
        :class:`HumanChannel` (an in-conversation notice) or an async-notify
        provider (an out-of-band email/SMS/Telegram notice). Delivery failures
        become durable ``notification.failed`` evidence; mandatory journal
        failures still propagate before another external effect is authorized.
        """
        channel_name = interaction.notify_channel
        if not channel_name or not message:
            return
        recipient = interaction.notify_recipient or interaction.originator
        if not recipient:
            self.logger.debug(
                "notify_originator: no recipient for interaction %s",
                interaction.interaction_id,
            )
            return

        journal = await self.get_event_journal()
        before = await journal.append(
            self._notification_event(
                interaction=interaction,
                event_name="hitl.notification.before",
                channel=channel_name,
                recipient=recipient,
            )
        )

        error: str | None = None
        # 1) In-conversation path — a registered HumanChannel.
        channel = self.channels.get(channel_name)
        if channel is not None:
            try:
                if await channel.send_notification(recipient, message) is False:
                    error = "not_accepted"
            except Exception as exc:
                error = type(exc).__name__
                self.logger.exception(
                    "notify_originator: HumanChannel %r failed for interaction %s",
                    channel_name,
                    interaction.interaction_id,
                )
        else:
            # 2) Out-of-band path — treat the name as an async-notify provider.
            try:
                await self._send_async_notify(
                    channel_name,
                    recipient,
                    message,
                    interaction.notify_provider_options,
                )
            except Exception as exc:
                error = type(exc).__name__
                self.logger.exception(
                    "notify_originator: async-notify provider %r failed for " "interaction %s",
                    channel_name,
                    interaction.interaction_id,
                )

        await journal.append(
            self._notification_event(
                interaction=interaction,
                event_name="hitl.notification.failed" if error is not None else "hitl.notification.sent",
                channel=channel_name,
                recipient=recipient,
                causation_id=before.event_id,
                error=error,
            )
        )

    async def _send_async_notify(
        self,
        provider: str,
        recipient: str,
        message: str,
        provider_options: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Send a single message to *recipient* via an async-notify provider.

        Args:
            provider: async-notify provider name (e.g. ``"email"``, ``"telegram"``).
            recipient: Address/ID of the recipient on the given provider.
            message: Plain-text message body.
            provider_options: Optional connection kwargs (hostname, port, token…)
                forwarded verbatim to the async-notify provider constructor.
                Must NOT contain secrets persisted anywhere — supply from env vars.
        """
        from notify import Notify  # lazy: optional dependency
        from .actions.backends.notify_provider import build_recipients

        provider = provider.lower()
        recipients = build_recipients(provider, [recipient])
        sender = Notify(provider, **(provider_options or {}))
        async with sender as conn:
            await conn.send(recipient=recipients, message=message)

    async def _finish_with_timeout(
        self,
        interaction: HumanInteraction,
        *,
        emit_exhausted: bool = False,
        response: HumanResponse | None = None,
        actor_id: str | None = None,
    ) -> None:
        """Claim and resolve a timeout, optionally emitting chain exhaustion.

        Losing attempts reconcile their local waiter and leave terminal side
        effects to the worker that successfully persisted the result.
        """
        await self._finish_chain(
            interaction,
            emit_exhausted=emit_exhausted,
            response=response,
            actor_id=actor_id,
            cause="timeout",
            tier_timed_out=response is None,
        )

    async def _finish_chain(
        self,
        interaction: HumanInteraction,
        *,
        emit_exhausted: bool,
        response: HumanResponse | None,
        actor_id: str | None,
        cause: str,
        tier_timed_out: bool,
        departure_cause: str | None = None,
    ) -> None:
        """Claim a terminal chain result with evidence for its actual cause.

        ``departure_cause`` asks the winner to also deliver the legacy
        ``hitl.tier.advanced`` emission for leaving the last tier.
        """
        result = self._build_timeout_result(interaction)
        result.tier_level = interaction.current_tier_level
        terminal_events: list[HitlLifecycleEvent] = []
        causation_id: str | None = None
        if response is not None:
            escalated = self._response_event(
                interaction=interaction,
                response=response,
                event_name="hitl.response.escalated",
                tier_level=interaction.current_tier_level,
                channel=interaction.channel,
                recipient=response.respondent,
                causation_id=self._response_event_id(response, "hitl.response.received"),
            )
            terminal_events.append(escalated)
            causation_id = escalated.event_id
        elif tier_timed_out and self._tier_name(interaction, interaction.current_tier_level) is not None:
            timed_out = self._tier_timed_out_event(interaction)
            terminal_events.append(timed_out)
            causation_id = timed_out.event_id
        if emit_exhausted:
            exhausted = self._chain_exhausted_event(interaction, causation_id=causation_id)
            terminal_events.append(exhausted)
            causation_id = exhausted.event_id
        terminal_event = self._terminal_event(
            interaction=interaction,
            result=result,
            causation_id=causation_id,
            actor_kind="human" if actor_id else "system",
            actor_id=actor_id or ("timeout" if tier_timed_out else "human_interaction_manager"),
            cause="chain_exhausted" if emit_exhausted else cause,
        )
        terminal_events.append(terminal_event)
        if not await self._persist_result(result, interaction=interaction, events=terminal_events):
            await self._reconcile_local_waiter(interaction.interaction_id)
            return

        # Unblock the waiting agent FIRST — do not let notification I/O
        # (which can hang for tens of seconds on a slow SMTP server) delay
        # the caller that is awaiting this future.
        future = self._pending_futures.pop(interaction.interaction_id, None)
        if future is not None and not future.done():
            future.set_result(result)
        else:
            await self._trigger_rehydration(interaction, result)

        # The resolved waiter may cancel the very timer task running this method,
        # so the winner's remaining effects run in their own task.
        await asyncio.shield(self._spawn(self._run_timeout_effects(interaction, emit_exhausted, departure_cause)))

    async def _run_timeout_effects(
        self,
        interaction: HumanInteraction,
        emit_exhausted: bool,
        departure_cause: str | None,
    ) -> None:
        """Emit the final departure and exhaustion, then schedule the requester notice."""
        if departure_cause is not None:
            await self._emit(
                "hitl.tier.advanced",
                HitlTierAdvancedEvent(
                    interaction_id=interaction.interaction_id,
                    policy_id=interaction.policy_id,
                    from_level=interaction.current_tier_level,
                    to_level=interaction.current_tier_level + 1,
                    cause=departure_cause,
                ),
                interaction=interaction,
            )
        if emit_exhausted:
            await self._emit(
                "hitl.chain.exhausted",
                HitlChainExhaustedEvent(
                    interaction_id=interaction.interaction_id,
                    policy_id=interaction.policy_id,
                ),
                interaction=interaction,
            )

        # Final courtesy notice to the requesting user — fire-and-forget so
        # network latency cannot affect the already-resolved future.
        self._spawn(
            self._notify_originator(
                interaction,
                self._build_user_escalation_message(interaction, None, "exhausted"),
            )
        )

    async def _escalate(self, interaction: HumanInteraction, channel: str) -> None:
        """Escalate to alternate humans when the primary target times out."""
        if not interaction.escalation_targets:
            # No escalation targets — treat as timeout/cancel
            result = self._build_timeout_result(interaction)
            result.tier_level = interaction.current_tier_level
            terminal_events: list[HitlLifecycleEvent] = []
            causation_id: str | None = None
            if self._tier_name(interaction, interaction.current_tier_level) is not None:
                timed_out = self._tier_timed_out_event(interaction)
                terminal_events.append(timed_out)
                causation_id = timed_out.event_id
            terminal_event = self._terminal_event(
                interaction=interaction,
                result=result,
                causation_id=causation_id,
                actor_id="timeout",
                cause="timeout",
            )
            terminal_events.append(terminal_event)
            if not await self._persist_result(result, interaction=interaction, events=terminal_events):
                await self._reconcile_local_waiter(interaction.interaction_id)
                return
            future = self._pending_futures.pop(interaction.interaction_id, None)
            if future is not None and not future.done():
                future.set_result(result)
            else:
                await self._trigger_rehydration(interaction, result)
            return

        original_future = self._pending_futures.pop(interaction.interaction_id, None)

        escalated = HumanInteraction(
            interaction_id=str(uuid4()),
            correlation_id=interaction.correlation_id,
            source_message_id=interaction.source_message_id,
            source_message_received_at=interaction.source_message_received_at,
            session_id=interaction.session_id,
            question=interaction.question,
            context=(
                f"{interaction.context or ''}\n\n"
                f"⚠️ Escalated: original recipients "
                f"({', '.join(interaction.target_humans)}) "
                f"did not respond within the time limit."
            ).strip(),
            interaction_type=interaction.interaction_type,
            options=interaction.options,
            form_schema=interaction.form_schema,
            default_response=interaction.default_response,
            target_humans=interaction.escalation_targets,
            consensus_mode=interaction.consensus_mode,
            timeout=interaction.timeout,
            timeout_action=TimeoutAction.CANCEL,  # prevent infinite escalation
            source_agent=interaction.source_agent,
            source_flow=interaction.source_flow,
            source_node=interaction.source_node,
        )

        interaction.status = InteractionStatus.ESCALATED
        await self._update_status(interaction)

        # Recursive call — the escalated interaction gets its own timeout
        try:
            escalated_result = await self.request_human_input(
                escalated,
                channel=channel,
            )
        except Exception as exc:
            if original_future is not None and not original_future.done():
                original_future.set_exception(exc)
            raise

        # Forward escalated result to the original caller
        escalated_result.escalated = True
        parent_result = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=escalated_result.status,
            responses=escalated_result.responses,
            consolidated_value=escalated_result.consolidated_value,
            timed_out=escalated_result.timed_out,
            escalated=True,
            tier_level=interaction.current_tier_level,
        )
        terminal_event = self._terminal_event(
            interaction=interaction,
            result=parent_result,
            actor_id="human_interaction_manager",
            cause="legacy_escalation",
        )
        if not await self._persist_result(parent_result, interaction=interaction, events=[terminal_event]):
            stored_result = await self.get_result(interaction.interaction_id)
            if original_future is not None and not original_future.done():
                if stored_result is not None:
                    original_future.set_result(stored_result)
                else:
                    self.logger.error(
                        "HITL %s: terminal claim lost but no stored result (storage inconsistency)",
                        interaction.interaction_id,
                    )
            return
        if original_future is not None and not original_future.done():
            original_future.set_result(escalated_result)
        else:
            # Original was in suspend mode
            await self._trigger_rehydration(interaction, escalated_result)

    async def _retry(self, interaction: HumanInteraction, channel: str) -> None:
        """Re-send the interaction to the same targets with a fresh timeout.

        Replaces the current timeout task so that the retry has its own
        deadline. Only retries once — subsequent timeout falls back to CANCEL.
        """
        retry_interaction = interaction.model_copy(update={"timeout_action": TimeoutAction.CANCEL})
        if self._tier_name(interaction, interaction.current_tier_level) is not None:
            journal = await self.get_event_journal()
            await journal.commit_progress(
                before=interaction.model_copy(deep=True),
                after=retry_interaction,
                responses=None,
                events=[self._tier_timed_out_event(interaction)],
                ttl=self._compute_ttl(retry_interaction),
            )

        # Re-dispatch
        await self._dispatch_to_channel(retry_interaction, channel)

        # Replace the timeout task with a new one
        old_task = self._timeout_tasks.pop(interaction.interaction_id, None)
        if old_task and not old_task.done():
            old_task.cancel()

        new_task = asyncio.create_task(self._handle_timeout(retry_interaction, channel))
        self._timeout_tasks[interaction.interaction_id] = new_task

    # ------------------------------------------------------------------
    # Rehydration (suspend/resume)
    # ------------------------------------------------------------------

    async def _trigger_rehydration(
        self,
        interaction: HumanInteraction,
        result: InteractionResult,
    ) -> None:
        """Publish a completion event for the suspend/resume pattern."""
        try:
            redis = await self._get_redis()
            await redis.publish(
                "hitl:completed",
                json.dumps(
                    {
                        "interaction_id": interaction.interaction_id,
                        "source_agent": interaction.source_agent,
                        "source_flow": interaction.source_flow,
                        "source_node": interaction.source_node,
                        "correlation_id": interaction.correlation_id,
                        "source_message_id": interaction.source_message_id,
                        "source_message_received_at": (
                            interaction.source_message_received_at.isoformat()
                            if interaction.source_message_received_at is not None
                            else None
                        ),
                        "session_id": interaction.session_id,
                    }
                ),
            )
        except Exception:
            self.logger.exception(
                "Failed to publish rehydration event for %s",
                interaction.interaction_id,
            )

    # ------------------------------------------------------------------
    # Public introspection helpers
    # ------------------------------------------------------------------

    def has_pending(self, interaction_id: str) -> bool:
        """Return True if there is an active pending future for this interaction.

        Provides a public interface to check pending state without callers
        reaching into ``_pending_futures`` directly (Issue 10).

        Args:
            interaction_id: UUID of the interaction to check.

        Returns:
            ``True`` when a non-done future exists for ``interaction_id``,
            ``False`` otherwise.
        """
        fut = self._pending_futures.get(interaction_id)
        return fut is not None and not fut.done()

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    async def close(self) -> None:
        """Release resources."""
        # Cancel timeout tasks
        for task in self._timeout_tasks.values():
            if not task.done():
                task.cancel()
        self._timeout_tasks.clear()

        # Cancel pending futures
        for future in self._pending_futures.values():
            if not future.done():
                future.cancel()
        self._pending_futures.clear()

        # Let audit callbacks and requester notices finish while channels are still open.
        await self._drain_detached_tasks(_CLOSE_DRAIN_TIMEOUT)

        # Close registered channels (releases per-channel resources like transcribers)
        for name, channel in self.channels.items():
            if hasattr(channel, "close"):
                try:
                    await channel.close()
                except Exception as exc:
                    self.logger.debug("Error closing channel %s: %s", name, exc)
        self.channels.clear()

        # Close Redis
        if self._redis is not None:
            await self._redis.close()
            self._redis = None
