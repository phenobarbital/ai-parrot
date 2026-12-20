"""FEAT-1044 — field-service activities: models, activity module and toolkit wiring."""

from __future__ import annotations

import pytest
from parrot.interfaces.odoointerface import OdooRPCError
from pydantic import ValidationError

from parrot_tools.odoo import fieldservice_activities as activities
from parrot_tools.odoo.fieldservice import _server_answered, _user_error_message
from .test_fieldservice_toolkit import (
    _approval,
    _calls,
    _complete_routes,
    _detail_routes,
    _fake_transport,
    _make_fieldservice_toolkit,
)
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


# ---------------------------------------------------------------------------------------------- toolkit wiring


def _row(id_: int, name: str, *, required: bool = False, state: str = "todo") -> dict:
    return {
        "id": id_, "name": name, "required": required, "state": state, "sequence": id_,
        "completed_by": False, "completed_on": False, "fsm_order_id": [1, "FSO/00001"],
    }  # fmt: skip


def _activity_routes(base: dict, acts: list[dict], *, relation: list[int] | None = None, on_done=None) -> dict:
    """Add fsm.activity / fsm.order relation / fsm.person / res.users routes (stateful) to *base*."""
    state = {a["id"]: dict(a) for a in acts}
    order_read = base.get(("fsm.order", "read"), lambda a, k: [])

    def read_order(args, kwargs):
        if (kwargs or {}).get("fields") == ["order_activity_ids"]:
            return [{"id": 1, "order_activity_ids": list(state) if relation is None else relation}]
        return order_read(args, kwargs)

    def read_activity(args, kwargs):
        row = state.get(args[0][0])
        return [dict(row)] if row else []

    def action_done(args, kwargs):
        if on_done:
            on_done(args[0][0], state)
        else:
            state[args[0][0]]["state"] = "done"
        return None

    def write(args, kwargs):
        state[args[0][0]].update(kwargs_vals := args[1])
        if "completed_by" in kwargs_vals:
            state[args[0][0]]["completed_by"] = [kwargs_vals["completed_by"], "U"]
        return True

    routes = dict(base)
    routes.update(
        {
            ("fsm.order", "read"): read_order,
            ("fsm.order", "fields_get"): lambda a, k: {"order_activity_ids": {}},
            ("fsm.activity", "fields_get"): lambda a, k: {f: {} for f in activities.ACTIVITY_FIELDS},
            ("fsm.activity", "search_read"): lambda a, k: [dict(r) for r in state.values()],
            ("fsm.activity", "read"): read_activity,
            ("fsm.activity", "action_done"): action_done,
            ("fsm.activity", "write"): write,
            ("fsm.person", "read"): lambda a, k: [{"id": 7, "partner_id": [70, "Rep P"]}],
            ("res.users", "search_read"): lambda a, k: [{"id": 42, "name": "Rep One"}],
        }
    )
    routes["state"] = state  # type: ignore[assignment]  # exposed for assertions; stripped by _tk
    return routes


def _tk(routes: dict, *, approve: bool = True, **kwargs):
    state = routes.pop("state", None)
    transport = _fake_transport(routes)
    manager = _approval(value=approve)
    toolkit = _make_fieldservice_toolkit(
        transport=transport, human_manager=manager, approval_targets={7: ["m"]}, **kwargs
    )
    return toolkit, transport, manager, state


def _writes(transport) -> list:
    return _calls(transport, "action_done") + _calls(transport, "write", "fsm.activity")


async def test_detail_lists_activities_and_pending() -> None:
    acts = [_row(1, "Photo", required=True), _row(2, "Sign", required=True), _row(3, "Done one", state="done")]
    acts[2]["completed_by"] = [5, "U"]
    toolkit, _t, _m, _s = _tk(_activity_routes(_detail_routes(), acts))
    detail = await toolkit.get_fso_detail(1)
    assert [a.id for a in detail.activities] == [1, 2, 3]
    assert detail.activities_pending == ["Photo", "Sign"]
    assert detail.activities[0].completed_by is None and "fsm_order_id" not in detail.activities[0].model_dump()
    assert "activities_unsupported" not in detail.warnings


