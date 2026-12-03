"""FEAT-950 Module 3 (interactions half): reactions, events, variants, targets, overlay chains."""

from __future__ import annotations

import copy

import pytest

from parrot.outputs.a2ui.catalog._conformance import overlay_chain_issues, validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
TOOL = ProducerOrigin.TOOL

SET_FILTER = {"functionCall": {"call": "setFilter", "args": {"column": "state", "values": [{"path": "/$event/category"}]}}}


def _c(**kw) -> Component:
    return Component.model_validate(kw)


def _chart(call_or_action="setFilter", event="pointClick", **extra):
    action = call_or_action if isinstance(call_or_action, (dict, list)) else {"functionCall": {"call": call_or_action, "args": {}}}
    base = {"id": "ch", "component": "Chart", "type": "bar", "x": "a", "y": ["b"], "interactions": {event: action}}
    base.update(extra)
    return _c(**base)


def _check(comps, origin=LLM, mode="report", **kw):
    return validate_components(comps, origin=origin, surface_catalog_id=DEFAULT_CATALOG_ID, props_mode=mode, **kw)


def _hard(issues):
    return [i for i in issues if i["severity"] == "hard"]


def test_unknown_and_unavailable_reaction(phase1):
    issues = _check([_chart("setFiltr")], mode="raise")
    assert issues[0]["code"] == "UNKNOWN_REACTION"
    msg = issues[0]["message"]
    assert "openOverlay" not in msg and "setFilter" in msg and "clear" in msg and "Did you mean 'setFilter'" in msg
    issues = _check([_chart("openOverlay")])
    assert issues[0]["code"] == "REACTION_NOT_YET_AVAILABLE" and "'openOverlay'" in issues[0]["message"]
    assert "Available reactions: clear, setFilter" in issues[0]["message"]
    assert "drillInto" not in issues[0]["message"].split("Available")[1]
    for origin in (LLM, TOOL):
        assert _check([_chart("setFiltr")], origin=origin)[0]["severity"] == "hard"


def test_valid_set_filter_passes(phase1):
    assert _check([_chart(SET_FILTER)]) == []
    assert _check([_chart([SET_FILTER, {"functionCall": {"call": "clear"}}])]) == []


def test_batch_limit(phase1):
    issues = _check([_chart([SET_FILTER] * 4)])
    assert issues[0]["code"] == "INVALID_REACTION_ARGS" and "1-3 actions" in issues[0]["message"]
    assert _check([_chart([])])[0]["code"] == "INVALID_REACTION_ARGS"


def test_invalid_args_and_catalog_id(phase1):
    bad = {"functionCall": {"call": "setFilter", "args": {"column": "s"}}}
    assert _check([_chart(bad)])[0]["code"] == "INVALID_REACTION_ARGS"
    wrong = {"functionCall": {"call": "clear", "catalogId": "https://x/v1"}}
    assert _check([_chart(wrong, event="blankClick")])[0]["code"] == "INVALID_REACTION_ARGS"
    ok = {"functionCall": {"call": "clear", "catalogId": DEFAULT_CATALOG_ID}}
    assert _check([_chart(ok, event="blankClick")]) == []
    scope = {"functionCall": {"call": "clear", "args": {"scope": "selection"}}}
    assert _check([_chart(scope, event="blankClick")])[0]["code"] == "INVALID_REACTION_ARGS"
    unknown_arg = {"functionCall": {"call": "clear", "args": {"nope": 1}}}
    assert _check([_chart(unknown_arg, event="blankClick")])[0]["code"] == "INVALID_REACTION_ARGS"


def test_reaction_not_allowed_on_event(phase1):
    issues = _check([_chart(SET_FILTER, event="blankClick")])
    assert issues[0]["code"] == "REACTION_NOT_ALLOWED_ON_EVENT"
    issues = _check([_chart(SET_FILTER, event="hover")])
    assert issues[0]["code"] == "REACTION_NOT_ALLOWED_ON_EVENT"


