"""Tests for HumanInteractionManager and HumanDecisionNode."""
import asyncio

import pytest
import pytz
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.manager import HumanInteractionManager
from parrot.human.node import HumanDecisionNode
from parrot.human.models import (
    BusinessHours,
    ConsensusMode,
    EscalationActionType,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
    HumanResponse,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    PromptState,
    Severity,
    TimeoutAction,
)
from .human.conftest import _RecordingHitlJournal

@pytest.fixture
def mock_channel():
    """Create a mock HumanChannel."""
    channel = MagicMock()
    channel.channel_type = "test"
    channel.send_interaction = AsyncMock(return_value=True)
    channel.send_notification = AsyncMock()
    channel.cancel_interaction = AsyncMock()
    channel.register_response_handler = AsyncMock()
    return channel


@pytest.fixture
def mock_redis():
    """Create a mock Redis client."""
    redis = AsyncMock()
    redis.setex = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.publish = AsyncMock()
    redis.close = AsyncMock()
    return redis


@pytest.fixture
def manager(mock_channel, mock_redis):
    """Create a manager with mocked dependencies."""
    mgr = HumanInteractionManager(
        channels={"test": mock_channel},
        event_journal=_RecordingHitlJournal(mock_redis),
    )
    mgr._redis = mock_redis
    return mgr


class TestConsensusEvaluation:
    """Test consensus logic without Redis/async."""

    def _make_response(self, value, respondent="u1"):
        return HumanResponse(
            interaction_id="test",
            respondent=respondent,
            response_type=InteractionType.APPROVAL,
            value=value,
        )

    def test_first_response_resolves_immediately(self):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1", "u2"],
            consensus_mode=ConsensusMode.FIRST_RESPONSE,
        )
        responses = [self._make_response(True, "u1")]
        reached, value = HumanInteractionManager._evaluate_consensus(
            interaction, responses
        )
        assert reached is True
        assert value is True

    def test_all_required_unanimous(self):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1", "u2"],
            consensus_mode=ConsensusMode.ALL_REQUIRED,
        )
        responses = [
            self._make_response(True, "u1"),
            self._make_response(True, "u2"),
        ]
        reached, value = HumanInteractionManager._evaluate_consensus(
            interaction, responses
        )
        assert reached is True
        assert value is True

    def test_all_required_conflict(self):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1", "u2"],
            consensus_mode=ConsensusMode.ALL_REQUIRED,
        )
        responses = [
            self._make_response(True, "u1"),
            self._make_response(False, "u2"),
        ]
        reached, value = HumanInteractionManager._evaluate_consensus(
            interaction, responses
        )
        assert reached is True
        assert value["conflict"] is True

    def test_all_required_partial(self):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1", "u2"],
            consensus_mode=ConsensusMode.ALL_REQUIRED,
        )
        responses = [self._make_response(True, "u1")]
        reached, _ = HumanInteractionManager._evaluate_consensus(
            interaction, responses
        )
        assert reached is False

    def test_majority_reached(self):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1", "u2", "u3"],
            consensus_mode=ConsensusMode.MAJORITY,
        )
        responses = [
            self._make_response(True, "u1"),
            self._make_response(True, "u2"),
        ]
        reached, value = HumanInteractionManager._evaluate_consensus(
            interaction, responses
        )
        assert reached is True
        assert value is True

    def test_majority_not_reached(self):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1", "u2", "u3"],
            consensus_mode=ConsensusMode.MAJORITY,
        )
        responses = [self._make_response(True, "u1")]
        reached, _ = HumanInteractionManager._evaluate_consensus(
            interaction, responses
        )
        assert reached is False

    def test_quorum_reached(self):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1", "u2", "u3", "u4"],
            consensus_mode=ConsensusMode.QUORUM,
        )
        # 2 of 4 responded, both agree
        responses = [
            self._make_response(True, "u1"),
            self._make_response(True, "u2"),
        ]
        reached, value = HumanInteractionManager._evaluate_consensus(
            interaction, responses
        )
        assert reached is True
        assert value is True


class TestResponseValidation:
    """Test response validation."""

    def test_matching_type_is_valid(self):
        interaction = HumanInteraction(
            question="q", interaction_type=InteractionType.APPROVAL
        )
        response = HumanResponse(
            interaction_id="x",
            respondent="u1",
            response_type=InteractionType.APPROVAL,
            value=True,
        )
        assert (
            HumanInteractionManager._validate_response(interaction, response)
            is True
        )

    def test_mismatched_type_is_invalid(self):
        interaction = HumanInteraction(
            question="q", interaction_type=InteractionType.APPROVAL
        )
        response = HumanResponse(
            interaction_id="x",
            respondent="u1",
            response_type=InteractionType.FREE_TEXT,
            value="hello",
        )
        assert (
            HumanInteractionManager._validate_response(interaction, response)
            is False
        )


class TestRequestHumanInput:
    """Test the long-polling request flow."""

    @pytest.mark.asyncio
    async def test_sends_to_channel_and_waits(self, manager, mock_channel):
        interaction = HumanInteraction(
            question="Approve?",
            interaction_type=InteractionType.APPROVAL,
            target_humans=["u1"],
            timeout=0.5,
            timeout_action=TimeoutAction.CANCEL,
        )

        # Simulate a response arriving shortly after dispatch
        async def simulate_response():
            await asyncio.sleep(0.1)
            response = HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="u1",
                response_type=InteractionType.APPROVAL,
                value=True,
            )
            await manager.receive_response(response)

        asyncio.create_task(simulate_response())

        # Load the interaction back when receive_response calls _load_interaction
        manager._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )

        result = await manager.request_human_input(
            interaction, channel="test"
        )

        assert result.status == InteractionStatus.COMPLETED
        assert result.consolidated_value is True
        mock_channel.send_interaction.assert_called_once()

    @pytest.mark.asyncio
    async def test_timeout_returns_cancel(self, manager, mock_channel):
        interaction = HumanInteraction(
            question="Will you respond?",
            interaction_type=InteractionType.FREE_TEXT,
            target_humans=["u1"],
            timeout=0.2,
            timeout_action=TimeoutAction.CANCEL,
        )

        result = await manager.request_human_input(
            interaction, channel="test"
        )

        assert result.status == InteractionStatus.TIMEOUT
        assert result.timed_out is True

    @pytest.mark.asyncio
    async def test_timeout_with_default(self, manager, mock_channel):
        interaction = HumanInteraction(
            question="Approve?",
            interaction_type=InteractionType.APPROVAL,
            target_humans=["u1"],
            timeout=0.2,
            timeout_action=TimeoutAction.DEFAULT,
            default_response=False,
        )

        result = await manager.request_human_input(
            interaction, channel="test"
        )

        assert result.status == InteractionStatus.COMPLETED
        assert result.consolidated_value is False
        assert result.timed_out is True

    @pytest.mark.asyncio
    async def test_level1_policy_start_does_not_terminate_immediately(
        self, manager, mock_channel
    ):
        """Regression: a valid Tier-1 policy start must dispatch, not terminate.

        Reproduces the off-by-one where ``_resolve_interaction_policy`` seeded
        ``current_tier_level = starting_tier.level - 1``. For a level-1 start
        that yielded 0, which collided with the "no applicable starting tier"
        sentinel at the top of ``request_human_input`` and aborted the whole
        interaction with an immediate TIMEOUT (never sending the card, never
        escalating to Tier 2).
        """
        policy = EscalationPolicy(
            name="teams-then-email",
            tiers=[
                EscalationTier(
                    level=1,
                    name="Teams Approval",
                    channel_type="test",
                    action_type=EscalationActionType.INTERACT,
                    target_humans=["approver@corp.com"],
                    timeout=0.2,
                ),
                EscalationTier(
                    level=2,
                    name="Email Escalation",
                    action_type=EscalationActionType.NOTIFY,
                    timeout=3600.0,
                    action_metadata={"kind": "email", "to": ["finance@corp.com"]},
                ),
            ],
        )
        manager._policies[policy.policy_id] = policy

        interaction = HumanInteraction(
            question="Approve USD 500.00?",
            interaction_type=InteractionType.APPROVAL,
            policy_id=policy.policy_id,
            severity=Severity.NORMAL,
            timeout_action=TimeoutAction.CANCEL,
        )

        result = await manager.request_human_input(interaction, channel="test")

        # The starting tier (level 1) must seed a 1-based cursor so the guard
        # does NOT mistake it for "no applicable tier".
        assert interaction.current_tier_level == 1
        # The card was actually dispatched to the Tier-1 approver — proving the
        # request was NOT killed by the no-tier guard *before* dispatch (the bug
        # returned immediately, so send_interaction was never called).
        mock_channel.send_interaction.assert_called_once()
        # It timed out for real (no responder) rather than being aborted up front.
        assert result.timed_out is True