async def test_detail_zero_activities_supported() -> None:
    toolkit, _t, _m, _s = _tk(_activity_routes(_complete_routes([1, 1, 2]), []))
    result = await toolkit.complete_fso(1)
    assert result.status == "completed" and result.warnings == []
    detail = await _tk(_activity_routes(_detail_routes(), []))[0].get_fso_detail(1)
    assert detail.activities == [] and "activities_unsupported" not in detail.warnings


async def test_detail_activities_unsupported_is_cached_and_unreadable_is_not() -> None:
    toolkit, transport, _m, _s = _tk(_detail_routes())
    detail = await toolkit.get_fso_detail(1)
    assert detail.activities == [] and "activities_unsupported" in detail.warnings
    await toolkit.get_fso_detail(1)
    assert len(_calls(transport, "fields_get", "fsm.activity")) == 1  # successful (definitive) probe cached

    calls = {"n": 0}

    def flaky(args, kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OdooRPCError("access denied", error_data={"faultCode": 1})
        return {f: {} for f in activities.ACTIVITY_FIELDS}

    routes = _activity_routes(_detail_routes(), [_row(1, "A")])
    routes[("fsm.activity", "fields_get")] = flaky
    toolkit, _t, _m, _s = _tk(routes)
    first = await toolkit.get_fso_detail(1)
    assert first.activities == [] and "activities_unreadable" in first.warnings
    second = await toolkit.get_fso_detail(1)
    assert [a.id for a in second.activities] == [1] and calls["n"] == 2


async def test_snapshot_incomplete_is_unreadable() -> None:
    routes = _activity_routes(_detail_routes(), [_row(1, "A")], relation=[1, 2])
    toolkit, transport, manager, _s = _tk(routes)
    detail = await toolkit.get_fso_detail(1)
    assert detail.activities == [] and "activities_unreadable" in detail.warnings
    routes = _activity_routes(_complete_routes([1]), [_row(1, "A")], relation=[1, 2])
    toolkit, transport, manager, _s = _tk(routes)
    result = await toolkit.complete_fso(1, [1])
    assert (result.status, result.warnings) == ("error", ["activities_unreadable"])
    manager.request_human_input.assert_not_awaited()
    assert _writes(transport) == []


async def test_no_addon_keeps_existing_reads_and_complete_unchanged() -> None:
    toolkit, transport, _m, _s = _tk(_complete_routes([1, 1, 2]))
    result = await toolkit.complete_fso(1)
    assert result.status == "completed" and result.warnings == [] and result.activities == []
    assert result.activities_applied is False
    assert all("order_activity_ids" not in str(c) for c in _calls(transport, "read", "fsm.order"))


async def test_complete_refused_before_approval_when_required_pending() -> None:
    acts = [_row(1, "Photo", required=True), _row(2, "Sign", required=True)]
    toolkit, transport, manager, _s = _tk(_activity_routes(_complete_routes([1]), acts))
    result = await toolkit.complete_fso(1)
    assert (result.status, result.warnings) == ("blocked", ["activities_pending"])
    assert result.detail == "Pending required activities: Photo, Sign"
    manager.request_human_input.assert_not_awaited()
    assert _writes(transport) == [] and _calls(transport, "action_complete") == []


async def test_optional_pending_does_not_block() -> None:
    toolkit, transport, _m, _s = _tk(_activity_routes(_complete_routes([1, 1, 2]), [_row(1, "Opt")]))
    result = await toolkit.complete_fso(1)
    assert result.status == "completed" and len(_calls(transport, "action_complete")) == 1


async def test_input_validation_direct_call() -> None:
    toolkit, transport, _m, _s = _tk(_activity_routes(_complete_routes([1]), [_row(1, "A")]))
    for bad in ([1, 1], [0], list(range(1, 22))):
        with pytest.raises(ValidationError):
            await toolkit.complete_fso(1, bad)
    assert transport.execute_kw.await_count == 0


async def test_order_refusal_table_for_complete_fso() -> None:
    acts = [_row(1, "A")]
    cases = [
        (_complete_routes([2]), [1], {}, ("conflict", ["order_closed"])),
        (_complete_routes([2]), None, {}, ("already_complete", [])),
        (_complete_routes([3]), [1], {}, ("conflict", ["order_closed_not_completed"])),
        (_complete_routes([1], person=None), [1], {}, ("denied", ["no_representative"])),
        (_complete_routes([1], company=(6, "X")), [1], {"company_id": 5}, ("error", ["out_of_company"])),
        (_complete_routes([1], pending=True), [1], {}, ("blocked", ["returns_pending"])),
    ]
    for base, ids, kw, expected in cases:
        toolkit, transport, manager, _s = _tk(_activity_routes(base, acts), **kw)
        result = await toolkit.complete_fso(1, ids)
        assert (result.status, result.warnings) == expected
        manager.request_human_input.assert_not_awaited()
        assert _writes(transport) == []


async def test_single_approval_names_everything() -> None:
    acts = [_row(1, "Photo\nshot", required=True), _row(2, "Photo\nshot")]
    toolkit, _t, manager, _s = _tk(_activity_routes(_complete_routes([1, 1, 2]), acts))
    await toolkit.complete_fso(1, [1, 2])
    assert manager.request_human_input.await_count == 1
    question = manager.request_human_input.await_args.args[0].question
    assert "\n" not in question
    assert "FSO/00001" in question and "Photo shot (#1)" in question and "(#2)" in question
    assert "completed by Rep One" in question
    toolkit, _t, manager, _s = _tk(_activity_routes(_complete_routes([1, 1, 2]), acts))
    await toolkit.complete_fso(1)  # required activity pending → refused, never asked
    assert manager.request_human_input.await_count == 0


async def test_activity_changed_after_approval_is_conflict() -> None:
    acts = [_row(1, "Photo", required=True)]
    routes = _activity_routes(_complete_routes([1, 1, 2]), acts)
    toolkit, transport, manager, state = _tk(routes)

    async def change(*a, **k):
        state[1]["name"] = "Renamed"  # renamed while the approval is pending
        return manager.request_human_input.return_value

    manager.request_human_input.side_effect = change
    result = await toolkit.complete_fso(1, [1])
    assert (result.status, result.warnings) == ("conflict", ["activities_changed_after_approval"])
    assert _writes(transport) == [] and _calls(transport, "action_complete") == []


async def test_new_required_activity_after_approval_is_conflict_for_complete_fso() -> None:
    routes = _activity_routes(_complete_routes([1, 1, 2]), [_row(1, "A"), _row(2, "Req", required=True, state="done")])
    toolkit, transport, manager, state = _tk(routes)

    async def change(*a, **k):
        state[2]["state"] = "todo"
        return manager.request_human_input.return_value

    manager.request_human_input.side_effect = change
    result = await toolkit.complete_fso(1, [1])
    assert result.warnings == ["activities_changed_after_approval"] and _writes(transport) == []


async def test_complete_with_activities_then_order() -> None:
    acts = [_row(1, "Photo", required=True), _row(2, "Sign", required=True)]
    toolkit, transport, manager, state = _tk(_activity_routes(_complete_routes([1, 1, 2]), acts))
    result = await toolkit.complete_fso(1, [2, 1])
    assert result.status == "completed" and result.applied is True and result.activities_applied is True
    assert [(o.activity_id, o.outcome) for o in result.activities] == [(1, "done"), (2, "done")]
    assert state[1]["completed_by"] == [42, "U"]
    assert manager.request_human_input.await_count == 1
    assert len(_calls(transport, "action_complete")) == 1 and len(_calls(transport, "action_done")) == 2


async def test_activities_kept_when_order_step_fails() -> None:
    routes = _activity_routes(_complete_routes([1, 1, 1]), [_row(1, "A", required=True)])
    routes[("fsm.order", "action_complete")] = lambda a, k: (_ for _ in ()).throw(
        OdooRPCError("no", error_data={"faultCode": 2, "faultString": "You must complete activity"})
    )
    toolkit, transport, _m, _s = _tk(routes)
    result = await toolkit.complete_fso(1, [1])
    assert result.status == "error" and result.applied is False and result.activities_applied is True
    assert [o.outcome for o in result.activities] == ["done"]
    assert len(_calls(transport, "action_complete")) == 1


async def test_activities_kept_when_order_commit_then_raise() -> None:
    routes = _activity_routes(_complete_routes([1, 1, 2]), [_row(1, "A", required=True)])
    routes[("fsm.order", "action_complete")] = lambda a, k: (_ for _ in ()).throw(TimeoutError("late"))
    toolkit, _t, _m, _s = _tk(routes)
    result = await toolkit.complete_fso(1, [1])
    assert result.status == "completed" and result.applied is True and "action_complete_unconfirmed" in result.warnings
    assert result.activities_applied is True and [o.outcome for o in result.activities] == ["done"]


async def test_partial_never_completes_order() -> None:
    def on_done(aid, state):
        if aid == 2:
            raise TimeoutError("t")  # unanswered, stays todo
        state[aid]["state"] = "done"

    routes = _activity_routes(_complete_routes([1, 1, 2]), [_row(1, "A"), _row(2, "B")], on_done=on_done)
    toolkit, transport, _m, _s = _tk(routes)
    result = await toolkit.complete_fso(1, [1, 2])
    assert result.status == "partial" and result.applied is False and result.activities_applied is True
    assert [o.outcome for o in result.activities] == ["done", "unknown"]
    assert _calls(transport, "action_complete") == []
    first_unknown = _activity_routes(
        _complete_routes([1, 1, 2]), [_row(1, "A")], on_done=lambda i, s: (_ for _ in ()).throw(TimeoutError())
    )
    toolkit, _t, _m, _s = _tk(first_unknown)
    result = await toolkit.complete_fso(1, [1])
    assert result.status == "partial" and result.activities_applied is None


def _approval_double(kind: str):
    from parrot.human import InteractionStatus

    if kind == "rejected":
        return _approval(status=InteractionStatus.COMPLETED, value=False), {7: ["m"]}
    if kind == "timeout":
        return _approval(status=InteractionStatus.TIMEOUT, value=True, timed_out=True), {7: ["m"]}
    if kind == "not_true":
        return _approval(value="yes"), {7: ["m"]}
    if kind == "no_route":
        return _approval(), {}
    manager = _approval()
    manager.request_human_input.side_effect = RuntimeError("down")
    return manager, {7: ["m"]}


@pytest.mark.parametrize("approval", ["rejected", "timeout", "no_route", "not_true", "raises"])
@pytest.mark.parametrize("entry", ["complete_fso", "complete_fso_activities"])
async def test_activity_tools_fail_closed_on_approval(entry: str, approval: str, monkeypatch) -> None:
    import parrot_tools.odoo.fieldservice as module

    monkeypatch.setattr(module, "get_default_human_manager", lambda: None)
    manager, targets = _approval_double(approval)
    transport = _fake_transport(
        {
            k: v
            for k, v in _activity_routes(_complete_routes([1, 1, 2]), [_row(1, "A", required=True)]).items()
            if k != "state"
        }
    )
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets=targets)
    result = await getattr(toolkit, entry)(1, [1])
    assert result.status in {"denied"}
    assert _writes(transport) == [] and _calls(transport, "action_complete") == []


