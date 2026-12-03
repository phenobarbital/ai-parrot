"""Tests for HITL policy bootstrap wiring and the ``parrot.human`` lazy exports."""

from __future__ import annotations

import asyncio
import sys
import types
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from pydantic import BaseModel

from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.human import get_default_human_manager, set_default_human_manager
from parrot.human.actions.notify import NotifyConfig
from parrot.human.approval import HumanApprovalTool
from parrot.human.bootstrap import setup_hitl_policy
from parrot.human.events import HitlTierEvent, TierCallback
from parrot.human.models import (
    EscalationActionType,
    EscalationPolicy,
    EscalationTier,
    HumanResponse,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    WaitStrategy,
)


class _ApprovalArgs(BaseModel):
    """Empty schema for the fixed-question approval tools used here."""


@pytest.fixture(autouse=True)
def reset_default_manager() -> Iterator[None]:
    """Keep the process-wide manager isolated between tests."""
    set_default_human_manager(None)
    yield
    set_default_human_manager(None)


def _policy(
    *,
    channel: str = "teams",
    on_event: TierCallback | None = None,
) -> EscalationPolicy:
    """Build a one-tier policy for bootstrap tests."""
    return EscalationPolicy.build(
        "Bootstrap policy",
        [
            EscalationTier.interact(
                "review",
                ["reviewer"],
                channel=channel,
                timeout=30,
            )
        ],
        on_event=on_event,
    )


def _tool(name: str, *, wait_strategy: WaitStrategy = WaitStrategy.BLOCK) -> HumanApprovalTool:
    """Build a policy-bound approval tool with no LLM-facing arguments."""
    return HumanApprovalTool(
        name=name,
        description="Ask a reviewer for approval.",
        args_schema=_ApprovalArgs,
        question_template="Approve this request?",
        wait_strategy=wait_strategy,
    )