class TestAsyncMode:
    """Test suspend/resume mode."""

    @pytest.mark.asyncio
    async def test_returns_interaction_id(self, manager):
        interaction = HumanInteraction(
            question="q",
            target_humans=["u1"],
        )
        iid = await manager.request_human_input_async(
            interaction, channel="test"
        )
        assert iid == interaction.interaction_id
        manager._redis.setex.assert_called()

    @pytest.mark.asyncio
    async def test_no_applicable_tier_terminates_without_dispatch(
        self, manager, mock_channel
    ):
        """SUSPEND path must terminate (not dispatch) when no tier applies.

        Mirrors the guard on the BLOCK path: when every tier is gated out by
        its severity floor, ``request_human_input_async`` must persist a
        terminal TIMEOUT result and return the id WITHOUT sending a card or
        scheduling a timeout task — so the caller resolves it on its next poll.
        """
        policy = EscalationPolicy(
            name="critical-only",
            tiers=[
                EscalationTier(
                    level=1,
                    name="Critical Tier",
                    action_type=EscalationActionType.NOTIFY,
                    min_severity=Severity.CRITICAL,
                    action_metadata={"kind": "email", "to": ["soc@corp.com"]},
                ),
            ],
        )
        manager._policies[policy.policy_id] = policy

        interaction = HumanInteraction(
            question="Approve?",
            interaction_type=InteractionType.APPROVAL,
            policy_id=policy.policy_id,
            severity=Severity.LOW,  # below the tier's CRITICAL floor
        )

        # Back the mocked redis with a tiny in-memory store so the persisted
        # terminal result can be read back via get_result.
        store: dict = {}
        manager._redis._store = store
        manager._redis.setex = AsyncMock(
            side_effect=lambda key, ttl, val: store.__setitem__(key, val)
        )
        manager._redis.get = AsyncMock(side_effect=lambda key: store.get(key))
        manager._redis.set = AsyncMock(
            side_effect=lambda key, value, nx, ex: None if nx and key in store else store.setdefault(key, value)
        )

        iid = await manager.request_human_input_async(
            interaction, channel="test"
        )

        assert iid == interaction.interaction_id
        # No tier applied -> the 1-based cursor was never seeded.
        assert interaction.current_tier_level == 0
        # Nothing was dispatched and no timeout task was scheduled.
        mock_channel.send_interaction.assert_not_called()
        assert interaction.interaction_id not in manager._timeout_tasks
        # A terminal TIMEOUT result is available for the caller's next poll.
        result = await manager.get_result(interaction.interaction_id)
        assert result is not None
        assert result.status == InteractionStatus.TIMEOUT
        assert result.timed_out is True


class TestClose:
    """Test cleanup."""

    @pytest.mark.asyncio
    async def test_close_releases_resources(self, manager, mock_redis):
        await manager.close()
        mock_redis.close.assert_called_once()
        assert manager._redis is None
        assert len(manager._pending_futures) == 0


class TestTerminalClaims:
    """Test atomic terminal-result ownership and local reconciliation."""

    @pytest.mark.asyncio
    async def test_terminal_result_claim(self, manager, mock_redis):
        """Only the first journal-backed writer owns result and evidence."""
        interaction = HumanInteraction(interaction_id="claim", question="Claim?")
        journal = manager._event_journal
        journal.interactions[interaction.interaction_id] = interaction.model_copy(deep=True)
        first = InteractionResult(interaction_id="claim", status=InteractionStatus.COMPLETED)
        second = InteractionResult(interaction_id="claim", status=InteractionStatus.CANCELLED)
        first_event = manager._terminal_event(interaction=interaction, result=first)
        second_event = manager._terminal_event(interaction=interaction, result=second)

        assert await manager._persist_result(first, interaction=interaction, events=[first_event]) is True
        assert await manager._persist_result(second, interaction=interaction, events=[second_event]) is False
        assert journal.results["claim"] == first
        assert [event.event_name for event in journal.events] == ["hitl.interaction.completed"]

    @pytest.mark.asyncio
    async def test_late_response_has_no_terminal_effects(self, manager):
        """A response after another writer's result does not accumulate or publish."""
        interaction = HumanInteraction(
            question="Approve?",
            interaction_type=InteractionType.APPROVAL,
            target_humans=["first", "second"],
        )
        winner = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.COMPLETED,
            consolidated_value=True,
        )
        manager._load_interaction = AsyncMock(return_value=interaction)
        manager.get_result = AsyncMock(return_value=winner)
        manager._persist_responses = AsyncMock()
        manager._persist_result = AsyncMock()
        manager._trigger_rehydration = AsyncMock()

        await manager.receive_response(
            HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="second",
                response_type=InteractionType.APPROVAL,
                value=False,
            )
        )

        manager._persist_responses.assert_not_awaited()
        manager._persist_result.assert_not_awaited()
        manager._trigger_rehydration.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_existing_result_reconciles_local_waiter(self, manager):
        """Response and cancellation adopt another worker's stored result."""
        interaction = HumanInteraction(question="Approve?", target_humans=["first"])
        winner = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.COMPLETED,
            consolidated_value=True,
        )
        response_future = asyncio.get_running_loop().create_future()
        response_timer = asyncio.create_task(asyncio.sleep(60))
        manager._pending_futures[interaction.interaction_id] = response_future
        manager._timeout_tasks[interaction.interaction_id] = response_timer
        manager._load_interaction = AsyncMock(return_value=interaction)
        manager.get_result = AsyncMock(return_value=winner)
        manager._persist_result = AsyncMock()

        await manager.receive_response(
            HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="first",
                response_type=InteractionType.FREE_TEXT,
                value="yes",
            )
        )

        assert response_future.result() == winner
        with pytest.raises(asyncio.CancelledError):
            await response_timer
        manager._persist_result.assert_not_awaited()

        cancellation_id = "cancel-reconcile"
        cancellation_winner = InteractionResult(
            interaction_id=cancellation_id,
            status=InteractionStatus.COMPLETED,
        )
        cancellation_future = asyncio.get_running_loop().create_future()
        manager._pending_futures[cancellation_id] = cancellation_future
        manager._load_interaction = AsyncMock(return_value=None)
        manager.get_result = AsyncMock(return_value=cancellation_winner)

        assert await manager.cancel_pending(cancellation_id) is False
        assert cancellation_future.result() == cancellation_winner
        manager._persist_result.assert_not_awaited()

        timeout_future = asyncio.get_running_loop().create_future()
        manager._pending_futures[interaction.interaction_id] = timeout_future
        manager._timeout_tasks[interaction.interaction_id] = asyncio.current_task()
        manager.get_result = AsyncMock(return_value=winner)

        with patch("parrot.human.manager.asyncio.sleep", new=AsyncMock()):
            await manager._handle_timeout(interaction, "test")

        assert timeout_future.result() == winner
        manager._persist_result.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_cancel_already_completed_or_unknown(self, manager):
        """Cancellation neither overwrites nor emits for completed or unknown work."""
        interaction = HumanInteraction(question="Approve?")
        winner = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.COMPLETED,
        )
        manager._load_interaction = AsyncMock(return_value=interaction)
        manager.get_result = AsyncMock(return_value=winner)
        manager._persist_result = AsyncMock()
        manager._emit = AsyncMock()

        assert await manager.cancel_pending(interaction.interaction_id) is False
        manager._persist_result.assert_not_awaited()
        manager._emit.assert_not_awaited()

        manager._load_interaction = AsyncMock(return_value=None)
        manager.get_result = AsyncMock(return_value=None)
        assert await manager.cancel_pending("unknown") is False
        manager._persist_result.assert_not_awaited()
        manager._emit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_terminal_paths_respect_claim(self, manager):
        """Response, cancellation, and no-tier paths return the persisted winner."""
        interaction = HumanInteraction(question="Approve?", target_humans=["first"])
        winner = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.CANCELLED,
        )
        manager._load_interaction = AsyncMock(return_value=interaction)
        manager._load_responses = AsyncMock(return_value=[])
        manager._persist_responses = AsyncMock()
        manager._persist_result = AsyncMock(return_value=False)
        manager.get_result = AsyncMock(side_effect=[None, winner])
        manager._trigger_rehydration = AsyncMock()

        await manager.receive_response(
            HumanResponse(
                interaction_id=interaction.interaction_id,
                respondent="first",
                response_type=InteractionType.FREE_TEXT,
                value="yes",
            )
        )
        manager._trigger_rehydration.assert_not_awaited()

        manager.get_result = AsyncMock(side_effect=[None, winner])
        assert await manager.cancel_pending(interaction.interaction_id) is False
        manager._trigger_rehydration.assert_not_awaited()

        no_tier = HumanInteraction(
            interaction_id=interaction.interaction_id,
            question="No applicable tier",
        )
        manager._emit = AsyncMock()
        manager.get_result = AsyncMock(return_value=winner)
        assert await manager._terminate_no_applicable_tier(no_tier) == winner
        manager._emit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_timeout_finish_and_legacy_escalation_respect_claim(self, manager):
        """Timeout and legacy escalation only resolve the terminal-claim winner."""
        interaction = HumanInteraction(question="Approve?", target_humans=["first"])
        manager._persist_result = AsyncMock(return_value=True)
        manager._emit = AsyncMock()
        manager._notify_originator = AsyncMock()
        timeout_future = asyncio.get_running_loop().create_future()
        manager._pending_futures[interaction.interaction_id] = timeout_future

        await manager._finish_with_timeout(interaction, emit_exhausted=True)
        await asyncio.sleep(0)

        assert timeout_future.result().timed_out is True
        manager._emit.assert_awaited_once()
        manager._notify_originator.assert_awaited_once()

        winner = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.COMPLETED,
            consolidated_value=True,
        )
        losing_future = asyncio.get_running_loop().create_future()
        manager._pending_futures[interaction.interaction_id] = losing_future
        manager._persist_result = AsyncMock(return_value=False)
        manager.get_result = AsyncMock(return_value=winner)
        manager._emit.reset_mock()
        manager._notify_originator.reset_mock()

        await manager._finish_with_timeout(interaction, emit_exhausted=True)

        assert losing_future.result() == winner
        manager._emit.assert_not_awaited()
        manager._notify_originator.assert_not_awaited()

        no_target_future = asyncio.get_running_loop().create_future()
        manager._pending_futures[interaction.interaction_id] = no_target_future
        await manager._escalate(interaction, "test")
        assert no_target_future.result() == winner

        parent = HumanInteraction(
            question="Approve?",
            target_humans=["first"],
            escalation_targets=["second"],
        )
        original_future = asyncio.get_running_loop().create_future()
        manager._pending_futures[parent.interaction_id] = original_future
        child_result = InteractionResult(
            interaction_id="child",
            status=InteractionStatus.COMPLETED,
            consolidated_value=True,
        )
        manager._persist_result = AsyncMock(return_value=True)
        manager._update_status = AsyncMock()
        manager.request_human_input = AsyncMock(return_value=child_result)

        await manager._escalate(parent, "test")

        forwarded_result = manager._persist_result.await_args.args[0]
        assert forwarded_result.interaction_id == parent.interaction_id
        assert forwarded_result.escalated is True
        assert original_future.result() is child_result


