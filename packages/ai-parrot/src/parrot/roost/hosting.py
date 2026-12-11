"""Host a core bot on Roost: endpoint assembly, identity-checked serving, caller-identity wake (FEAT-1009)."""

from __future__ import annotations

import asyncio
import json
import logging
from contextvars import ContextVar
from typing import TYPE_CHECKING, Mapping, Optional

from parrot.auth.agent_guard import agent_access_allowed
from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext
from parrot.roost import squawk_bridge
from parrot.roost.carriers.base import Carrier
from parrot.roost.endpoint import RoostEndpoint, ServeGuard, WakeCallback
from parrot.roost.gating import Dispatch, GatingDispatcher, HandlerRegistry
from parrot.roost.grant import GrantPolicy
from parrot.roost.messages import FailureInfo, RoostMessage
from parrot.roost.performatives import CarrierKind, FailureCode, Performative
from parrot.roost.protocols import ProtocolEngine

if TYPE_CHECKING:
    from parrot.bots.abstract import AbstractBot
    from parrot.registry import AgentRegistry

logger = logging.getLogger(__name__)

_NOT_AVAILABLE = "not available"

current_roost_hops: ContextVar[int] = ContextVar("current_roost_hops", default=0)
"""Chain depth of the Roost turn being served; 0 outside one. Read by PeerToolkit."""


def make_serve_guard(agent_name: str, registry: "AgentRegistry") -> ServeGuard:
    """Refuse a wake when the message carries no identity or ``agent_name``'s policy denies it.

    A declared policy source that never loaded (``registry.agent_policy_ready`` is
    ``False``) refuses before the PDP guard runs, even when the evaluator would allow.
    The refusal detail is the fixed string ``"not available"`` for every denial — it never
    names the agent or the reason, so a caller cannot probe for the agent's existence
    (spec §2 "Sin fuga de existencia").

    Args:
        agent_name: Name of the agent whose policy gates the wake.
        registry: Registry holding the shared policy evaluator and per-agent policies.

    Returns:
        A ``ServeGuard`` returning ``None`` to allow the wake or ``"not available"`` to refuse it.
    """

    def guard(msg: RoostMessage) -> Optional[str]:
        """Authorize an inbound Roost wake with the caller's identity.

        Args:
            msg: Inbound message whose resolved authority is evaluated.

        Returns:
            ``None`` when serving is allowed, otherwise the fixed unavailable detail.
        """
        authority = squawk_bridge.resolve_authority(msg)
        if not isinstance(authority, PermissionContext):
            return _NOT_AVAILABLE
        if not registry.agent_policy_ready(agent_name):
            # A declared policy source never loaded: refuse even when the PDP would allow.
            return _NOT_AVAILABLE
        if not agent_access_allowed(
            registry.evaluator,
            agent_name,
            authority,
            has_policy=registry.has_agent_policy(agent_name),
        ):
            return _NOT_AVAILABLE
        return None

    return guard


