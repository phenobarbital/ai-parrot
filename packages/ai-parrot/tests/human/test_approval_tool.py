"""Unit tests for parrot.human.approval.HumanApprovalTool (FEAT-940 M6)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import Field

from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.human import set_default_human_manager
from parrot.human.approval import HumanApprovalTool
from parrot.human.models import (
    EscalationPolicy,
    EscalationTier,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    Severity,
    TimeoutAction,
    WaitStrategy,
)
from parrot.tools.abstract import AbstractToolArgsSchema
from parrot.tools.manager import ToolManager
from parrot.utils import helpers
from parrot.utils.helpers import RequestContext


class _Args(AbstractToolArgsSchema):
    """LLM-facing arguments for the test approval tool."""

    amount: float = Field(..., gt=0)
    reason: str
    requestor: str
    currency: str = "USD"
    severity: str = "normal"


@pytest.fixture(autouse=True)
def reset_default_manager() -> Iterator[None]:
    """Keep the process-wide manager isolated between tests."""
    set_default_human_manager(None)
    yield
    set_default_human_manager(None)


@pytest.fixture
def policy() -> EscalationPolicy:
    """Return a three-tier policy whose first tier is an approval interaction."""
    return EscalationPolicy.build(
        "expense test",
        [
            EscalationTier.interact("t1", ["a@x.com"], timeout=60),
            EscalationTier.interact("t2", ["b@x.com"]),
            EscalationTier.notify("t3", ["a@x.com", "b@x.com"]),
        ],
    )


@pytest.fixture
def fake_manager() -> MagicMock:
    """Return a manager double with a connected Teams channel."""
    manager = MagicMock()
    manager.channels = {"teams": object()}
    manager.request_human_input = AsyncMock(return_value=_result(InteractionStatus.COMPLETED, value=True))
    manager.request_human_input_async = AsyncMock(return_value="iid")
    return manager


@pytest.fixture
def make_tool() -> Callable[..., HumanApprovalTool]:
    """Return a factory for consistently configured approval tools."""

    def _make_tool(**overrides: Any) -> HumanApprovalTool:
        values: dict[str, Any] = {
            "name": "approve_expense",
            "description": "Approve an expense request.",
            "args_schema": _Args,
            "question_template": "Approve {amount} {currency} for {requestor}: {reason}",
            "context_field": "reason",
            "source_agent": "expense-agent",
        }
        values.update(overrides)
        return HumanApprovalTool(**values)

    return _make_tool


@pytest.fixture
def requester_context() -> Iterator[str]:
    """Bind a request carrying an authenticated email to the request ContextVar."""
    email = "requester@example.com"
    request = SimpleNamespace(user=SimpleNamespace(email=email))
    token = helpers._current_ctx.set(RequestContext(request=request))
    try:
        yield email
    finally:
        helpers._current_ctx.reset(token)


def _result(
    status: InteractionStatus,
    *,
    value: Any = None,
    escalated: bool = False,
    action_metadata: dict[str, Any] | None = None,
) -> InteractionResult:
    """Build a compact interaction result for formatting and execution tests."""
    return InteractionResult(
        interaction_id="result-id",
        status=status,
        consolidated_value=value,
        escalated=escalated,
        action_metadata=action_metadata or {},
    )


@pytest.mark.asyncio
async def test_approval_tool_unbound_or_no_manager(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    fake_manager: MagicMock,
) -> None:
    """Missing manager, policy, or channel produces an actionable string."""
    arguments = {
        "amount": 10.0,
        "reason": "Travel",
        "requestor": "prompt-value",
        "currency": "USD",
    }

    unbound = make_tool()
    assert "no HumanInteractionManager is bound" in await unbound._execute(**arguments)

    unbound.bind_policy(policy)
    assert "no HumanInteractionManager is bound" in await unbound._execute(**arguments)

    no_policy = make_tool()
    no_policy._manager = fake_manager
    assert "no escalation policy is bound" in await no_policy._execute(**arguments)

    missing_channel = make_tool()
    fake_manager.channels = {}
    missing_channel.bind_policy(policy, manager=fake_manager)
    assert "is not connected on the bound manager" in await missing_channel._execute(**arguments)


def test_approval_tool_builds_interaction(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    fake_manager: MagicMock,
) -> None:
    """The interaction carries first-tier wiring, bounded context, and severity."""
    tool = make_tool()
    tool.bind_policy(policy, manager=fake_manager)
    long_reason = f"  {'x' * 600}  "

    interaction = tool.build_interaction(
        "requester@example.com",
        amount=125.5,
        currency="EUR",
        requestor="Prompt Person",
        reason=long_reason,
        severity="HIGH",
    )

    assert interaction.question.startswith("Approve 125.5 EUR for Prompt Person:")
    assert interaction.context == "x" * 500
    assert interaction.interaction_type == InteractionType.APPROVAL
    assert interaction.target_humans == ["a@x.com"]
    assert interaction.timeout == 60
    assert interaction.timeout_action == TimeoutAction.ESCALATE
    assert interaction.policy_id == policy.policy_id
    assert interaction.severity == Severity.HIGH
    assert interaction.source_agent == "expense-agent"

    invalid = tool.build_interaction(
        None,
        amount=10,
        currency="USD",
        requestor="Prompt Person",
        reason="Reason",
        severity="urgent",
    )
    assert invalid.severity == Severity.NORMAL


@pytest.mark.asyncio
async def test_approval_tool_requester_from_session(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    fake_manager: MagicMock,
    requester_context: str,
) -> None:
    """Only the authenticated session email is used for requester notification."""
    tool = make_tool()
    tool.bind_policy(policy, manager=fake_manager)

    await tool._execute(
        amount=20,
        reason="Hotel",
        requestor="attacker@example.net",
        currency="USD",
        severity="normal",
    )

    interaction = fake_manager.request_human_input.await_args.args[0]
    assert interaction.originator == requester_context
    assert interaction.notify_recipient == requester_context
    assert interaction.notify_channel == "teams"
    assert "attacker@example.net" in interaction.question


@pytest.mark.asyncio
async def test_approval_tool_no_email_skips_notify(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    fake_manager: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A missing session email warns once while still sending the approval request."""
    tool = make_tool()
    tool.bind_policy(policy, manager=fake_manager)

    with caplog.at_level("WARNING", logger=tool.logger.name):
        await tool._execute(
            amount=20,
            reason="Hotel",
            requestor="llm@example.net",
            currency="USD",
        )

    interaction = fake_manager.request_human_input.await_args.args[0]
    assert interaction.originator is None
    assert interaction.notify_recipient is None
    assert interaction.notify_channel is None
    assert fake_manager.request_human_input.await_count == 1
    warnings = [record for record in caplog.records if "no requester email" in record.message]
    assert len(warnings) == 1


