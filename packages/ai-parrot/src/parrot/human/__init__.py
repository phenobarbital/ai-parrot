"""
Human-in-the-Loop (HITL) Architecture for AI-Parrot.

Provides agent-level (HumanTool) and flow-level (HumanDecisionNode)
human interaction capabilities with pluggable communication channels.
"""

# Merge with the ai-parrot-integrations satellite, which contributes
# parrot/human/channels/telegram.py. Without extend_path this stays a
# single-directory package and the satellite's channel modules (resolved
# lazily below, e.g. TelegramHumanChannel) are never found.
from pkgutil import extend_path

__path__ = extend_path(__path__, __name__)

import importlib
from typing import TYPE_CHECKING, Optional

# Lazy: every export is loaded only on access via PEP 562 __getattr__ below.
# Heavy channel deps (aiogram, botbuilder) stay isolated between the Telegram
# and Teams channels (FEAT-205 / D3), and importing ``parrot.human.models``
# (as the flow gates do) no longer loads the CLI channel, whose navconfig
# import broke the ``parrot sdd`` helpers without ``env/`` (issue:f82571ff889e).
_LAZY_EXPORTS: dict[str, str] = {
    "WaitStrategy": ".models",
    "InteractionType": ".models",
    "InteractionStatus": ".models",
    "PromptState": ".models",
    "TimeoutAction": ".models",
    "ConsensusMode": ".models",
    "ChoiceOption": ".models",
    "HumanInteraction": ".models",
    "HumanResponse": ".models",
    "HitlCommentRequired": ".models",
    "comment_requirement": ".models",
    "InteractionResult": ".models",
    "Severity": ".models",
    "BusinessHours": ".models",
    "HumanChannel": ".channels.base",
    "CLIDaemonHumanChannel": ".channels.cli",
    "CLIHumanChannel": ".channels.cli",
    "HumanInteractionManager": ".manager",
    "HumanTool": ".tool",
    "HumanApprovalTool": ".approval",
    "setup_hitl_policy": ".bootstrap",
    "EscalationTier": ".models",
    "EscalationPolicy": ".models",
    "EscalationActionType": ".models",
    "HitlTierEvent": ".events",
    "ResponseComment": ".events",
    "TierCallback": ".events",
    "HumanDecisionNode": ".node",
    "TelegramHumanChannel": ".channels.telegram",
    "TeamsHumanChannel": ".channels.teams",  # FEAT-205: botbuilder — lazy to avoid aiogram clash
    "HitlLifecycleEvent": ".events",
    "HitlEventName": ".events",
    "HitlEventJournal": ".journal",
    "HitlAuditUnavailable": ".journal",
    "HitlTransitionConflict": ".journal",
    "PostgresHitlAuditSubscriber": ".audit",
    "HitlMessageContext": ".ingress",
    "hitl_message_scope": ".ingress",
    "current_hitl_message": ".ingress",
}


def __getattr__(name: str):
    """Resolve a package export on first access and cache it (PEP 562)."""
    module_path = _LAZY_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(module_path, package=__name__)
    value = getattr(module, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Expose the lazy exports to :func:`dir`."""
    return sorted(set(globals()) | set(_LAZY_EXPORTS))


if TYPE_CHECKING:
    from .models import (
        WaitStrategy,
        InteractionType,
        InteractionStatus,
        PromptState,
        TimeoutAction,
        ConsensusMode,
        ChoiceOption,
        HumanInteraction,
        HumanResponse,
        InteractionResult,
        Severity,
        BusinessHours,
    )
    from .channels.base import HumanChannel
    from .channels.cli import CLIDaemonHumanChannel, CLIHumanChannel
    from .manager import HumanInteractionManager
    from .tool import HumanTool
    from .approval import HumanApprovalTool
    from .bootstrap import setup_hitl_policy
    from .models import EscalationActionType, EscalationPolicy, EscalationTier
    from .events import HitlTierEvent, TierCallback
    from .events import ResponseComment
    from .models import HitlCommentRequired, comment_requirement
    from .node import HumanDecisionNode
    from .channels.telegram import TelegramHumanChannel
    from parrot.human.channels.teams import TeamsHumanChannel  # FEAT-205 — lazy export
    from .events import HitlEventName, HitlLifecycleEvent
    from .journal import HitlAuditUnavailable, HitlEventJournal, HitlTransitionConflict
    from .audit import PostgresHitlAuditSubscriber
    from .ingress import HitlMessageContext, current_hitl_message, hitl_message_scope


# Process-wide default HumanInteractionManager.
# Set by IntegrationBotManager when it wires HITL channels so that
# HumanTool instances constructed inside agent_tools() (before the
# integration has started) can resolve the manager lazily at invocation time.
_default_manager: Optional["HumanInteractionManager"] = None


def set_default_human_manager(manager: Optional["HumanInteractionManager"]) -> None:
    """Register the process-wide default HumanInteractionManager."""
    global _default_manager
    _default_manager = manager


def get_default_human_manager() -> Optional["HumanInteractionManager"]:
    """Return the process-wide default HumanInteractionManager, if any."""
    return _default_manager


__all__ = [
    # Models
    "WaitStrategy",
    "InteractionType",
    "InteractionStatus",
    "PromptState",
    "TimeoutAction",
    "ConsensusMode",
    "ChoiceOption",
    "HumanInteraction",
    "HumanResponse",
    "InteractionResult",
    "Severity",
    "BusinessHours",
    # Channels
    "HumanChannel",
    "CLIHumanChannel",
    "CLIDaemonHumanChannel",
    "TelegramHumanChannel",
    "TeamsHumanChannel",
    # Engine
    "HumanInteractionManager",
    "set_default_human_manager",
    "get_default_human_manager",
    # Consumers
    "HumanTool",
    "HumanDecisionNode",
    "HumanApprovalTool",
    "setup_hitl_policy",
    # Escalation
    "EscalationTier",
    "EscalationPolicy",
    "EscalationActionType",
    "HitlTierEvent",
    "ResponseComment",
    "HitlCommentRequired",
    "comment_requirement",
    "TierCallback",
    "HitlLifecycleEvent",
    "HitlEventName",
    "HitlEventJournal",
    "HitlAuditUnavailable",
    "HitlTransitionConflict",
    "PostgresHitlAuditSubscriber",
    "HitlMessageContext",
    "hitl_message_scope",
    "current_hitl_message",
]