def test_not_allowed_on_component(phase1):
    for comp in (
        _c(id="i", component="InfoCard", title="t", interactions={"x": SET_FILTER}),
        _c(id="t", component="Text", text="t", interactions={"x": SET_FILTER}),
        _c(id="m", component="Map", layers=[], interactions={"featureClick": SET_FILTER}),
    ):
        assert _check([comp])[0]["code"] == "INTERACTION_NOT_ALLOWED_ON_COMPONENT"


def test_closed_gate_rejects_everything():
    assert _check([_chart(SET_FILTER)])[0]["code"] == "INTERACTION_NOT_ALLOWED_ON_COMPONENT"


def test_event_origin_context(phase1):
    event_action = {"event": {"name": "refresh"}}
    for mode in ("report", "raise"):
        issues = _check([_chart(event_action)], origin=LLM, mode=mode)
        assert issues[0]["code"] == "INTERACTION_EVENT_RESERVED" and issues[0]["severity"] == "hard"
    assert _check([_chart(event_action)], origin=TOOL) == []
    malformed = {"event": {"nombre": "x"}}
    assert _check([_chart(malformed)], origin=TOOL)[0]["code"] == "INVALID_REACTION_ARGS"


@pytest.mark.parametrize("ctype", ["bar", "horizontalBar", "line", "area", "pie", "donut", "scatter"])
def test_point_click_chart_types(phase1, ctype):
    assert _check([_chart(SET_FILTER, type=ctype)]) == []


@pytest.mark.parametrize("ctype", ["gauge", "funnel", "waterfall", "heatmap", "treemap", "radar", "map"])
def test_point_click_rejected_on_other_types(phase1, ctype):
    assert _check([_chart(SET_FILTER, type=ctype)])[0]["code"] == "EVENT_NOT_EMITTED_BY_VARIANT"


@pytest.mark.parametrize("variant", ["half", "split", "ranked"])
def test_point_click_rejected_on_variants(phase1, variant):
    assert _check([_chart(SET_FILTER, variant=variant)])[0]["code"] == "EVENT_NOT_EMITTED_BY_VARIANT"


def test_chart_combinations_and_bound_type(phase1):
    for extra in ({"stacked": True}, {"splitSeries": True}, {"seriesTypes": ["bar", "line"], "y": ["a", "b"]}, {"layout": "half"}):
        assert _check([_chart(SET_FILTER, **extra)]) == [], extra
    issues = _check([_chart(SET_FILTER, type={"path": "/t"})])
    assert issues[0]["code"] == "EVENT_NOT_EMITTED_BY_VARIANT"


def _table(**extra):
    base = {"id": "t", "component": "DataTable", "columns": [{"name": "a"}], "interactions": {"rowClick": SET_FILTER}}
    base.update(extra)
    return _c(**base)


def test_row_click_variants(phase1):
    assert _check([_table()]) == []
    assert _check([_table(variant="formatted")]) == []
    for extra in ({"variant": "pivot"}, {"variant": "grouped"}, {"truncated": True}, {"totalRows": 500}):
        assert _check([_table(**extra)])[0]["code"] == "EVENT_NOT_EMITTED_BY_VARIANT", extra


def test_cell_click_not_offered_in_phase1(phase1):
    c = _table(interactions={"cellClick": SET_FILTER})
    assert _check([c])[0]["code"] == "REACTION_NOT_ALLOWED_ON_EVENT"


def test_kpi_click(phase1):
    c = _c(id="k", component="KPICard", label="a", value=1, interactions={"kpiClick": SET_FILTER})
    assert _check([c]) == []


def test_targets_existence_and_type(phase1):
    def with_targets(targets):
        action = {"functionCall": {"call": "setFilter", "args": {"column": "s", "values": ["x"], "targets": targets}}}
        return [_chart(action), _c(id="t", component="DataTable", columns=[]), _c(id="x", component="Text", text="t")]

    assert _check(with_targets(["t"])) == []
    assert _check(with_targets(["ghost"]))[0]["code"] == "INTERACTION_TARGET_DANGLING"
    assert _check(with_targets(["x"]))[0]["code"] == "INTERACTION_TARGET_TYPE"


def test_inline_not_allowed(phase1):
    issues = _check([_chart(SET_FILTER)], allow_interactions=False)
    assert issues[0]["code"] == "INTERACTION_NOT_ALLOWED_INLINE"


