"""One-call wiring of a HITL escalation policy: channel, notify config, policy and tools."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Optional, Sequence

from .models import EscalationPolicy

if TYPE_CHECKING:
    from .actions.notify import NotifyConfig
    from .approval import HumanApprovalTool
    from parrot.bots.base import BaseBot

logger = logging.getLogger(__name__)

__all__ = ["setup_hitl_policy"]


async def setup_hitl_policy(
    policy: EscalationPolicy,
    *,
    app: Any = None,
    manager: Any = None,
    notify: Optional["NotifyConfig"] = None,
    tools: Sequence["HumanApprovalTool"] = (),
    agents: Sequence["BaseBot"] = (),
) -> bool:
    """Wire ``policy`` on ``manager`` (default: ``get_default_human_manager()``).

    1. Resolve the supplied manager, or the default only when the argument is ``None``. No manager =>
       warning, ``False``; fresh tools stay unbound and an existing binding is not changed.
    2. When a tier uses ``channel_type == "teams"`` and ``"teams"`` is not registered on that manager,
       set up the Teams HITL channel (best effort; failures are logged and do not abort).
    3. ``manager.register_policy(policy, notify=notify)``.
    4. ``tool.bind_policy(policy, manager=manager)`` for each tool.

    Args:
        policy: The escalation policy to register.
        app: The aiohttp application, needed only to register the Teams webhook.
        manager: The manager to wire; ``None`` resolves the process-wide default once.
        notify: Per-policy async-notify configuration for NOTIFY tiers.
        tools: Approval tools to bind to ``policy`` and the resolved manager.
        agents: Agents that should use this manager's shared durable event journal.

    Returns:
        ``True`` when the policy was registered and the tools bound, ``False`` without a manager.
    """
    if manager is None:
        from . import get_default_human_manager

        resolved = get_default_human_manager()
    else:
        resolved = manager

    if resolved is None:
        logger.warning(
            "setup_hitl_policy: no HumanInteractionManager available; policy %s not registered.",
            policy.policy_id,
        )
        return False

    if agents:
        journal = await resolved.get_event_journal()
        for agent in agents:
            agent.bind_hitl_journal(journal)

    needs_teams = any(tier.channel_type == "teams" for tier in policy.tiers)
    if needs_teams and "teams" not in resolved.channels:
        await _setup_teams(app, resolved)

    resolved.register_policy(policy, notify=notify)
    for tool in tools:
        tool.bind_policy(policy, manager=resolved)
    logger.info(
        "setup_hitl_policy: policy %s registered (%d tiers, %d tools).",
        policy.policy_id,
        len(policy.tiers),
        len(tools),
    )
    return True


async def _setup_teams(app: Any, manager: Any) -> None:
    """Register the Teams HITL channel on ``manager``; log and return on any failure."""
    try:
        from .channels.teams import TeamsHitlConfig, setup_teams_hitl

        config = TeamsHitlConfig()
        if app is None:
            logger.warning(
                "setup_hitl_policy: no aiohttp application was supplied; Teams tiers are disabled.",
            )
            return
        if not config.app_id:
            logger.warning(
                "setup_hitl_policy: MSTEAMS_HITL_APP_ID is empty; Teams tiers are disabled.",
            )
            return

        await setup_teams_hitl(app, manager, config, "teams")
        await manager.startup()
        logger.info("setup_hitl_policy: Teams HITL channel registered.")
    except ImportError:
        logger.warning(
            "setup_hitl_policy: Teams HITL integration is unavailable; Teams tiers are disabled.",
        )
    except Exception:
        logger.error(
            "setup_hitl_policy: Teams HITL channel setup failed; Teams tiers are disabled.",
            exc_info=True,
        )