# ---------------------------------------------------------------------------
# HumanDecisionNode tests
# ---------------------------------------------------------------------------

class TestHumanDecisionNode:
    """Tests for HumanDecisionNode.ask() — all manager I/O is mocked."""

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _result(
        value: object = None,
        status: InteractionStatus = InteractionStatus.COMPLETED,
        **kwargs: object,
    ) -> InteractionResult:
        return InteractionResult(
            interaction_id="test-id",
            status=status,
            consolidated_value=value,
            **kwargs,
        )

    @staticmethod
    def _mock_manager(return_value: InteractionResult) -> AsyncMock:
        mgr = AsyncMock()
        mgr.request_human_input = AsyncMock(return_value=return_value)
        return mgr

    # ------------------------------------------------------------------
    # Guard: no manager
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_no_manager_raises_runtime_error(self):
        node = HumanDecisionNode(name="gate", manager=None)
        with pytest.raises(RuntimeError, match="no manager"):
            await node.ask("Q?")

    # ------------------------------------------------------------------
    # Happy path: completed result
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_returns_consolidated_value_on_completion(self):
        node = HumanDecisionNode(
            name="gate",
            manager=self._mock_manager(self._result(True)),
        )
        assert await node.ask("Approve?") is True

    @pytest.mark.asyncio
    async def test_returns_string_value(self):
        node = HumanDecisionNode(
            name="gate",
            manager=self._mock_manager(self._result("approved")),
        )
        assert await node.ask() == "approved"

    # ------------------------------------------------------------------
    # interaction_config path
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_config_generates_fresh_interaction_id(self):
        mgr = self._mock_manager(self._result("ok"))
        config = HumanInteraction(question="Approve?", target_humans=["u1"])
        original_id = config.interaction_id

        node = HumanDecisionNode(name="gate", manager=mgr, interaction_config=config)
        await node.ask()

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.interaction_id != original_id
        assert sent.source_node == "gate"

    @pytest.mark.asyncio
    async def test_config_source_node_is_overridden(self):
        mgr = self._mock_manager(self._result("ok"))
        config = HumanInteraction(
            question="Q?",
            target_humans=["u1"],
            source_node="old_node",
        )
        node = HumanDecisionNode(name="my_gate", manager=mgr, interaction_config=config)
        await node.ask()

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.source_node == "my_gate"

    @pytest.mark.asyncio
    async def test_config_question_appended_to_context(self):
        mgr = self._mock_manager(self._result(True))
        config = HumanInteraction(
            question="Approve?",
            context="Base context.",
            target_humans=["u1"],
        )
        node = HumanDecisionNode(name="gate", manager=mgr, interaction_config=config)
        await node.ask("Flow context here")

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert "Base context." in sent.context
        assert "Flow context here" in sent.context

    @pytest.mark.asyncio
    async def test_config_original_is_not_mutated(self):
        """model_copy() must not modify the stored interaction_config."""
        mgr = self._mock_manager(self._result(True))
        config = HumanInteraction(
            question="Approve?",
            context="Original context.",
            target_humans=["u1"],
        )
        node = HumanDecisionNode(name="gate", manager=mgr, interaction_config=config)
        await node.ask("Extra context")

        assert config.context == "Original context."

    @pytest.mark.asyncio
    async def test_config_no_question_context_unchanged(self):
        """Empty runtime question must not alter the interaction context."""
        mgr = self._mock_manager(self._result(True))
        config = HumanInteraction(
            question="Approve?",
            context="Existing context.",
            target_humans=["u1"],
        )
        node = HumanDecisionNode(name="gate", manager=mgr, interaction_config=config)
        await node.ask()  # empty question

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.context == "Existing context."

    # ------------------------------------------------------------------
    # source_agent / source_flow resolution (is not None logic)
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_source_agent_none_falls_back_to_config(self):
        mgr = self._mock_manager(self._result("ok"))
        config = HumanInteraction(
            question="Q?",
            source_agent="config_agent",
            target_humans=["u1"],
        )
        node = HumanDecisionNode(
            name="gate",
            manager=mgr,
            interaction_config=config,
            source_agent=None,   # explicit None → fall back to config
        )
        await node.ask()
        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.source_agent == "config_agent"

    @pytest.mark.asyncio
    async def test_source_agent_overrides_config(self):
        mgr = self._mock_manager(self._result("ok"))
        config = HumanInteraction(
            question="Q?",
            source_agent="config_agent",
            target_humans=["u1"],
        )
        node = HumanDecisionNode(
            name="gate",
            manager=mgr,
            interaction_config=config,
            source_agent="override_agent",
        )
        await node.ask()
        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.source_agent == "override_agent"

    # ------------------------------------------------------------------
    # No-config path
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_no_config_uses_runtime_question(self):
        mgr = self._mock_manager(self._result("done"))
        node = HumanDecisionNode(name="gate", manager=mgr, target_humans=["u1"])
        await node.ask("What to do?")

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.question == "What to do?"

    @pytest.mark.asyncio
    async def test_no_config_defaults_to_free_text(self):
        mgr = self._mock_manager(self._result("ok"))
        node = HumanDecisionNode(name="gate", manager=mgr, target_humans=["u1"])
        await node.ask("Q?")

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.interaction_type == InteractionType.FREE_TEXT

    @pytest.mark.asyncio
    async def test_no_config_uses_custom_interaction_type(self):
        """Constructor interaction_type param must be forwarded in the no-config path."""
        mgr = self._mock_manager(self._result(True))
        node = HumanDecisionNode(
            name="gate",
            manager=mgr,
            target_humans=["u1"],
            interaction_type=InteractionType.APPROVAL,
        )
        await node.ask("Approve?")

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert sent.interaction_type == InteractionType.APPROVAL

    @pytest.mark.asyncio
    async def test_no_config_empty_question_uses_fallback(self):
        mgr = self._mock_manager(self._result("ok"))
        node = HumanDecisionNode(name="my_gate", manager=mgr)
        await node.ask()  # empty question

        sent: HumanInteraction = mgr.request_human_input.call_args[0][0]
        assert "my_gate" in sent.question

    # ------------------------------------------------------------------
    # Terminal statuses: TIMEOUT and CANCELLED return InteractionResult
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_timeout_returns_full_interaction_result(self):
        timeout_result = self._result(status=InteractionStatus.TIMEOUT, timed_out=True)
        mgr = self._mock_manager(timeout_result)
        node = HumanDecisionNode(name="gate", manager=mgr)

        result = await node.ask("Q?")

        assert result is timeout_result
        assert result.status == InteractionStatus.TIMEOUT
        assert result.timed_out is True

    @pytest.mark.asyncio
    async def test_cancelled_returns_full_interaction_result(self):
        cancelled_result = self._result(status=InteractionStatus.CANCELLED)
        mgr = self._mock_manager(cancelled_result)
        node = HumanDecisionNode(name="gate", manager=mgr)

        result = await node.ask("Q?")

        assert result is cancelled_result
        assert result.status == InteractionStatus.CANCELLED

    # ------------------------------------------------------------------
    # Infrastructure error → re-raise
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_reraises_infrastructure_errors(self):
        mgr = AsyncMock()
        mgr.request_human_input = AsyncMock(
            side_effect=ConnectionError("Redis connection refused")
        )
        node = HumanDecisionNode(name="gate", manager=mgr)

        with pytest.raises(RuntimeError, match="failed to obtain human input"):
            await node.ask("Q?")

    @pytest.mark.asyncio
    async def test_reraised_error_chains_original_cause(self):
        original = ValueError("unexpected payload")
        mgr = AsyncMock()
        mgr.request_human_input = AsyncMock(side_effect=original)
        node = HumanDecisionNode(name="gate", manager=mgr)

        with pytest.raises(RuntimeError) as exc_info:
            await node.ask("Q?")
        assert exc_info.value.__cause__ is original

    # ------------------------------------------------------------------
    # Consensus conflict dict
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_conflict_dict_is_returned_as_value(self):
        conflict = {"conflict": True, "responses": [True, False]}
        mgr = self._mock_manager(self._result(conflict))
        node = HumanDecisionNode(name="gate", manager=mgr)

        result = await node.ask("Q?")

        assert result == conflict
        assert result["conflict"] is True

    # ------------------------------------------------------------------
    # Escalated result: log + return consolidated_value
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_escalated_result_still_returns_value(self):
        escalated = self._result("approved", escalated=True)
        mgr = self._mock_manager(escalated)
        node = HumanDecisionNode(name="gate", manager=mgr)

        assert await node.ask("Q?") == "approved"

    # ------------------------------------------------------------------
    # FSM interface contract
    # ------------------------------------------------------------------

    def test_name_property(self):
        node = HumanDecisionNode(name="approval_gate", manager=AsyncMock())
        assert node.name == "approval_gate"

    def test_is_configured_is_true(self):
        node = HumanDecisionNode(name="gate", manager=AsyncMock())
        assert node.is_configured is True

    def test_tool_manager_is_none(self):
        node = HumanDecisionNode(name="gate", manager=AsyncMock())
        assert node.tool_manager is None