def test_target_checks_on_merged_view(phase1):
    action = {"functionCall": {"call": "setFilter", "args": {"column": "s", "values": ["x"], "targets": ["t"]}}}
    existing = {"t": _c(id="t", component="DataTable", columns=[]), "ch": _chart(action)}
    # patch replaces the table with a Text: the unchanged chart now targets the wrong type
    patch = [_c(id="t", component="Text", text="x")]
    issues = _check(patch, is_update=True, existing_components=existing)
    assert [i["code"] for i in issues] == ["INTERACTION_TARGET_TYPE"]
    # without a snapshot: a target outside the patch is not provable
    issues = _check([_chart(action)], is_update=True)
    assert {i["code"] for i in issues} == {"VALIDATION_CONTEXT_INCOMPLETE"}


# --- overlay chains (dormant until `overlays`, tested with every flag on) ---------------------


def _opener(cid, target, comp="Button"):
    action = {"functionCall": {"call": "openOverlay", "args": {"contentId": target}}}
    return _c(id=cid, component="Chart", type="bar", x="a", y=["b"], interactions={"pointClick": action})


def _chain(n):
    """c0 opens o1; o1's subtree holds a chart opening o2; ... depth n."""
    comps = [_opener("c0", "o1")]
    for i in range(1, n + 1):
        nxt = f"o{i + 1}" if i < n else None
        child = [f"x{i}"] if nxt else []
        comps.append(_c(id=f"o{i}", component="Column", children=[f"x{i}"] if nxt else []))
        if nxt:
            comps.append(_opener(f"x{i}", nxt))
    return comps


def test_overlay_depth_and_cycle(enable_all_features):
    assert overlay_chain_issues(_chain(4)) == []
    issues = overlay_chain_issues(_chain(5))
    assert [i["code"] for i in issues] == ["OVERLAY_DEPTH_EXCEEDED"]
    cyc = [_opener("c0", "o1"), _c(id="o1", component="Column", children=["x1"]), _opener("x1", "o1")]
    assert [i["code"] for i in overlay_chain_issues(cyc)] == ["OVERLAY_CYCLE"]


def test_overlay_chain_through_tabs_and_modal(enable_all_features):
    comps = [
        _opener("c0", "o1"),
        _c(id="o1", component="Tabs", tabs=[{"title": "a", "child": "m"}]),
        _c(id="m", component="Modal", trigger="m2", content="x1"),
        _c(id="m2", component="Text", text="t"),
        _opener("x1", "o1"),
    ]
    assert [i["code"] for i in overlay_chain_issues(comps)] == ["OVERLAY_CYCLE"]


def test_partial_update_overlay_cycle(enable_all_features):
    existing = {c.id: c for c in [_c(id="root", component="Column", children=["c0"]), _opener("c0", "o1"),
                                  _c(id="o1", component="Column", children=["x1"]), _c(id="x1", component="Text", text="t")]}
    snapshot = copy.deepcopy({k: v.model_dump() for k, v in existing.items()})
    patch = [_opener("x1", "o1")]  # replaces the Text with an opener closing the loop
    issues = _check(patch, is_update=True, existing_components=existing)
    assert "OVERLAY_CYCLE" in {i["code"] for i in issues}
    assert {k: v.model_dump() for k, v in existing.items()} == snapshot
    # without a snapshot the patch alone proves nothing about the chain
    issues = _check(patch, is_update=True)
    assert "OVERLAY_CYCLE" not in {i["code"] for i in issues}
    assert "VALIDATION_CONTEXT_INCOMPLETE" in {i["code"] for i in issues}


def test_deferred_reactions_validate_with_all_features(enable_all_features):
    drill = {"functionCall": {"call": "drillInto", "args": {"value": {"path": "/$event/category"}}}}
    c = _chart(drill, drill={"levels": ["a", "b"]})
    assert _hard(_check([c])) == []
    overlay = {"functionCall": {"call": "openOverlay", "args": {"contentId": {"path": "/x"}}}}
    assert _check([_chart(overlay)])[0]["code"] == "INVALID_REACTION_ARGS"
