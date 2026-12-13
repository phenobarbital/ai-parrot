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


def test_closed_gate_rejects_everything(monkeypatch):
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    clear_model_cache()
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset())  # explicit closed state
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


# --- envelope-level partial updates (D24) ------------------------------------------------------

from parrot.outputs.a2ui.catalog import validate_envelope  # noqa: E402
from parrot.outputs.a2ui.catalog.base import CatalogValidationError  # noqa: E402
from parrot.outputs.a2ui.models import CreateSurface, UpdateComponents  # noqa: E402


def _update(*components):
    return UpdateComponents(surfaceId="s", components=list(components))


def _codes(exc):
    return {i["code"] for i in exc.value.issues}


def _snapshot(*components):
    return {c.id: c for c in components}


def test_partial_update_merged_state(phase1):
    table = _c(id="t", component="DataTable", columns=[{"name": "a"}])
    root = _c(id="root", component="Column", children=["ch", "t"])
    action = {"functionCall": {"call": "setFilter", "args": {"column": "a", "values": ["x"], "targets": ["t"]}}}
    chart = _chart(action)
    state = _snapshot(root, table, chart)
    # a one-chart patch passes with a complete snapshot (replacing an existing id is normal)
    validate_envelope(_update(chart), origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, existing_components=state)
    # an unchanged component now targets the wrong type
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(
            _update(_c(id="t", component="Text", text="x")),
            origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, existing_components=state,
        )
    assert "INTERACTION_TARGET_TYPE" in _codes(exc)
    # duplicate ids inside the patch fail
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(_update(chart, chart), origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, existing_components=state)
    assert "DUPLICATE_ID" in _codes(exc)
    # a create without root still fails; existing_components is rejected on a create
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(CreateSurface(surfaceId="s", catalogId=DEFAULT_CATALOG_ID, components=[chart]), origin=LLM)
    assert "MISSING_ROOT" in _codes(exc)
    with pytest.raises(ValueError):
        validate_envelope(
            CreateSurface(surfaceId="s", catalogId=DEFAULT_CATALOG_ID, components=[root]),
            existing_components=state,
        )