# ==========================================================================
# FEAT-194 TASK-1277 tests — action-failure fix + advance_chain + TTL
# ==========================================================================

def _make_policy(*tiers):
    return EscalationPolicy(name="test-policy", tiers=list(tiers))


def _notify_tier(level, action_metadata=None, target_humans=None, business_hours=None, min_severity=None):
    meta = action_metadata or {"kind": "email", "to": ["ops@x.com"]}
    return EscalationTier(
        level=level,
        name=f"L{level}",
        action_type=EscalationActionType.NOTIFY,
        action_metadata=meta,
        target_humans=target_humans or [],
        business_hours=business_hours,
        min_severity=min_severity,
    )


def _interact_tier(level, target_humans):
    return EscalationTier(
        level=level,
        name=f"L{level}",
        action_type=EscalationActionType.INTERACT,
        target_humans=target_humans,
    )


@pytest.fixture
def mgr_with_redis():
    """Manager with fully mocked Redis and no real channels."""
    redis = AsyncMock()
    redis.setex = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.publish = AsyncMock()
    redis.close = AsyncMock()
    redis._store = {}
    mgr = HumanInteractionManager(event_journal=_RecordingHitlJournal(redis))
    mgr._redis = redis
    return mgr


def _seed_interaction(mgr, interaction):
    """Seed the deterministic journal with one server-owned interaction."""
    mgr._event_journal.interactions[interaction.interaction_id] = interaction.model_copy(deep=True)
    mgr._redis._store[f"hitl:interaction:{interaction.interaction_id}"] = interaction.model_dump_json()


async def _seed_dispatch(mgr, interaction, response):
    """Record one unambiguous server dispatch for a response test."""
    interaction.correlation_id = interaction.correlation_id or interaction.interaction_id
    interaction.channel = interaction.channel or "test"
    response.delivery_id = f"delivery:{interaction.interaction_id}:{response.respondent}"
    event = mgr._dispatch_event(
        event_name="hitl.dispatch.before",
        interaction=interaction,
        channel=interaction.channel,
        recipient=response.respondent,
        delivery_id=response.delivery_id,
    )
    await mgr._event_journal.append(event)


class TestActionFailureAdvances:
    """Tests for action-failure detection and tier advancement."""

    async def test_action_error_dict_advances_to_next_tier(self, mgr_with_redis):
        """When action returns error=True, manager advances to next tier."""
        mgr = mgr_with_redis

        # Tier 1: NOTIFY that returns error=True; Tier 2: NOTIFY that succeeds
        policy = _make_policy(
            _notify_tier(1, {"kind": "email", "to": ["a@b.com"]}),
            _notify_tier(2, {"kind": "email", "to": ["b@b.com"]}),
        )
        interaction = HumanInteraction(
            question="Test?",
            policy=policy,
            current_tier_level=0,
            policy_id="p1",
        )
        mgr._policies["p1"] = policy
        _seed_interaction(mgr, interaction)

        # Make tier-1 action fail; tier-2 action succeed
        action_results = [
            {"message": "fail", "error": True},
            {"message": "ok tier2", "status": "sent"},
        ]
        call_count = {"n": 0}

        async def mock_execute(interaction_obj, tier_obj):
            idx = call_count["n"]
            call_count["n"] += 1
            return action_results[idx]

        mgr._actions[EscalationActionType.NOTIFY].execute = mock_execute
        # Capture persist_result calls
        persisted = []
        async def fake_persist_result(result, *, interaction, events):
            persisted.append(result)
            return True

        mgr._persist_result = fake_persist_result
        mgr._persist_interaction = AsyncMock()
        mgr._update_status = AsyncMock()
        mgr._trigger_rehydration = AsyncMock()

        await mgr._escalate_to_next_tier(interaction, "test", cause="timeout")

        # Should have attempted both tiers
        assert call_count["n"] == 2
        assert persisted, "A result should have been persisted"
        final = persisted[-1]
        assert final.tier_level == 2
        assert final.action_metadata.get("message") == "ok tier2"

    async def test_all_tiers_fail_terminates_cleanly(self, mgr_with_redis):
        """When all tiers fail, chain terminates via _finish_with_timeout."""
        mgr = mgr_with_redis

        policy = _make_policy(
            _notify_tier(1),
            _notify_tier(2),
        )
        interaction = HumanInteraction(
            question="Test?",
            policy=policy,
            current_tier_level=0,
            policy_id="p1",
        )
        mgr._policies["p1"] = policy
        _seed_interaction(mgr, interaction)

        async def always_fail(interaction_obj, tier_obj):
            return {"message": "fail", "error": True}

        mgr._actions[EscalationActionType.NOTIFY].execute = always_fail
        persisted = []
        async def fake_persist_result(result, *, interaction, events):
            persisted.append(result)
            return True

        mgr._persist_result = fake_persist_result
        mgr._persist_interaction = AsyncMock()
        mgr._update_status = AsyncMock()
        mgr._trigger_rehydration = AsyncMock()

        await mgr._escalate_to_next_tier(interaction, "test", cause="timeout")

        assert persisted
        # Chain exhausted → terminates with TIMEOUT-like status
        final = persisted[-1]
        assert final.status in (InteractionStatus.TIMEOUT, InteractionStatus.CANCELLED)


