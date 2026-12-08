"""Contract coverage for optional HITL prompt updates."""

from typing import Optional

import pytest

import parrot.human as human_pkg
from parrot.human.channels.base import HumanChannel, ResponseCallback
from parrot.human.models import HumanInteraction, PromptState


class MinimalChannel(HumanChannel):
    """Implement only the pre-existing abstract channel interface."""

    async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
        return True

    async def send_notification(self, recipient: str, message: str) -> Optional[bool]:
        return True

    async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:
        return False

    async def register_response_handler(self, callback: ResponseCallback) -> None:
        self.callback = callback


@pytest.mark.parametrize("state", list(PromptState))
def test_prompt_state_is_terminal(state: PromptState) -> None:
    """Only recorded and escalated may later become terminal."""
    assert len(PromptState) == 7
    assert {member.value for member in PromptState} == {
        "approved",
        "rejected",
        "completed",
        "recorded",
        "escalated",
        "expired",
        "cancelled",
    }
    if state in (PromptState.RECORDED, PromptState.ESCALATED):
        assert state.is_terminal is False
    else:
        assert state.is_terminal is True
    # Package re-export resolves lazily to the same enum.
    assert human_pkg.PromptState is PromptState
    assert "PromptState" in human_pkg.__all__


@pytest.mark.asyncio
async def test_update_interaction_default_is_noop() -> None:
    """Old channel implementations inherit a harmless update method."""
    # A subclass implementing only the pre-existing abstract interface
    # remains instantiable: update_interaction adds no abstract requirement.
    channel = MinimalChannel()
    for state in PromptState:
        result = await channel.update_interaction(
            "interaction-1",
            "user@example.com",
            delivery_id="delivery-1",
            state=state,
            respondent="decider",
        )
        assert result is False
