"""FEAT-984: the ``micro-charts`` gate — Chart variants minibars / dots / thermometer (pivot props: TASK-6166)."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS, CHART_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
NEW = {"minibars", "dots", "thermometer"}


def _variant_values(schema: dict) -> set[str]:
    prop = schema["properties"]["variant"]
    branches = [prop, *prop.get("anyOf", [])]
    return {v for b in branches for v in b.get("enum", [])}


def _variant_lists(schema: dict) -> list[list[str]]:
    prop = schema["properties"]["variant"]
    return [b["enum"] for b in [prop, *prop.get("anyOf", [])] if "enum" in b]


def _chart(**kw) -> Component:
    return Component.model_validate({"id": "c", "component": "Chart", "type": "bar", "x": "k", "y": ["v"], **kw})


@pytest.fixture
def gate_open(monkeypatch):
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.MICRO_CHARTS})
    yield
    clear_model_cache()


def test_gate_constant_and_production_state():
    assert ix.MICRO_CHARTS == "micro-charts" and ix.MICRO_CHARTS not in ix.ENABLED_FEATURES


def test_full_schema_carries_the_variants():
    assert NEW <= _variant_values(CHART_SCHEMA)


def test_closed_gate_offers_none_and_keeps_order():
    offered = ix.offered_schema("Chart", CHART_SCHEMA)
    assert not NEW & _variant_values(offered)
    assert _variant_lists(offered) == [["half", "split", "ranked"]]
    assert NEW <= _variant_values(CHART_SCHEMA)  # the input is never mutated


def test_open_gate_offers_all(gate_open):
    assert NEW <= _variant_values(ix.offered_schema("Chart", CHART_SCHEMA))


def test_closed_gate_drops_the_variant_with_a_finding():
    clear_model_cache()
    out, warns = strip_unknown_props([_chart(variant="minibars")], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    comp = out[0]
    extra = comp.model_extra or {}
    assert extra.get("variant") is None
    assert any(
        w.get("code") == "INVALID_PROP_VALUE" and w.get("prop") == "variant" and w.get("action") == "dropped"
        for w in warns
    ), warns


def test_point_click_still_rejected_on_minibars(gate_open):
    comp = _chart(
        variant="minibars",
        interactions={"pointClick": {"functionCall": {"call": "noop", "args": {}}}},
    )
    issues = validate_components([comp], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert any("a chart with variant 'minibars' emits no clicks" in str(i) for i in issues), issues


def test_instructions_clause_follows_the_gate(gate_open, monkeypatch):
    assert "minibars" in ix.render_instructions(CHART_INSTRUCTIONS)
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {ix.MICRO_CHARTS})
    assert "minibars" not in ix.render_instructions(CHART_INSTRUCTIONS)


def test_guide_budget_open_and_closed(enable_all_features):
    assert len(build_guide()) <= GUIDE_MAX_CHARS
    assert len(build_guide(frozenset())) <= GUIDE_MAX_CHARS
    assert "minibars" in build_guide()
