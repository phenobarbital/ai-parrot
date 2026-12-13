"""Policy-bound approval tool for Human-in-the-Loop escalation chains."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, List, Optional, Type

from pydantic import BaseModel

from ..auth.session_identity import resolve_session_email
from ..core.exceptions import HumanInteractionInterrupt
from ..tools.abstract import AbstractTool
from ..utils.helpers import current_context
from .models import (
    CommentEnforcement,
    CommentMode,
    EscalationPolicy,
    HumanInteraction,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    Severity,
    TimeoutAction,
    WaitStrategy,
)

if TYPE_CHECKING:
    from .manager import HumanInteractionManager

_CONTEXT_LIMIT = 500


class HumanApprovalTool(AbstractTool):
    """Ask the first tier of a bound escalation policy to approve or reject a request.

    The LLM supplies only the fields of ``args_schema``; policy, targets, channel, timeout and
    requester identity are wiring and never appear in the schema.
    """

    def __init__(
        self,
        *,
        name: str,
        description: str,
        args_schema: Type[BaseModel],
        question_template: str,
        context_field: Optional[str] = None,
        wait_strategy: WaitStrategy = WaitStrategy.BLOCK,
        notify_channel: Optional[str] = "teams",
        source_agent: Optional[str] = None,
        comment_mode: CommentMode = "none",
        comment_enforcement: CommentEnforcement = "soft",
        notify_comment: bool = True,
        **kwargs: Any,
    ) -> None:
        """Initialize a policy-bound approval tool.

        ``question_template`` is formatted with the validated tool arguments
        (``str.format(**kwargs)``). ``context_field`` names the argument used as the
        interaction context (truncated to 500 characters).

        Args:
            comment_mode: Approval comment prompt mode wired into each interaction.
            comment_enforcement: Whether missing required comments are accepted or refused.
            notify_comment: Whether originator notifications include the deciding comment.
        """
        super().__init__(name=name, description=description, **kwargs)
        self._init_kwargs.update(
            args_schema=args_schema,
            question_template=question_template,
            context_field=context_field,
            wait_strategy=wait_strategy,
            notify_channel=notify_channel,
            source_agent=source_agent,
            comment_mode=comment_mode,
            comment_enforcement=comment_enforcement,
            notify_comment=notify_comment,
        )
        self.args_schema = args_schema
        self.question_template = question_template
        self.context_field = context_field
        self.wait_strategy = wait_strategy
        self.notify_channel = notify_channel
        self.source_agent = source_agent
        self.comment_mode = comment_mode
        self.comment_enforcement = comment_enforcement
        self.notify_comment = notify_comment
        self._manager: Optional["HumanInteractionManager"] = None
        self._policy_id: Optional[str] = None
        self._targets: List[str] = []
        self._timeout: Optional[float] = None
        self._channel: Optional[str] = None

    def bind_policy(
        self,
        policy: EscalationPolicy,
        *,
        manager: Optional["HumanInteractionManager"] = None,
    ) -> None:
        """Bind the policy's first tier and one exact manager instance.

        The supplied manager is used when present; otherwise the current process default is
        resolved once. Rebinding replaces the complete policy/manager binding together.

        Args:
            policy: Escalation policy whose lowest-level tier handles the request first.
            manager: Exact manager to use, or ``None`` to capture the current default.
        """
        if manager is None:
            from . import get_default_human_manager

            manager = get_default_human_manager()

        first = min(policy.tiers, key=lambda tier: tier.level)
        self._policy_id, self._targets, self._timeout, self._channel, self._manager = (
            policy.policy_id,
            list(first.target_humans),
            first.timeout,
            first.channel_type,
            manager,
        )

    def clone(self) -> "HumanApprovalTool":
        """Return a new instance with the same configuration and policy binding."""
        clone = self.__class__(**self._get_clone_kwargs())
        clone.routing_meta = dict(self.routing_meta)
        clone._manager, clone._policy_id = self._manager, self._policy_id
        clone._targets, clone._timeout, clone._channel = list(self._targets), self._timeout, self._channel
        return clone

    def _resolve_channel(self) -> Optional[str]:
        """Return the first tier's channel, or the manager's only channel when the tier names none."""
        if self._channel is not None:
            return self._channel
        channels = list(getattr(self._manager, "channels", {}))
        return channels[0] if len(channels) == 1 else None

    async def _requester_email(self) -> Optional[str]:
        """Return the authenticated requester's email, warning once when absent."""
        ctx = current_context()
        request = getattr(ctx, "request", None) if ctx is not None else None
        email = resolve_session_email(request) if request is not None else None
        if not email:
            self.logger.warning(
                "%s: no requester email in the session; the requester will not be notified.",
                self.name,
            )
        return email or None

    def build_interaction(
        self,
        requester: Optional[str],
        **kwargs: Any,
    ) -> HumanInteraction:
        """Build an approval interaction from validated tool arguments.

        Args:
            requester: Authenticated requester email, if one was resolved.
            **kwargs: Validated LLM-facing tool arguments.

        Returns:
            The interaction wired to the bound policy's first tier.
        """
        try:
            severity = Severity(str(kwargs.get("severity", "")).lower())
        except (TypeError, ValueError):
            severity = Severity.NORMAL

        context = None
        if self.context_field is not None:
            context = str(kwargs[self.context_field]).strip()[:_CONTEXT_LIMIT]

        requester_fields: dict[str, Optional[str]] = {}
        if requester:
            requester_fields = {
                "originator": requester,
                "notify_recipient": requester,
                "notify_channel": self.notify_channel,
            }

        return HumanInteraction(
            question=self.question_template.format(**kwargs),
            context=context,
            interaction_type=InteractionType.APPROVAL,
            target_humans=list(self._targets),
            timeout=self._timeout,
            timeout_action=TimeoutAction.ESCALATE,
            policy_id=self._policy_id,
            severity=severity,
            source_agent=self.source_agent,
            comment_mode=self.comment_mode,
            comment_enforcement=self.comment_enforcement,
            notify_comment=self.notify_comment,
            **requester_fields,
        )

    @staticmethod
    def format_result(result: InteractionResult) -> str:
        """Format a terminal result with a stable outcome prefix.

        Args:
            result: Consolidated interaction result.

        Returns:
            One line beginning with the outcome prefix.
        """
        if result.escalated or result.status == InteractionStatus.ESCALATED:
            message = ""
            if "message" in result.action_metadata:
                message = f" {result.action_metadata['message']}"
            return f"[escalated]{message}"
        if result.status == InteractionStatus.TIMEOUT:
            return "[timeout] No se recibió una respuesta dentro del tiempo límite."
        if result.status == InteractionStatus.CANCELLED:
            return "[cancelled] La interacción fue cancelada."
        if result.consolidated_value is True:
            return "[approved] Solicitud aprobada." + HumanApprovalTool._comment_suffix(result)
        if result.consolidated_value is False:
            return "[denied] Solicitud rechazada." + HumanApprovalTool._comment_suffix(result)
        return "[no-response] No se alcanzó un consenso."

    @staticmethod
    def _comment_suffix(result: InteractionResult) -> str:
        """Return `` Motivo: <c1> | <c2>`` for the non-empty comments in vote order, or ``""``."""
        comments = [response.comment for response in result.responses if response.comment]
        return f" Motivo: {' | '.join(comments)}" if comments else ""

    async def _execute(self, **kwargs: Any) -> str:
        """Execute the approval using only the manager captured by ``bind_policy``."""
        if self._manager is None:
            return (
                f"{self.name}: approval system unavailable — no HumanInteractionManager is bound "
                "to this tool. Please try again later."
            )
        if self._policy_id is None:
            return f"{self.name}: approval system not configured — no escalation policy is bound."
        channel = self._resolve_channel()
        if channel is None:
            return (
                f"{self.name}: the first approval tier names no channel and the bound manager does not "
                "have exactly one. Please contact an administrator."
            )
        if channel not in getattr(self._manager, "channels", {}):
            return (
                f"{self.name}: approval channel '{channel}' is not connected on the bound "
                "manager. Please contact an administrator."
            )

        requester = await self._requester_email()
        interaction = self.build_interaction(requester, **kwargs)
        if self.wait_strategy == WaitStrategy.SUSPEND:
            interaction_id = await self._manager.request_human_input_async(
                interaction,
                channel=channel,
                schedule_timeout=True,
            )
            self.logger.info(
                "%s SUSPEND: raising HumanInteractionInterrupt for interaction %s (policy_id=%s)",
                self.name,
                interaction_id,
                self._policy_id,
            )
            raise HumanInteractionInterrupt(
                prompt=interaction.question,
                interaction_id=interaction_id,
                policy_id=self._policy_id,
            )

        result = await self._manager.request_human_input(
            interaction,
            channel=channel,
        )
        return self.format_result(result)
