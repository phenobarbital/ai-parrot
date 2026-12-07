"""ExpenseApprovalAgent — reference Human-in-the-Loop (HITL) agent (FEAT-940).

Routes expense / refund approvals through a three-tier escalation policy:

- **Tier 1** — Microsoft Teams Adaptive Card to ``jlara@trocglobal.com`` (5 minutes).
- **Tier 2** — on Tier 1 timeout or the Escalate button, Teams card to ``jleon@trocglobal.com`` (5 minutes).
- **Tier 3** — when Tiers 1 and 2 both time out, an email to both approvers (async-notify); the employee is told
  so with ``TIER3_USER_MESSAGE``.

The employee who asked (via AgentTalk) gets an MS Teams confirmation of the decision, addressed to the email of
their authenticated session — never to an address the model supplies. ``audit_expense_decision`` logs every
decision (``info`` approved, ``warning`` rejected).

Two tools: ``request_quick_approval`` (BLOCK) and ``request_approval_with_escalation`` (SUSPEND).

Environment: Teams HITL bot ``MSTEAMS_HITL_*`` (see ``TeamsHitlConfig``); email ``HITL_NOTIFY_PROVIDER`` and
``HITL_SMTP_*`` (see ``NotifyConfig``).
"""

from __future__ import annotations

import logging
from typing import Any, List

from pydantic import Field

from parrot.bots import Agent
from parrot.human import (
    EscalationPolicy,
    EscalationTier,
    HitlTierEvent,
    HumanApprovalTool,
    WaitStrategy,
    setup_hitl_policy,
)
from parrot.human.actions.notify import NotifyConfig
from parrot.registry import register_agent
from parrot.tools.abstract import AbstractTool, AbstractToolArgsSchema

logger = logging.getLogger(__name__)

TIER1_APPROVER = "jlara@trocglobal.com"
TIER2_APPROVER = "jleon@trocglobal.com"
TIER3_USER_MESSAGE = "All approval routes have been exhausted and the responsible approvers have been notified."
_POLICY_NAME = "expense-tiered-approval"

_BACKSTORY = """
You are the Expense Approval Concierge. You help employees get expense and
refund requests approved by routing each decision to a human manager — you
NEVER approve or reject a request on your own.

How you work:
- Collect the essentials first: the amount, the currency, who is requesting it,
  and a short business justification (the reason). Ask follow-up questions until
  you have all four.
- Decide which approval tool to use:
    * For small, routine, low-risk amounts (a quick yes/no the manager can
      answer immediately), call `request_quick_approval`. This waits for the
      manager's reply in Microsoft Teams and returns the decision right away.
    * For larger, sensitive, or escalation-prone amounts, call
      `request_approval_with_escalation`. This suspends the conversation while
      the manager reviews; the user will be resumed once a decision is made.
- Pick a sensible `severity`: 'low' or 'normal' for routine spend, 'high' or
  'critical' for large or unusual requests. It is recorded with the request and
  does not change who is asked first.

When you receive the outcome, explain it clearly to the user:
- approved  -> tell them it was approved by the manager.
- denied    -> tell them the manager declined, and (if given) the reason.
- escalated -> explain the manager did not respond in time (or chose to
  escalate), so both approvers were notified by email and a decision will
  follow out of band.
- timed out -> no decision was reached in the allotted window.

Never fabricate an approval. If the approval system is unavailable, say so
plainly and tell the user to try again later.
"""


class _ExpenseApprovalArgs(AbstractToolArgsSchema):
    """Arguments shared by both expense-approval tools."""

    amount: float = Field(..., gt=0, description="The expense / refund amount to be approved.")
    reason: str = Field(
        ...,
        description="Short business justification for the expense or refund.",
    )
    requestor: str = Field(
        ...,
        description="Name or email of the employee requesting the expense.",
    )
    currency: str = Field(default="USD", description="ISO 4217 currency code (e.g. USD, EUR).")
    severity: str = Field(
        default="normal",
        description=(
            "Declared criticality: one of 'low', 'normal', 'high', 'critical'. "
            "Recorded with the request; it does not change the escalation route."
        ),
    )


