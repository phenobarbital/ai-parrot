"""
Teams HITL Human Channel for AI-Parrot.

Implements the full :class:`~parrot.human.channels.base.HumanChannel` contract
for Microsoft Teams, enabling the Human-in-the-Loop engine to deliver
interactions (approvals, free-text questions, forms, polls, etc.) to
managers/humans via Teams private 1:1 chats.

The channel uses a dedicated HITL bot identity (separate from the
conversational MSTeamsAgentWrapper identity) and relies on:

- :class:`~parrot.integrations.msteams.graph.GraphClient` — email→AAD resolution.
- :class:`~parrot.integrations.msteams.proactive.ProactiveMessenger` — warm/cold
  proactive 1:1 bootstrap.
- :class:`~parrot.integrations.msteams.hitl_cards.TeamsCardRenderer` — per-
  InteractionType Adaptive Card rendering.
- Redis — ConversationReference + sent-activity maps.

See ``parrot/human/channels/telegram.py`` for the reference implementation
and ``sdd/specs/hitl-teams-channel.spec.md`` for the full spec.

Inbound demux:
    The channel's :meth:`TeamsHumanChannel.on_turn` webhook handler inspects
    every incoming activity.  When ``activity.value.get("hitl") is True`` the
    activity is treated as a card-submit response; ``respondent`` is taken from
    the BF-validated ``activity.from_property.aad_object_id`` (never from the
    card payload) and a :class:`~parrot.human.models.HumanResponse` is built
    and dispatched to the stored ``_response_callback``.

Security:
    ``respondent`` identity always comes from the Bot Framework validated
    activity ``from_property.aad_object_id`` — the card payload is untrusted.

Late-reply handling:
    If a ``hitl:result:{interaction_id}`` tombstone key exists in Redis, the
    card submit was received after the interaction expired.  Submissions with
    delivery provenance still invoke the response callback so the manager can
    durably record the ignored receipt before an in-thread acknowledgment is
    sent.  Legacy submissions without delivery provenance retain the existing
    acknowledgment-only behavior because their originating delivery is
    ambiguous.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from http import HTTPStatus
from typing import Any, Dict, Optional
from weakref import WeakValueDictionary

from navconfig import config as navconfig
from pydantic import BaseModel, Field, field_validator, model_validator

from aiohttp import web
from botbuilder.core import CardFactory, MessageFactory, TurnContext
from botbuilder.schema import Activity, ActivityTypes

from parrot.human.channels.base import (
    ESCALATE_OPTION_KEY,
    CancelCallback,
    HumanChannel,
    ResponseCallback,
)
from parrot.human.journal import HitlAuditUnavailable
from parrot.human.models import (
    HitlCommentRequired,
    HumanInteraction,
    HumanResponse,
    InteractionResult,
    InteractionType,
    PromptState,
)
from parrot.integrations.msteams.graph import GraphClient
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer
from parrot.integrations.msteams.proactive import (
    ConversationReferenceStore,
    ProactiveDeliveryError,
    ProactiveMessenger,
    SentActivityStore,
)

_TOMBSTONE_PREFIX = "hitl:result:"


class TeamsHumanChannel(HumanChannel):
    """Teams Human Channel for HITL interactions.

    Delivers :class:`~parrot.human.models.HumanInteraction` objects to
    Microsoft Teams users via proactive 1:1 Adaptive Card messages, and
    captures card-submit responses back to the HITL engine.

    Lifecycle::

        channel = TeamsHumanChannel(adapter, graph_client, redis, config)
        await channel.register_response_handler(manager.receive_response)
        await channel.start()          # registers webhook route on the app
        # … manager handles interactions …
        await channel.stop()

    Args:
        adapter: :class:`~.hitl_adapter.HitlCloudAdapter` for this HITL bot.
        graph_client: :class:`~.graph.GraphClient` for email→AAD resolution.
        redis: Async Redis client for convref + sent-activity stores.
        config: :class:`~.teams_setup.TeamsHitlConfig` boot configuration.
        app: Optional aiohttp ``web.Application``; required when
            :meth:`start` should register the webhook route.
    """

    channel_type = "teams"
    render_reject_button = True

    def __init__(
        self,
        adapter: Any,
        graph_client: GraphClient,
        redis: Any,
        config: Any,  # TeamsHitlConfig — imported lazily to avoid circular import
        app: Optional[web.Application] = None,
    ) -> None:
        self._adapter = adapter
        self._graph_client = graph_client
        self._redis = redis
        self._config = config
        self._app = app

        self.logger = logging.getLogger("parrot.human.channels.teams")

        # Response + cancel callbacks registered by the manager.
        self._response_callback: Optional[ResponseCallback] = None
        self._cancel_callback: Optional[CancelCallback] = None

        # One weakly held lock per interaction serializes clicked, proactive
        # and cancellation card writes; idle entries are collectible.
        self._card_update_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

        # Sub-components (built from injected deps)
        self._convref_store = ConversationReferenceStore(
            redis, ttl=getattr(config, "convref_ttl", 2_592_000)
        )
        self._sent_store = SentActivityStore(redis)
        self._renderer = TeamsCardRenderer(
            render_reject_button=self.render_reject_button,
            texts=getattr(config, "texts", None),
        )
        self._messenger = ProactiveMessenger(
            adapter=adapter,
            convref_store=self._convref_store,
            app_id=getattr(config, "app_id", ""),
            tenant_id=getattr(config, "tenant_id", ""),
        )

    # ── Lifecycle ──────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Register the inbound webhook route on the aiohttp app.

        If no ``app`` was supplied at construction, this is a no-op;
        the caller is responsible for registering the route manually via
        :meth:`messages_handler`.
        """
        if self._app is not None:
            route = getattr(self._config, "route", "/api/teams-hitl/messages")
            webhook = self._app.router.add_post(route, self.messages_handler)
            self.logger.info(
                "TeamsHumanChannel: webhook registered at %s", route
            )
            self._enable_cors(webhook, route)

    def _enable_cors(self, webhook: Any, route: str) -> None:
        """Enrol the webhook route in the application's CORS table, when one exists.

        The route is registered after the host application has wired CORS for its own routes, so
        without this a preflight ``OPTIONS`` on it is answered ``405 Method Not Allowed``.

        Args:
            webhook: The aiohttp route returned by ``router.add_post``.
            route: The route path, for logging.
        """
        try:
            from aiohttp_cors import APP_CONFIG_KEY
        except ImportError:
            return
        cors = self._app.get(APP_CONFIG_KEY)
        if cors is None:
            return
        try:
            cors.add(webhook)
            self.logger.info("TeamsHumanChannel: CORS enabled for %s", route)
        except (TypeError, ValueError, RuntimeError) as exc:
            self.logger.warning("TeamsHumanChannel: could not enable CORS for %s: %s", route, exc)

    async def stop(self) -> None:
        """Shut down the channel and release underlying resources.

        Closes the :class:`~.graph.GraphClient` aiohttp session and the
        Redis client (if the Redis client exposes a ``close`` or ``aclose``
        method).
        """
        # Close the Graph client's aiohttp session.
        try:
            await self._graph_client.close()
        except Exception:  # noqa: BLE001
            self.logger.exception("Error closing GraphClient session during stop()")

        # Close the Redis client if possible.
        try:
            if hasattr(self._redis, "aclose"):
                await self._redis.aclose()
            elif hasattr(self._redis, "close"):
                await self._redis.close()
        except Exception:  # noqa: BLE001
            self.logger.exception("Error closing Redis client during stop()")

    # ── Webhook handler ────────────────────────────────────────────────────

    async def messages_handler(self, request: web.Request) -> web.Response:
        """aiohttp handler for ``POST /api/teams-hitl/messages``.

        Processes incoming Bot Framework activities via the CloudAdapter,
        authenticating the JWT and dispatching to :meth:`on_turn`.

        Args:
            request: Incoming aiohttp request.

        Returns:
            An aiohttp ``web.Response``: 400 for a body that is not JSON, 401 (one warning line, no
            traceback) when the adapter rejects the request before the turn starts, and 500 with the
            traceback when the turn itself fails.
        """
        if "application/json" not in request.content_type:
            return web.Response(status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)

        try:
            body = await request.json()
        except ValueError:
            self.logger.warning("Teams HITL webhook: request body is not valid JSON")
            return web.Response(status=HTTPStatus.BAD_REQUEST)
        activity = Activity().deserialize(body)
        auth_header = request.headers.get("Authorization", "")

        # The adapter authenticates the request before it calls the turn handler, so a failure
        # raised while the turn has not started is a rejected request, not a processing error.
        turn_started = False

        async def _on_turn(turn_context: TurnContext) -> None:
            nonlocal turn_started
            turn_started = True
            await self.on_turn(turn_context)

        try:
            response = await self._adapter.process_activity(auth_header, activity, _on_turn)
            if response:
                return web.json_response(
                    data=response.body, status=response.status
                )
            return web.Response(status=HTTPStatus.OK)
        except Exception as exc:  # noqa: BLE001
            if not turn_started:
                self.logger.warning(
                    "Teams HITL webhook: request rejected before the turn started (%s: %s)",
                    type(exc).__name__,
                    exc,
                )
                return web.Response(status=HTTPStatus.UNAUTHORIZED)
            self.logger.error(
                "Error processing Teams HITL activity: %s", exc, exc_info=True
            )
            return web.Response(status=HTTPStatus.INTERNAL_SERVER_ERROR)

    async def on_turn(self, turn_context: TurnContext) -> None:
        """Bot Framework on_turn handler — inbound demux.

        Inspects every incoming activity:
        - Refreshes the ConversationReference cache (cache-on-contact, OQ-4).
        - When ``activity.value`` contains ``hitl: True``, builds a
          :class:`~parrot.human.models.HumanResponse` and calls the stored
          response callback.
        - ``respondent`` is always taken from the BF-validated
          ``activity.from_property.aad_object_id`` (never from the payload).

        Args:
            turn_context: The current Bot Framework turn context.
        """
        activity = turn_context.activity

        # Always refresh ConversationReference on inbound contact (OQ-4).
        # Prefer the sender's email as the cache key (matches what send_interaction
        # uses for lookup).  Fall back to aad_object_id if no email is available.
        sender_aad = (
            getattr(activity.from_property, "aad_object_id", None)
            if activity.from_property
            else None
        )
        sender_email = (
            getattr(activity.from_property, "email", None)
            if activity.from_property
            else None
        )
        cache_key = sender_email or sender_aad
        if cache_key:
            await self._messenger.capture_reference(activity, cache_key)

        # Only process message-type activities with HITL value payloads.
        if activity.type != ActivityTypes.message:
            return

        value = activity.value or {}
        if not isinstance(value, dict) or not value.get("hitl"):
            return

        interaction_id = value.get("interaction_id")
        if not interaction_id:
            self.logger.warning("HITL activity missing interaction_id; ignoring.")
            return

        # Check for a late-reply tombstone.  A tombstone changes only the
        # acknowledgment text when delivery provenance is present: the manager
        # must still receive that attributable submission so it can durably
        # record response.received/response.ignored.
        tombstone_key = f"{_TOMBSTONE_PREFIX}{interaction_id}"
        try:
            tombstone = await self._redis.get(tombstone_key)
        except Exception:  # noqa: BLE001
            tombstone = None

        # Build HumanResponse — respondent from BF-validated activity, never payload.
        respondent = (
            getattr(activity.from_property, "aad_object_id", None)
            or getattr(activity.from_property, "id", "unknown")
            if activity.from_property
            else "unknown"
        )

        parsed_value = self._parse_response_value(value)
        response_type = self._infer_response_type(value, parsed_value)
        activity_id = getattr(activity, "id", None)
        response_id = activity_id if isinstance(activity_id, str) and activity_id else None
        raw_delivery_id = value.get("delivery_id")
        delivery_id = raw_delivery_id if isinstance(raw_delivery_id, str) and raw_delivery_id else None
        respondent_name = getattr(activity.from_property, "name", None) if activity.from_property else None

        if tombstone and delivery_id is None:
            await turn_context.send_activity(self._renderer.text("reply_not_recorded"))
            return

        metadata: Dict[str, Any] = {"channel": "teams"}
        if isinstance(respondent_name, str) and respondent_name:
            metadata["respondent_name"] = respondent_name

        try:
            human_response = HumanResponse(
                interaction_id=interaction_id,
                response_id=response_id,
                delivery_id=delivery_id,
                respondent=respondent,
                response_type=response_type,
                value=parsed_value,
                timestamp=datetime.now(timezone.utc),
                metadata=metadata,
                comment=self._parse_comment(value),
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.error(
                "Failed to build HumanResponse for interaction %r: %s",
                interaction_id,
                exc,
            )
            return

        if self._response_callback is not None:
            # Read the question first: a terminal pass may delete the record while the callback runs.
            sent_before = await self._sent_store.get(interaction_id, delivery_id)
            try:
                verdict = await self._response_callback(human_response)
            except HitlCommentRequired:
                # Nothing was recorded: ask for the reason and leave the card live (FEAT-996 AC18).
                await turn_context.send_activity(self._renderer.text("reply_comment_required"))
                return
            except HitlAuditUnavailable:
                # The journal could not durably record the receipt: tell the
                # user to retry, never acknowledge success or mutate the card,
                # and propagate the original failure.
                try:
                    await turn_context.send_activity(self._renderer.text("reply_retry"))
                except Exception:  # noqa: BLE001
                    self.logger.exception("Failed to send retry feedback for %s", interaction_id)
                raise
        else:
            self.logger.warning(
                "No response callback registered; discarding response for %r.",
                interaction_id,
            )
            return

        if isinstance(verdict, PromptState):
            replaced = await self._update_clicked_card(
                turn_context,
                interaction_id,
                delivery_id,
                verdict,
                respondent,
                respondent_name,
                human_response.timestamp,
                (sent_before or {}).get("question"),
            )
            if not replaced:
                await turn_context.send_activity(self._renderer.text("reply_recorded"))
        else:
            await turn_context.send_activity(self._renderer.text("reply_not_recorded"))

    async def _has_result(self, interaction_id: str) -> bool:
        """Return whether the interaction already has a terminal result in Redis.

        Args:
            interaction_id: Interaction to look up.

        Returns:
            ``True`` when the result key exists; ``False`` when absent or unreadable.
        """
        try:
            return bool(await self._redis.get(f"{_TOMBSTONE_PREFIX}{interaction_id}"))
        except Exception:  # noqa: BLE001
            self.logger.warning("Could not read the result of interaction %r.", interaction_id, exc_info=True)
            return False

    def _card_lock(self, interaction_id: str) -> asyncio.Lock:
        """Return the shared per-interaction card-update lock, creating it on demand.

        The lock is weakly held by the channel: callers must keep the returned
        strong reference for the whole locked section so the entry cannot
        vanish mid-write, and idle entries are collectible.

        Args:
            interaction_id: Interaction whose card writes are serialized.

        Returns:
            The shared :class:`asyncio.Lock` for this interaction.
        """
        lock = self._card_update_locks.get(interaction_id)
        if lock is None:
            lock = asyncio.Lock()
            self._card_update_locks[interaction_id] = lock
        return lock

    async def _canonical_prompt_context(
        self,
        interaction_id: str,
        verdict: PromptState,
        respondent: str,
        respondent_name: Optional[str],
        decided_at: datetime,
    ) -> tuple[Optional[str], Optional[datetime], Optional[str]]:
        """Resolve server-owned display attribution for a terminal clicked card.

        Reads the persisted :class:`~parrot.human.models.InteractionResult` and
        validates its ``_prompt`` snapshot (written by the manager before the
        terminal claim). A matching snapshot wins over the clicker's identity.
        An old result without the snapshot, a mismatched snapshot, or an
        unavailable result never invents a decider: individual attribution is
        omitted and only the supplied terminal timestamp is kept.

        Args:
            interaction_id: Interaction the click belongs to.
            verdict: The manager's prompt verdict for this response.
            respondent: Authenticated respondent id (fallback display identity).
            respondent_name: Sender display name from the activity, when available.
            decided_at: Timestamp of the response being acknowledged.

        Returns:
            A ``(respondent, decided_at, comment)`` triple to render; every
            element may be ``None``. The comment comes from the same canonical
            snapshot, never from the clicker's submit (FEAT-996 AC19).
        """
        fallback_respondent = respondent_name or respondent
        if not verdict.is_terminal:
            return fallback_respondent, decided_at, None
        try:
            raw = await self._redis.get(f"{_TOMBSTONE_PREFIX}{interaction_id}")
        except Exception:  # noqa: BLE001
            self.logger.warning(
                "Could not read the persisted result of interaction %r; omitting individual attribution.",
                interaction_id,
                exc_info=True,
            )
            return None, decided_at, None
        if raw is None:
            return None, decided_at, None
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            result = InteractionResult.model_validate_json(raw)
        except Exception:  # noqa: BLE001
            self.logger.warning(
                "Persisted result of interaction %r is not decodable; omitting individual attribution.",
                interaction_id,
                exc_info=True,
            )
            return None, decided_at, None
        snapshot = result.action_metadata.get("_prompt")
        if not isinstance(snapshot, dict) or snapshot.get("state") != verdict.value:
            # Legacy result without the canonical snapshot (or one that does not
            # match this verdict): never invent a decider.
            return None, decided_at, None
        snap_respondent = snapshot.get("respondent")
        if not isinstance(snap_respondent, str) or not snap_respondent:
            snap_respondent = None
        snap_decided_at: Optional[datetime] = None
        raw_decided_at = snapshot.get("decided_at")
        if isinstance(raw_decided_at, str) and raw_decided_at:
            try:
                snap_decided_at = datetime.fromisoformat(raw_decided_at)
            except ValueError:
                snap_decided_at = None
        snap_comment = snapshot.get("comment")
        if not isinstance(snap_comment, str) or not snap_comment:
            snap_comment = None
        return snap_respondent, snap_decided_at if snap_decided_at is not None else decided_at, snap_comment

    async def _update_clicked_card(
        self,
        turn_context: TurnContext,
        interaction_id: str,
        delivery_id: Optional[str],
        verdict: PromptState,
        respondent: str,
        respondent_name: Optional[str],
        decided_at: datetime,
        question: Optional[str] = None,
    ) -> bool:
        """Replace the clicked card in the same turn with the resolved card for ``verdict``.

        Terminal cards use the server-owned canonical context persisted with
        the result instead of the clicker's identity. The write is serialized
        with proactive and cancellation writes through the per-interaction
        lock, rechecking nonterminal obsolescence inside it.

        Args:
            turn_context: The current Bot Framework turn context.
            interaction_id: Interaction the click belongs to.
            delivery_id: Delivery provenance from the card payload, when present.
            verdict: The manager's prompt verdict for this response.
            respondent: Authenticated respondent id (fallback display identity).
            respondent_name: Sender display name from the activity, when available.
            decided_at: Timestamp of the response being acknowledged.
            question: Question read before the callback ran, used when the record is gone.

        Returns:
            ``True`` when the card was replaced (no text ack should be sent);
            ``False`` when the caller must fall back to a text acknowledgment.
        """
        reply_to_id = getattr(turn_context.activity, "reply_to_id", None)
        if not (isinstance(reply_to_id, str) and reply_to_id):
            return False
        lock = self._card_lock(interaction_id)
        async with lock:
            record = await self._sent_store.get(interaction_id, delivery_id)
            if not verdict.is_terminal and (record is None or await self._has_result(interaction_id)):
                # The interaction is already closed: never overwrite the final card.
                return False
            display_respondent, display_decided_at, display_comment = await self._canonical_prompt_context(
                interaction_id,
                verdict,
                respondent,
                respondent_name,
                decided_at,
            )
            try:
                card = self._renderer.render_resolved(
                    interaction_id,
                    verdict,
                    question=(record or {}).get("question") or question,
                    respondent=display_respondent,
                    decided_at=display_decided_at,
                    comment=display_comment,
                )
                update = Activity(
                    id=reply_to_id,
                    type=ActivityTypes.message,
                    attachments=[CardFactory.adaptive_card(card)],
                )
                await turn_context.update_activity(update)
            except Exception:  # noqa: BLE001
                self.logger.exception(
                    "Card replacement failed for interaction %r; falling back to a text acknowledgment.",
                    interaction_id,
                )
                return False
            if verdict.is_terminal:
                # Delete the per-delivery record only after the terminal card is on
                # screen, so a failed replacement stays retryable by lifecycle calls.
                # The legacy latest-send record is kept, so SentActivityStore.get may
                # still fall back to it for this delivery.
                await self._sent_store.delete(interaction_id, delivery_id)
            # RECORDED/ESCALATED keep the record so the final result can replace it.
            return True

    @staticmethod
    def _infer_response_type(
        value: dict, parsed_value: Any
    ) -> InteractionType:
        """Infer the InteractionType from the submit data payload.

        The card always embeds ``interaction_id`` and ``hitl: True``; other
        fields depend on the card type.  We detect approval by boolean
        ``value``, multi-choice by list, form by dict, otherwise free_text.

        Args:
            value: The raw ``activity.value`` dict.
            parsed_value: The parsed semantic value.

        Returns:
            The most appropriate :class:`~parrot.human.models.InteractionType`.
        """
        card_value = value.get("value")
        if card_value in ("approve", "reject", ESCALATE_OPTION_KEY):
            if card_value == ESCALATE_OPTION_KEY:
                return InteractionType.FREE_TEXT  # manager routes via value
            return InteractionType.APPROVAL
        if isinstance(parsed_value, bool):
            return InteractionType.APPROVAL
        if isinstance(parsed_value, list):
            return InteractionType.MULTI_CHOICE
        if isinstance(parsed_value, dict):
            return InteractionType.FORM
        return InteractionType.FREE_TEXT

    @staticmethod
    def _parse_comment(value: dict) -> Optional[str]:
        """Raw comment from the submit data: ``reject_comment`` when a non-empty str, else ``comment``.

        The manager normalizes it (strip / empty → None / 1000 cut); this only picks the field.

        Args:
            value: The raw ``activity.value`` dict.

        Returns:
            The raw comment string, or ``None`` when no usable field is present.
        """
        reject_comment = value.get("reject_comment")
        if isinstance(reject_comment, str) and reject_comment.strip():
            return reject_comment
        comment = value.get("comment")
        return comment if isinstance(comment, str) else None

    @staticmethod
    def _parse_response_value(value: dict) -> Any:
        """Extract the semantic response value from the card submit data.

        Precedence:
        1. ``value["value"]`` — approval / escalate / single-choice value.
        2. ``value["selected_option"]`` — single-choice Input.ChoiceSet.
        3. ``value["selected_options"]`` — multi-choice (comma-separated string).
        4. ``value["poll_choice"]`` — poll.
        5. ``value["response_text"]`` — free-text.
        6. Whole ``value`` dict (form fall-through).

        Args:
            value: The raw ``activity.value`` dict.

        Returns:
            Parsed semantic value.
        """
        if "value" in value:
            raw = value["value"]
            if raw == "approve":
                return True
            if raw == "reject":
                return False
            return raw  # ESCALATE_OPTION_KEY or other string sentinel

        if "selected_option" in value:
            return value["selected_option"]

        if "selected_options" in value:
            opts = value["selected_options"]
            if isinstance(opts, str):
                return [o.strip() for o in opts.split(",") if o.strip()]
            return opts

        if "poll_choice" in value:
            return value["poll_choice"]

        if "response_text" in value:
            return value["response_text"]

        # Form: return only business fields, without transport correlation.
        form_data = {k: v for k, v in value.items() if k not in ("hitl", "interaction_id", "delivery_id", "field")}
        return form_data

    # ── Outbound ───────────────────────────────────────────────────────────

    async def send_interaction(
        self,
        interaction: HumanInteraction,
        recipient: str,
    ) -> bool:
        """Send an HITL interaction card to a Teams user.

        Steps:
        1. Resolve ``recipient`` (email) → AAD user via GraphClient.
        2. Render the Adaptive Card for the interaction type.
        3. Send the card via ProactiveMessenger (warm or cold path).
        4. Store the sent-activity metadata in Redis.

        Args:
            interaction: The pending human interaction.
            recipient: Recipient email address (decision D4).

        Returns:
            ``True`` on successful delivery, ``False`` on any failure.
        """
        # 1. Resolve recipient.
        resolved = await self._graph_client.get_user_by_email(recipient)
        if resolved is None:
            self.logger.warning(
                "Could not resolve Teams user for email %r; "
                "send_interaction returning False.",
                recipient,
            )
            return False

        # 2. Render Adaptive Card.
        card_dict = self._renderer.render(interaction)

        # 3. Send via ProactiveMessenger.
        async def _build_activity(turn_context: TurnContext) -> Optional[str]:
            card_attachment = CardFactory.adaptive_card(card_dict)
            msg = MessageFactory.attachment(card_attachment)
            response = await turn_context.send_activity(msg)
            if response:
                return response.id
            return None

        try:
            act_id = await self._messenger.send(resolved, _build_activity)
        except ProactiveDeliveryError as exc:
            self.logger.error(
                "Proactive delivery failed for %r (interaction %r): %s",
                recipient,
                interaction.interaction_id,
                exc,
            )
            return False
        except Exception as exc:  # noqa: BLE001
            self.logger.exception(
                "Unexpected error sending interaction %r to %r: %s",
                interaction.interaction_id,
                recipient,
                exc,
            )
            return False

        # 4. Store sent-activity metadata.
        try:
            convref = await self._convref_store.get(recipient)
            if convref is None:
                self.logger.debug(
                    "No convref cached after send for %r; sent map may be incomplete.",
                    recipient,
                )
            else:
                stored_act_id = act_id or ""
                await self._sent_store.set(
                    interaction.interaction_id,
                    convref,
                    stored_act_id,
                    recipient,
                    delivery_id=interaction.delivery_id,
                    question=interaction.question,
                )
                if not stored_act_id:
                    self.logger.warning(
                        "Sent-activity record for interaction %r has an empty "
                        "activity_id — cancel_interaction may not work for this "
                        "interaction (update_activity requires a valid activity ID).",
                        interaction.interaction_id,
                    )
        except Exception:  # noqa: BLE001
            self.logger.exception(
                "Error storing sent-activity for interaction %r",
                interaction.interaction_id,
            )

        return True

    async def is_recipient_identity(self, recipient: str, respondent: str) -> bool:
        """Match a recipient email to the AAD object ID of a submission.

        Args:
            recipient: Email address the card was sent to.
            respondent: Bot Framework validated AAD object ID.

        Returns:
            ``True`` when Graph resolves the email to that object ID.
        """
        if recipient == respondent:
            return True
        resolved = await self._graph_client.get_user_by_email(recipient)
        return resolved is not None and bool(resolved.aad_object_id) and resolved.aad_object_id == respondent

    async def send_notification(
        self,
        recipient: str,
        message: str,
    ) -> bool:
        """Send a one-way notification to a Teams user (no reply expected).

        Uses the same proactive 1:1 bootstrap as :meth:`send_interaction` (D2).

        Args:
            recipient: Recipient email address.
            message: Plain-text notification message.

        Returns:
            ``True`` when Teams accepted the message, ``False`` otherwise.
        """
        resolved = await self._graph_client.get_user_by_email(recipient)
        if resolved is None:
            self.logger.warning(
                "Could not resolve Teams user for email %r; notification not sent.",
                recipient,
            )
            return False

        async def _build_activity(turn_context: TurnContext) -> Optional[str]:
            response = await turn_context.send_activity(message)
            if response:
                return response.id
            return None

        try:
            await self._messenger.send(resolved, _build_activity)
        except ProactiveDeliveryError as exc:
            self.logger.error(
                "Notification delivery failed for %r: %s", recipient, exc
            )
            return False
        except Exception as exc:  # noqa: BLE001
            self.logger.exception(
                "Unexpected error sending notification to %r: %s", recipient, exc
            )
            return False
        return True

    async def cancel_interaction(
        self,
        interaction_id: str,
        recipient: str,
    ) -> bool:
        """Cancel/withdraw a pending interaction by updating its card to a disabled state.

        Idempotent: if no sent-activity record exists (already cancelled or
        never sent), returns ``False`` without raising.

        Args:
            interaction_id: The HITL interaction UUID.
            recipient: The recipient's email address.

        Returns:
            ``True`` if the card was successfully updated, ``False`` otherwise.
        """
        lock = self._card_lock(interaction_id)
        async with lock:
            sent = await self._sent_store.get(interaction_id)
            if sent is None:
                self.logger.debug(
                    "cancel_interaction: no sent record for %r (already cancelled?).",
                    interaction_id,
                )
                return False

            if sent.get("recipient") != recipient:
                self.logger.warning(
                    "cancel_interaction: sent record for %r belongs to %r, not %r; refusing to update.",
                    interaction_id,
                    sent.get("recipient"),
                    recipient,
                )
                return False

            try:
                disabled_card = self._renderer.render_disabled(
                    interaction_id,
                    reason=self._renderer.text("reason_withdrawn"),
                )
            except Exception:  # noqa: BLE001
                self.logger.exception(
                    "cancel_interaction: could not render the withdrawal card for %r; "
                    "the sent record is retained for a retry.",
                    interaction_id,
                )
                return False

            if not await self._replace_card(recipient, sent["activity_id"], disabled_card):
                return False
            await self._sent_store.delete(interaction_id)
            return True

    async def update_interaction(
        self,
        interaction_id: str,
        recipient: str,
        *,
        delivery_id: Optional[str],
        state: PromptState,
        respondent: Optional[str] = None,
        decided_at: Optional[datetime] = None,
        comment: Optional[str] = None,
    ) -> bool:
        """Replace the card of one delivery with the resolved card for ``state``.

        Returns False without sending when there is no sent record for the delivery, the record's
        recipient differs from ``recipient``, its activity id is empty, or no conversation reference
        is cached for ``recipient`` (never bootstraps a conversation). Deletes the per-delivery
        record after a terminal state. Transport errors are logged and give False.

        Args:
            interaction_id: Interaction the prompt belongs to.
            recipient: Address the prompt was dispatched to.
            delivery_id: The delivery attempt that produced the prompt, when known.
            state: What the prompt must now show.
            respondent: Display name (or id) of who decided, for terminal states.
            decided_at: When the state was reached (UTC).
            comment: The decider's reason, shown on decision-state cards (FEAT-996 AC19).

        Returns:
            ``True`` when the sent card was found and replaced.
        """
        lock = self._card_lock(interaction_id)
        async with lock:
            if not state.is_terminal and await self._has_result(interaction_id):
                # Rechecked inside the shared lock: a terminal write that won the
                # race must never be overwritten by this stale nonterminal pass.
                return False
            record = await self._sent_store.get(interaction_id, delivery_id)
            if record is None:
                self.logger.debug(
                    "update_interaction: no sent record for %r (delivery %r).",
                    interaction_id,
                    delivery_id,
                )
                return False
            if record.get("recipient") != recipient:
                self.logger.warning(
                    "update_interaction: sent record for %r belongs to %r, not %r; refusing to update.",
                    interaction_id,
                    record.get("recipient"),
                    recipient,
                )
                return False
            activity_id = record.get("activity_id") or ""
            if not activity_id:
                self.logger.warning(
                    "update_interaction: sent record for %r (delivery %r) has an empty activity id.",
                    interaction_id,
                    delivery_id,
                )
                return False
            if await self._convref_store.get(recipient) is None:
                self.logger.warning(
                    "update_interaction: no ConversationReference cached for %r; "
                    "cannot update the card without bootstrapping a new conversation.",
                    recipient,
                )
                return False

            card = self._renderer.render_resolved(
                interaction_id,
                state,
                question=record.get("question"),
                respondent=respondent,
                decided_at=decided_at,
                comment=comment,
            )
            if not await self._replace_card(recipient, activity_id, card):
                return False
            if state.is_terminal:
                await self._sent_store.delete(interaction_id, delivery_id)
            # RECORDED/ESCALATED keep the record so the final result can replace it.
            return True

    async def _replace_card(self, recipient: str, activity_id: str, card: Dict[str, Any]) -> bool:
        """Proactively replace one sent activity with ``card`` (shared by cancel and update).

        Uses ``self._messenger.send(_FakeResolvedUser(email=recipient), ...)`` and
        ``turn_context.update_activity`` exactly as ``cancel_interaction`` does today.
        Returns False on ProactiveDeliveryError or any other error; a swallowed
        callback failure never becomes True.

        Args:
            recipient: Recipient email address (must have a cached conversation reference).
            activity_id: The Teams activity id of the card to replace.
            card: The Adaptive Card dict to show instead.

        Returns:
            ``True`` when the update activity was accepted, ``False`` otherwise.
        """
        # Verify a ConversationReference exists for the recipient before attempting
        # to send.  Using _FakeResolvedUser with an empty aad_object_id on a cold
        # path would trigger a new-conversation bootstrap, which is never appropriate
        # for a card replacement.
        existing_convref = await self._convref_store.get(recipient)
        if existing_convref is None:
            self.logger.warning(
                "_replace_card: no ConversationReference found for %r; "
                "cannot update card without bootstrapping a new conversation.  Returning False.",
                recipient,
            )
            return False

        updated = False

        async def _build_update(turn_context: TurnContext) -> Optional[str]:
            nonlocal updated
            update = Activity(
                id=activity_id,
                type=ActivityTypes.message,
                attachments=[CardFactory.adaptive_card(card)],
            )
            try:
                await turn_context.update_activity(update)
                updated = True
            except Exception as exc:  # noqa: BLE001
                self.logger.warning(
                    "update_activity for activity %r failed: %s — card may already be gone.",
                    activity_id,
                    exc,
                )
            return None

        try:
            await self._messenger.send(
                _FakeResolvedUser(email=recipient),
                _build_update,
            )
        except ProactiveDeliveryError as exc:
            self.logger.error(
                "_replace_card delivery failed for %r (activity %r): %s",
                recipient,
                activity_id,
                exc,
            )
            return False
        except Exception as exc:  # noqa: BLE001
            self.logger.exception(
                "Unexpected error replacing activity %r for %r: %s",
                activity_id,
                recipient,
                exc,
            )
            return False
        return updated

    # ── Callback registration ──────────────────────────────────────────────

    async def register_response_handler(
        self,
        callback: ResponseCallback,
    ) -> None:
        """Store the manager's response callback.

        Args:
            callback: :meth:`HumanInteractionManager.receive_response`.
        """
        self._response_callback = callback

    async def register_cancel_handler(
        self,
        callback: CancelCallback,
    ) -> None:
        """Store the manager's cancel callback.

        Args:
            callback: :meth:`HumanInteractionManager.cancel_pending`.
        """
        self._cancel_callback = callback


class _FakeResolvedUser:
    """Minimal duck-typed ResolvedTeamsUser for cancel_interaction."""

    def __init__(self, email: str) -> None:
        self.email = email
        self.aad_object_id = ""
        self.upn = email
        self.service_url = None


# ── TeamsHitlConfig ───────────────────────────────────────────────────────────

_APP_TYPES = {"multitenant": "MultiTenant", "singletenant": "SingleTenant"}


def _env(*names: str, default: str = "") -> str:
    """Return the first non-empty navconfig value among ``names``.

    Args:
        *names: Variable names, most specific first.
        default: Value used when none of them is set.

    Returns:
        The first non-empty value, or ``default``.
    """
    for name in names:
        value = navconfig.get(name, "")
        if value:
            return str(value)
    return default


class TeamsHitlConfig(BaseModel):
    """Boot configuration for the shared HITL bot identity.

    All credential fields must be supplied from navconfig / environment
    variables.  Use ``${VAR_NAME}`` style substitution in your config
    files — never hardcode secrets here.

    Attributes:
        app_id: Microsoft App ID for the HITL bot (``MSTEAMS_HITL_APP_ID``).
        app_password: Microsoft App Password (``MSTEAMS_HITL_APP_PASSWORD``).
        app_type: Bot app type, ``"MultiTenant"`` (default) or ``"SingleTenant"``
            (``MSTEAMS_HITL_APP_TYPE``, case-insensitive). A single-tenant bot requires ``tenant_id``.
        tenant_id: AAD tenant ID (``MSTEAMS_HITL_TENANT_ID``, then the shared ``MSTEAMS_TENANT_ID``).
        graph_client_id: Graph app registration client ID (``MSTEAMS_HITL_GRAPH_CLIENT_ID``, then
            ``MSTEAMS_GRAPH_CLIENT_ID``).
        graph_client_secret: Graph app registration client secret (``MSTEAMS_HITL_GRAPH_CLIENT_SECRET``,
            then ``MSTEAMS_GRAPH_CLIENT_SECRET``).
        graph_tenant_id: Tenant ID for the Graph app (``MSTEAMS_HITL_GRAPH_TENANT_ID``, then
            ``MSTEAMS_GRAPH_TENANT_ID``, then ``tenant_id``).
        redis_url: Async Redis connection URL (``MSTEAMS_HITL_REDIS_URL``, then ``REDIS_URL``).
        route: Webhook route for the HITL bot (default: ``/api/teams-hitl/messages``).
        convref_ttl: ConversationReference cache TTL in seconds (default: 30 days).

    When no Graph client id and secret are configured at all, the bot's own app registration is used
    for Graph, so one registration holding ``User.Read.All`` is enough.

    Per-agent override (OQ-9 / OQ-9-impl):
        A per-agent HITL identity is exposed via keyed channels on the
        ``HumanInteractionManager``.  Register it as a named entry instead
        of the default ``"teams"``::

            channel = TeamsHumanChannel(adapter, gc, redis, per_agent_config)
            manager.register_channel("teams:my-agent", channel)

        The agent's tier or HITL tool can then reference ``channel="teams:my-agent"``
        to select the dedicated identity.  The default shared identity remains
        at ``"teams"`` for all tiers that do not need a distinct bot appearance.
        Selection mechanism: keyed-channel pattern (simpler than BotConfig at
        construction, avoids deep construction-time coupling).
    """

    app_id: str = Field(
        default_factory=lambda: navconfig.get("MSTEAMS_HITL_APP_ID", ""),
        description="Microsoft App ID for the HITL bot.",
    )
    app_password: str = Field(
        default_factory=lambda: navconfig.get("MSTEAMS_HITL_APP_PASSWORD", ""),
        description="Microsoft App Password for the HITL bot.",
    )
    tenant_id: str = Field(
        default_factory=lambda: _env("MSTEAMS_HITL_TENANT_ID", "MSTEAMS_TENANT_ID"),
        description="AAD tenant ID.",
    )
    graph_client_id: str = Field(
        default_factory=lambda: _env("MSTEAMS_HITL_GRAPH_CLIENT_ID", "MSTEAMS_GRAPH_CLIENT_ID"),
        description="Graph app registration client ID.",
    )
    graph_client_secret: str = Field(
        default_factory=lambda: _env("MSTEAMS_HITL_GRAPH_CLIENT_SECRET", "MSTEAMS_GRAPH_CLIENT_SECRET"),
        description="Graph app registration client secret.",
    )
    graph_tenant_id: str = Field(
        default_factory=lambda: _env("MSTEAMS_HITL_GRAPH_TENANT_ID", "MSTEAMS_GRAPH_TENANT_ID"),
        description="Tenant ID for the Graph app registration.",
    )
    redis_url: str = Field(
        default_factory=lambda: _env("MSTEAMS_HITL_REDIS_URL", "REDIS_URL", default="redis://localhost:6379/0"),
        description="Async Redis connection URL.",
    )
    route: str = Field(
        default="/api/teams-hitl/messages",
        description="aiohttp route for the HITL webhook.",
    )
    texts: Dict[str, str] = Field(
        default_factory=dict,
        description="Overrides for the HITL card and reply texts.",
    )
    convref_ttl: int = Field(
        default=2_592_000,
        description="ConversationReference cache TTL in seconds (default 30 days).",
    )
    app_type: str = Field(
        default_factory=lambda: _env("MSTEAMS_HITL_APP_TYPE", default="MultiTenant"),
        validate_default=True,
        description="Bot app type: 'MultiTenant' or 'SingleTenant'.",
    )

    @field_validator("app_type")
    @classmethod
    def _normalise_app_type(cls, value: str) -> str:
        """Accept the app type in any letter case and return its canonical spelling."""
        canonical = _APP_TYPES.get(str(value).strip().lower())
        if canonical is None:
            raise ValueError(f"app_type must be 'MultiTenant' or 'SingleTenant', got {value!r}")
        return canonical

    @model_validator(mode="after")
    def _resolve_dependent_fields(self) -> "TeamsHitlConfig":
        """Require a tenant for single-tenant bots and default the Graph identity to the bot's."""
        if self.app_type == "SingleTenant" and not self.tenant_id:
            raise ValueError("A SingleTenant HITL bot needs a tenant id (MSTEAMS_HITL_TENANT_ID).")
        if not self.graph_client_id and not self.graph_client_secret:
            self.graph_client_id = self.app_id
            self.graph_client_secret = self.app_password
        if not self.graph_tenant_id:
            self.graph_tenant_id = self.tenant_id
        return self


# ── setup_teams_hitl ──────────────────────────────────────────────────────────

async def setup_teams_hitl(
    app: Any,
    manager: Any,  # HumanInteractionManager — Any to avoid circular import
    config: TeamsHitlConfig,
    channel_name: str = "teams",
) -> "TeamsHumanChannel":
    """Wire the shared HITL bot in one call.

    Creates the adapter, GraphClient, Redis connection, and
    :class:`TeamsHumanChannel`, registers the webhook route on the
    aiohttp app, excludes that route from the navigator-auth middleware
    (the Bot Framework JWT is validated by the channel itself), and
    registers the channel as ``channel_name`` on the
    ``HumanInteractionManager``.

    After this call, ``manager.startup()`` will wire the response and
    cancel handlers by calling :meth:`TeamsHumanChannel.register_response_handler`
    and :meth:`TeamsHumanChannel.register_cancel_handler`.

    Args:
        app: The aiohttp ``web.Application`` instance.
        manager: The :class:`~parrot.human.manager.HumanInteractionManager`.
        config: Boot configuration (all creds from navconfig/env vars).
        channel_name: Channel registration key (default ``"teams"``).
            Use ``"teams:my-agent"`` for per-agent override (OQ-9-impl).

    Returns:
        The constructed :class:`TeamsHumanChannel` instance.

    Example::

        from parrot.human import get_default_human_manager
        from parrot.human.channels.teams import TeamsHitlConfig, setup_teams_hitl

        config = TeamsHitlConfig()   # reads from environment
        manager = get_default_human_manager()
        channel = await setup_teams_hitl(app, manager, config)
        # manager.startup() wires response/cancel handlers; call it after all
        # channels are registered.
    """
    import redis.asyncio as aioredis  # type: ignore[import]

    from parrot.integrations.msteams.graph import GraphClient
    from parrot.integrations.msteams.hitl_adapter import HitlCloudAdapter

    _logger = logging.getLogger("parrot.human.channels.teams.setup")

    # Build the adapter.
    adapter = HitlCloudAdapter(
        app_id=config.app_id,
        app_password=config.app_password,
        app_type=config.app_type,
        tenant_id=config.tenant_id if config.app_type == "SingleTenant" else None,
    )

    # Build the Graph client.
    graph_client = GraphClient(
        client_id=config.graph_client_id,
        client_secret=config.graph_client_secret,
        tenant_id=config.graph_tenant_id,
    )

    # Build the Redis client.
    redis_client = aioredis.from_url(config.redis_url)

    # Assemble the channel.
    channel = TeamsHumanChannel(
        adapter=adapter,
        graph_client=graph_client,
        redis=redis_client,
        config=config,
        app=app,
    )

    # Register route and start the channel (registers webhook route).
    await channel.start()

    # The Bot Framework signs its requests with its own JWT, which the channel validates. The
    # navigator-auth middleware would reject that bearer token, so the route is excluded from it.
    auth = app.get("auth") if app is not None else None
    if auth is not None:
        auth.add_exclude_list(config.route)
        _logger.info("setup_teams_hitl: excluded %s from the auth middleware", config.route)
    else:
        _logger.warning(
            "setup_teams_hitl: no auth handler on the application; %s is not excluded from authentication.",
            config.route,
        )

    # Register the channel on the manager.
    manager.register_channel(channel_name, channel)

    _logger.info(
        "setup_teams_hitl: Teams HITL channel registered as %r "
        "(route=%s, app_id=%s)",
        channel_name,
        config.route,
        config.app_id[:4] + "****" if len(config.app_id) > 4 else "***",
    )

    return channel


# ── Auto-register with ChannelRegistry on import ──────────────────────────────

try:
    from parrot.human.channels import ChannelRegistry
    ChannelRegistry.register("teams", TeamsHumanChannel)
except ImportError:
    pass  # ChannelRegistry not yet available (e.g. during install)
