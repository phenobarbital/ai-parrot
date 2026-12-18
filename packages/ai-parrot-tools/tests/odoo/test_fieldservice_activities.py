"""FEAT-1044 — field-service activities: models, activity module and toolkit wiring."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot_tools.odoo.models import (
    CompleteFsoActivitiesInput,
    CompleteFsoInput,
    FsmActivitiesResult,
    FsmActivity,
    FsmActivityOutcome,
    FsmOrder,
    FsmOrderDetail,
    FsmStageResult,
)
from parrot_tools.odoo.models.fieldservice_inputs import MAX_ACTIVITIES


def test_activity_entity_keeps_extras_and_rejects_unknown_state() -> None:
    act = FsmActivity(id=1, name="A", state="todo", foo=1)
    assert act.foo == 1
    assert act.required is False
    with pytest.raises(ValidationError):
        FsmActivity(id=1, state="weird")


def test_input_validation_models() -> None:
    for model in (CompleteFsoInput, CompleteFsoActivitiesInput):
        with pytest.raises(ValidationError, match="duplicate activity id 3"):
            model(order_id=1, activity_ids=[3, 3])
        with pytest.raises(ValidationError):
            model(order_id=1, activity_ids=[0])
        with pytest.raises(ValidationError):
            model(order_id=1, activity_ids=list(range(1, MAX_ACTIVITIES + 2)))
        assert model(order_id=1, activity_ids=[1, 2]).activity_ids == [1, 2]
    assert CompleteFsoInput(order_id=1).activity_ids == []
    with pytest.raises(ValidationError):
        CompleteFsoActivitiesInput(order_id=1)
    with pytest.raises(ValidationError):
        CompleteFsoActivitiesInput(order_id=1, activity_ids=[])


def test_result_defaults_are_backward_compatible() -> None:
    res = FsmStageResult(order_id=1, status="completed", applied=True)
    assert res.activities == []
    assert res.activities_applied is False
    assert FsmStageResult(order_id=1, status="partial", applied=False).status == "partial"
    detail = FsmOrderDetail(order=FsmOrder(id=1))
    assert detail.activities == [] and detail.activities_pending == []
    out = FsmActivityOutcome(activity_id=1, outcome="done")
    assert FsmActivitiesResult(order_id=1, status="done", activities=[out]).activities_applied is False
