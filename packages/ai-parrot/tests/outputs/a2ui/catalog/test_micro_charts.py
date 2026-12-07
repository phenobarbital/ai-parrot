"""FEAT-984: the ``micro-charts`` gate — Chart variants minibars / dots / thermometer (pivot props: TASK-6166)."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_INSTRUCTIONS, CHART_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS, DATATABLE_SCHEMA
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
    assert ix.MICRO_CHARTS == "micro-charts" and ix.MICRO_CHARTS in ix.ENABLED_FEATURES  # opened in 1.8.0


def test_full_schema_carries_the_variants():
    assert NEW <= _variant_values(CHART_SCHEMA)


def test_closed_gate_offers_none_and_keeps_order(gates_1_7_0):
    offered = ix.offered_schema("Chart", CHART_SCHEMA)
    assert not NEW & _variant_values(offered)
    assert _variant_lists(offered) == [["half", "split", "ranked"]]
    assert NEW <= _variant_values(CHART_SCHEMA)  # the input is never mutated


def test_open_gate_offers_all(gate_open):
    assert NEW <= _variant_values(ix.offered_schema("Chart", CHART_SCHEMA))


def test_closed_gate_drops_the_variant_with_a_finding(gates_1_7_0):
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


def _pivot_props(schema: dict) -> dict:
    return schema["properties"]["pivot"]["properties"]


def _pivot_table(**pivot) -> Component:
    return Component.model_validate({
        "id": "t", "component": "DataTable", "variant": "pivot",
        "columns": [{"name": "y"}, {"name": "m"}, {"name": "v"}],
        "pivot": {"rows": "y", "column": "m", "measure": "v", **pivot},
    })


def _strip_pivot():
    return strip_unknown_props(
        [_pivot_table(sort="key-desc", mutedRows=["2025"])], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID
    )


def test_full_schema_carries_the_pivot_props():
    assert {"sort", "mutedRows"} <= set(_pivot_props(DATATABLE_SCHEMA))
    assert _pivot_props(DATATABLE_SCHEMA)["mutedRows"]["maxItems"] == 12


def test_closed_gate_hides_the_pivot_props(gates_1_7_0):
    props = _pivot_props(ix.offered_schema("DataTable", DATATABLE_SCHEMA))
    assert "sort" not in props and "mutedRows" not in props
    assert "sort" in _pivot_props(DATATABLE_SCHEMA)  # the input is never mutated


def test_open_gate_offers_the_pivot_props(gate_open):
    props = _pivot_props(ix.offered_schema("DataTable", DATATABLE_SCHEMA))
    assert {"sort", "mutedRows"} <= set(props)
    assert props["sort"]["enum"] == ["total", "key-desc", "key-asc", "source"]


def test_closed_gate_strips_the_pivot_props_with_findings(gates_1_7_0):
    clear_model_cache()
    out, warns = _strip_pivot()
    pivot = (out[0].model_extra or {})["pivot"]
    assert "sort" not in pivot and "mutedRows" not in pivot
    assert {pivot["rows"], pivot["column"], pivot["measure"]} == {"y", "m", "v"}
    dropped = [w for w in warns if w.get("action") == "dropped"]
    assert {w["prop"] for w in dropped} >= {"pivot.sort", "pivot.mutedRows"}
    assert all(w["code"] == "INVALID_PROP_VALUE" for w in dropped if w["prop"].startswith("pivot."))


def test_open_gate_keeps_the_pivot_props(gate_open):
    out, warns = _strip_pivot()
    pivot = (out[0].model_extra or {})["pivot"]
    assert pivot["sort"] == "key-desc" and pivot["mutedRows"] == ["2025"]
    assert not warns


def test_datatable_clause_follows_the_gate(gate_open, monkeypatch):
    assert "mutedRows" in ix.render_instructions(DATATABLE_INSTRUCTIONS)
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {ix.MICRO_CHARTS})
    assert "mutedRows" not in ix.render_instructions(DATATABLE_INSTRUCTIONS)


def test_micro_trims_still_match_the_closed_guide(enable_all_features, monkeypatch):
    from parrot.outputs.a2ui.catalog.parrot.guide import _MICRO_TRIMS

    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {ix.MICRO_CHARTS})
    closed = build_guide()
    stale = [old for old, _ in _MICRO_TRIMS if old not in closed]
    assert not stale, f"stale _MICRO_TRIMS entries: {stale}"