def make_bot_wake(agent: "AbstractBot", *, timeout: float = 60.0) -> WakeCallback:
    """WakeCallback that answers an addressed QUERY by running ``agent.ask`` as the caller. Never raises.

    The inbound chain depth (``msg.hops``) is published on :data:`current_roost_hops` for the
    duration of the turn and reset afterwards, so the agent's own peer consultations continue
    the chain instead of restarting it at depth 0. The caller's identity
    (``squawk_bridge.resolve_authority``) is passed to ``agent.ask`` as ``permission_context=``,
    so every tool the woken turn runs is authorized as the caller (AC 7). When the resolved
    authority is a real :class:`PermissionContext`, its ``session.user_id`` is also passed as
    ``user_id=``, so the turn is attributed to the resolved caller — never to the endpoint's
    boot identity or to the sender agent's name.

    Args:
        agent: The bot to wake.
        timeout: Default turn timeout in seconds; an envelope ``budget_ms`` overrides it.

    Returns:
        A ``WakeCallback`` answering with an ``inform`` reply, a typed ``failure`` reply
        (``TIMEOUT`` / ``INTERNAL``), or ``None`` when the message is not an addressed query.
    """

    async def wake(msg: RoostMessage, dispatch: Dispatch) -> Optional[RoostMessage]:
        """Run an addressed query as the resolved caller and build its reply.

        Args:
            msg: Inbound Roost message to serve.
            dispatch: Gating decision associated with the message.

        Returns:
            An inform or typed failure reply, or ``None`` for an unsupported message.
        """
        if msg.performative is not Performative.QUERY or not msg.receivers:
            return None
        question = msg.content if isinstance(msg.content, str) else json.dumps(msg.content, default=str)
        budget_ms = getattr(msg.envelope, "budget_ms", None)
        turn_timeout = budget_ms / 1000 if budget_ms else timeout
        authority = squawk_bridge.resolve_authority(msg)
        hops_token = current_roost_hops.set(msg.hops)
        # The turn task inherits the ContextVars of whoever started the endpoint: rebind the caller.
        pctx_token = _pctx_var.set(authority)
        try:
            prompt = f"A peer agent ({msg.sender.name}) asks you: {question}"
            ask_kwargs = {"permission_context": authority}
            if isinstance(authority, PermissionContext):
                ask_kwargs["user_id"] = authority.session.user_id
            response = await asyncio.wait_for(agent.ask(prompt, **ask_kwargs), turn_timeout)
            to_text = getattr(response, "to_text", None)
            text = to_text() if callable(to_text) else str(response)
            usage = getattr(response, "usage", None)
            tokens = getattr(usage, "total_tokens", 0) or 0
            return msg.reply(Performative.INFORM, content=text, tokens=tokens)
        except asyncio.TimeoutError:
            logger.warning("Roost wake for %s timed out after %.1fs", agent.name, turn_timeout)
            return msg.reply(
                Performative.FAILURE, failure=FailureInfo(code=FailureCode.TIMEOUT, detail="agent turn timed out")
            )
        except Exception as exc:  # noqa: BLE001 — never propagate into the carrier's delivery loop
            logger.error("Roost wake failed for %s: %s", agent.name, type(exc).__name__)
            return msg.reply(
                Performative.FAILURE, failure=FailureInfo(code=FailureCode.INTERNAL, detail=type(exc).__name__)
            )
        finally:
            _pctx_var.reset(pctx_token)
            current_roost_hops.reset(hops_token)

    return wake


def build_bot_endpoint(
    agent: "AbstractBot",
    *,
    registry: "AgentRegistry",
    carriers: Mapping[CarrierKind, Carrier],
    wake_timeout: float = 60.0,
) -> Optional[RoostEndpoint]:
    """Endpoint for ``agent`` built from its registry Roost advert, or ``None`` without an advert.

    The same ``RoostAgentConfig`` object is shared by the endpoint and the dispatcher, one
    ``ProtocolEngine`` and one ``GrantPolicy`` are created, and ``permission_context`` stays
    ``None`` so the endpoint resolves the caller identity per request from
    ``parrot.auth.context._pctx_var`` (spec §7 "Two grant sources").

    Args:
        agent: The bot to host.
        registry: Registry whose metadata carries the bot's Roost advert.
        carriers: Carriers the endpoint subscribes on, keyed by kind.
        wake_timeout: Default turn timeout for the wake callback.

    Returns:
        A wired ``RoostEndpoint``, or ``None`` when the registry has no Roost advert for the bot.
    """
    metadata = registry.get_metadata(agent.name)
    config = metadata.roost if metadata is not None else None
    if config is None:
        return None
    engine = ProtocolEngine()
    grant = GrantPolicy()
    dispatcher = GatingDispatcher(
        self_name=agent.name,
        config=config,
        engine=engine,
        handlers=HandlerRegistry(),
        grant=grant,
    )
    return RoostEndpoint(
        agent_name=agent.name,
        config=config,
        engine=engine,
        dispatcher=dispatcher,
        carriers=carriers,
        tool_manager=agent.tool_manager,
        wake=make_bot_wake(agent, timeout=wake_timeout),
        serve_guard=make_serve_guard(agent.name, registry),
        registry=registry,
        grant=grant,
    )