async def test_activities_tool_refusal_table() -> None:
    acts = [_row(1, "A"), _row(2, "Done", state="done")]
    cases = [
        (_complete_routes([2]), {}, [1], ("conflict", ["order_closed"])),
        (_complete_routes([3]), {}, [1], ("conflict", ["order_closed"])),
        (_complete_routes([1], person=None), {}, [1], ("denied", ["no_representative"])),
        (_complete_routes([1], company=(6, "X")), {"company_id": 5}, [1], ("error", ["out_of_company"])),
        (_complete_routes([1]), {}, [99], ("conflict", ["activity_not_in_order:99"])),
        (_complete_routes([1]), {}, [2], ("conflict", ["activity_not_todo:2"])),
        ({("fsm.order", "read"): lambda a, k: []}, {}, [1], ("error", ["not_found"])),
    ]
    for base, kw, ids, expected in cases:
        routes = (
            _activity_routes(base, acts)
            if ("fsm.order", "read") in base and base[("fsm.order", "read")](None, None)
            else _activity_routes(base, acts)
        )
        toolkit, transport, manager, _s = _tk(routes, **kw)
        result = await toolkit.complete_fso_activities(1, ids)
        assert (result.status, result.warnings) == expected, expected
        assert result.activities_applied is False
        manager.request_human_input.assert_not_awaited()
        assert _writes(transport) == []