class TestAdvanceChainPublic:
    """Tests for the public advance_chain() method."""

    async def test_advance_chain_reject_picks_next_tier(self, mgr_with_redis):
        """advance_chain(cause='reject') advances to the next tier."""
        mgr = mgr_with_redis

        policy = _make_policy(
            _interact_tier(1, ["u1"]),
            _notify_tier(2),
        )
        interaction = HumanInteraction(
            question="?",
            policy=policy,
            current_tier_level=1,  # currently at tier 1
            policy_id="p1",
        )
        mgr._policies["p1"] = policy

        serialised = interaction.model_dump_json()
        mgr._redis.get = AsyncMock(side_effect=[serialised, None])

        advanced_to = []
        async def fake_next_tier(inter, ch, cause="timeout", _depth=0, **kwargs):
            advanced_to.append(cause)

        mgr._escalate_to_next_tier = fake_next_tier

        await mgr.advance_chain(interaction.interaction_id, cause="reject")
        assert advanced_to == ["reject"]

    async def test_advance_chain_unknown_id_is_silent(self, mgr_with_redis):
        """advance_chain with an unknown id is silently ignored."""
        mgr = mgr_with_redis
        mgr._redis.get = AsyncMock(return_value=None)
        # Should not raise
        await mgr.advance_chain("nonexistent-id", cause="timeout")

    async def test_advance_chain_already_resolved_is_silent(self, mgr_with_redis):
        """advance_chain does nothing when result already persisted."""
        mgr = mgr_with_redis

        policy = _make_policy(_notify_tier(1))
        interaction = HumanInteraction(
            question="?",
            policy=policy,
            current_tier_level=1,
        )
        result = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.COMPLETED,
        )
        # Load interaction, then load result
        mgr._redis.get = AsyncMock(side_effect=[
            interaction.model_dump_json(),  # _load_interaction
            result.model_dump_json(),       # get_result
        ])
        called = []
        async def fake_next_tier(*a, **k):
            called.append(True)
        mgr._escalate_to_next_tier = fake_next_tier

        await mgr.advance_chain(interaction.interaction_id, cause="reject")
        assert not called, "Should not advance an already-resolved interaction"


class TestStartingTierSelection:
    """Tests for severity-driven starting tier selection in request_human_input."""

    async def test_select_starting_tier_called_with_severity(self, mgr_with_redis):
        """_resolve_interaction_policy sets current_tier_level from select_starting_tier."""
        mgr = mgr_with_redis

        policy = _make_policy(
            _notify_tier(1, min_severity=Severity.NORMAL),
            _notify_tier(2, min_severity=Severity.HIGH),
        )
        mgr._policies["p1"] = policy
        interaction = HumanInteraction(
            question="?",
            policy_id="p1",
            severity=Severity.NORMAL,
        )
        await mgr._resolve_interaction_policy(interaction)
        # NORMAL qualifies for L1 (min_severity=NORMAL <= NORMAL); current_tier_level
        # is 1-based, so starting at tier level 1 means current_tier_level == 1.
        # (0 is reserved as the "no applicable tier" sentinel — see
        # test_no_applicable_tier_leaves_level_zero.)
        assert interaction.current_tier_level == 1

    async def test_no_applicable_tier_leaves_level_zero(self, mgr_with_redis):
        """When no tier is applicable, current_tier_level stays 0."""
        mgr = mgr_with_redis

        policy = _make_policy(
            _notify_tier(1, min_severity=Severity.CRITICAL),
        )
        mgr._policies["p1"] = policy
        interaction = HumanInteraction(
            question="?",
            policy_id="p1",
            severity=Severity.LOW,
        )
        await mgr._resolve_interaction_policy(interaction)
        assert interaction.current_tier_level == 0


class TestRedisTtlMultiTier:
    """Tests for the extended Redis TTL formula."""

    def test_ttl_covers_sum_of_tier_timeouts(self):
        """Multi-tier TTL is at least the sum of tier timeouts."""
        mgr = HumanInteractionManager()
        policy = _make_policy(
            EscalationTier(
                level=1, name="L1",
                timeout=1800,
                action_type=EscalationActionType.NOTIFY,
                action_metadata={"kind": "email", "to": ["a@b"]},
            ),
            EscalationTier(
                level=2, name="L2",
                timeout=3600,
                action_type=EscalationActionType.NOTIFY,
                action_metadata={"kind": "email", "to": ["b@b"]},
            ),
        )
        interaction = HumanInteraction(
            question="?",
            policy=policy,
            timeout=3600.0,
        )
        ttl = mgr._compute_ttl(interaction)
        # sum(1800, 3600) + 60 = 5460 > 3600 + 60
        assert ttl >= 5460

    def test_ttl_capped_at_24h(self):
        """TTL never exceeds 86400 (24h)."""
        mgr = HumanInteractionManager()
        policy = _make_policy(
            EscalationTier(
                level=1, name="L1",
                timeout=50000,
                action_type=EscalationActionType.NOTIFY,
                action_metadata={"kind": "email", "to": ["a@b"]},
            ),
            EscalationTier(
                level=2, name="L2",
                timeout=50000,
                action_type=EscalationActionType.NOTIFY,
                action_metadata={"kind": "email", "to": ["b@b"]},
            ),
        )
        interaction = HumanInteraction(question="?", policy=policy)
        ttl = mgr._compute_ttl(interaction)
        assert ttl == 86400  # capped


class TestRejectDetectorIntegration:
    """Tests for RejectIntentDetector wiring into receive_response (TASK-1278)."""

    async def test_reject_intent_routes_to_advance_chain(self, mgr_with_redis):
        """Free-text response with escalation intent calls advance_chain(cause='reject')."""
        from parrot.human.escalation_intent import RejectIntentDetector

        mgr = mgr_with_redis
        detector = RejectIntentDetector()
        mgr._reject_detector = detector

        policy = _make_policy(_notify_tier(1))
        interaction = HumanInteraction(
            question="How can I help?",
            policy=policy,
            interaction_type=InteractionType.FREE_TEXT,
        )
        mgr._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )

        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            value="I need a human",
            respondent="user1",
            response_type=InteractionType.FREE_TEXT,
        )
        await _seed_dispatch(mgr, interaction, response)

        advanced = []
        async def fake_advance(iid, cause, *, actor_id, response):
            advanced.append(cause)

        mgr.advance_chain = fake_advance

        await mgr.receive_response(response)
        assert advanced == ["reject"]

    async def test_reject_intent_does_not_accumulate(self, mgr_with_redis):
        """When escalation intent is detected, response is NOT accumulated."""
        from parrot.human.escalation_intent import RejectIntentDetector

        mgr = mgr_with_redis
        detector = RejectIntentDetector()
        mgr._reject_detector = detector

        policy = _make_policy(_notify_tier(1))
        interaction = HumanInteraction(
            question="How can I help?",
            policy=policy,
            interaction_type=InteractionType.FREE_TEXT,
        )
        mgr._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )

        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            value="pasame con un humano",
            respondent="user1",
            response_type=InteractionType.FREE_TEXT,
        )
        await _seed_dispatch(mgr, interaction, response)

        mgr.advance_chain = AsyncMock()
        mgr._persist_responses = AsyncMock()

        await mgr.receive_response(response)

        mgr.advance_chain.assert_called_once_with(
            interaction.interaction_id,
            cause="reject",
            actor_id="user1",
            response=response,
        )
        mgr._persist_responses.assert_not_called()

    async def test_no_detector_configured_accumulates_normally(self, mgr_with_redis):
        """Without a detector, 'I need a human' is accumulated as a regular response."""
        mgr = mgr_with_redis
        # No detector — default None
        assert mgr._reject_detector is None

        policy = _make_policy(_notify_tier(1))
        interaction = HumanInteraction(
            question="How can I help?",
            policy=policy,
            interaction_type=InteractionType.FREE_TEXT,
        )
        mgr._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )
        mgr._load_responses = AsyncMock(return_value=[])
        mgr._evaluate_consensus = MagicMock(return_value=(False, None))
        _seed_interaction(mgr, interaction)

        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            value="I need a human",
            respondent="user1",
            response_type=InteractionType.FREE_TEXT,
        )
        await _seed_dispatch(mgr, interaction, response)
        await mgr.receive_response(response)
        assert mgr._event_journal.responses[interaction.interaction_id] == [response]