def test_partial_update_without_snapshot_does_not_raise_missing_root(phase1, caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        validate_envelope(_update(_chart(SET_FILTER)), origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert any("VALIDATION_CONTEXT_INCOMPLETE" in r.getMessage() for r in caplog.records)
    # locally provable errors still raise
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(_update(_chart("setFiltr")), origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "UNKNOWN_REACTION" in _codes(exc)


def test_partial_update_dangling_reference_with_snapshot(phase1):
    state = _snapshot(_c(id="root", component="Column", children=["a"]), _c(id="a", component="Text", text="x"))
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(
            _update(_c(id="root", component="Column", children=["a", "ghost"])),
            origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, existing_components=state,
        )
    assert "DANGLING_CHILD" in _codes(exc)


def test_partial_update_preserves_origin_boundary():
    tool_only = _c(id="doc", component="HtmlDocument", html="<p>x</p>")
    state = _snapshot(_c(id="root", component="Column", children=["doc"]), tool_only)
    patch = _c(id="x", component="Text", text="hi")
    # unchanged TOOL-only content over trusted state passes for an LLM patch
    validate_envelope(_update(patch), origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, existing_components=state)
    # the same content inside the patch is rejected
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(_update(tool_only), origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, existing_components=state)
    assert "TOOL_ONLY_NOT_ALLOWED_FOR_LLM" in _codes(exc)


def test_target_existence_and_type(phase1):
    def env(targets):
        action = {"functionCall": {"call": "setFilter", "args": {"column": "s", "values": ["x"], "targets": targets}}}
        return CreateSurface(
            surfaceId="s", catalogId=DEFAULT_CATALOG_ID,
            components=[
                _c(id="root", component="Column", children=["ch", "t", "x"]),
                _chart(action),
                _c(id="t", component="DataTable", columns=[]),
                _c(id="x", component="Text", text="t"),
            ],
        )

    validate_envelope(env(["t"]), origin=LLM)
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(env(["ghost"]), origin=LLM)
    assert "INTERACTION_TARGET_DANGLING" in _codes(exc)
    with pytest.raises(CatalogValidationError) as exc:
        validate_envelope(env(["x"]), origin=LLM)
    assert "INTERACTION_TARGET_TYPE" in _codes(exc)


def test_unchanged_existing_state_is_not_retroactively_rejected(phase1):
    """Review finding: cosmetic/interaction findings on UNCHANGED components must not reject an unrelated patch."""
    from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID as D

    existing = {
        "kpi": _c(id="kpi", component="KPICard", label="x", value=1, bogus=1),
        "ch": _chart(SET_FILTER),
        "t": _c(id="t", component="Text", text="a"),
    }
    patch = [_c(id="t", component="Text", text="b")]
    issues = validate_components(
        patch, origin=LLM, surface_catalog_id=D, props_mode="raise", is_update=True, existing_components=existing
    )
    assert _hard(issues) == []
    # ...but a patch that breaks a target type of an unchanged component is still caught
    existing["ch"] = _chart({"functionCall": {"call": "setFilter", "args": {"column": "s", "values": ["a"], "targets": ["t"]}}})
    issues = validate_components(
        patch, origin=LLM, surface_catalog_id=D, props_mode="raise", is_update=True, existing_components=existing
    )
    assert [i["code"] for i in _hard(issues)] == ["INTERACTION_TARGET_TYPE"]


# --- FEAT-983 TASK-6176: back.widget gating while drill is closed ------------------------------------------------

BACK_WIDGET = {"functionCall": {"call": "back", "args": {"widget": "ch"}}}


def _back_chart(action=BACK_WIDGET):
    return _chart(action, event="blankClick")


def test_back_widget_stripped_when_drill_closed(gates_1_7_0):
    """Soft finding, key dropped, chart otherwise valid."""
    from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props

    out, warnings = strip_unknown_props([_back_chart()], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert [w["code"] for w in warnings] == ["UNKNOWN_PROP"] and warnings[0]["prop"] == "interactions.blankClick.widget"
    cleaned = out[0].model_dump(by_alias=True, exclude_none=True) if hasattr(out[0], "model_dump") else out[0]
    call = cleaned["interactions"]["blankClick"]["functionCall"]
    assert "widget" not in call.get("args", {})
    # list form is stripped too, and the original is never mutated
    comp = _back_chart([BACK_WIDGET])
    _, warnings = strip_unknown_props([comp], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert len(warnings) == 1
    assert "widget" in comp.model_dump()["interactions"]["blankClick"][0]["functionCall"]["args"]
    # no hard finding from the raw dict
    assert _hard(_check([_back_chart()])) == []


def test_back_widget_kept_when_drill_open(monkeypatch):
    from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"drill"})
    _, warnings = strip_unknown_props([_back_chart()], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert warnings == []


# --- FEAT-983 TASK-6178: select.context, clear.scope by phase, selectTab index bound -----------------------------


def _select(args):
    return _chart({"functionCall": {"call": "select", "args": args}})


def test_select_context_shape(enable_all_features):
    ok = {"scope": "store", "key": {"path": "/$event/store"}, "context": {"name": {"path": "/$event/name"}, "n": "x"}}
    assert _check([_select(ok)]) == []
    for bad in ([1, 2], 5, {"n": 3}):
        issues = _check([_select({"scope": "store", "key": "k", "context": bad})])
        assert [i["code"] for i in _hard(issues)] == ["INVALID_REACTION_ARGS"], bad
    assert [i["code"] for i in _hard(_check([_select({"scope": "s", "key": "k", "bogus": 1})]))] == ["INVALID_REACTION_ARGS"]


def test_clear_scope_enum_by_phase(monkeypatch):
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

    def scope():
        return ix.offered_reaction_args("clear")["properties"]["scope"]["enum"]

    base = ix.ENABLED_FEATURES - {"selection", "drill"}
    monkeypatch.setattr(ix, "ENABLED_FEATURES", base)
    assert scope() == ["filters", "all"]
    monkeypatch.setattr(ix, "ENABLED_FEATURES", base | {"selection"})
    assert scope() == ["filters", "all", "selection"]
    monkeypatch.setattr(ix, "ENABLED_FEATURES", base | {"drill"})
    assert scope() == ["filters", "all", "drill"]


def _tabs(count=2):
    return _c(id="t", component="Tabs", tabs=[{"title": f"T{i}", "child": "k"} for i in range(count)])


def _tab_opener(index):
    return _chart({"functionCall": {"call": "selectTab", "args": {"tabs": "t", "index": index}}})


def test_selectTab_index_out_of_range(enable_all_features):
    kid = _c(id="k", component="Text", text="t")
    assert _hard(_check([_tab_opener(1), _tabs(2), kid])) == []
    issues = _hard(_check([_tab_opener(2), _tabs(2), kid]))
    assert [i["code"] for i in issues] == ["TAB_INDEX_OUT_OF_RANGE"]
    # a bound index is rejected by the (unchanged) args schema, never by the range check
    bound = [i["code"] for i in _hard(_check([_tab_opener({"path": "/$event/i"}), _tabs(2), kid]))]
    assert "TAB_INDEX_OUT_OF_RANGE" not in bound


def test_clear_scope_selection_and_drill_validate_end_to_end(enable_all_features, monkeypatch):
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

    def clear(scope):
        return _chart({"functionCall": {"call": "clear", "args": {"scope": scope}}})

    for scope in ("filters", "all", "selection", "drill"):
        assert _hard(_check([clear(scope)])) == [], scope
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {"selection", "drill"})
    issues = _hard(_check([clear("selection")]))
    assert [i["code"] for i in issues] == ["INVALID_REACTION_ARGS"]


def test_partial_update_tabs_shrink_flags_unchanged_emitter(enable_all_features):
    kid = _c(id="k", component="Text", text="t")
    existing = {c.id: c for c in (_tab_opener(1), _tabs(2), kid)}
    issues = _hard(_check([_tabs(1)], is_update=True, existing_components=existing))
    assert [i["code"] for i in issues] == ["TAB_INDEX_OUT_OF_RANGE"]


def test_partial_update_drop_drill_flags_unchanged_emitter(enable_all_features):
    pointing = {"functionCall": {"call": "drillInto", "args": {"value": "a", "widget": "tgt"}}}
    emitter = _chart(pointing)
    target = _c(id="tgt", component="Chart", type="bar", x="a", y=["b"], drill={"levels": ["a", "c"]})
    plain = _c(id="tgt", component="Chart", type="bar", x="a", y=["b"])
    assert _hard(_check([emitter, target])) == []
    issues = _hard(_check([plain], is_update=True, existing_components={c.id: c for c in (emitter, target)}))
    assert [i["code"] for i in issues] == ["DRILL_INVALID"]
