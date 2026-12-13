"""FEAT-996 channel base contract: comment on resolved prompts, late-comment handler."""

from __future__ import annotations

from typing import Optional

from parrot.human.channels.base import CommentCallback, HumanChannel, ResponseCallback
from parrot.human.models import HumanInteraction, PromptState


class MinimalChannel(HumanChannel):
    """Implements only the abstract interface (pattern: tests/human/test_prompt_updates.py)."""

    async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
        return True

    async def send_notification(self, recipient: str, message: str) -> Optional[bool]:
        return True

    async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:
        return True

    async def register_response_handler(self, callback: ResponseCallback) -> None:
        return None


async def test_base_channel_comment_defaults() -> None:
    """update_interaction(comment=…) returns False; register_comment_handler is a no-op."""
    channel = MinimalChannel()

    updated = await channel.update_interaction(
        "i1",
        "r1",
        delivery_id=None,
        state=PromptState.REJECTED,
        respondent="ana",
        comment="budget",
    )
    assert updated is False

    called = False

    async def record_comment(interaction_id: str, respondent: str, response_id: str, comment: str) -> bool:
        nonlocal called
        called = True
        return True

    result = await channel.register_comment_handler(record_comment)
    assert result is None
    assert called is False


def test_comment_callback_alias_is_exported() -> None:
    """CommentCallback is importable from the base module."""
    assert CommentCallback is not None