@pytest.mark.asyncio
async def test_approval_tool_block_and_suspend(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    fake_manager: MagicMock,
    requester_context: str,
) -> None:
    """BLOCK formats the response and SUSPEND raises the interaction interrupt."""
    block = make_tool()
    block.bind_policy(policy, manager=fake_manager)
    result = await block._execute(
        amount=20,
        reason="Hotel",
        requestor="Prompt Person",
        currency="USD",
    )
    assert result.startswith("[approved]")

    suspend = make_tool(wait_strategy=WaitStrategy.SUSPEND)
    suspend.bind_policy(policy, manager=fake_manager)
    with pytest.raises(HumanInteractionInterrupt) as exc_info:
        await suspend._execute(
            amount=30,
            reason="Flight",
            requestor="Prompt Person",
            currency="USD",
        )

    assert exc_info.value.interaction_id == "iid"
    assert exc_info.value.policy_id == policy.policy_id
    call = fake_manager.request_human_input_async.await_args
    assert call.kwargs["channel"] == "teams"
    assert call.kwargs["schedule_timeout"] is True


def test_format_result_variants() -> None:
    """Every terminal form has its prefix and conflicts remain neutral."""
    escalated = _result(
        InteractionStatus.ESCALATED,
        action_metadata={"message": "Forwarded to finance."},
    )
    assert HumanApprovalTool.format_result(escalated) == "[escalated] Forwarded to finance."
    assert HumanApprovalTool.format_result(_result(InteractionStatus.TIMEOUT)).startswith("[timeout]")
    assert HumanApprovalTool.format_result(_result(InteractionStatus.CANCELLED)).startswith("[cancelled]")
    assert HumanApprovalTool.format_result(_result(InteractionStatus.COMPLETED, value=True)).startswith("[approved]")
    assert HumanApprovalTool.format_result(_result(InteractionStatus.COMPLETED, value=False)).startswith("[denied]")

    conflict = HumanApprovalTool.format_result(_result(InteractionStatus.COMPLETED, value={"conflict": True}))
    assert conflict == "[no-response] No se alcanzó un consenso."
    assert not conflict.startswith("[approved]")