async def test_activities_tool_ignores_pending_returns_and_required_changes() -> None:
    routes = _activity_routes(_complete_routes([1, 1], pending=True), [_row(1, "A"), _row(2, "Req", required=True)])
    toolkit, transport, manager, state = _tk(routes)

    async def change(*a, **k):
        state[2]["state"] = "done"  # unrelated required activity changes during approval
        return manager.request_human_input.return_value

    manager.request_human_input.side_effect = change
    result = await toolkit.complete_fso_activities(1, [1])
    assert result.status == "done" and result.activities_applied is True
    assert _calls(transport, "action_complete") == []  # the order is never completed here
    question = manager.request_human_input.await_args.args[0].question
    assert question.startswith("Mark activities of field service order FSO/00001 (#1) as done: A (#1).")
    assert "completed by Rep One" in question and manager.request_human_input.await_count == 1


async def test_activities_tool_author_fallback_in_summary() -> None:
    routes = _activity_routes(_complete_routes([1]), [_row(1, "A")])
    routes[("res.users", "search_read")] = lambda a, k: []
    toolkit, _t, manager, _s = _tk(routes)
    result = await toolkit.complete_fso_activities(1, [1])
    assert result.status == "done"
    assert (
        "integration user (representative's user not found)" in manager.request_human_input.await_args.args[0].question
    )