class TestEscalateButtonInterception:
    """Tests for ESCALATE_OPTION_KEY button interception in receive_response (TASK-1279)."""

    async def test_escalate_value_routes_to_advance_chain(self, mgr_with_redis):
        """response.value == '__escalate__' on policy-bound interaction → advance_chain."""
        from parrot.human.channels.base import ESCALATE_OPTION_KEY
        from parrot.human.models import ChoiceOption

        mgr = mgr_with_redis
        policy = _make_policy(_notify_tier(1))
        interaction = HumanInteraction(
            question="Approve?",
            policy=policy,
            interaction_type=InteractionType.SINGLE_CHOICE,
            options=[ChoiceOption(key="yes", label="Yes"), ChoiceOption(key="no", label="No")],
        )
        mgr._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )

        advanced = []
        async def fake_advance(iid, cause, *, actor_id, response):
            advanced.append(cause)

        mgr.advance_chain = fake_advance

        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            value=ESCALATE_OPTION_KEY,
            respondent="user1",
            response_type=InteractionType.SINGLE_CHOICE,
        )
        await _seed_dispatch(mgr, interaction, response)
        await mgr.receive_response(response)
        assert advanced == ["reject"]

    async def test_escalate_value_does_not_accumulate(self, mgr_with_redis):
        """ESCALATE_OPTION_KEY response is NOT accumulated as a regular response."""
        from parrot.human.channels.base import ESCALATE_OPTION_KEY
        from parrot.human.models import ChoiceOption

        mgr = mgr_with_redis
        policy = _make_policy(_notify_tier(1))
        interaction = HumanInteraction(
            question="Approve?",
            policy=policy,
            interaction_type=InteractionType.SINGLE_CHOICE,
            options=[ChoiceOption(key="yes", label="Yes")],
        )
        mgr._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )
        mgr.advance_chain = AsyncMock()
        mgr._persist_responses = AsyncMock()

        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            value=ESCALATE_OPTION_KEY,
            respondent="user1",
            response_type=InteractionType.SINGLE_CHOICE,
        )
        await _seed_dispatch(mgr, interaction, response)
        await mgr.receive_response(response)
        mgr._persist_responses.assert_not_called()

    async def test_escalate_value_without_policy_accumulates(self, mgr_with_redis):
        """ESCALATE_OPTION_KEY value without policy is accumulated normally."""
        from parrot.human.channels.base import ESCALATE_OPTION_KEY

        mgr = mgr_with_redis
        # Use FREE_TEXT so no options required; no policy
        interaction = HumanInteraction(
            question="What?",
            interaction_type=InteractionType.FREE_TEXT,
        )
        mgr._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )
        mgr._load_responses = AsyncMock(return_value=[])
        mgr._evaluate_consensus = MagicMock(return_value=(False, None))
        _seed_interaction(mgr, interaction)

        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            value=ESCALATE_OPTION_KEY,
            respondent="user1",
            response_type=InteractionType.FREE_TEXT,
        )
        await _seed_dispatch(mgr, interaction, response)
        await mgr.receive_response(response)
        assert mgr._event_journal.responses[interaction.interaction_id] == [response]

    async def test_escalate_on_approval_interaction_with_free_text_type(
        self, mgr_with_redis
    ):
        """Teams sends the Escalate button as FREE_TEXT even on APPROVAL
        interactions.  The sentinel must be checked before type validation
        so the escalation is not silently discarded."""
        from parrot.human.channels.base import ESCALATE_OPTION_KEY

        mgr = mgr_with_redis
        policy = _make_policy(_notify_tier(1))
        interaction = HumanInteraction(
            question="Approve expense?",
            policy=policy,
            interaction_type=InteractionType.APPROVAL,
        )
        mgr._redis.get = AsyncMock(
            side_effect=lambda key: interaction.model_dump_json() if key.startswith("hitl:interaction:") else None
        )

        advanced = []

        async def fake_advance(iid, cause, *, actor_id, response):
            advanced.append(cause)

        mgr.advance_chain = fake_advance

        response = HumanResponse(
            interaction_id=interaction.interaction_id,
            value=ESCALATE_OPTION_KEY,
            respondent="approver@corp.com",
            response_type=InteractionType.FREE_TEXT,
        )
        await _seed_dispatch(mgr, interaction, response)
        await mgr.receive_response(response)
        assert advanced == ["reject"], (
            "Escalate sentinel on APPROVAL interaction must reach "
            "advance_chain even when response_type is FREE_TEXT"
        )


async def _prepare_prompt_verdict_test(
    manager: HumanInteractionManager,
    interaction: HumanInteraction,
    responses: list[HumanResponse],
) -> None:
    """Seed one interaction and its delivery records in the recording journal."""
    for response in responses:
        await _seed_dispatch(manager, interaction, response)
    _seed_interaction(manager, interaction)
    manager._redis.get = AsyncMock(side_effect=lambda key: manager._redis._store.get(key))


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, PromptState.APPROVED), (False, PromptState.REJECTED)],
)
@pytest.mark.asyncio
async def test_receive_response_returns_state_on_first_response(
    mgr_with_redis: HumanInteractionManager,
    value: bool,
    expected: PromptState,
) -> None:
    """An accepted approval returns the matching prompt state."""
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice"],
    )
    response = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=value,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [response])

    assert await mgr_with_redis.receive_response(response) == expected
    await mgr_with_redis._drain_detached_tasks(1.0)


@pytest.mark.asyncio
async def test_receive_response_returns_recorded_on_partial_consensus(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """An accepted first vote in ALL_REQUIRED consensus returns RECORDED."""
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice", "bob"],
        consensus_mode=ConsensusMode.ALL_REQUIRED,
    )
    response = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=True,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [response])

    assert await mgr_with_redis.receive_response(response) == PromptState.RECORDED


@pytest.mark.asyncio
async def test_receive_response_returns_none_when_ignored(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """Unknown, duplicate, and late responses return no prompt verdict."""
    unknown = HumanResponse(
        interaction_id="unknown-interaction",
        respondent="alice",
        response_type=InteractionType.FREE_TEXT,
        value="answer",
    )
    assert await mgr_with_redis.receive_response(unknown) is None

    partial = HumanInteraction(
        question="Need both answers",
        target_humans=["alice", "bob"],
        consensus_mode=ConsensusMode.ALL_REQUIRED,
    )
    duplicate = HumanResponse(
        interaction_id=partial.interaction_id,
        respondent="alice",
        response_type=InteractionType.FREE_TEXT,
        value="first",
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, partial, [duplicate])
    assert await mgr_with_redis.receive_response(duplicate) == PromptState.RECORDED
    assert await mgr_with_redis.receive_response(duplicate) is None

    terminal = HumanInteraction(
        question="First answer wins",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice", "bob"],
    )
    winner = HumanResponse(
        interaction_id=terminal.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=True,
    )
    late = HumanResponse(
        interaction_id=terminal.interaction_id,
        respondent="bob",
        response_type=InteractionType.APPROVAL,
        value=False,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, terminal, [winner, late])
    assert await mgr_with_redis.receive_response(winner) == PromptState.APPROVED
    assert await mgr_with_redis.receive_response(late) is None
    await mgr_with_redis._drain_detached_tasks(1.0)


@pytest.mark.asyncio
async def test_receive_response_returns_escalated_on_escalate_click(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """A policy-bound escalate sentinel returns ESCALATED."""
    policy = _make_policy(_interact_tier(1, ["alice"]), _interact_tier(2, ["bob"]))
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice"],
        policy=policy,
        policy_id=policy.policy_id,
        current_tier_level=1,
    )
    response = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.FREE_TEXT,
        value=ESCALATE_OPTION_KEY,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [response])
    mgr_with_redis.advance_chain = AsyncMock()

    assert await mgr_with_redis.receive_response(response) == PromptState.ESCALATED
    mgr_with_redis.advance_chain.assert_awaited_once_with(
        interaction.interaction_id,
        cause="reject",
        actor_id="alice",
        response=response,
    )


