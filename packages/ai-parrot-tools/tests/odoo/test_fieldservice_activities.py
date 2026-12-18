"""FEAT-1044 — field-service activities: models, activity module and toolkit wiring."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot_tools.odoo import fieldservice_activities as activities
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


def _act(id_: int, name: str = "A", *, required: bool = False, state: str = "todo") -> FsmActivity:
    return FsmActivity(id=id_, name=name, required=required, state=state)


def test_support_status_branches() -> None:
    full = {f: {} for f in activities.ACTIVITY_FIELDS}
    assert activities.support_status(RuntimeError("boom")) == "unreadable"
    assert activities.support_status({}) == "unsupported"
    assert activities.support_status([]) == "unsupported"  # type: ignore[arg-type]
    assert activities.support_status({k: v for k, v in full.items() if k != "fsm_order_id"}) == "unsupported"
    assert activities.support_status(full) == "supported"


async def test_read_activities_single_ordered_search_read() -> None:
    calls: list[tuple] = []

    async def execute(model, method, args, kwargs):
        calls.append((model, method, args, kwargs))
        return [
            {
                "id": 1,
                "name": False,
                "required": True,
                "state": "todo",
                "sequence": False,
                "completed_by": False,
                "completed_on": False,
                "fsm_order_id": [5, "O"],
                "extra": 1,
            },
        ]

    result = await activities.read_activities(execute, 5)
    assert len(calls) == 1
    assert calls[0][0:2] == ("fsm.activity", "search_read")
    assert calls[0][2] == [[("fsm_order_id", "=", 5)]]
    assert calls[0][3]["order"] == "sequence, id"
    act = result[0]
    assert act.name is None and act.sequence is None and act.completed_by is None and act.completed_on is None
    assert act.extra == 1 and "fsm_order_id" not in act.model_dump()

    async def bad(model, method, args, kwargs):
        return [{"id": 1, "state": "weird"}]

    with pytest.raises(ValueError):
        await activities.read_activities(bad, 5)


def test_refusal_rules_in_order() -> None:
    acts = [_act(1, "Req", required=True), _act(2, "Opt"), _act(3, "Done", state="done"), _act(4, "")]
    refuse = activities.refuse_activities
    assert refuse(acts, [99], require_all_required=False) == ("conflict", ["activity_not_in_order:99"], None)
    assert refuse(acts, [2, 3], require_all_required=False) == ("conflict", ["activity_not_todo:3"], None)
    assert refuse(acts, [4], require_all_required=False) == ("conflict", ["activity_unreadable:4"], None)
    status, warnings, detail = refuse(acts, [2], require_all_required=True)
    assert (status, warnings) == ("blocked", ["activities_pending"])
    assert detail == "Pending required activities: Req"
    assert refuse(acts, [1, 2], require_all_required=True) is None
    assert refuse([_act(2, "Opt")], [], require_all_required=True) is None  # optional todo never blocks
    assert len(refuse([_act(i, "x" * 70, required=True) for i in range(1, 9)], [], require_all_required=True)[2]) <= 200


def test_summary_sanitizes_names_and_disambiguates() -> None:
    acts = [_act(1, "line1\nline2\x00x"), _act(2, "z" * 200), _act(3, "same"), _act(4, "same")]
    text = activities.summary_items(acts, [1, 2, 3, 4])
    assert "\n" not in text and "\x00" not in text
    assert "line1 line2 x (#1)" in text
    assert "z" * 79 + "… (#2)" in text
    assert "same (#3); same (#4)" in text
    assert activities.summary_items(acts, [4, 3]) == "same (#3); same (#4)"


def test_changed_after_approval_definition() -> None:
    before = [_act(1, "A"), _act(2, "Req", required=True), _act(3, "Opt")]
    changed = activities.changed_after_approval
    assert changed(before, None, [1], compare_required=False) is True
    assert changed(before, list(before), [1], compare_required=True) is False
    assert changed(before, [_act(1, "B"), *before[1:]], [1], compare_required=False) is True
    assert changed(before, before[1:], [1], compare_required=False) is True
    assert changed(before, [_act(1, "A", state="done"), *before[1:]], [1], compare_required=False) is True
    req_done = [before[0], _act(2, "Req", required=True, state="done"), before[2]]
    assert changed(before, req_done, [1], compare_required=False) is False
    assert changed(before, req_done, [1], compare_required=True) is True
    opt_done = [before[0], before[1], _act(3, "Opt", state="done")]
    assert changed(before, opt_done, [1], compare_required=True) is False