async def test_activities_result_table() -> None:
    def make(on_done):
        return _tk(_activity_routes(_complete_routes([1]), [_row(1, "A"), _row(2, "B")], on_done=on_done))

    def answered_error(aid, state):
        raise OdooRPCError("no", error_data={"faultCode": 2, "faultString": "Nope"})

    def timeout(aid, state):
        raise TimeoutError("t")

    def second_fails(aid, state):
        if aid == 2:
            raise OdooRPCError("no", error_data={"faultCode": 2, "faultString": "Nope"})
        state[aid]["state"] = "done"

    toolkit, *_ = make(None)
    result = await toolkit.complete_fso_activities(1, [1, 2])
    assert (result.status, result.activities_applied) == ("done", True)
    toolkit, *_ = make(second_fails)
    result = await toolkit.complete_fso_activities(1, [1, 2])
    assert (result.status, result.activities_applied) == ("partial", True)
    assert [o.outcome for o in result.activities] == ["done", "error"]
    toolkit, *_ = make(answered_error)
    result = await toolkit.complete_fso_activities(1, [1, 2])
    assert (result.status, result.activities_applied) == ("error", False)
    assert [o.outcome for o in result.activities] == ["error", "not_attempted"] and result.activities[
        0
    ].detail == "Nope"
    toolkit, transport, *_ = make(timeout)
    result = await toolkit.complete_fso_activities(1, [1, 2])
    assert (result.status, result.activities_applied, result.warnings) == ("partial", None, ["outcome_unknown"])
    assert len(_calls(transport, "action_done")) == 1  # never replayed


async def test_input_validation_activities_tool_and_surface() -> None:
    toolkit, transport, _m, _s = _tk(_activity_routes(_complete_routes([1]), [_row(1, "A")]))
    for bad in ([], [1, 1], [0], list(range(1, 22))):
        with pytest.raises(ValidationError):
            await toolkit.complete_fso_activities(1, bad)
    assert transport.execute_kw.await_count == 0
    names = {t.name for t in toolkit.get_tools()}
    assert "odoo_complete_fso_activities" in names
    assert not any("cancel" in n and "activit" in n for n in names)


async def test_author_warning_reaches_toolkit_outcomes() -> None:
    routes = _activity_routes(_complete_routes([1, 1, 2]), [_row(1, "A", required=True)])
    routes[("res.users", "search_read")] = lambda a, k: []
    toolkit, _t, _m, _s = _tk(routes)
    result = await toolkit.complete_fso(1, [1])
    assert result.status == "completed" and result.activities[0].warnings == ["completed_by_unresolved"]
    routes = _activity_routes(_complete_routes([1]), [_row(1, "A")])
    routes[("fsm.person", "read")] = lambda a, k: (_ for _ in ()).throw(RuntimeError("acl"))
    toolkit, _t, _m, _s = _tk(routes)
    result = await toolkit.complete_fso_activities(1, [1])
    assert result.status == "done" and result.activities[0].warnings == ["completed_by_unreadable"]