@pytest.mark.asyncio
async def test_terminal_result_updates_every_delivery(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """A winning terminal claim updates every delivery without delaying the verdict."""
    update_started = asyncio.Event()
    release_update = asyncio.Event()

    async def slow_update(*args: object, **kwargs: object) -> bool:
        update_started.set()
        await release_update.wait()
        return True

    channel = MagicMock()
    channel.update_interaction = AsyncMock(side_effect=slow_update)
    mgr_with_redis.channels["test"] = channel
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice", "bob"],
    )
    winner = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=True,
        metadata={"respondent_name": "Alice Approver"},
    )
    other_delivery = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="bob",
        response_type=InteractionType.APPROVAL,
        value=False,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [winner, other_delivery])

    verdict = await asyncio.wait_for(mgr_with_redis.receive_response(winner), timeout=1.0)
    assert verdict == PromptState.APPROVED
    await asyncio.wait_for(update_started.wait(), timeout=1.0)
    release_update.set()
    await mgr_with_redis._drain_detached_tasks(1.0)

    assert channel.update_interaction.await_count == 2
    assert {call.args[1] for call in channel.update_interaction.await_args_list} == {"alice", "bob"}
    assert {call.kwargs["delivery_id"] for call in channel.update_interaction.await_args_list} == {
        winner.delivery_id,
        other_delivery.delivery_id,
    }
    assert all(call.kwargs["state"] == PromptState.APPROVED for call in channel.update_interaction.await_args_list)
    assert all(call.kwargs["respondent"] == "Alice Approver" for call in channel.update_interaction.await_args_list)
    assert all(call.kwargs["decided_at"].tzinfo == timezone.utc for call in channel.update_interaction.await_args_list)

    losing_result = InteractionResult(
        interaction_id=interaction.interaction_id,
        status=InteractionStatus.CANCELLED,
    )
    losing_event = mgr_with_redis._terminal_event(interaction=interaction, result=losing_result)
    assert await mgr_with_redis._persist_result(losing_result, interaction=interaction, events=[losing_event]) is False
    await mgr_with_redis._drain_detached_tasks(1.0)
    assert channel.update_interaction.await_count == 2


def test_cancel_and_timeout_states() -> None:
    """Cancellation, timeout, exhaustion, and completion values map correctly."""
    approval = HumanInteraction(question="Approve?", interaction_type=InteractionType.APPROVAL)
    free_text = HumanInteraction(question="Answer?", interaction_type=InteractionType.FREE_TEXT)

    assert (
        HumanInteractionManager._prompt_state_for(
            approval,
            InteractionResult(
                interaction_id=approval.interaction_id,
                status=InteractionStatus.COMPLETED,
                consolidated_value=True,
            ),
        )
        == PromptState.APPROVED
    )
    assert (
        HumanInteractionManager._prompt_state_for(
            approval,
            InteractionResult(
                interaction_id=approval.interaction_id,
                status=InteractionStatus.COMPLETED,
                consolidated_value=False,
            ),
        )
        == PromptState.REJECTED
    )
    for value in ({"conflict": True}, "approved"):
        assert (
            HumanInteractionManager._prompt_state_for(
                approval,
                InteractionResult(
                    interaction_id=approval.interaction_id,
                    status=InteractionStatus.COMPLETED,
                    consolidated_value=value,
                ),
            )
            == PromptState.COMPLETED
        )
    assert (
        HumanInteractionManager._prompt_state_for(
            free_text,
            InteractionResult(
                interaction_id=free_text.interaction_id,
                status=InteractionStatus.COMPLETED,
                consolidated_value=True,
            ),
        )
        == PromptState.COMPLETED
    )
    assert (
        HumanInteractionManager._prompt_state_for(
            approval,
            InteractionResult(interaction_id=approval.interaction_id, status=InteractionStatus.CANCELLED),
        )
        == PromptState.CANCELLED
    )
    for status in (InteractionStatus.TIMEOUT, InteractionStatus.ESCALATED):
        assert (
            HumanInteractionManager._prompt_state_for(
                approval,
                InteractionResult(interaction_id=approval.interaction_id, status=status),
            )
            == PromptState.EXPIRED
        )


@pytest.mark.asyncio
async def test_update_prompts_swallows_channel_errors(
    manager: HumanInteractionManager,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unreadable records and individual channel failures are isolated and logged."""
    manager._delivery_records = AsyncMock(side_effect=RuntimeError("journal unavailable"))
    await manager._update_prompts("interaction-errors", PromptState.EXPIRED)
    assert "Failed to load prompt deliveries" in caplog.text

    good = MagicMock()
    good.update_interaction = AsyncMock(return_value=True)
    raising = MagicMock()
    raising.update_interaction = AsyncMock(side_effect=RuntimeError("transport unavailable"))
    non_awaitable = MagicMock()
    non_awaitable.update_interaction = MagicMock(return_value=True)
    manager.channels = {"good": good, "raising": raising, "non-awaitable": non_awaitable}
    manager._delivery_records = AsyncMock(
        return_value=[
            {"attempt": "a-1", "channel": "raising", "recipient": "alice", "tier_level": 1},
            {"attempt": "a-2", "channel": "missing", "recipient": "bob", "tier_level": 1},
            {"attempt": "a-3", "channel": "non-awaitable", "recipient": "carol", "tier_level": 1},
            {"attempt": "a-4", "channel": "good", "recipient": "dave", "tier_level": 1},
        ]
    )

    await manager._update_prompts("interaction-errors", PromptState.ESCALATED, tier_level=1)

    raising.update_interaction.assert_awaited_once()
    non_awaitable.update_interaction.assert_called_once()
    good.update_interaction.assert_awaited_once()
    assert "is not registered" in caplog.text
    assert caplog.text.count("Failed to update prompt") >= 2


# ==========================================================================
# TASK-6260 — canonical terminal prompt context and ordered manager updates
# ==========================================================================


@pytest.mark.parametrize("default", [True, False, "arbitrary-default"])
def test_timed_out_default_displays_expired(default: object) -> None:
    """AC1: a timed-out DEFAULT result shows EXPIRED but keeps its business value."""
    interaction = HumanInteraction(
        question="Approve?",
        interaction_type=InteractionType.APPROVAL,
        timeout_action=TimeoutAction.DEFAULT,
        default_response=default,
    )
    result = HumanInteractionManager._build_timeout_result(interaction)
    # The agent still gets the original COMPLETED default result.
    assert result.status == InteractionStatus.COMPLETED
    assert result.consolidated_value == default
    assert result.timed_out is True
    # ...while the prompt displays EXPIRED.
    assert HumanInteractionManager._prompt_state_for(interaction, result) == PromptState.EXPIRED


@pytest.mark.asyncio
async def test_prompt_context_first_response_attribution(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """AC2/AC3: FIRST_RESPONSE keeps the accepted person's name and timestamp."""
    channel = MagicMock()
    channel.update_interaction = AsyncMock(return_value=True)
    mgr_with_redis.channels["test"] = channel
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice"],
    )
    response = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=True,
        metadata={"respondent_name": "Alice Approver"},
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [response])

    assert await mgr_with_redis.receive_response(response) == PromptState.APPROVED
    await mgr_with_redis._drain_detached_tasks(1.0)

    stored = mgr_with_redis._event_journal.results[interaction.interaction_id]
    prompt = stored.action_metadata["_prompt"]
    assert prompt["state"] == PromptState.APPROVED.value
    assert prompt["respondent"] == "Alice Approver"
    assert prompt["decided_at"] == response.timestamp.isoformat()
    # The committed snapshot is identical to the channel-update arguments.
    call = channel.update_interaction.await_args_list[0]
    assert call.kwargs["state"] == PromptState.APPROVED
    assert call.kwargs["respondent"] == "Alice Approver"
    assert call.kwargs["decided_at"] == response.timestamp


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("consensus_mode", "voters"),
    [
        (ConsensusMode.ALL_REQUIRED, ["alice", "bob"]),
        (ConsensusMode.MAJORITY, ["alice", "bob", "carol"]),
        (ConsensusMode.QUORUM, ["alice", "bob", "carol", "dave"]),
    ],
)
async def test_prompt_context_collective_modes_omit_attribution(
    mgr_with_redis: HumanInteractionManager,
    consensus_mode: ConsensusMode,
    voters: list,
) -> None:
    """AC2: collective consensus modes never attribute an individual decider."""
    channel = MagicMock()
    channel.update_interaction = AsyncMock(return_value=True)
    mgr_with_redis.channels["test"] = channel
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=voters,
        consensus_mode=consensus_mode,
    )
    responses = [
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent=name,
            response_type=InteractionType.APPROVAL,
            value=True,
            metadata={"respondent_name": f"{name.title()} Voter"},
        )
        for name in voters[:2]
    ]
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, responses)

    assert await mgr_with_redis.receive_response(responses[0]) == PromptState.RECORDED
    assert await mgr_with_redis.receive_response(responses[1]) == PromptState.APPROVED
    await mgr_with_redis._drain_detached_tasks(1.0)

    stored = mgr_with_redis._event_journal.results[interaction.interaction_id]
    prompt = stored.action_metadata["_prompt"]
    assert prompt["state"] == PromptState.APPROVED.value
    assert prompt["respondent"] is None
    terminal_event = next(
        event for event in mgr_with_redis._event_journal.events if event.event_name == "hitl.interaction.approved"
    )
    assert prompt["decided_at"] == terminal_event.occurred_at.isoformat()
    # The terminal channel update carries the same collective context.
    terminal_calls = [
        call for call in channel.update_interaction.await_args_list if call.kwargs["state"] == PromptState.APPROVED
    ]
    assert terminal_calls
    assert all(call.kwargs["respondent"] is None for call in terminal_calls)
    assert all(call.kwargs["decided_at"] == terminal_event.occurred_at for call in terminal_calls)


