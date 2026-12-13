"""FEAT-996: CLI comment prompt."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from parrot.human.channels.cli import CLIHumanChannel
from parrot.human.models import (
    ChoiceOption,
    HitlCommentRequired,
    HumanInteraction,
    HumanResponse,
    InteractionType,
)


def _approval(mode: str, enforcement: str = "soft") -> HumanInteraction:
    """Build an APPROVAL interaction with the requested comment settings."""
    return HumanInteraction(
        question="Approve?",
        interaction_type=InteractionType.APPROVAL,
        comment_mode=mode,
        comment_enforcement=enforcement,
    )


async def test_cli_prompts_comment_only_when_required_or_optional() -> None:
    """No prompt for 'none'; prompt for optional/required (AC25)."""
    channel = CLIHumanChannel(console=MagicMock())
    with patch("parrot.human.channels.cli.Prompt.ask", return_value="  over budget ") as ask:
        assert await channel._prompt_comment(_approval("none"), False) is None
        ask.assert_not_called()
        assert await channel._prompt_comment(_approval("required_on_reject"), False) == "over budget"
        ask.assert_called_once_with("Reason", default="")

    with patch("parrot.human.channels.cli.Prompt.ask", return_value="") as ask:
        assert await channel._prompt_comment(_approval("optional"), True) is None
        ask.assert_called_once_with("Comment (optional)", default="")


async def test_cli_strict_reprompts_until_non_empty() -> None:
    """Strict + required re-prompts until the answer is non-empty (AC25)."""
    console = MagicMock()
    channel = CLIHumanChannel(console=console)
    interaction = _approval("required_on_reject", enforcement="strict")

    with patch("parrot.human.channels.cli.Prompt.ask", side_effect=["", "   ", "reason"]) as ask:
        result = await channel._prompt_comment(interaction, False)

    assert result == "reason"
    assert ask.call_count == 3
    assert console.print.call_count == 2


async def test_cli_strict_refusal_keeps_pending() -> None:
    """A HitlCommentRequired from the callback is reported, not raised."""
    console = MagicMock()
    channel = CLIHumanChannel(console=console)
    interaction = _approval("required_on_reject", enforcement="strict")
    callback = AsyncMock(side_effect=HitlCommentRequired(interaction.interaction_id, False))
    await channel.register_response_handler(callback)

    with (
        patch.object(channel, "_capture_response", new=AsyncMock(return_value=False)),
        patch.object(channel, "_prompt_comment", new=AsyncMock(return_value=None)),
    ):
        delivered = await channel.send_interaction(interaction, "local")

    assert delivered is True
    assert interaction.interaction_id in channel._pending
    callback.assert_awaited_once()
    sent_response: HumanResponse = callback.await_args.args[0]
    assert sent_response.comment is None
    assert any("still pending" in str(call.args[0]) for call in console.print.call_args_list if call.args)


async def test_cli_send_interaction_passes_comment_on_response() -> None:
    """send_interaction forwards the captured comment on HumanResponse.comment."""
    channel = CLIHumanChannel(console=MagicMock())
    interaction = _approval("required_on_reject")
    callback = AsyncMock()
    await channel.register_response_handler(callback)

    with (
        patch.object(channel, "_capture_response", new=AsyncMock(return_value=False)),
        patch("parrot.human.channels.cli.Prompt.ask", return_value="  missing invoice  "),
    ):
        delivered = await channel.send_interaction(interaction, "local")

    assert delivered is True
    assert interaction.interaction_id not in channel._pending
    callback.assert_awaited_once()
    sent_response: HumanResponse = callback.await_args.args[0]
    assert sent_response.value is False
    assert sent_response.comment == "missing invoice"


@pytest.mark.parametrize("exc_cls", [EOFError, KeyboardInterrupt])
async def test_cli_comment_prompt_interrupted_returns_none(exc_cls: type[BaseException]) -> None:
    """EOFError / KeyboardInterrupt during the comment prompt yields None."""
    channel = CLIHumanChannel(console=MagicMock())
    interaction = _approval("required_on_reject", enforcement="strict")

    with patch("parrot.human.channels.cli.Prompt.ask", side_effect=exc_cls()):
        assert await channel._prompt_comment(interaction, False) is None


async def test_cli_single_choice_option_comment() -> None:
    """SINGLE_CHOICE uses the chosen option's comment requirement."""
    channel = CLIHumanChannel(console=MagicMock())
    interaction = HumanInteraction(
        question="Validation result?",
        interaction_type=InteractionType.SINGLE_CHOICE,
        options=[
            ChoiceOption(key="ok", label="OK", comment="none"),
            ChoiceOption(key="issues", label="Issues found", comment="required"),
        ],
        comment_enforcement="strict",
    )

    with patch("parrot.human.channels.cli.Prompt.ask", return_value="row 42 null") as ask:
        assert await channel._prompt_comment(interaction, "ok") is None
        ask.assert_not_called()
        assert await channel._prompt_comment(interaction, "issues") == "row 42 null"
        ask.assert_called_once_with("Reason", default="")