async def test_required_activity_added_during_approval_to_empty_order_is_conflict() -> None:
    routes = _activity_routes(_complete_routes([1, 1, 2]), [])
    toolkit, transport, manager, state = _tk(routes)

    async def add(*a, **k):
        state[5] = _row(5, "New req", required=True)
        return manager.request_human_input.return_value

    manager.request_human_input.side_effect = add
    result = await toolkit.complete_fso(1)
    assert (result.status, result.warnings) == ("conflict", ["activities_changed_after_approval"])
    assert _calls(transport, "action_complete") == []


async def test_returns_pending_wins_over_no_representative_for_complete_fso() -> None:
    toolkit, transport, manager, _s = _tk(_complete_routes([1], pending=True, person=None))
    result = await toolkit.complete_fso(1)
    assert (result.status, result.warnings) == ("blocked", ["returns_pending"])
    manager.request_human_input.assert_not_awaited()
    toolkit, _t, _m, _s = _tk(_activity_routes(_complete_routes([1], pending=True, person=None), [_row(1, "A")]))
    result = await toolkit.complete_fso_activities(1, [1])  # the activities tool never applies returns
    assert (result.status, result.warnings) == ("denied", ["no_representative"])


async def test_resolved_user_with_empty_name_is_named_by_id() -> None:
    routes = _activity_routes(_complete_routes([1]), [_row(1, "A")])
    routes[("res.users", "search_read")] = lambda a, k: [{"id": 42, "name": False}]
    toolkit, _t, manager, _s = _tk(routes)
    result = await toolkit.complete_fso_activities(1, [1])
    question = manager.request_human_input.await_args.args[0].question
    assert result.status == "done" and "completed by user #42." in question and "integration user" not in question


async def test_detail_pending_names_are_never_empty() -> None:
    acts = [_row(1, "", required=True), _row(2, "Sign\nnow", required=True)]
    toolkit, _t, _m, _s = _tk(_activity_routes(_detail_routes(), acts))
    assert (await toolkit.get_fso_detail(1)).activities_pending == ["#1", "Sign now"]


async def test_revalidation_snapshot_unreadable_after_approval_is_conflict() -> None:
    for entry, args, stages in (("complete_fso", (1, [1]), [1, 1, 2]), ("complete_fso_activities", (1, [1]), [1, 1])):
        routes = _activity_routes(_complete_routes(stages), [_row(1, "A")])
        toolkit, transport, manager, state = _tk(routes)

        _break_snapshot_on_approval(transport, manager)
        result = await getattr(toolkit, entry)(*args)
        assert result.status == "conflict" and result.warnings == ["activities_changed_after_approval"], entry
        assert _writes(transport) == [] and _calls(transport, "action_complete") == []


def _break_snapshot_on_approval(transport, manager) -> None:
    result = manager.request_human_input.return_value

    async def hook(*a, **k):
        transport.execute_kw.side_effect = _broken(transport.execute_kw.side_effect)
        return result

    manager.request_human_input.side_effect = hook


def _broken(original):
    async def inner(model, method, args=None, kwargs=None):
        if model == "fsm.activity" and method == "search_read":
            raise RuntimeError("snapshot down")
        return await original(model, method, args, kwargs)

    return inner


async def test_stage_changed_after_approval_on_activities_path() -> None:
    routes = _activity_routes(_complete_routes([1, 3]), [_row(1, "A")])
    toolkit, transport, _m, _s = _tk(routes)
    result = await toolkit.complete_fso_activities(1, [1])
    assert (result.status, result.warnings) == ("conflict", ["stage_changed_after_approval"])
    assert _writes(transport) == []


async def test_full_complete_run_never_cancels() -> None:
    toolkit, transport, _m, _s = _tk(_activity_routes(_complete_routes([1, 1, 2]), [_row(1, "A", required=True)]))
    await toolkit.complete_fso(1, [1])
    for call in transport.execute_kw.await_args_list:
        model, method, args = call.args[0], call.args[1], call.args[2] if len(call.args) > 2 else None
        assert method != "action_cancel"
        if method == "write" and model == "fsm.activity":
            assert "state" not in args[1]