@pytest.mark.asyncio
async def test_prompt_context_quorum_opposing_last_voter(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """AC2: a QUORUM whose last voter opposes the winning value still omits attribution."""
    channel = MagicMock()
    channel.update_interaction = AsyncMock(return_value=True)
    mgr_with_redis.channels["test"] = channel
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice", "bob", "carol", "dave"],
        consensus_mode=ConsensusMode.QUORUM,
    )
    votes = [
        HumanResponse(
            interaction_id=interaction.interaction_id,
            respondent=name,
            response_type=InteractionType.APPROVAL,
            value=value,
        )
        for name, value in (("alice", True), ("bob", False), ("carol", True))
    ]
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, votes)

    assert await mgr_with_redis.receive_response(votes[0]) == PromptState.RECORDED
    assert await mgr_with_redis.receive_response(votes[1]) == PromptState.RECORDED
    # The opposing last vote completes the quorum; the winning value is True.
    assert await mgr_with_redis.receive_response(votes[2]) == PromptState.APPROVED
    await mgr_with_redis._drain_detached_tasks(1.0)

    stored = mgr_with_redis._event_journal.results[interaction.interaction_id]
    assert stored.consolidated_value is True
    prompt = stored.action_metadata["_prompt"]
    assert prompt["state"] == PromptState.APPROVED.value
    assert prompt["respondent"] is None
    assert prompt["decided_at"] is not None


@pytest.mark.asyncio
async def test_prompt_context_preserves_metadata_and_loser_has_none(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """AC3: _prompt is additive, and a losing claim carries no snapshot or effects."""
    channel = MagicMock()
    channel.update_interaction = AsyncMock(return_value=True)
    mgr_with_redis.channels["test"] = channel
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice"],
    )
    response = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=True,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [response])

    assert await mgr_with_redis.receive_response(response) == PromptState.APPROVED
    await mgr_with_redis._drain_detached_tasks(1.0)
    assert channel.update_interaction.await_count == 1

    # A losing terminal claim must not schedule effects nor carry a snapshot.
    loser = InteractionResult(
        interaction_id=interaction.interaction_id,
        status=InteractionStatus.CANCELLED,
        action_metadata={"ticket_id": "T-1"},
    )
    losing_event = mgr_with_redis._terminal_event(interaction=interaction, result=loser)
    assert await mgr_with_redis._persist_result(loser, interaction=interaction, events=[losing_event]) is False
    await mgr_with_redis._drain_detached_tasks(1.0)
    assert channel.update_interaction.await_count == 1
    # The stored winner keeps its snapshot; the loser's metadata is untouched.
    stored = mgr_with_redis._event_journal.results[interaction.interaction_id]
    assert stored.action_metadata["_prompt"]["state"] == PromptState.APPROVED.value
    assert "_prompt" in loser.action_metadata  # built pre-claim but never committed
    assert loser.action_metadata["ticket_id"] == "T-1"

    # Other action_metadata keys survive the additive _prompt write.
    extra = InteractionResult(
        interaction_id="other-interaction",
        status=InteractionStatus.COMPLETED,
        consolidated_value="done",
        action_metadata={"ticket_id": "T-9"},
    )
    other = HumanInteraction(
        interaction_id="other-interaction",
        question="Anything?",
        target_humans=["alice"],
    )
    _seed_interaction(mgr_with_redis, other)
    terminal_event = mgr_with_redis._terminal_event(interaction=other, result=extra)
    assert await mgr_with_redis._persist_result(extra, interaction=other, events=[terminal_event]) is True
    await mgr_with_redis._drain_detached_tasks(1.0)
    stored_other = mgr_with_redis._event_journal.results["other-interaction"]
    assert stored_other.action_metadata["ticket_id"] == "T-9"
    assert stored_other.action_metadata["_prompt"]["state"] == PromptState.COMPLETED.value


@pytest.mark.asyncio
async def test_update_prompts_serializes_and_skips_obsolete_nonterminal(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """AC4: a delayed ESCALATED pass cannot finish after the terminal pass."""
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice"],
    )
    response = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=True,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [response])

    escalated_started = asyncio.Event()
    release_escalated = asyncio.Event()
    call_order: list[PromptState] = []

    async def gated_update(*args: object, **kwargs: object) -> bool:
        state = kwargs["state"]
        if state == PromptState.ESCALATED:
            escalated_started.set()
            await release_escalated.wait()
        call_order.append(state)
        return True

    channel = MagicMock()
    channel.update_interaction = AsyncMock(side_effect=gated_update)
    mgr_with_redis.channels["test"] = channel

    # Start the stale nonterminal pass first; it blocks inside the lock.
    escalated_pass = asyncio.create_task(
        mgr_with_redis._update_prompts(interaction.interaction_id, PromptState.ESCALATED)
    )
    await asyncio.wait_for(escalated_started.wait(), timeout=1.0)

    # The terminal pass queues behind the lock and commits its result first.
    terminal_task = asyncio.create_task(mgr_with_redis.receive_response(response))
    await asyncio.sleep(0)  # let the terminal pass reach the lock
    release_escalated.set()
    assert await asyncio.wait_for(terminal_task, timeout=1.0) == PromptState.APPROVED
    await escalated_pass
    await mgr_with_redis._drain_detached_tasks(1.0)

    # The terminal pass finished after the stale pass released the lock, and
    # no nonterminal update was applied after the terminal one.
    assert PromptState.APPROVED in call_order
    assert call_order[-1] == PromptState.APPROVED


@pytest.mark.asyncio
async def test_update_prompts_skips_nonterminal_when_terminal_exists(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """AC4: a nonterminal pass started after a terminal result is a no-op."""
    interaction = HumanInteraction(
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["alice"],
    )
    response = HumanResponse(
        interaction_id=interaction.interaction_id,
        respondent="alice",
        response_type=InteractionType.APPROVAL,
        value=True,
    )
    await _prepare_prompt_verdict_test(mgr_with_redis, interaction, [response])
    channel = MagicMock()
    channel.update_interaction = AsyncMock(return_value=True)
    mgr_with_redis.channels["test"] = channel

    assert await mgr_with_redis.receive_response(response) == PromptState.APPROVED
    await mgr_with_redis._drain_detached_tasks(1.0)
    terminal_calls = channel.update_interaction.await_count

    # A late ESCALATED pass must not touch the channel at all.
    await mgr_with_redis._update_prompts(interaction.interaction_id, PromptState.ESCALATED)
    assert channel.update_interaction.await_count == terminal_calls


@pytest.mark.asyncio
async def test_update_prompts_independent_interactions_and_idle_lock_cleanup(
    mgr_with_redis: HumanInteractionManager,
) -> None:
    """AC4: different interactions stay independent; idle locks are collectible."""
    import gc

    first = HumanInteraction(question="One?", target_humans=["alice"])
    second = HumanInteraction(question="Two?", target_humans=["bob"])
    for interaction in (first, second):
        _seed_interaction(mgr_with_redis, interaction)

    mgr_with_redis._delivery_records = AsyncMock(return_value=[])
    # A terminal result for the first interaction must not block the second.
    result = InteractionResult(
        interaction_id=first.interaction_id,
        status=InteractionStatus.COMPLETED,
        consolidated_value="done",
    )
    terminal_event = mgr_with_redis._terminal_event(interaction=first, result=result)
    assert await mgr_with_redis._persist_result(result, interaction=first, events=[terminal_event]) is True

    await mgr_with_redis._update_prompts(first.interaction_id, PromptState.ESCALATED)
    await mgr_with_redis._update_prompts(second.interaction_id, PromptState.ESCALATED)
    # The second interaction's records were still loaded (not skipped).
    assert mgr_with_redis._delivery_records.await_count >= 1

    # Idle lock entries do not grow: once no pass holds them, they vanish.
    gc.collect()
    assert first.interaction_id not in mgr_with_redis._prompt_locks
    assert second.interaction_id not in mgr_with_redis._prompt_locks
    assert len(mgr_with_redis._prompt_locks) == 0
