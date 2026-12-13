"""FEAT-996 comment contract: models, requirement helper, events and exports."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import get_args

import pytest
from pydantic import ValidationError

import parrot.human as human
from parrot.human.events import HitlEventName, HitlLifecycleEvent, HitlTierEvent, ResponseComment
from parrot.human.models import (
    COMMENT_MAX_LENGTH,
    ChoiceOption,
    HitlCommentRequired,
    HumanInteraction,
    HumanResponse,
    InteractionType,
    comment_requirement,
)


def _approval(mode: str = "none") -> HumanInteraction:
    """Build an approval interaction with the requested comment mode."""
    return HumanInteraction(question="Approve?", interaction_type=InteractionType.APPROVAL, comment_mode=mode)


def _lifecycle_event(**overrides: object) -> HitlLifecycleEvent:
    """Create valid lifecycle evidence for comment-contract tests."""
    values: dict[str, object] = {
        "event_id": "00000000-0000-4000-8000-000000000001",
        "event_name": "hitl.response.received",
        "occurred_at": datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc),
        "correlation_id": "correlation-1",
        "interaction_id": "interaction-1",
        "actor_kind": "human",
        "actor_id": "human:ada",
        "value": False,
    }
    values.update(overrides)
    return HitlLifecycleEvent(**values)


def test_comment_fields_default_none() -> None:
    """New fields default to none/soft/True/None; HumanResponse still rejects unknown keys."""
    interaction = HumanInteraction(question="Approve?")
    option = ChoiceOption(key="ok", label="OK")
    response = HumanResponse(
        interaction_id="interaction-1",
        respondent="human:ada",
        response_type=InteractionType.APPROVAL,
        value=True,
    )

    assert interaction.comment_mode == "none"
    assert interaction.comment_enforcement == "soft"
    assert interaction.notify_comment is True
    assert option.comment == "none"
    assert response.comment is None
    assert HumanInteraction.model_json_schema()["type"] == "object"

    with pytest.raises(ValidationError):
        HumanResponse(
            interaction_id="interaction-1",
            respondent="human:ada",
            response_type=InteractionType.APPROVAL,
            value=True,
            unknown_key=1,
        )
    with pytest.raises(ValidationError, match="approval responses must be a bool"):
        HumanResponse(
            interaction_id="interaction-1",
            respondent="human:ada",
            response_type=InteractionType.APPROVAL,
            value="yes",
        )


def test_invalid_comment_values_rejected() -> None:
    """Comment configuration rejects values outside its Literal types."""
    with pytest.raises(ValidationError):
        HumanInteraction(question="Approve?", comment_mode="maybe")
    with pytest.raises(ValidationError):
        HumanInteraction(question="Approve?", comment_enforcement="hard")
    with pytest.raises(ValidationError):
        ChoiceOption(key="ok", label="OK", comment="always")


@pytest.mark.parametrize(
    ("mode", "value", "expected"),
    [
        ("none", True, "none"),
        ("none", False, "none"),
        ("optional", True, "optional"),
        ("optional", False, "optional"),
        ("required", True, "required"),
        ("required", False, "required"),
        ("required_on_reject", True, "optional"),
        ("required_on_reject", False, "required"),
        ("required", "__escalate__", "none"),
        ("required_on_reject", "__escalate__", "none"),
    ],
)
def test_comment_requirement_matrix(mode: str, value: object, expected: str) -> None:
    """APPROVAL truth table, including the escalate sentinel (a str, never a bool)."""
    assert comment_requirement(_approval(mode), value) == expected


def test_comment_requirement_single_choice_and_other_types() -> None:
    """SINGLE_CHOICE uses the chosen option; unmatched keys and other types give 'none'."""
    interaction = HumanInteraction(
        question="Choose",
        interaction_type=InteractionType.SINGLE_CHOICE,
        options=[
            ChoiceOption(key="ok", label="OK"),
            ChoiceOption(key="issues", label="Issues", comment="required"),
            ChoiceOption(key="maybe", label="Maybe", comment="optional"),
        ],
    )

    assert comment_requirement(interaction, "ok") == "none"
    assert comment_requirement(interaction, "issues") == "required"
    assert comment_requirement(interaction, "maybe") == "optional"
    assert comment_requirement(interaction, "unknown") == "none"
    assert comment_requirement(HumanInteraction(question="Explain", comment_mode="required"), "text") == "none"


def test_hitl_comment_required_carries_context() -> None:
    """HitlCommentRequired is a ValueError carrying interaction_id and decision."""
    error = HitlCommentRequired("interaction-1", False)

    assert isinstance(error, ValueError)
    assert error.interaction_id == "interaction-1"
    assert error.decision is False
    assert "interaction-1" in str(error)


def test_allowed_detail_keys_include_comment() -> None:
    """Comment detail keys and the commented lifecycle topic validate."""
    assert "hitl.response.commented" in get_args(HitlEventName)

    received = _lifecycle_event(
        details={
            "response_type": "approval",
            "comment": "Needs revision",
            "comment_missing": False,
            "comment_truncated": True,
        }
    )
    commented = _lifecycle_event(
        event_name="hitl.response.commented",
        details={"comment": "Added later"},
    )

    assert received.details["comment"] == "Needs revision"
    assert commented.event_name == "hitl.response.commented"


def test_tier_event_comment_fields() -> None:
    """HitlTierEvent(kind='commented') validates; comment fields default empty."""
    event = HitlTierEvent(kind="commented", interaction_id="interaction-1")

    assert event.comment is None
    assert event.comment_missing is False
    assert event.comments == []
    assert "comment" not in event.model_dump()
    assert HitlTierEvent.model_json_schema()["type"] == "object"

    amended = HitlTierEvent(
        kind="commented",
        interaction_id="interaction-1",
        comment="Added later",
        comments=[ResponseComment(respondent="human:ada", value=False, comment="Added later")],
    )
    assert amended.comments[0].comment == "Added later"
    assert amended.model_dump()["comment"] == "Added later"


def test_comment_exports() -> None:
    """parrot.human exports the new public names."""
    for name in ("HitlCommentRequired", "comment_requirement", "ResponseComment"):
        assert name in human.__all__
        assert getattr(human, name) is not None
    assert COMMENT_MAX_LENGTH == 1000
