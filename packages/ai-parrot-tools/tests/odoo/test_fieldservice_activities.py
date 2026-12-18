"""FEAT-1044 — field-service activities: models, activity module and toolkit wiring."""

from __future__ import annotations

import pytest
from parrot.interfaces.odoointerface import OdooRPCError
from pydantic import ValidationError

from parrot_tools.odoo import fieldservice_activities as activities
from parrot_tools.odoo.fieldservice import _server_answered, _user_error_message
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


def _fault(code: int = 1, text: str = "cannot marshal None") -> OdooRPCError:
    return OdooRPCError(text, error_data={"faultCode": code, "faultString": text})


def _stateful_execute(
    states: dict,
    *,
    on_done=None,
    on_write=None,
    users=None,
    person_partner=(7, "P"),
    read_raises: set | None = None,
    completed: dict | None = None,
):
    """In-memory fsm.activity / fsm.person / res.users double; ``on_done(id)`` may mutate states then raise."""
    calls: list[tuple] = []
    completed = completed if completed is not None else {}

    async def execute(model, method, args=None, kwargs=None):
        calls.append((model, method, args, kwargs))
        if model == "fsm.activity" and method == "action_done":
            aid = args[0][0]
            if on_done:
                on_done(aid, states)
            else:
                states[aid] = "done"
            return None
        if model == "fsm.activity" and method == "read":
            aid = args[0][0]
            if read_raises and aid in read_raises:
                raise RuntimeError("read boom")
            if aid not in states:
                return []
            if kwargs["fields"] == ["completed_by"]:
                return [{"id": aid, "completed_by": completed.get(aid, False)}]
            return [{"id": aid, "state": states[aid]}]
        if model == "fsm.activity" and method == "write":
            if on_write:
                on_write(args[0][0], args[1], completed)
            else:
                completed[args[0][0]] = [args[1]["completed_by"], "U"]
            return True
        if model == "fsm.person":
            if person_partner is Exception:
                raise RuntimeError("no acl")
            return [{"id": args[0][0], "partner_id": person_partner or False}]
        if model == "res.users":
            return users if users is not None else [{"id": 42, "name": "Rep"}]
        raise AssertionError((model, method))

    execute.calls = calls  # type: ignore[attr-defined]
    return execute


def _apply(execute, acts, ids, author=None):
    return activities.apply_activities(
        execute, acts, ids, author_id=author, answered=_server_answered, user_message=_user_error_message
    )


async def test_action_done_matrix() -> None:
    acts = [_act(1, "A")]
    fault = _fault()
    cases = {
        # (on_done, read_raises) -> (outcome, warnings)
        "returned_done": (None, None, "done", []),
        "raised_done": (
            lambda i, s: (s.__setitem__(i, "done"), (_ for _ in ()).throw(fault)),
            None,
            "done",
            ["action_done_no_response"],
        ),
        "returned_todo": (lambda i, s: None, None, "error", ["action_done_no_effect"]),
        "raised_answered_todo": (lambda i, s: (_ for _ in ()).throw(_fault(2, "Cannot do it")), None, "error", []),
        "raised_unanswered_todo": (
            lambda i, s: (_ for _ in ()).throw(TimeoutError("t")),
            None,
            "unknown",
            ["outcome_unknown"],
        ),
        "cancel": (lambda i, s: s.__setitem__(i, "cancel"), None, "unknown", ["unexpected_state:cancel"]),
        "read_raises": (None, {1}, "unknown", ["verification_failed"]),
    }
    for label, (on_done, read_raises, want, warns) in cases.items():
        ex = _stateful_execute({1: "todo"}, on_done=on_done, read_raises=read_raises)
        out = await _apply(ex, acts, [1])
        assert [o.outcome for o in out] == [want], label
        assert out[0].warnings == warns, label
        assert sum(1 for c in ex.calls if c[1] == "action_done") == 1, label
    ex = _stateful_execute({1: "todo"}, on_done=lambda i, s: (_ for _ in ()).throw(_fault(2, "Cannot do it")))
    assert (await _apply(ex, acts, [1]))[0].detail == "Cannot do it"
    ex = _stateful_execute({1: "todo"}, on_done=lambda i, s: s.pop(i))  # record vanished
    out = await _apply(ex, acts, [1])
    assert out[0].outcome == "unknown" and out[0].warnings == ["activity_missing"]