@pytest.mark.asyncio
async def test_bound_manager_is_stable(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    requester_context: str,
) -> None:
    """Default replacement cannot reroute a binding, while explicit rebind replaces it."""
    first_manager = MagicMock()
    first_manager.channels = {"teams": object()}
    first_manager.request_human_input = AsyncMock(return_value=_result(InteractionStatus.COMPLETED, value=True))
    second_manager = MagicMock()
    second_manager.channels = {"teams": object()}
    second_manager.request_human_input = AsyncMock(return_value=_result(InteractionStatus.COMPLETED, value=False))

    set_default_human_manager(first_manager)
    tool = make_tool()
    tool.bind_policy(policy)
    set_default_human_manager(second_manager)

    arguments = {
        "amount": 40,
        "reason": "Conference",
        "requestor": "Prompt Person",
        "currency": "USD",
    }
    assert (await tool._execute(**arguments)).startswith("[approved]")
    first_manager.request_human_input.assert_awaited_once()
    second_manager.request_human_input.assert_not_awaited()

    replacement = EscalationPolicy.build(
        "replacement",
        [EscalationTier.interact("replacement-tier", ["new@x.com"], timeout=90)],
    )
    tool.bind_policy(replacement, manager=second_manager)
    assert (await tool._execute(**arguments)).startswith("[denied]")
    rebound_interaction = second_manager.request_human_input.await_args.args[0]
    assert rebound_interaction.policy_id == replacement.policy_id
    assert rebound_interaction.target_humans == ["new@x.com"]
    assert rebound_interaction.timeout == 90


@pytest.mark.asyncio
async def test_suspend_interrupt_survives_the_tool_manager(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    fake_manager: MagicMock,
    requester_context: str,
) -> None:
    """The SUSPEND interrupt reaches the caller through the real execution path."""
    suspend = make_tool(wait_strategy=WaitStrategy.SUSPEND)
    suspend.bind_policy(policy, manager=fake_manager)
    tools = ToolManager()
    tools.register_tool(suspend)

    with pytest.raises(HumanInteractionInterrupt) as exc_info:
        await tools.execute_tool(
            suspend.name,
            {"amount": 30, "reason": "Flight", "requestor": "Prompt Person", "currency": "USD"},
        )

    assert exc_info.value.interaction_id == "iid"


def test_clone_keeps_configuration_and_binding(
    make_tool: Callable[..., HumanApprovalTool], policy: EscalationPolicy, fake_manager: MagicMock
) -> None:
    """A clone carries the same wiring and the same policy/manager binding."""
    original = make_tool(routing_meta={"requires_grant": True})
    original.bind_policy(policy, manager=fake_manager)

    clone = original.clone()
    assert clone.routing_meta == original.routing_meta

    assert clone is not original
    assert clone.args_schema is original.args_schema
    assert clone.question_template == original.question_template
    assert clone._manager is fake_manager
    assert clone._policy_id == policy.policy_id


@pytest.mark.asyncio
async def test_first_tier_without_channel_uses_the_only_channel(
    make_tool: Callable[..., HumanApprovalTool],
    policy: EscalationPolicy,
    fake_manager: MagicMock,
    requester_context: str,
) -> None:
    """A tier that names no channel works with a single-channel manager and explains itself otherwise."""
    policy.tiers[0].channel_type = None
    tool = make_tool()
    tool.bind_policy(policy, manager=fake_manager)
    arguments = {"amount": 1, "reason": "Taxi", "requestor": "Person", "currency": "USD"}

    assert (await tool._execute(**arguments)).startswith("[approved]")
    assert fake_manager.request_human_input.await_args.kwargs["channel"] == "teams"

    fake_manager.channels = {"teams": object(), "web": object()}
    assert "names no channel" in await tool._execute(**arguments)