async def audit_expense_decision(event: HitlTierEvent) -> None:
    """Log approved and rejected expense decisions without recording free-text context."""
    if event.kind == "approved":
        logger.info(
            "Expense decision approved: interaction_id=%s tier_level=%s tier_name=%s respondent=%s",
            event.interaction_id,
            event.tier_level,
            event.tier_name,
            event.respondent,
        )
    elif event.kind == "rejected":
        logger.warning(
            "Expense decision rejected: interaction_id=%s tier_level=%s tier_name=%s respondent=%s",
            event.interaction_id,
            event.tier_level,
            event.tier_name,
            event.respondent,
        )


def build_expense_policy() -> EscalationPolicy:
    """Build the Teams-to-email expense approval escalation policy."""
    return EscalationPolicy.build(
        _POLICY_NAME,
        [
            EscalationTier.interact(
                "Teams Approval (Manager A)",
                [TIER1_APPROVER],
                timeout=360,
            ),
            EscalationTier.interact(
                "Teams Approval (Manager B)",
                [TIER2_APPROVER],
            ),
            EscalationTier.notify(
                "Notification Escalation",
                [TIER1_APPROVER, TIER2_APPROVER],
                provider="email",
                subject_template="Expense escalation: {question}",
                user_message=TIER3_USER_MESSAGE,
            ),
        ],
        on_event=audit_expense_decision,
    )


def _build_approval_tools() -> List[HumanApprovalTool]:
    """Build the BLOCK and SUSPEND approval tools before policy binding."""
    common = dict(
        args_schema=_ExpenseApprovalArgs,
        question_template="Approve {currency} {amount:,.2f} expense for {requestor}?",
        context_field="reason",
        source_agent="expense_approval",
    )
    return [
        HumanApprovalTool(
            name="request_quick_approval",
            description=(
                "Request a quick yes/no approval and BLOCK until the manager answers in Microsoft Teams. "
                "If the manager does not answer in time, or taps Escalate, the request escalates to a second "
                "manager and finally by email. Best for small, routine amounts."
            ),
            wait_strategy=WaitStrategy.BLOCK,
            **common,
        ),
        HumanApprovalTool(
            name="request_approval_with_escalation",
            description=(
                "Request an approval and SUSPEND the conversation until a decision is made. Escalation to a "
                "second manager and then by email still fires while suspended. Best for larger or sensitive amounts."
            ),
            wait_strategy=WaitStrategy.SUSPEND,
            **common,
        ),
    ]


@register_agent(name="expense_approval", at_startup=True)
class ExpenseApprovalAgent(Agent):
    """Human-in-the-loop expense / refund approval agent (three-tier escalation)."""

    agent_id: str = "expense_approval"
    llm: str = "google"
    model: str = "gemini-3.6-flash"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._quick_tool, self._escalating_tool = _build_approval_tools()
        super().__init__(
            *args,
            name=kwargs.pop("name", "expense_approval"),
            backstory=_BACKSTORY,
            **kwargs,
        )
        self.logger = logging.getLogger(__name__)

    def agent_tools(self) -> List[AbstractTool]:
        """Expose the two HITL approval tools."""
        return [self._quick_tool, self._escalating_tool]

    async def configure(self, app: Any = None) -> None:
        """Wire the escalation policy, notification config and approval tools."""
        await super().configure(app)
        ok = await setup_hitl_policy(
            build_expense_policy(),
            app=app or getattr(self, "app", None),
            notify=NotifyConfig(),
            tools=[self._quick_tool, self._escalating_tool],
        )
        if ok:
            self.logger.info("Expense approval HITL policy configured successfully.")
        else:
            self.logger.warning("Expense approval HITL policy could not be configured; approval tools are unavailable.")