async def test_batch_stops_and_marks_not_attempted() -> None:
    acts = [_act(1, "A"), _act(2, "B"), _act(3, "C"), _act(4, "D")]

    def on_done(aid, states):
        if aid == 2:
            raise _fault(2, "No")
        states[aid] = "done"

    ex = _stateful_execute({1: "todo", 2: "todo", 3: "todo", 4: "todo"}, on_done=on_done)
    out = await _apply(ex, acts, [4, 3, 2, 1])
    assert [(o.activity_id, o.outcome) for o in out] == [
        (1, "done"),
        (2, "error"),
        (3, "not_attempted"),
        (4, "not_attempted"),
    ]
    assert [c[2][0][0] for c in ex.calls if c[1] == "action_done"] == [1, 2]


async def test_author_resolution_and_write() -> None:
    execute = _stateful_execute({})
    assert await activities.representative_user(execute, 1) == (42, "Rep", None)
    for users in ([], [{"id": 1}, {"id": 2}]):
        assert (await activities.representative_user(_stateful_execute({}, users=users), 1))[
            2
        ] == "completed_by_unresolved"
    assert (await activities.representative_user(_stateful_execute({}, person_partner=None), 1))[
        2
    ] == "completed_by_unresolved"
    assert (await activities.representative_user(_stateful_execute({}, person_partner=Exception), 1))[
        2
    ] == "completed_by_unreadable"

    acts = [_act(1, "A")]
    out = (await _apply(_stateful_execute({1: "todo"}), acts, [1], author=42))[0]
    assert out.outcome == "done" and out.warnings == [] and out.completed_by == [42, "U"]

    def raising_write(aid, vals, completed):
        completed[aid] = [vals["completed_by"], "U"]
        raise _fault()

    out = (await _apply(_stateful_execute({1: "todo"}, on_write=raising_write), acts, [1], author=42))[0]
    assert out.outcome == "done" and out.warnings == []

    out = (
        await _apply(
            _stateful_execute({1: "todo"}, on_write=lambda a, v, c: c.__setitem__(a, [9, "X"])), acts, [1], author=42
        )
    )[0]
    assert out.outcome == "done" and out.warnings == ["author_not_set"]

    ex = _stateful_execute({1: "todo"})
    real = ex

    async def flaky(model, method, args=None, kwargs=None):
        if kwargs and kwargs.get("fields") == ["completed_by"]:
            raise RuntimeError("boom")
        return await real(model, method, args, kwargs)

    out = (await _apply(flaky, acts, [1], author=42))[0]
    assert out.outcome == "done" and out.warnings == ["author_unverified"]


async def test_activity_error_detail_is_safe() -> None:
    acts = [_act(1, "A")]
    ex = _stateful_execute({1: "todo"}, on_done=lambda i, s: (_ for _ in ()).throw(_fault(1, "Traceback secret")))
    out = (await _apply(ex, acts, [1]))[0]
    assert out.outcome == "error" and out.detail is None
    ex = _stateful_execute({1: "todo"}, on_done=lambda i, s: (_ for _ in ()).throw(_fault(2, "Plain\nmessage")))
    assert (await _apply(ex, acts, [1]))[0].detail == "Plain message"


async def test_never_cancels() -> None:
    ex = _stateful_execute({1: "todo", 2: "todo"})
    await _apply(ex, [_act(1), _act(2)], [1, 2], author=42)
    assert all(c[1] != "action_cancel" for c in ex.calls)
    assert all("state" not in (c[2][1] if c[1] == "write" else {}) for c in ex.calls)
