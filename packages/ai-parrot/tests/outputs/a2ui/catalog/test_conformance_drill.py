"""FEAT-983 Module 2: Chart.drill validator rules and drill targets."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
LEVELS = ["category", "month", "item"]
DRILL_INTO = {"functionCall": {"call": "drillInto", "args": {"value": {"path": "/$event/category"}}}}


def _chart(cid="ch", **extra):
    base = {"id": cid, "component": "Chart", "type": "bar", "x": "category", "y": ["amount"],
            "drill": {"levels": LEVELS}}
    base.update(extra)
    return Component.model_validate(base)


def _check(comps):
    return validate_components(comps, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, props_mode="report")


def _codes(issues):
    return [i["code"] for i in issues if i["severity"] == "hard"]


@pytest.fixture(autouse=True)
def _open(enable_all_features):
    yield


def test_valid_drill_passes():
    assert _check([_chart(interactions={"pointClick": DRILL_INTO})]) == []


def test_drill_x_must_equal_level0():
    assert _codes(_check([_chart(x="month")])) == ["DRILL_INVALID"]


@pytest.mark.parametrize("levels", [["category"], ["a", "b", "c", "d", "e"], ["category", "category"], ["category", ""]])
def test_drill_levels_bounds_unique(levels):
    assert _codes(_check([_chart(drill={"levels": levels})])) == ["DRILL_INVALID"]


def test_drill_unknown_key_and_aggregate_enum():
    assert _codes(_check([_chart(drill={"levels": LEVELS, "bogus": 1})])) == ["DRILL_INVALID"]
    assert _codes(_check([_chart(drill={"levels": LEVELS, "aggregate": "median"})])) == ["DRILL_INVALID"]
    assert _check([_chart(drill={"levels": LEVELS, "aggregate": "avg", "breadcrumb": False})]) == []


@pytest.mark.parametrize("extra", [{"type": "gauge"}, {"variant": "ranked"}])
def test_drill_on_unclickable_type_or_variant(extra):
    assert "DRILL_INVALID" in _codes(_check([_chart(**extra)]))


def test_drillInto_target_without_drill():
    plain = Component.model_validate({"id": "plain", "component": "Chart", "type": "bar", "x": "category", "y": ["amount"],
                                      "interactions": {"pointClick": DRILL_INTO}})
    assert _codes(_check([plain])) == ["DRILL_INVALID"]
    pointing = {"functionCall": {"call": "drillInto", "args": {"value": "a", "widget": "plain"}}}
    emitter = _chart(cid="ch", interactions={"pointClick": pointing})
    other = Component.model_validate({"id": "plain", "component": "Chart", "type": "bar", "x": "category", "y": ["amount"]})
    assert _codes(_check([emitter, other])) == ["DRILL_INVALID"]
    assert _check([emitter, _chart(cid="plain")]) == []


def test_back_widget_target_without_drill():
    back = {"functionCall": {"call": "back", "args": {"widget": "plain"}}}
    holder = _chart(cid="ch", interactions={"blankClick": back})
    other = Component.model_validate({"id": "plain", "component": "Chart", "type": "bar", "x": "category", "y": ["amount"]})
    assert _codes(_check([holder, other])) == ["DRILL_INVALID"]
    assert _check([holder, _chart(cid="plain")]) == []


def test_drill_stripped_when_gate_closed(monkeypatch):
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {"drill"})
    out, warnings = strip_unknown_props([_chart()], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert [(w["code"], w["prop"]) for w in warnings] == [("UNKNOWN_PROP", "drill")]
    assert _codes(_check([_chart()])) == []  # soft only: the chart renders plain
