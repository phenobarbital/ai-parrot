"""FEAT-996: comment configuration and output of HumanTool / HumanApprovalTool."""

from __future__ import annotations

from typing import Any

import pytest

from parrot.human.approval import HumanApprovalTool
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult, InteractionStatus, InteractionType
from parrot.human.tool import HumanTool
from parrot.tools.abstract import AbstractToolArgsSchema


class _ApprovalArgs(AbstractToolArgsSchema):
    """Minimal LLM-facing arguments for the approval tool under test."""

    request: str


class _CaptureManager:
    """Capture interactions submitted by ``HumanTool``."""

    def __init__(self) -> None:
        self.interactions: list[HumanInteraction] = []

    async def request_human_input(
        self,
        interaction: HumanInteraction,
        channel: str | None = None,
    ) -> InteractionResult:
        """Record one interaction and return a completed result."""
        self.interactions.append(interaction)
        return InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.COMPLETED,
            consolidated_value="ok",
        )


def _result(*responses: HumanResponse, value: Any, escalated: bool = False) -> InteractionResult:
    """Build a completed interaction result with the supplied votes."""
    return InteractionResult(
        interaction_id="i1",
        status=InteractionStatus.COMPLETED,
        responses=list(responses),
        consolidated_value=value,
        escalated=escalated,
    )


def _vote(
    respondent: str,
    value: Any,
    comment: str | None = None,
    kind: InteractionType = InteractionType.APPROVAL,
) -> HumanResponse:
    """Build one human vote for an interaction result."""
    return HumanResponse(
        interaction_id="i1",
        respondent=respondent,
        response_type=kind,
        value=value,
        comment=comment,
    )


def test_human_tool_compat_without_comment() -> None:
    """Returns the bare bool / key exactly as today when no response has a comment."""
    assert HumanTool._format_result(_result(_vote("a", False), value=False)) is False
    single_choice = _vote("a", "ok", kind=InteractionType.SINGLE_CHOICE)
    assert HumanTool._format_result(_result(single_choice, value="ok")) == "ok"


def test_human_tool_dict_with_comment() -> None:
    """APPROVAL and SINGLE_CHOICE dict shapes, including comments; escalated wrapping preserved."""
    approval_result = _result(
        _vote("a", True),
        _vote("b", False, "Missing evidence"),
        value=False,
    )
    approval_value = {
        "approved": False,
        "comment": "Missing evidence",
        "comments": [
            {"respondent": "a", "approved": True, "comment": None},
            {"respondent": "b", "approved": False, "comment": "Missing evidence"},
        ],
    }
    assert HumanTool._format_result(approval_result) == approval_value

    choice_response = _vote(
        "a",
        "issues",
        "Null values found",
        kind=InteractionType.SINGLE_CHOICE,
    )
    choice_value = {
        "choice": "issues",
        "comment": "Null values found",
        "comments": [
            {"respondent": "a", "choice": "issues", "comment": "Null values found"},
        ],
    }
    assert HumanTool._format_result(_result(choice_response, value="issues")) == choice_value
    assert HumanTool._format_result(_result(choice_response, value="issues", escalated=True)) == {
        "escalated": True,
        "value": choice_value,
    }


async def test_human_tool_parses_comment_settings() -> None:
    """comment_mode and option comment reach HumanInteraction."""
    manager = _CaptureManager()
    tool = HumanTool(manager=manager)

    await tool._execute(
        question="Approve the deployment?",
        interaction_type="approval",
        comment_mode="required_on_reject",
    )
    assert manager.interactions[-1].comment_mode == "required_on_reject"

    await tool._execute(
        question="What did validation find?",
        interaction_type="single_choice",
        options=[
            {"key": "issues", "label": "Issues found", "comment": "required"},
            "OK",
        ],
    )
    interaction = manager.interactions[-1]
    assert interaction.options is not None
    assert interaction.options[0].comment == "required"
    assert interaction.options[1].comment == "none"

    error = await tool._execute(
        question="What did validation find?",
        interaction_type="single_choice",
        options=[{"key": "issues", "label": "Issues found", "comment": "always"}],
    )
    assert isinstance(error, str)
    assert error.startswith("HumanTool error:")


def test_approval_tool_wires_comment_mode() -> None:
    """Constructor args reach build_interaction and are absent from args_schema."""
    tool = HumanApprovalTool(
        name="approve_request",
        description="Approve a request.",
        args_schema=_ApprovalArgs,
        question_template="Approve {request}?",
        comment_mode="required",
        comment_enforcement="strict",
        notify_comment=False,
    )
    tool._timeout = 60.0

    interaction = tool.build_interaction(None, request="invoice 42")
    assert interaction.comment_mode == "required"
    assert interaction.comment_enforcement == "strict"
    assert interaction.notify_comment is False
    assert tool._init_kwargs["comment_mode"] == "required"
    assert tool._init_kwargs["comment_enforcement"] == "strict"
    assert tool._init_kwargs["notify_comment"] is False
    assert "comment_mode" not in tool.args_schema.model_fields
    assert "comment_enforcement" not in tool.args_schema.model_fields
    assert "notify_comment" not in tool.args_schema.model_fields


@pytest.mark.parametrize(
    ("value", "prefix"),
    [(True, "[approved] Solicitud aprobada."), (False, "[denied] Solicitud rechazada.")],
)
def test_approval_format_result_reason(value: bool, prefix: str) -> None:
    """' Motivo: a | b' is appended when comments exist; unchanged otherwise."""
    with_comments = _result(_vote("a", value, "a"), _vote("b", value), _vote("c", value, "b"), value=value)
    assert HumanApprovalTool.format_result(with_comments) == f"{prefix} Motivo: a | b"
    assert HumanApprovalTool.format_result(_result(_vote("a", value), value=value)) == prefix