@pytest.mark.asyncio
async def test_setup_hitl_policy_no_manager(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A missing manager leaves fresh and existing tool bindings unchanged."""
    import parrot.human as human

    policy = _policy()
    fresh = _tool("fresh")
    existing = _tool("existing")
    previous_manager = MagicMock()
    existing.bind_policy(policy, manager=previous_manager)
    resolve_default = MagicMock(return_value=None)

    with monkeypatch.context() as scoped:
        scoped.setattr(human, "get_default_human_manager", resolve_default)
        with caplog.at_level("WARNING", logger="parrot.human.bootstrap"):
            configured = await setup_hitl_policy(policy, tools=[fresh, existing])

    assert configured is False
    resolve_default.assert_called_once_with()
    assert fresh._manager is None
    assert existing._manager is previous_manager
    assert existing._policy_id == policy.policy_id
    assert get_default_human_manager() is None
    warnings = [record for record in caplog.records if "no HumanInteractionManager" in record.message]
    assert len(warnings) == 1


@pytest.mark.asyncio
async def test_setup_hitl_policy_registers_and_binds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bootstrap registers notify config and binds every tool idempotently."""
    import parrot.human.bootstrap as bootstrap_module

    policy = _policy()
    notify = NotifyConfig(default_provider="email", provider_options={})
    manager = MagicMock()
    manager.channels = {"teams": object()}
    tools = [_tool("first"), _tool("second")]
    teams_setup = AsyncMock()
    monkeypatch.setattr(bootstrap_module, "_setup_teams", teams_setup)

    assert await setup_hitl_policy(policy, manager=manager, notify=notify, tools=tools) is True
    assert await setup_hitl_policy(policy, manager=manager, notify=notify, tools=tools) is True

    assert manager.register_policy.call_args_list == [
        call(policy, notify=notify),
        call(policy, notify=notify),
    ]
    teams_setup.assert_not_awaited()
    for tool in tools:
        assert tool._manager is manager
        assert tool._policy_id == policy.policy_id
    assert get_default_human_manager() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("has_different_default", [False, True])
async def test_setup_hitl_policy_custom_manager(has_different_default: bool) -> None:
    """A supplied manager receives registration and both approval request modes."""
    policy = _policy()
    custom = MagicMock()
    custom.channels = {"teams": object()}
    custom.request_human_input = AsyncMock(
        return_value=InteractionResult(
            interaction_id="block-id",
            status=InteractionStatus.COMPLETED,
            consolidated_value=True,
        )
    )
    custom.request_human_input_async = AsyncMock(return_value="suspend-id")

    different_default = None
    if has_different_default:
        different_default = MagicMock()
        different_default.channels = {"teams": object()}
        different_default.request_human_input = AsyncMock()
        different_default.request_human_input_async = AsyncMock()
    set_default_human_manager(different_default)

    block = _tool("block")
    suspend = _tool("suspend", wait_strategy=WaitStrategy.SUSPEND)
    assert await setup_hitl_policy(policy, manager=custom, tools=[block, suspend]) is True

    assert (await block._execute()).startswith("[approved]")
    with pytest.raises(HumanInteractionInterrupt) as exc_info:
        await suspend._execute()

    assert exc_info.value.interaction_id == "suspend-id"
    custom.register_policy.assert_called_once_with(policy, notify=None)
    custom.request_human_input.assert_awaited_once()
    custom.request_human_input_async.assert_awaited_once()
    assert get_default_human_manager() is different_default
    if different_default is not None:
        different_default.request_human_input.assert_not_awaited()
        different_default.request_human_input_async.assert_not_awaited()


@pytest.mark.asyncio
async def test_setup_hitl_policy_teams_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Teams setup failures warn without preventing policy registration."""
    policy = _policy()

    unavailable_manager = MagicMock()
    unavailable_manager.channels = {}
    with monkeypatch.context() as scoped:
        scoped.setitem(sys.modules, "parrot.human.channels.teams", None)
        with caplog.at_level("WARNING", logger="parrot.human.bootstrap"):
            assert await setup_hitl_policy(policy, app=object(), manager=unavailable_manager) is True
    unavailable_manager.register_policy.assert_called_once_with(policy, notify=None)
    assert "integration is unavailable" in caplog.text

    module = types.ModuleType("parrot.human.channels.teams")

    class ConfiguredTeamsHitlConfig:
        """Teams config double with a usable app id."""

        app_id = "configured-app"

    setup_teams_hitl = AsyncMock()
    module.TeamsHitlConfig = ConfiguredTeamsHitlConfig
    module.setup_teams_hitl = setup_teams_hitl

    missing_app_manager = MagicMock()
    missing_app_manager.channels = {}
    caplog.clear()
    with monkeypatch.context() as scoped:
        scoped.setitem(sys.modules, "parrot.human.channels.teams", module)
        with caplog.at_level("WARNING", logger="parrot.human.bootstrap"):
            assert await setup_hitl_policy(policy, manager=missing_app_manager) is True
    setup_teams_hitl.assert_not_awaited()
    missing_app_manager.register_policy.assert_called_once_with(policy, notify=None)
    assert "no aiohttp application" in caplog.text

    class EmptyTeamsHitlConfig:
        """Teams config double with no configured app id."""

        app_id = ""

    module.TeamsHitlConfig = EmptyTeamsHitlConfig
    missing_id_manager = MagicMock()
    missing_id_manager.channels = {}
    caplog.clear()
    with monkeypatch.context() as scoped:
        scoped.setitem(sys.modules, "parrot.human.channels.teams", module)
        with caplog.at_level("WARNING", logger="parrot.human.bootstrap"):
            assert await setup_hitl_policy(policy, app=object(), manager=missing_id_manager) is True
    setup_teams_hitl.assert_not_awaited()
    missing_id_manager.register_policy.assert_called_once_with(policy, notify=None)
    assert "MSTEAMS_HITL_APP_ID is empty" in caplog.text

    app = object()
    configured_manager = MagicMock()
    configured_manager.channels = {}
    configured_manager.startup = AsyncMock()

    async def register_teams(
        target_app: Any,
        target_manager: Any,
        config: Any,
        channel_name: str,
    ) -> None:
        """Model the integration helper's channel registration side effect."""
        assert target_app is app
        assert isinstance(config, ConfiguredTeamsHitlConfig)
        target_manager.channels[channel_name] = object()

    module.TeamsHitlConfig = ConfiguredTeamsHitlConfig
    module.setup_teams_hitl = AsyncMock(side_effect=register_teams)
    with monkeypatch.context() as scoped:
        scoped.setitem(sys.modules, "parrot.human.channels.teams", module)
        assert await setup_hitl_policy(policy, app=app, manager=configured_manager) is True
        assert await setup_hitl_policy(policy, app=app, manager=configured_manager) is True

    module.setup_teams_hitl.assert_awaited_once()
    configured_manager.startup.assert_awaited_once()
    assert configured_manager.register_policy.call_count == 2


@pytest.mark.asyncio
async def test_custom_manager_bootstrap_to_tool(hitl_manager: Any, tier_events: Any) -> None:
    """Bootstrap drives real BLOCK/SUSPEND requests through the supplied manager."""
    policy = _policy(channel="fake", on_event=tier_events)
    notify = NotifyConfig(default_provider="email", provider_options={})
    different_default = MagicMock()
    set_default_human_manager(different_default)
    block = _tool("block")
    suspend = _tool("suspend", wait_strategy=WaitStrategy.SUSPEND)

    assert (
        await setup_hitl_policy(
            policy,
            manager=hitl_manager,
            notify=notify,
            tools=[block, suspend],
        )
        is True
    )
    assert get_default_human_manager() is different_default

    with pytest.raises(HumanInteractionInterrupt) as exc_info:
        await suspend._execute()
    suspended_id = exc_info.value.interaction_id
    fake_channel = hitl_manager.channels["fake"]
    assert (suspended_id, "reviewer") in fake_channel.sent

    blocking_call = asyncio.create_task(block._execute())
    for _ in range(10):
        if len(fake_channel.sent) >= 2:
            break
        await asyncio.sleep(0)
    assert len(fake_channel.sent) >= 2
    blocking_id = fake_channel.sent[-1][0]
    await hitl_manager.receive_response(
        HumanResponse(
            interaction_id=blocking_id,
            respondent="reviewer",
            response_type=InteractionType.APPROVAL,
            value=True,
        )
    )

    assert (await asyncio.wait_for(blocking_call, timeout=1)).startswith("[approved]")
    assert await hitl_manager.cancel_pending(suspended_id) is True
    for _ in range(5):
        await asyncio.sleep(0)

    assert block._manager is hitl_manager
    assert suspend._manager is hitl_manager
    assert policy.policy_id in hitl_manager._policy_actions
    assert any(event.kind == "entered" for event in tier_events.events)


def test_lazy_exports() -> None:
    """Every new public name resolves through the package lazy-export table."""
    import parrot.human as human

    expected = {
        "HumanApprovalTool": HumanApprovalTool,
        "setup_hitl_policy": setup_hitl_policy,
        "EscalationTier": EscalationTier,
        "EscalationPolicy": EscalationPolicy,
        "EscalationActionType": EscalationActionType,
        "HitlTierEvent": HitlTierEvent,
        "TierCallback": TierCallback,
    }

    assert set(expected) <= set(human.__all__)
    assert {name: human._LAZY_EXPORTS[name] for name in expected} == {
        "HumanApprovalTool": ".approval",
        "setup_hitl_policy": ".bootstrap",
        "EscalationTier": ".models",
        "EscalationPolicy": ".models",
        "EscalationActionType": ".models",
        "HitlTierEvent": ".events",
        "TierCallback": ".events",
    }
    for name, value in expected.items():
        assert getattr(human, name) is value
